import time

from nonebot import get_driver, logger, require
from nonebot.plugin import PluginMetadata, inherit_supported_adapters

require("nonebot_plugin_alconna")
require("nonebot_plugin_apscheduler")
require("nonebot_plugin_htmlrender")
require("nonebot_plugin_localstore")
require("nonebot_plugin_uninfo")

USAGE_TEXT = (
    "bili sub <UID>   - 为当前群订阅 UP 主\n"
    "bili unsub <UID> - 取消当前群订阅\n"
    "bili list        - 查看当前群订阅列表\n"
    "bili new <UID> [count] - 查看最新动态"
)

from .application.follow_sync import sync_followed_targets
from .config import Config
from .dependencies import get_dynamic_route_policy
from .handlers import command as command
from .infra.auth import ensure_credential_valid
from .infra.data_manager import data_manager
from .runtime.scheduler import (
    refresh_live_room_ids_on_startup,
    setup_scheduler,
)

__all__ = ("USAGE_TEXT", "__plugin_meta__", "command")

__plugin_meta__ = PluginMetadata(
    name="B站动态订阅",
    description="订阅B站UP主动态和直播通知推送",
    usage=USAGE_TEXT,
    type="application",
    homepage="https://github.com/Misty02600/nonebot-plugin-bilidyn",
    config=Config,
    supported_adapters=inherit_supported_adapters(
        "nonebot_plugin_alconna", "nonebot_plugin_uninfo"
    ),
    extra={"author": "Misty02600 <Misty02600@gmail.com>"},
)

driver = get_driver()


@driver.on_startup
async def _startup():
    plugin_started_ts = int(time.time())
    target_count = len(data_manager.get_all_targets())
    advanced_count = data_manager.advance_dynamic_watermarks(plugin_started_ts)
    logger.info(
        "动态启动水位已推进: "
        f"plugin_started_ts={plugin_started_ts}, target_count={target_count}, "
        f"advanced_count={advanced_count}, action=advance_startup_watermark"
    )

    credential = await ensure_credential_valid()
    await refresh_live_room_ids_on_startup(credential)
    await sync_followed_targets(
        credential,
        dynamic_mode=get_dynamic_route_policy().dynamic_mode,
        trigger="startup",
    )
    setup_scheduler()
    logger.info("B站动态订阅插件已启动")
