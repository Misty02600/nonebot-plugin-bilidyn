"""B站动态和直播检测定时任务。"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime

from bilibili_api import live as bili_live
from bilibili_api import user as bili_user
from nonebot import logger, require
from nonebot_plugin_alconna.uniseg import Image, UniMessage

require("nonebot_plugin_apscheduler")
from nonebot_plugin_apscheduler import scheduler

from .config import plugin_config
from .core.data_models import (
    DynamicFilterType,
    FilterMode,
    GroupSubscription,
    TargetState,
    coerce_int,
)
from .credential import (
    get_credential,
    is_login_invalid_error,
    notify_login_invalid_once,
    reset_login_invalid_notify_state,
)
from .group_runtime import (
    get_accessible_group_ids_by_self_id,
    should_warn_stale_group,
    split_sendable_and_stale_group_ids,
)
from .infra.data_manager import data_manager
from .profile import (
    apply_profile_updates,
    extract_profile_from_author,
    format_profile_summary,
)
from .render import render_dynamic_card, render_live_card

# ============ 动态类型映射 ============

_DYNAMIC_TYPE_MAP: dict[str, DynamicFilterType] = {
    "DYNAMIC_TYPE_WORD": DynamicFilterType.DYNAMIC,
    "DYNAMIC_TYPE_DRAW": DynamicFilterType.DYNAMIC,
    "DYNAMIC_TYPE_FORWARD": DynamicFilterType.FORWARD,
    "DYNAMIC_TYPE_AV": DynamicFilterType.VIDEO,
    "DYNAMIC_TYPE_ARTICLE": DynamicFilterType.ARTICLE,
    "DYNAMIC_TYPE_MUSIC": DynamicFilterType.MUSIC,
    "DYNAMIC_TYPE_LIVE": DynamicFilterType.LIVE,
    "DYNAMIC_TYPE_LIVE_RCMD": DynamicFilterType.LIVE,
}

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


def _should_push(dynamic_type: str, text: str, subscription: GroupSubscription) -> bool:
    """检查是否应该推送此类型的动态。"""
    filter_type = _DYNAMIC_TYPE_MAP.get(dynamic_type)
    if not filter_type:
        return True  # 未知类型默认推送

    type_filter = subscription.dynamic_filter.type_filter
    if type_filter.mode == FilterMode.BLACK_LIST and filter_type in type_filter.types:
        return False
    if (
        type_filter.mode == FilterMode.WHITE_LIST
        and filter_type not in type_filter.types
    ):
        return False

    for keyword in subscription.dynamic_filter.keyword_blacklist:
        if keyword and keyword in text:
            return False
    return True


def _extract_dynamic_text(item: dict) -> str:
    """提取用于关键字过滤的文本。"""
    modules = item.get("modules", {})
    dynamic_module = modules.get("module_dynamic", {})
    desc = dynamic_module.get("desc", {}) or {}
    text_parts = [desc.get("text", "")]
    major = dynamic_module.get("major", {}) or {}
    major_type = major.get("type", "")
    if major_type == "MAJOR_TYPE_ARCHIVE":
        text_parts.append(major.get("archive", {}).get("title", ""))
    if major_type == "MAJOR_TYPE_ARTICLE":
        text_parts.append(major.get("article", {}).get("title", ""))
    return "\n".join(part for part in text_parts if part)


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


def _extract_latest_dynamic_ts(items: list[dict]) -> int:
    """提取一批动态里的最新发布时间戳。"""
    return max(
        coerce_int(item.get("modules", {}).get("module_author", {}).get("pub_ts", 0))
        for item in items
    )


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
        return UniMessage(Image(raw=image_bytes)) + "\n" + _format_dynamic_push_msg(
            item, target_name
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
        return UniMessage(Image(raw=image_bytes)) + "\n" + _format_live_push_msg(
            target.name, room_id
        )
    except Exception:
        logger.debug("直播图片渲染失败，回退到文本", exc_info=True)
        return _format_live_msg(target, title, room_id)


async def _render_or_format(item: dict, target: TargetState) -> str | UniMessage:
    """尝试渲染动态图片，失败时回退到纯文本。"""
    return await build_dynamic_push_message(item, target)


async def _send_to_groups(
    group_ids: list[str],
    message: str | UniMessage,
    *,
    at_all: bool = False,
    accessible_group_ids_by_self_id: dict[str, set[str]] | None = None,
) -> None:
    """向多个群发送消息。"""
    push_interval = plugin_config.bili_push.push_interval
    msg = message if isinstance(message, UniMessage) else UniMessage(message)
    if at_all:
        from nonebot_plugin_alconna.uniseg import AtAll as MsgAtAll

        msg = UniMessage(MsgAtAll()) + "\n" + msg
    sendable_group_ids, stale_group_ids = await split_sendable_and_stale_group_ids(
        group_ids,
        accessible_group_ids_by_self_id=accessible_group_ids_by_self_id,
    )
    for group_id in stale_group_ids:
        if should_warn_stale_group(group_id):
            logger.warning(f"群 {group_id} 已不在当前 Bot 的群列表中，跳过本次推送")
    for group_id in sendable_group_ids:
        try:
            target = data_manager.get_group_target(group_id)
            if target is None:
                logger.warning(f"群 {group_id} 未绑定推送目标，跳过本次推送")
                continue
            await msg.send(target=target)
            if push_interval > 0:
                await asyncio.sleep(push_interval)
        except Exception:
            logger.exception(f"推送消息到群 {group_id} 失败")


# ============ 动态检测任务 ============


async def refresh_dynamic_baselines_on_startup(credential=None) -> None:
    """启动时刷新动态基线，避免补发停机期间的历史动态。"""
    targets = data_manager.get_all_targets()
    if not targets:
        return

    for target in targets:
        try:
            current_ts = coerce_int(target.last_dynamic_ts)
            u = bili_user.User(uid=target.uid, credential=credential)
            result = await u.get_dynamics_new(offset="")
            reset_login_invalid_notify_state()
            if not result:
                continue

            items: list[dict] = result.get("items", [])
            if not items:
                continue

            latest_seen_ts = _extract_latest_dynamic_ts(items)
            if latest_seen_ts <= current_ts:
                continue

            data_manager.update_target(target.uid, last_dynamic_ts=latest_seen_ts)
            logger.info(
                f"启动时已刷新 {target.name}({target.uid}) 的动态基线，"
                "跳过停机期间历史动态补发"
            )
        except Exception as exc:
            if is_login_invalid_error(exc):
                logger.warning("启动刷新动态基线时发现 B 站登录已失效，跳过本轮基线刷新")
                return
            logger.exception(f"启动刷新 {target.name}({target.uid}) 动态基线失败")

        await asyncio.sleep(1)


async def check_dynamics() -> None:
    """检测所有订阅用户的新动态"""
    credential = get_credential()
    targets = data_manager.get_all_targets()
    if not targets:
        return

    try:
        accessible_group_ids_by_self_id = await get_accessible_group_ids_by_self_id()
    except Exception:
        logger.exception("读取 OneBot11 群列表失败，本轮将跳过失效群检查")
        accessible_group_ids_by_self_id = {}

    for target in targets:
        try:
            last_dynamic_ts = coerce_int(target.last_dynamic_ts)
            u = bili_user.User(uid=target.uid, credential=credential)
            result = await u.get_dynamics_new(offset="")
            reset_login_invalid_notify_state()
            if not result:
                continue

            items: list[dict] = result.get("items", [])
            if not items:
                continue

            latest_seen_ts = _extract_latest_dynamic_ts(items)
            if last_dynamic_ts <= 0:
                data_manager.update_target(target.uid, last_dynamic_ts=latest_seen_ts)
                logger.info(
                    f"已为 {target.name}({target.uid}) 建立动态基线，跳过历史动态补发"
                )
                continue

            new_items = []
            for item in items:
                modules = item.get("modules", {})
                author = modules.get("module_author", {})
                pub_ts = coerce_int(author.get("pub_ts", 0))
                if pub_ts > last_dynamic_ts:
                    new_items.append(item)

            if not new_items:
                continue

            # 更新最新动态时间戳
            latest_ts = _extract_latest_dynamic_ts(new_items)
            data_manager.update_target(target.uid, last_dynamic_ts=latest_ts)

            # 更新 UP 主名称
            if items:
                first_author = items[0].get("modules", {}).get("module_author", {})
                profile = extract_profile_from_author(first_author)
                apply_profile_updates(target, profile)
                data_manager.apply_target_profile(target.uid, profile)

            group_ids = data_manager.get_group_ids_by_target(target.uid)
            for item in reversed(new_items):
                dtype = item.get("type", "")
                dynamic_text = _extract_dynamic_text(item)
                filter_type = _DYNAMIC_TYPE_MAP.get(dtype)

                # 渲染图片（仅一次，共享给各群）
                rendered_msg: str | UniMessage | None = None
                for group_id in group_ids:
                    subscription = data_manager.get_group_subscription(
                        group_id, target.uid
                    )
                    if subscription is None:
                        continue
                    if _should_push(dtype, dynamic_text, subscription):
                        if rendered_msg is None:
                            rendered_msg = await _render_or_format(item, target)
                        should_at_all = (
                            filter_type is not None
                            and filter_type in subscription.at_all_types
                        )
                        await _send_to_groups(
                            [group_id],
                            rendered_msg,
                            at_all=should_at_all,
                            accessible_group_ids_by_self_id=(
                                accessible_group_ids_by_self_id
                            ),
                        )

        except Exception as exc:
            if is_login_invalid_error(exc):
                await notify_login_invalid_once()
                logger.warning(
                    f"检测 {target.name}({target.uid}) 动态时发现 B 站登录已失效，"
                    "本轮动态检测提前结束"
                )
                return
            logger.exception(f"检测 {target.name}({target.uid}) 动态失败")

        # 每个用户间隔一下，避免请求过快
        await asyncio.sleep(1)


# ============ 直播检测任务 ============


async def check_lives() -> None:
    """检测订阅用户的直播状态"""
    credential = get_credential()
    targets = data_manager.get_all_targets()
    if not targets:
        return

    try:
        accessible_group_ids_by_self_id = await get_accessible_group_ids_by_self_id()
    except Exception:
        logger.exception("读取 OneBot11 群列表失败，本轮将跳过失效群检查")
        accessible_group_ids_by_self_id = {}

    for target in targets:
        if not target.live_room_id:
            continue
        try:
            room = bili_live.LiveRoom(
                room_display_id=target.live_room_id,
                credential=credential,
            )
            info = await room.get_room_info()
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

                for group_id in group_ids:
                    subscription = data_manager.get_group_subscription(
                        group_id, target.uid
                    )
                    should_at_all = (
                        subscription is not None
                        and DynamicFilterType.LIVE in subscription.at_all_types
                    )
                    await _send_to_groups(
                        [group_id],
                        rendered_msg,
                        at_all=should_at_all,
                        accessible_group_ids_by_self_id=(
                            accessible_group_ids_by_self_id
                        ),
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
                    accessible_group_ids_by_self_id=accessible_group_ids_by_self_id,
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
