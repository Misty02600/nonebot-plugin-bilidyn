"""APScheduler 作业注册与轮询间隔维护。"""

from datetime import datetime
from functools import partial

from nonebot import logger, require

require("nonebot_plugin_apscheduler")
from nonebot_plugin_apscheduler import scheduler

from ..config import Config
from ..infra.auth import AuthService
from ..infra.bili_client import BiliClient
from ..infra.data_manager import DataManager
from ..render.messages import CardRenderer
from .polling import check_dynamics, check_lives


def _is_low_speed_hour(config: Config) -> bool:
    hour = datetime.now().hour
    start = config.bili_low_speed_start
    end = config.bili_low_speed_end
    if start <= end:
        return start <= hour < end
    return hour >= start or hour < end


def _effective_interval(base: int, config: Config) -> int:
    if _is_low_speed_hour(config):
        return base * config.bili_low_speed_multiplier
    return base


def setup_scheduler(
    config: Config,
    data_manager: DataManager,
    bili_client: BiliClient,
    auth_service: AuthService,
    card_renderer: CardRenderer,
) -> None:
    """注册动态、直播和间隔刷新任务。"""
    dynamic_interval = _effective_interval(config.bili_dynamic_interval, config)
    live_interval = _effective_interval(config.bili_live_interval, config)

    scheduler.add_job(
        partial(
            check_dynamics,
            config,
            data_manager,
            bili_client,
            auth_service,
            card_renderer,
        ),
        "interval",
        seconds=dynamic_interval,
        id="bili_check_dynamics",
        replace_existing=True,
        misfire_grace_time=30,
    )
    scheduler.add_job(
        partial(
            check_lives,
            data_manager,
            bili_client,
            auth_service,
            card_renderer,
        ),
        "interval",
        seconds=live_interval,
        id="bili_check_lives",
        replace_existing=True,
        misfire_grace_time=30,
    )
    scheduler.add_job(
        partial(_refresh_intervals, config),
        "cron",
        minute=0,
        id="bili_refresh_intervals",
        replace_existing=True,
    )

    logger.info(f"B站订阅任务已注册: 动态{dynamic_interval}s, 直播{live_interval}s")


def _refresh_intervals(config: Config) -> None:
    dynamic_interval = _effective_interval(config.bili_dynamic_interval, config)
    live_interval = _effective_interval(config.bili_live_interval, config)

    dynamic_job = scheduler.get_job("bili_check_dynamics")
    if dynamic_job is not None:
        dynamic_job.reschedule("interval", seconds=dynamic_interval)

    live_job = scheduler.get_job("bili_check_lives")
    if live_job is not None:
        live_job.reschedule("interval", seconds=live_interval)

    logger.debug(f"更新检测间隔: 动态{dynamic_interval}s, 直播{live_interval}s")
