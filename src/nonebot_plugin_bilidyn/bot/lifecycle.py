"""NoneBot 启动流程。"""

import time

from nonebot import logger

from ..application.follow_sync import FollowSyncService
from ..application.live_room_sync import LiveRoomSyncService
from ..config import Config
from ..infra.auth import AuthService
from ..infra.bili_client import BiliClient
from ..infra.data_manager import DataManager
from ..render.messages import CardRenderer
from .scheduler import setup_scheduler


async def startup(
    config: Config,
    data_manager: DataManager,
    bili_client: BiliClient,
    auth_service: AuthService,
    follow_sync_service: FollowSyncService,
    live_room_sync_service: LiveRoomSyncService,
    card_renderer: CardRenderer,
) -> None:
    """初始化动态水位和登录相关数据后注册定时任务。"""
    plugin_started_ts = int(time.time())
    target_count = len(data_manager.get_all_targets())
    advanced_count = data_manager.advance_dynamic_watermarks(plugin_started_ts)
    logger.info(
        "动态启动水位已推进: "
        f"plugin_started_ts={plugin_started_ts}, target_count={target_count}, "
        f"advanced_count={advanced_count}, action=advance_startup_watermark"
    )

    credential = await auth_service.ensure_credential_valid()
    await live_room_sync_service.refresh_missing_live_room_ids(credential)
    await follow_sync_service.sync_followed_targets(
        credential,
        dynamic_mode=config.bili_dynamic_mode,
        trigger="startup",
    )
    setup_scheduler(
        config,
        data_manager,
        bili_client,
        auth_service,
        card_renderer,
    )
    logger.info("B站动态订阅插件已启动")
