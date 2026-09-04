"""B站动态与直播轮询及主动投递。"""

from __future__ import annotations

import asyncio
import time

from nonebot import logger
from nonebot.exception import ActionFailed
from nonebot_plugin_alconna import SerializeFailed
from nonebot_plugin_alconna.uniseg import Image, UniMessage
from nonebot_plugin_uniref import encode_ref, ref_to_target

from ..application.dynamic_collection import (
    DynamicCollection,
    DynamicFetchError,
    collect_followed_dynamic_pages,
    collect_user_dynamic_pages,
)
from ..config import Config
from ..core.data_models import (
    SubscriptionRef,
    TargetState,
    coerce_int,
)
from ..core.profile import extract_profile_from_author
from ..infra.auth import AuthService, is_login_invalid_error
from ..infra.bili_client import BiliClient
from ..infra.data_manager import DataManager
from ..render.messages import CardRenderer, format_live_close_message

_LIVE_DYNAMIC_TYPES = frozenset(
    {
        "DYNAMIC_TYPE_LIVE",
        "DYNAMIC_TYPE_LIVE_RCMD",
    }
)
_PUSH_INTERVAL_SECONDS = 0.5


def _message_kind(message: str | UniMessage) -> str:
    """标记发送消息的主要类型，便于 warning 日志排查。"""
    if isinstance(message, str):
        return "text"
    return "image-card" if message.has(Image) else "text"


async def _send_to_destinations(
    destinations: list[SubscriptionRef],
    message: str | UniMessage,
    *,
    target_label: str | None = None,
) -> None:
    """向由 UniRef 标识的订阅归属发送消息。"""
    msg = message if isinstance(message, UniMessage) else UniMessage(message)
    kind = _message_kind(message)
    for index, ref in enumerate(destinations):
        encoded_ref = encode_ref(ref)
        try:
            await msg.send(target=ref_to_target(ref))
        except ActionFailed as exc:
            info = getattr(exc, "info", None)
            detail = f", target={target_label}" if target_label else ""
            logger.warning(
                f"订阅归属 {encoded_ref} 推送失败{detail}, kind={kind}, info={info!r}"
            )
        except SerializeFailed as exc:
            detail = f", target={target_label}" if target_label else ""
            logger.warning(
                f"订阅归属 {encoded_ref} 暂无兼容 Bot 或可用发送路径{detail}, "
                f"kind={kind}, error={exc}"
            )
        except Exception:
            logger.exception(f"推送消息到订阅归属 {encoded_ref} 失败")

        if index + 1 < len(destinations):
            await asyncio.sleep(_PUSH_INTERVAL_SECONDS)


def _dynamic_pub_ts(item: dict) -> int:
    return coerce_int(item.get("modules", {}).get("module_author", {}).get("pub_ts", 0))


def _log_discarded_catchup_items(
    dynamic_mode: str,
    collection: DynamicCollection,
) -> None:
    if not collection.complete:
        return
    discarded = {
        uid: count for uid, count in collection.discarded_by_uid.items() if count > 0
    }
    if not discarded:
        return

    affected_uids = sorted(discarded)
    baselines = {uid: collection.baselines[uid] for uid in affected_uids}
    cutoffs = {uid: collection.effective_cutoffs[uid] for uid in affected_uids}
    received = {uid: collection.received_by_uid.get(uid, 0) for uid in affected_uids}
    logger.warning(
        "动态追赶窗口已丢弃陈旧候选: "
        f"dynamic_mode={dynamic_mode}, uids={affected_uids}, "
        f"old_baselines={baselines}, effective_cutoffs={cutoffs}, "
        f"pages={collection.pages}, received={received}, discarded={discarded}, "
        "stop_reason=catchup_cutoff"
    )


async def _process_dynamic_collection(
    targets: list[TargetState],
    collection: DynamicCollection,
    data_manager: DataManager,
    card_renderer: CardRenderer,
    *,
    dynamic_mode: str,
) -> None:
    _log_discarded_catchup_items(dynamic_mode, collection)
    for target in targets:
        uid = target.uid
        latest_seen_ts = collection.latest_seen_ts.get(uid, 0)
        if latest_seen_ts <= 0:
            continue

        current_ts = coerce_int(target.last_dynamic_ts)
        if latest_seen_ts > current_ts:
            data_manager.update_target(uid, last_dynamic_ts=latest_seen_ts)

        if collection.baselines.get(uid, current_ts) <= 0:
            logger.info(f"已为 {target.name}({uid}) 建立动态基线，跳过历史动态补发")
            continue

        candidates = collection.candidates_by_uid.get(uid, [])
        if not candidates:
            continue

        latest_item = collection.latest_item_by_uid.get(uid)
        if latest_item is not None:
            author = latest_item.get("modules", {}).get("module_author", {})
            profile = extract_profile_from_author(author)
            data_manager.apply_target_profile(uid, profile)

        push_items = [
            item for item in candidates if item.get("type") not in _LIVE_DYNAMIC_TYPES
        ]
        if not push_items:
            continue

        destinations = data_manager.get_destination_refs_by_target(uid)
        for item in sorted(push_items, key=_dynamic_pub_ts):
            rendered_msg = await card_renderer.build_dynamic_push_message(
                item,
                target,
            )
            await _send_to_destinations(
                destinations,
                rendered_msg,
                target_label=f"{target.name}({uid})",
            )


async def _check_per_up_target(
    target: TargetState,
    credential,
    cycle_started_ts: int,
    data_manager: DataManager,
    bili_client: BiliClient,
    auth_service: AuthService,
    card_renderer: CardRenderer,
    *,
    dynamic_mode: str,
    source: str,
) -> bool:
    try:
        collection = await collect_user_dynamic_pages(
            target.uid,
            coerce_int(target.last_dynamic_ts),
            cycle_started_ts,
            credential,
            bili_client.get_user_dynamics_new,
        )
    except DynamicFetchError as exc:
        if is_login_invalid_error(exc.cause):
            await auth_service.notify_login_invalid_once()
            logger.warning(
                f"检测 {target.name}({target.uid}) 动态时发现 B 站登录已失效，"
                f"dynamic_mode={dynamic_mode}, source={source}, pages={exc.pages}, "
                "stop_reason=login_invalid，本轮动态检测提前结束"
            )
            return False
        logger.exception(
            f"动态请求失败: dynamic_mode={dynamic_mode}, source={source}, "
            f"uid={target.uid}, pages={exc.pages}, stop_reason=request_error"
        )
        return True

    if not collection.complete:
        logger.warning(
            "动态分页未完整覆盖，本轮不提交该 UID 水位: "
            f"dynamic_mode={dynamic_mode}, source={source}, uid={target.uid}, "
            f"pages={collection.pages}, stop_reason={collection.stop_reason}, "
            "action=skip_cycle"
        )
        return True

    await _process_dynamic_collection(
        [target],
        collection,
        data_manager,
        card_renderer,
        dynamic_mode=dynamic_mode,
    )
    return True


async def _check_per_up_targets(
    targets: list[TargetState],
    credential,
    cycle_started_ts: int,
    data_manager: DataManager,
    bili_client: BiliClient,
    auth_service: AuthService,
    card_renderer: CardRenderer,
    *,
    dynamic_mode: str,
    source: str,
) -> bool:
    for index, target in enumerate(targets):
        should_continue = await _check_per_up_target(
            target,
            credential,
            cycle_started_ts,
            data_manager,
            bili_client,
            auth_service,
            card_renderer,
            dynamic_mode=dynamic_mode,
            source=source,
        )
        if not should_continue:
            return False
        if index + 1 < len(targets):
            await asyncio.sleep(1)
    return True


async def _check_follow_feed_targets(
    targets: list[TargetState],
    credential,
    cycle_started_ts: int,
    data_manager: DataManager,
    bili_client: BiliClient,
    auth_service: AuthService,
    card_renderer: CardRenderer,
) -> None:
    baselines = {target.uid: coerce_int(target.last_dynamic_ts) for target in targets}
    if credential is None:
        logger.warning(
            "聚合动态请求缺少有效凭据，跳过本轮: "
            f"dynamic_mode=follow_feed, "
            f"uids={sorted(baselines)}, "
            "pages=0, stop_reason=missing_credential, action=skip_cycle"
        )
        return

    try:
        collection = await collect_followed_dynamic_pages(
            baselines,
            cycle_started_ts,
            credential,
            bili_client.get_followed_dynamic_feed,
        )
        auth_service.reset_login_invalid_notify_state()
    except DynamicFetchError as exc:
        if is_login_invalid_error(exc.cause):
            await auth_service.notify_login_invalid_once()
            logger.warning(
                "聚合动态请求发现 B 站登录已失效: "
                f"dynamic_mode=follow_feed, uids={sorted(baselines)}, "
                f"pages={exc.pages}, stop_reason=login_invalid，"
                "本轮动态检测提前结束"
            )
            return
        logger.exception(
            "聚合动态请求失败，回退逐 UP: "
            f"dynamic_mode=follow_feed, uids={sorted(baselines)}, "
            f"pages={exc.pages}, stop_reason=request_error, "
            "action=fallback_per_up"
        )
    else:
        if collection.complete:
            await _process_dynamic_collection(
                targets,
                collection,
                data_manager,
                card_renderer,
                dynamic_mode="follow_feed",
            )
            return
        logger.warning(
            "聚合动态分页未完整覆盖，回退逐 UP: "
            f"dynamic_mode=follow_feed, uids={sorted(baselines)}, "
            f"pages={collection.pages}, stop_reason={collection.stop_reason}, "
            "action=fallback_per_up"
        )

    await asyncio.sleep(1)
    await _check_per_up_targets(
        targets,
        credential,
        cycle_started_ts,
        data_manager,
        bili_client,
        auth_service,
        card_renderer,
        dynamic_mode="follow_feed",
        source="per_up_fallback",
    )


async def check_dynamics(
    config: Config,
    data_manager: DataManager,
    bili_client: BiliClient,
    auth_service: AuthService,
    card_renderer: CardRenderer,
) -> None:
    """按配置的来源检测所有订阅用户的新动态。"""
    credential = auth_service.get_credential()
    targets = data_manager.get_all_targets()
    if not targets:
        return

    cycle_started_ts = int(time.time())
    dynamic_mode = config.bili_dynamic_mode
    if dynamic_mode == "follow_feed":
        await _check_follow_feed_targets(
            targets,
            credential,
            cycle_started_ts,
            data_manager,
            bili_client,
            auth_service,
            card_renderer,
        )
        return

    await _check_per_up_targets(
        targets,
        credential,
        cycle_started_ts,
        data_manager,
        bili_client,
        auth_service,
        card_renderer,
        dynamic_mode="per_up",
        source="per_up",
    )


# ============ 直播检测任务 ============


async def check_lives(
    data_manager: DataManager,
    bili_client: BiliClient,
    auth_service: AuthService,
    card_renderer: CardRenderer,
) -> None:
    """检测订阅用户的直播状态"""
    credential = auth_service.get_credential()
    targets = data_manager.get_all_targets()
    if not targets:
        return

    for target in targets:
        if not target.live_room_id:
            continue
        try:
            info = await bili_client.get_live_room_info(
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
                data_manager.update_target(
                    target.uid,
                    is_living=True,
                    live_start_ts=remote_live_start_ts or int(time.time()),
                )
                destinations = data_manager.get_destination_refs_by_target(target.uid)

                rendered_msg = await card_renderer.build_live_push_message(
                    target,
                    title,
                    target.live_room_id,
                    cover,
                    area_name,
                )
                await _send_to_destinations(
                    destinations,
                    rendered_msg,
                    target_label=f"{target.name}({target.uid})",
                )
            elif not is_living and was_living:
                duration = ""
                if target.live_start_ts:
                    seconds = max(0, int(time.time()) - target.live_start_ts)
                    hours, remainder = divmod(seconds, 3600)
                    minutes, _ = divmod(remainder, 60)
                    duration = f"{hours}小时{minutes}分钟"
                data_manager.update_target(
                    target.uid,
                    is_living=False,
                    live_start_ts=None,
                )
                destinations = data_manager.get_destination_refs_by_target(target.uid)
                msg = format_live_close_message(target.name, duration)
                await _send_to_destinations(
                    destinations,
                    msg,
                    target_label=f"{target.name}({target.uid})",
                )

        except Exception as exc:
            if is_login_invalid_error(exc):
                await auth_service.notify_login_invalid_once()
                logger.warning(
                    f"检测 {target.name}({target.uid}) 直播状态时发现 B 站登录已失效，"
                    "本轮直播检测提前结束"
                )
                return
            logger.exception(f"检测 {target.name}({target.uid}) 直播状态失败")

        await asyncio.sleep(1)
