"""APScheduler 作业注册与轮询间隔维护。"""

from datetime import datetime

from nonebot import logger, require

require("nonebot_plugin_apscheduler")
from nonebot_plugin_apscheduler import scheduler

from ..dependencies import get_check_config
from .polling import check_dynamics, check_lives


def _is_low_speed_hour() -> bool:
    check_config = get_check_config()
    hour = datetime.now().hour
    start, end = check_config.low_speed_start, check_config.low_speed_end
    if start <= end:
        return start <= hour < end
    return hour >= start or hour < end


def _effective_interval(base: int) -> int:
    if _is_low_speed_hour():
        return base * get_check_config().low_speed_multiplier
    return base


def setup_scheduler() -> None:
    """注册动态、直播和间隔刷新任务。"""
    check_config = get_check_config()
    dynamic_interval = _effective_interval(check_config.dynamic_interval)
    live_interval = _effective_interval(check_config.live_interval)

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
    scheduler.add_job(
        _refresh_intervals,
        "cron",
        minute=0,
        id="bili_refresh_intervals",
        replace_existing=True,
    )

    logger.info(f"B站订阅任务已注册: 动态{dynamic_interval}s, 直播{live_interval}s")


def _refresh_intervals() -> None:
    check_config = get_check_config()
    dynamic_interval = _effective_interval(check_config.dynamic_interval)
    live_interval = _effective_interval(check_config.live_interval)

    dynamic_job = scheduler.get_job("bili_check_dynamics")
    if dynamic_job is not None:
        dynamic_job.reschedule("interval", seconds=dynamic_interval)

    live_job = scheduler.get_job("bili_check_lives")
    if live_job is not None:
        live_job.reschedule("interval", seconds=live_interval)

    logger.debug(f"更新检测间隔: 动态{dynamic_interval}s, 直播{live_interval}s")
