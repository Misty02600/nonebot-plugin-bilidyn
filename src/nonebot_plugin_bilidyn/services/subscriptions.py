"""匹配和维护订阅目标，检查相邻两次轮询之间发生的动态与直播变化。"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Iterator
from typing import Literal

from bilibili_api import Credential
from nonebot import logger

from ..config import DynamicMode
from ..infra.bili_client import BiliClient
from ..infra.storage import BiliStorage
from ..models import (
    CredentialStatus,
    DynamicCollection,
    DynamicFetchError,
    DynamicUpdate,
    LiveEnded,
    LiveStarted,
    SubscriptionRef,
    TargetState,
    coerce_int,
    dynamic_pub_ts,
    is_login_invalid_error,
)
from .profile import (
    extract_live_room_id_from_user_info,
    extract_profile_from_author,
    extract_profile_from_user_info,
)

FollowSyncTrigger = Literal["startup", "qr_login"]

_LIVE_DYNAMIC_TYPES = frozenset(
    {
        "DYNAMIC_TYPE_LIVE",
        "DYNAMIC_TYPE_LIVE_RCMD",
    }
)
_CATCHUP_WINDOW_SECONDS = 6 * 60 * 60


def _effective_cutoff(baseline: int, cycle_started_ts: int) -> int:
    """没有基线时从本轮开始时间算起；已有基线最多回看六小时。"""
    if baseline <= 0:
        return cycle_started_ts
    return max(baseline, cycle_started_ts - _CATCHUP_WINDOW_SECONDS)


class MissingCredentialError(RuntimeError):
    """关注流订阅需要已登录的账号。"""


class SubscriptionService:
    """维护所有订阅方共用的 UP 主状态，每轮检查使用调用方提供的当前凭据。"""

    def __init__(
        self,
        storage: BiliStorage,
        bili_client: BiliClient,
    ) -> None:
        self._storage = storage
        self._bili_client = bili_client

    async def subscribe(
        self,
        ref: SubscriptionRef,
        uid: int,
        dynamic_mode: DynamicMode,
    ) -> tuple[bool, TargetState]:
        """首次全局订阅时先确认远端关注，成功后再保存订阅。"""
        first = not self._storage.has_target_subscribers(uid)
        target = await fetch_target_state(
            uid, self._storage.get_credential(), self._bili_client
        )
        if (
            dynamic_mode == "follow_feed"
            and first
            and not self._storage.has_target_subscribers(uid)
        ):
            credential = self._storage.get_credential()
            if credential is None:
                raise MissingCredentialError("关注流订阅缺少有效的 B 站登录凭据")
            await self._bili_client.ensure_user_followed(uid, credential)
        return self._storage.add_destination_subscription(ref, target), target

    async def sync_followed_targets(
        self,
        credential: Credential | None,
        *,
        dynamic_mode: DynamicMode,
        trigger: FollowSyncTrigger,
    ) -> None:
        """在关注流模式下尝试补齐已有目标的关注关系。

        Args:
            credential: 用于查询和修改关注关系的 B 站凭据。
            dynamic_mode: 当前动态获取路线。
            trigger: 发起同步的运行阶段，用于区分启动和二维码换号日志。
        """
        if dynamic_mode != "follow_feed":
            return

        trigger_label = "启动" if trigger == "startup" else "二维码登录"
        targets = self._storage.list_push_targets()
        if not targets:
            return
        if credential is None:
            logger.warning(f"{trigger_label}时缺少登录凭据，跳过同步关注")
            return

        for index, target in enumerate(targets):
            try:
                followed = await self._bili_client.ensure_user_followed(
                    target.uid,
                    credential,
                )
                if followed:
                    logger.info(f"{trigger_label}时已关注 UP 主 {target.uid}")
            except Exception as exc:
                if is_login_invalid_error(exc):
                    logger.warning(f"关注 UP 主 {target.uid} 时登录已失效：{exc!r}")
                    break
                logger.warning(f"关注 UP 主 {target.uid} 失败：{exc!r}")

            if index + 1 < len(targets):
                await asyncio.sleep(1)

    async def refresh_missing_live_room_ids(
        self,
        credential: Credential | None,
    ) -> None:
        """只补全缺失的直播间；登录失效时停止本轮，其他错误不影响后续目标。"""
        targets = [
            target
            for target in self._storage.list_push_targets()
            if not target.live_room_id
        ]
        for target in targets:
            try:
                info = await self._bili_client.get_user_info(target.uid, credential)
                live_room_id = extract_live_room_id_from_user_info(info)
                if live_room_id is None:
                    logger.debug(f"UP 主 {target.uid} 没有可用的直播间")
                else:
                    self._storage.update_target(target.uid, live_room_id=live_room_id)
                    logger.info(f"已补全 UP 主 {target.uid} 的直播间号 {live_room_id}")
            except Exception as exc:
                if is_login_invalid_error(exc):
                    logger.warning(
                        f"查询 UP 主 {target.uid} 的直播间时登录已失效：{exc!r}"
                    )
                    return
                logger.warning(f"补全 UP 主 {target.uid} 的直播间号失败：{exc!r}")

            await asyncio.sleep(1)

    async def check_dynamics(
        self,
        credential: Credential | None,
        *,
        dynamic_mode: DynamicMode,
    ) -> AsyncIterator[DynamicUpdate | CredentialStatus]:
        """按配置检查一轮动态。关注流不完整时，逐个 UP 主重查，避免推进错误的水位。"""
        targets = self._storage.list_push_targets()
        if not targets:
            return
        cycle_started_ts = int(time.time())
        if dynamic_mode == "follow_feed":
            baselines = {
                target.uid: coerce_int(target.last_dynamic_ts) for target in targets
            }
            if credential is None:
                logger.debug("缺少登录凭据，跳过本轮关注流检查")
                return
            try:
                collection = await self._bili_client.collect_followed_dynamics(
                    baselines,
                    credential,
                    cutoffs={
                        uid: _effective_cutoff(baseline, cycle_started_ts)
                        for uid, baseline in baselines.items()
                    },
                )
            except DynamicFetchError as exc:
                if is_login_invalid_error(exc.cause):
                    logger.warning(f"查询关注流时登录已失效：{exc.cause!r}")
                    yield CredentialStatus.INVALID
                    return
                logger.warning(f"查询关注流失败：{exc.cause!r}")
                logger.debug("本轮改为逐个查询 UP 主动态")
            else:
                yield CredentialStatus.FOLLOW_FEED_AVAILABLE
                if collection.complete:
                    for update in self._dynamic_updates(targets, collection):
                        yield update
                    return
                logger.debug("关注流分页不完整，本轮改为逐个查询 UP 主动态")
            await asyncio.sleep(1)

        for index, target in enumerate(targets):
            baseline = coerce_int(target.last_dynamic_ts)
            try:
                collection = await self._bili_client.collect_user_dynamics(
                    target.uid,
                    baseline,
                    credential,
                    cutoff_ts=_effective_cutoff(baseline, cycle_started_ts),
                )
            except DynamicFetchError as exc:
                if is_login_invalid_error(exc.cause):
                    logger.warning(
                        f"查询 UP 主 {target.uid} 的动态时登录已失效：{exc.cause!r}"
                    )
                    yield CredentialStatus.INVALID
                    return
                logger.warning(f"查询 UP 主 {target.uid} 的动态失败：{exc.cause!r}")
            else:
                if collection.complete:
                    for update in self._dynamic_updates([target], collection):
                        yield update
                else:
                    logger.debug(f"UP 主 {target.uid} 的动态分页不完整，保留原水位")
            if index + 1 < len(targets):
                await asyncio.sleep(1)

    def _dynamic_updates(
        self,
        targets: list[TargetState],
        collection: DynamicCollection,
    ) -> Iterator[DynamicUpdate]:
        """逐个更新目标的动态水位；首次建立基线时不补发历史动态。

        已有基线时更新作者资料，并按发布时间从早到晚返回待推送的非直播动态。
        """
        for target in targets:
            uid = target.uid
            latest_seen_ts = collection.latest_seen_ts.get(uid, 0)
            if latest_seen_ts <= 0:
                continue

            current_ts = coerce_int(target.last_dynamic_ts)
            if latest_seen_ts > current_ts:
                self._storage.update_target(uid, last_dynamic_ts=latest_seen_ts)

            if collection.baselines.get(uid, current_ts) <= 0:
                logger.info(f"已为 UP 主 {uid} 建立动态基线")
                continue

            candidates = collection.candidates_by_uid.get(uid, [])
            if not candidates:
                continue

            latest_item = collection.latest_item_by_uid.get(uid)
            if latest_item is not None:
                author = latest_item.get("modules", {}).get("module_author", {})
                profile = extract_profile_from_author(author)
                self._storage.apply_target_profile(uid, profile)

            push_items = [
                item
                for item in candidates
                if item.get("type") not in _LIVE_DYNAMIC_TYPES
            ]
            if not push_items:
                continue

            yield DynamicUpdate(target, sorted(push_items, key=dynamic_pub_ts))

    async def check_lives(
        self,
        credential: Credential | None,
    ) -> AsyncIterator[LiveStarted | LiveEnded | CredentialStatus]:
        """比较远端直播状态与本地记录；发现开播、新场次或下播时先更新记录，再返回状态变化。"""
        targets = self._storage.list_push_targets()
        if not targets:
            return

        for target in targets:
            if not target.live_room_id:
                continue
            try:
                info = await self._bili_client.get_live_room_info(
                    target.live_room_id,
                    credential,
                )
                if not info:
                    continue

                room_info = info.get("room_info", {})
                live_status = room_info.get("live_status", 0)
                title = room_info.get("title", "")
                cover = room_info.get("cover", "")
                area_name = room_info.get("area_name", "")
                remote_live_start_ts = coerce_int(room_info.get("live_start_time"))

                was_living = target.is_living
                is_living = live_status == 1
                is_new_live = is_living and (
                    not was_living
                    or remote_live_start_ts > coerce_int(target.live_start_ts)
                )

                if is_new_live:
                    self._storage.update_target(
                        target.uid,
                        is_living=True,
                        live_start_ts=remote_live_start_ts or int(time.time()),
                    )
                    yield LiveStarted(
                        target, target.live_room_id, title, cover, area_name
                    )
                elif not is_living and was_living:
                    duration = None
                    if target.live_start_ts:
                        duration = max(0, int(time.time()) - target.live_start_ts)
                    self._storage.update_target(
                        target.uid,
                        is_living=False,
                        live_start_ts=None,
                    )
                    yield LiveEnded(target, duration)

            except Exception as exc:
                if is_login_invalid_error(exc):
                    logger.warning(
                        f"查询直播间 {target.live_room_id} 时登录已失效：{exc!r}"
                    )
                    yield CredentialStatus.INVALID
                    return
                logger.warning(f"查询直播间 {target.live_room_id} 失败：{exc!r}")

            await asyncio.sleep(1)


_MAX_NAME_CANDIDATES = 5
_NAME_SCORE_CUTOFF = 40.0
_NAME_AUTO_SELECT_SCORE = 88.0
_NAME_AUTO_SELECT_MARGIN = 8.0


class TargetResolutionError(ValueError):
    """输入无法确定唯一的 UP 主，异常消息包含原因或可选 UID。"""


def match_target_name(query: str, names: dict[int, str]) -> int:
    """从 UID 到昵称的候选表匹配一个 UP 主；无法确定时抛出 TargetResolutionError。"""
    matches = [(name, 100.0, uid) for uid, name in names.items() if name == query]
    if len(matches) == 1:
        return matches[0][2]
    if not matches:
        from rapidfuzz import fuzz, process

        matches = process.extract(
            query,
            names,
            scorer=fuzz.WRatio,
            limit=_MAX_NAME_CANDIDATES,
            score_cutoff=_NAME_SCORE_CUTOFF,
        )
        if not matches:
            raise TargetResolutionError(f"未找到与“{query}”接近的 UP 主，请改用 UID")

        # 只有首选足够相似、且与次选拉开差距时才自动选中。
        _, best_score, best_uid = matches[0]
        if best_score >= _NAME_AUTO_SELECT_SCORE and (
            len(matches) == 1 or best_score - matches[1][1] >= _NAME_AUTO_SELECT_MARGIN
        ):
            return best_uid

    lines = [f"无法确定“{query}”指的是哪位 UP 主，请改用 UID："]
    for name, score, uid in matches:
        lines.append(f"- {name} (UID: {uid}, 匹配度: {score:.1f})")
    raise TargetResolutionError("\n".join(lines))


async def fetch_target_state(
    uid: int,
    credential: Credential | None,
    bili_client: BiliClient,
) -> TargetState:
    """拉取并初始化订阅目标状态。"""
    subscribed_ts = int(time.time())
    info = await bili_client.get_user_info(uid, credential)
    profile = extract_profile_from_user_info(info)
    live_room_id = extract_live_room_id_from_user_info(info)

    return profile.to_target_state(
        uid=uid,
        fallback_name=str(info.get("name") or uid),
        live_room_id=live_room_id,
        last_dynamic_ts=subscribed_ts,
    )
