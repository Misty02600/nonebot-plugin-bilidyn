"""NoneBot 生命周期注册。"""

import time

from nonebot import get_driver, logger

from ..application.follow_sync import sync_followed_targets
from ..application.live_room_sync import refresh_missing_live_room_ids
from ..dependencies import get_dynamic_route_policy
from ..infra.auth import ensure_credential_valid
from ..infra.data_manager import data_manager
from .scheduler import setup_scheduler

driver = get_driver()


@driver.on_startup
async def startup() -> None:
    """初始化动态水位和登录相关数据后注册定时任务。"""
    plugin_started_ts = int(time.time())
    target_count = len(data_manager.get_all_targets())
    advanced_count = data_manager.advance_dynamic_watermarks(plugin_started_ts)
    logger.info(
        "动态启动水位已推进: "
        f"plugin_started_ts={plugin_started_ts}, target_count={target_count}, "
        f"advanced_count={advanced_count}, action=advance_startup_watermark"
    )

    credential = await ensure_credential_valid()
    await refresh_missing_live_room_ids(credential)
    await sync_followed_targets(
        credential,
        dynamic_mode=get_dynamic_route_policy().dynamic_mode,
        trigger="startup",
    )
    setup_scheduler()
    logger.info("B站动态订阅插件已启动")
