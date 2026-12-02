"""注册轮询作业并向订阅场景投递动态和直播通知。"""

import asyncio
from datetime import datetime

from nonebot import get_driver, logger
from nonebot.exception import ActionFailed
from nonebot_plugin_alconna import SerializeFailed
from nonebot_plugin_alconna.uniseg import UniMessage
from nonebot_plugin_apscheduler import scheduler
from nonebot_plugin_uniref import SceneRef, encode_ref, ref_to_target

from ..config import Config
from ..models import (
    CredentialStatus,
    DynamicUpdate,
    LiveStarted,
    is_login_invalid_error,
)
from . import runtime
from .messages import (
    build_dynamic_push_message,
    build_live_push_message,
    format_live_close_message,
)

_PUSH_INTERVAL_SECONDS = 0.5


@get_driver().on_startup
def register_polling_jobs() -> None:
    """按当前配置和时段计算初始间隔，挂载动态、直播和间隔刷新作业。"""
    dynamic_interval, live_interval = _polling_intervals(runtime.get_config())

    # 按动态检查间隔查找订阅 UP 主的新动态，有更新就推送给订阅方。
    scheduler.add_job(
        push_dynamic_updates,
        "interval",
        seconds=dynamic_interval,
        id="bili_check_dynamics",
        replace_existing=True,
        misfire_grace_time=30,
    )
    # 按直播检查间隔查询订阅 UP 主的直播状态，通知订阅方开播或下播。
    scheduler.add_job(
        push_live_updates,
        "interval",
        seconds=live_interval,
        id="bili_check_lives",
        replace_existing=True,
        misfire_grace_time=30,
    )
    # 每个整点判断是否处于低频时段，调整前两项任务的间隔，不在这里查询 B 站。
    scheduler.add_job(
        refresh_intervals,
        "cron",
        minute=0,
        id="bili_refresh_intervals",
        replace_existing=True,
    )

    logger.info(
        f"已注册轮询任务：动态每 {dynamic_interval} 秒，直播每 {live_interval} 秒"
    )


async def push_dynamic_updates() -> None:
    """把本轮动态按订阅场景投递，并处理登录状态提醒。"""
    config = runtime.get_config()
    storage = runtime.get_storage()
    subscriptions = runtime.get_subscription_service()
    auth_service = runtime.get_auth_service()
    renderer = runtime.get_card_renderer()

    async for update in subscriptions.check_dynamics(
        storage.get_credential(),
        dynamic_mode=config.bili_dynamic_mode,
    ):
        if update is CredentialStatus.INVALID:
            await auth_service.notify_login_invalid_once()
        elif update is CredentialStatus.FOLLOW_FEED_AVAILABLE:
            auth_service.reset_login_invalid_notify_state()
        elif isinstance(update, DynamicUpdate):
            target = update.target
            destinations = storage.get_destination_refs_by_target(target.uid)
            for item in update.items:
                message = await build_dynamic_push_message(item, target, renderer)
                await _send_to_destinations(destinations, message, uid=target.uid)


async def push_live_updates() -> None:
    """逐个投递开播与下播通知，单个目标渲染失败后继续处理后续目标。"""
    storage = runtime.get_storage()
    subscriptions = runtime.get_subscription_service()
    auth_service = runtime.get_auth_service()
    renderer = runtime.get_card_renderer()

    async for update in subscriptions.check_lives(storage.get_credential()):
        if isinstance(update, CredentialStatus):
            await auth_service.notify_login_invalid_once()
            return
        target = update.target
        try:
            destinations = storage.get_destination_refs_by_target(target.uid)
            if isinstance(update, LiveStarted):
                message = await build_live_push_message(
                    target,
                    update.title,
                    update.room_id,
                    renderer,
                    update.cover,
                    update.area_name,
                )
            else:
                duration = ""
                if update.duration_seconds is not None:
                    hours, remainder = divmod(update.duration_seconds, 3600)
                    duration = f"{hours}小时{remainder // 60}分钟"
                message = format_live_close_message(target.name, duration)
            await _send_to_destinations(destinations, message, uid=target.uid)
        except Exception as exc:
            if is_login_invalid_error(exc):
                await auth_service.notify_login_invalid_once()
                return
            logger.exception(f"投递 UP 主 {target.uid} 的直播通知失败")


def refresh_intervals() -> None:
    """每个整点重新设置已有轮询任务的间隔，不立即执行检查。"""
    dynamic_interval, live_interval = _polling_intervals(runtime.get_config())

    dynamic_job = scheduler.get_job("bili_check_dynamics")
    if dynamic_job is not None:
        dynamic_job.reschedule("interval", seconds=dynamic_interval)

    live_job = scheduler.get_job("bili_check_lives")
    if live_job is not None:
        live_job.reschedule("interval", seconds=live_interval)

    logger.debug(f"已更新轮询间隔：动态 {dynamic_interval} 秒，直播 {live_interval} 秒")


def _polling_intervals(config: Config) -> tuple[int, int]:
    """按同一个本地小时计算动态和直播间隔；低频时段含起点、不含终点。"""
    hour = datetime.now().hour
    start = config.bili_low_speed_start
    end = config.bili_low_speed_end
    if start <= end:
        low_speed = start <= hour < end
    else:
        low_speed = hour >= start or hour < end
    multiplier = config.bili_low_speed_multiplier if low_speed else 1
    return (
        config.bili_dynamic_interval * multiplier,
        config.bili_live_interval * multiplier,
    )


async def _send_to_destinations(
    destinations: list[SceneRef],
    message: str | UniMessage,
    *,
    uid: int,
) -> None:
    """向由 UniRef 标识的订阅归属发送消息。"""
    msg = message if isinstance(message, UniMessage) else UniMessage(message)
    for index, ref in enumerate(destinations):
        try:
            await msg.send(target=ref_to_target(ref))
        except (ActionFailed, SerializeFailed) as exc:
            logger.warning(f"向 {encode_ref(ref)} 推送 UP 主 {uid} 的通知失败：{exc!r}")
        except Exception:
            logger.exception(f"向 {encode_ref(ref)} 推送 UP 主 {uid} 的通知失败")

        if index + 1 < len(destinations):
            await asyncio.sleep(_PUSH_INTERVAL_SECONDS)
