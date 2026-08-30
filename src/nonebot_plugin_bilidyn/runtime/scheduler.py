"""B站动态和直播检测定时任务。"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime

from nonebot import logger, require
from nonebot.exception import ActionFailed
from nonebot_plugin_alconna.uniseg import Image, UniMessage

require("nonebot_plugin_apscheduler")
from nonebot_plugin_apscheduler import scheduler

from ..config import plugin_config
from ..core.data_models import (
    TargetState,
    coerce_int,
)
from ..core.profile import (
    apply_profile_updates,
    extract_live_room_id_from_user_info,
    extract_profile_from_author,
    format_profile_summary,
)
from ..infra.auth import (
    get_credential,
    is_login_invalid_error,
    notify_login_invalid_once,
    reset_login_invalid_notify_state,
)
from ..infra.bili_client import (
    ensure_user_followed,
    get_followed_dynamic_feed,
    get_live_room_info,
    get_user_dynamics_new,
    get_user_info,
)
from ..infra.data_manager import data_manager
from ..render import render_dynamic_card, render_live_card
from .dynamic_source import (
    DynamicCollection,
    DynamicFetchError,
    collect_followed_dynamic_pages,
    collect_user_dynamic_pages,
)

_DYNAMIC_TYPE_TEXT: dict[str, str] = {
    "DYNAMIC_TYPE_WORD": "动态",
    "DYNAMIC_TYPE_DRAW": "动态",
    "DYNAMIC_TYPE_FORWARD": "转发动态",
    "DYNAMIC_TYPE_AV": "视频",
    "DYNAMIC_TYPE_ARTICLE": "专栏",
    "DYNAMIC_TYPE_MUSIC": "音乐",
    "DYNAMIC_TYPE_LIVE": "直播",
    "DYNAMIC_TYPE_LIVE_RCMD": "直播",
    "DYNAMIC_TYPE_PGC": "番剧",
    "DYNAMIC_TYPE_PGC_UNION": "番剧",
    "DYNAMIC_TYPE_COMMON_SQUARE": "动态",
    "DYNAMIC_TYPE_UGC_SEASON": "合集",
    "DYNAMIC_TYPE_NONE": "已删除",
}

_LIVE_DYNAMIC_TYPES = frozenset(
    {
        "DYNAMIC_TYPE_LIVE",
        "DYNAMIC_TYPE_LIVE_RCMD",
    }
)


def format_dynamic_message(item: dict, target_name: str) -> str:
    """格式化动态消息为推送文本。

    Args:
        item: bilibili-api 返回的单条动态数据。
        target_name: 兜底使用的 UP 主名称。

    Returns:
        str: 可直接发送的动态文本。
    """
    dtype = item.get("type", "DYNAMIC_TYPE_UNKNOWN")
    type_text = _DYNAMIC_TYPE_TEXT.get(dtype, "动态")

    modules = item.get("modules", {})
    author = modules.get("module_author", {})
    name = author.get("name", target_name)
    pub_time = author.get("pub_time", "")

    dynamic_module = modules.get("module_dynamic", {})
    desc = dynamic_module.get("desc", {})
    text = desc.get("text", "") if desc else ""

    major = dynamic_module.get("major", {})
    major_text = ""
    if major:
        major_type = major.get("type", "")
        if major_type == "MAJOR_TYPE_ARCHIVE":
            archive = major.get("archive", {})
            title = archive.get("title", "")
            major_text = f"\n📺 {title}"
        elif major_type == "MAJOR_TYPE_ARTICLE":
            article = major.get("article", {})
            title = article.get("title", "")
            major_text = f"\n📝 {title}"
        elif major_type == "MAJOR_TYPE_DRAW":
            draw = major.get("draw", {})
            items = draw.get("items", [])
            if items:
                major_text = f"\n🖼️ 共{len(items)}张图片"

    did = item.get("id_str", "")
    link = f"https://t.bilibili.com/{did}" if did else ""

    summary = ""
    target = (
        data_manager.get_target(int(author.get("mid") or 0))
        if author.get("mid")
        else None
    )
    if target is not None:
        summary = format_profile_summary(target)

    parts = [f"【{name}】发布了{type_text}"]
    if summary:
        parts.append(summary)
    if pub_time:
        parts.append(pub_time)
    if text:
        content = text[:200] + ("..." if len(text) > 200 else "")
        parts.append(content)
    if major_text:
        parts.append(major_text)
    if link:
        parts.append(link)

    return "\n".join(parts)


def _format_dynamic_push_msg(item: dict, target_name: str) -> str:
    """格式化原插件默认风格的动态推送文本。"""
    dtype = item.get("type", "DYNAMIC_TYPE_UNKNOWN")
    type_text = _DYNAMIC_TYPE_TEXT.get(dtype, "动态")
    author = item.get("modules", {}).get("module_author", {})
    name = author.get("name", target_name) or target_name
    did = item.get("id_str", "")
    parts = [f"{name}@{type_text}"]
    if did:
        parts.append(f"https://t.bilibili.com/{did}")
    return "\n".join(parts)


def _format_live_msg(
    target: TargetState,
    title: str,
    room_id: int,
    cover: str = "",
) -> str:
    """格式化直播消息"""
    parts = [f"【{target.name}】正在直播！"]
    summary = format_profile_summary(target)
    if summary:
        parts.append(summary)
    parts.append(f"标题: {title}")
    parts.append(f"https://live.bilibili.com/{room_id}")
    return "\n".join(parts)


def _format_live_push_msg(target_name: str, room_id: int) -> str:
    """格式化原插件默认风格的直播开播文本。"""
    return f"{target_name}@直播\nhttps://live.bilibili.com/{room_id}"


def _format_live_close_msg(target_name: str, duration: str = "") -> str:
    """格式化原插件默认风格的直播结束消息。"""
    message = f"{target_name} 直播结束啦!"
    if duration:
        message += f"\n直播时长: {duration}"
    return message


async def build_dynamic_push_message(
    item: dict,
    target: TargetState | None,
    fallback_name: str = "",
) -> str | UniMessage:
    """构建原插件默认风格的动态推送消息。"""
    target_name = (
        item.get("modules", {}).get("module_author", {}).get("name", "")
        or (target.name if target is not None else "")
        or fallback_name
    )
    try:
        image_bytes = await render_dynamic_card(item, target)
        return (
            UniMessage(Image(raw=image_bytes))
            + "\n"
            + _format_dynamic_push_msg(item, target_name)
        )
    except Exception:
        logger.debug("动态图片渲染失败，回退到文本", exc_info=True)
        return format_dynamic_message(item, target_name)


async def build_live_push_message(
    target: TargetState,
    title: str,
    room_id: int,
    cover: str = "",
    area_name: str = "",
) -> str | UniMessage:
    """构建原插件默认风格的直播开播消息。"""
    try:
        image_bytes = await render_live_card(target, title, room_id, cover, area_name)
        return (
            UniMessage(Image(raw=image_bytes))
            + "\n"
            + _format_live_push_msg(target.name, room_id)
        )
    except Exception:
        logger.debug("直播图片渲染失败，回退到文本", exc_info=True)
        return _format_live_msg(target, title, room_id)


async def _render_or_format(item: dict, target: TargetState) -> str | UniMessage:
    """尝试渲染动态图片，失败时回退到纯文本。"""
    return await build_dynamic_push_message(item, target)


def _message_kind(message: str | UniMessage) -> str:
    """标记发送消息的主要类型，便于 warning 日志排查。"""
    if isinstance(message, str):
        return "text"
    return "image-card" if message.has(Image) else "text"


async def _send_to_groups(
    group_ids: list[str],
    message: str | UniMessage,
    *,
    target_label: str | None = None,
) -> None:
    """向多个群发送消息。"""
    push_interval = plugin_config.bili_push.push_interval
    msg = message if isinstance(message, UniMessage) else UniMessage(message)
    kind = _message_kind(message)
    for group_id in group_ids:
        try:
            target = data_manager.get_group_target(group_id)
            if target is None:
                logger.debug(f"群 {group_id} 未绑定推送目标，跳过本次推送")
                continue
            await msg.send(target=target)
            if push_interval > 0:
                await asyncio.sleep(push_interval)
        except ActionFailed as exc:
            info = getattr(exc, "info", None)
            detail = f", target={target_label}" if target_label else ""
            logger.warning(
                f"群 {group_id} 推送失败{detail}, kind={kind}, info={info!r}"
            )
        except Exception:
            logger.exception(f"推送消息到群 {group_id} 失败")


# ============ 动态检测任务 ============


async def refresh_live_room_ids_on_startup(credential=None) -> None:
    """启动时为缺少直播间 ID 的历史订阅补全数据。"""
    targets = [
        target for target in data_manager.get_all_targets() if not target.live_room_id
    ]

    for target in targets:
        try:
            info = await get_user_info(target.uid, credential)
            reset_login_invalid_notify_state()
            live_room_id = extract_live_room_id_from_user_info(info)
            if live_room_id is None:
                logger.debug(f"{target.name}({target.uid}) 没有可用的直播间")
            else:
                data_manager.update_target(target.uid, live_room_id=live_room_id)
                logger.info(
                    f"启动时已补全 {target.name}({target.uid}) 的直播间 ID: "
                    f"{live_room_id}"
                )
        except Exception as exc:
            if is_login_invalid_error(exc):
                logger.warning("启动补全直播间信息时发现 B 站登录已失效，跳过本轮补全")
                return
            logger.exception(f"启动补全 {target.name}({target.uid}) 直播间信息失败")

        await asyncio.sleep(1)


async def sync_followed_targets_on_startup(credential=None) -> None:
    """在关注流模式启动时尝试补齐已有目标的关注关系。"""
    if plugin_config.bili_check.dynamic_mode != "follow_feed":
        return

    targets = data_manager.get_all_targets()
    if not targets:
        return
    if credential is None:
        logger.warning(
            "启动关注同步缺少有效凭据，跳过补关注并继续使用关注流: "
            f"dynamic_mode=follow_feed, "
            f"uids={sorted(target.uid for target in targets)}, "
            "stop_reason=missing_credential, action=continue_follow_feed"
        )
        return

    for index, target in enumerate(targets):
        try:
            await ensure_user_followed(target.uid, credential)
            reset_login_invalid_notify_state()
        except Exception as exc:
            if is_login_invalid_error(exc):
                logger.warning(
                    "启动关注同步发现 B 站登录已失效，停止补关注并继续使用关注流: "
                    f"dynamic_mode=follow_feed, uid={target.uid}, "
                    "stop_reason=login_invalid, action=continue_follow_feed"
                )
                break
            logger.warning(
                f"启动关注同步失败，{target.name}({target.uid}) 仍使用关注流: "
                f"dynamic_mode=follow_feed, uid={target.uid}, "
                "stop_reason=follow_failed, action=continue_follow_feed, "
                f"error={exc!r}"
            )

        if index + 1 < len(targets):
            await asyncio.sleep(1)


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
            apply_profile_updates(target, profile)
            data_manager.apply_target_profile(uid, profile)

        push_items = [
            item for item in candidates if item.get("type") not in _LIVE_DYNAMIC_TYPES
        ]
        if not push_items:
            continue

        group_ids = data_manager.get_group_ids_by_target(uid)
        for item in sorted(push_items, key=_dynamic_pub_ts):
            rendered_msg = await _render_or_format(item, target)
            await _send_to_groups(
                group_ids,
                rendered_msg,
                target_label=f"{target.name}({uid})",
            )


async def _check_per_up_target(
    target: TargetState,
    credential,
    cycle_started_ts: int,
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
            get_user_dynamics_new,
        )
        reset_login_invalid_notify_state()
    except DynamicFetchError as exc:
        if is_login_invalid_error(exc.cause):
            await notify_login_invalid_once()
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
        dynamic_mode=dynamic_mode,
    )
    return True


async def _check_per_up_targets(
    targets: list[TargetState],
    credential,
    cycle_started_ts: int,
    *,
    dynamic_mode: str,
    source: str,
) -> bool:
    for index, target in enumerate(targets):
        should_continue = await _check_per_up_target(
            target,
            credential,
            cycle_started_ts,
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
) -> None:
    baselines = {target.uid: coerce_int(target.last_dynamic_ts) for target in targets}
    if credential is None:
        logger.warning(
            "聚合动态请求缺少有效凭据，回退逐 UP: "
            f"dynamic_mode=follow_feed, "
            f"uids={sorted(baselines)}, "
            "pages=0, stop_reason=missing_credential, action=fallback_per_up"
        )
        await _check_per_up_targets(
            targets,
            credential,
            cycle_started_ts,
            dynamic_mode="follow_feed",
            source="per_up_fallback",
        )
        return

    try:
        collection = await collect_followed_dynamic_pages(
            baselines,
            cycle_started_ts,
            credential,
            get_followed_dynamic_feed,
        )
        reset_login_invalid_notify_state()
    except DynamicFetchError as exc:
        if is_login_invalid_error(exc.cause):
            await notify_login_invalid_once()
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
        dynamic_mode="follow_feed",
        source="per_up_fallback",
    )


async def check_dynamics() -> None:
    """按配置的来源检测所有订阅用户的新动态。"""
    credential = get_credential()
    targets = data_manager.get_all_targets()
    if not targets:
        return

    cycle_started_ts = int(time.time())
    if plugin_config.bili_check.dynamic_mode == "follow_feed":
        await _check_follow_feed_targets(targets, credential, cycle_started_ts)
        return

    await _check_per_up_targets(
        targets,
        credential,
        cycle_started_ts,
        dynamic_mode="per_up",
        source="per_up",
    )


# ============ 直播检测任务 ============


async def check_lives() -> None:
    """检测订阅用户的直播状态"""
    credential = get_credential()
    targets = data_manager.get_all_targets()
    if not targets:
        return

    for target in targets:
        if not target.live_room_id:
            continue
        try:
            info = await get_live_room_info(target.live_room_id, credential)
            reset_login_invalid_notify_state()
            if not info:
                continue

            room_info = info.get("room_info", {})
            live_status = room_info.get("live_status", 0)
            title = room_info.get("title", "")
            cover = room_info.get("cover", "")
            area_name = room_info.get("area_name", "")

            was_living = target.is_living
            is_living = live_status == 1

            if is_living and not was_living:
                data_manager.update_target(
                    target.uid,
                    is_living=True,
                    live_start_ts=int(time.time()),
                )
                group_ids = data_manager.get_group_ids_by_target(target.uid)

                rendered_msg = await build_live_push_message(
                    target,
                    title,
                    target.live_room_id,
                    cover,
                    area_name,
                )
                await _send_to_groups(
                    group_ids,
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
                group_ids = data_manager.get_group_ids_by_target(target.uid)
                msg = _format_live_close_msg(target.name, duration)
                await _send_to_groups(
                    group_ids,
                    msg,
                    target_label=f"{target.name}({target.uid})",
                )

        except Exception as exc:
            if is_login_invalid_error(exc):
                await notify_login_invalid_once()
                logger.warning(
                    f"检测 {target.name}({target.uid}) 直播状态时发现 B 站登录已失效，"
                    "本轮直播检测提前结束"
                )
                return
            logger.exception(f"检测 {target.name}({target.uid}) 直播状态失败")

        await asyncio.sleep(1)


# ============ 注册定时任务 ============


def _is_low_speed_hour() -> bool:
    """判断当前是否处于低频时段。"""
    check_cfg = plugin_config.bili_check
    hour = datetime.now().hour
    start, end = check_cfg.low_speed_start, check_cfg.low_speed_end
    if start <= end:
        return start <= hour < end
    # 跨午夜，如 23:00 ~ 06:00
    return hour >= start or hour < end


def _effective_interval(base: int) -> int:
    """根据低频时段返回实际的检测间隔。"""
    if _is_low_speed_hour():
        return base * plugin_config.bili_check.low_speed_multiplier
    return base


def setup_scheduler() -> None:
    """注册定时检测任务"""
    check_cfg = plugin_config.bili_check

    dynamic_interval = _effective_interval(check_cfg.dynamic_interval)
    live_interval = _effective_interval(check_cfg.live_interval)

    scheduler.add_job(
        check_dynamics,
        "interval",
        seconds=dynamic_interval,
        id="bili_check_dynamics",
        replace_existing=True,
        misfire_grace_time=30,
    )
    scheduler.add_job(
        check_lives,
        "interval",
        seconds=live_interval,
        id="bili_check_lives",
        replace_existing=True,
        misfire_grace_time=30,
    )

    # 每小时重新评估是否需要调整间隔
    scheduler.add_job(
        _refresh_intervals,
        "cron",
        minute=0,
        id="bili_refresh_intervals",
        replace_existing=True,
    )

    logger.info(f"B站订阅任务已注册: 动态{dynamic_interval}s, 直播{live_interval}s")


def _refresh_intervals() -> None:
    """整点重新评估检测间隔并更新任务。"""
    check_cfg = plugin_config.bili_check
    dynamic_interval = _effective_interval(check_cfg.dynamic_interval)
    live_interval = _effective_interval(check_cfg.live_interval)

    dyn_job = scheduler.get_job("bili_check_dynamics")
    if dyn_job is not None:
        dyn_job.reschedule("interval", seconds=dynamic_interval)

    live_job = scheduler.get_job("bili_check_lives")
    if live_job is not None:
        live_job.reschedule("interval", seconds=live_interval)

    logger.debug(f"更新检测间隔: 动态{dynamic_interval}s, 直播{live_interval}s")
