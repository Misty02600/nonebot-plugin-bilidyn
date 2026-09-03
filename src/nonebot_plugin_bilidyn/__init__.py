from nonebot import require
from nonebot.plugin import PluginMetadata, inherit_supported_adapters

require("nonebot_plugin_alconna")
require("nonebot_plugin_apscheduler")
require("nonebot_plugin_htmlrender")
require("nonebot_plugin_localstore")
require("nonebot_plugin_uninfo")
require("nonebot_plugin_uniref")

USAGE_TEXT = (
    "bili sub <UID>   - 订阅 UP 主\n"
    "bili unsub <UID> - 取消当前场景内订阅\n"
    "bili list        - 查看订阅列表\n"
    "bili new <UID> [count] - 查看最新动态"
)

from . import bot as bot
from .config import Config

__all__ = ("USAGE_TEXT", "__plugin_meta__", "bot")

__plugin_meta__ = PluginMetadata(
    name="B站动态订阅",
    description="订阅B站UP主动态和直播通知推送",
    usage=USAGE_TEXT,
    type="application",
    homepage="https://github.com/Misty02600/nonebot-plugin-bilidyn",
    config=Config,
    supported_adapters=inherit_supported_adapters(
        "nonebot_plugin_alconna",
        "nonebot_plugin_uninfo",
        "nonebot_plugin_uniref",
    ),
    extra={"author": "Misty02600 <Misty02600@gmail.com>"},
)
