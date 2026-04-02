from nonebot import get_driver, logger, require
from nonebot.plugin import PluginMetadata, inherit_supported_adapters

require("nonebot_plugin_alconna")
require("nonebot_plugin_apscheduler")
require("nonebot_plugin_htmlrender")
require("nonebot_plugin_localstore")
require("nonebot_plugin_uninfo")

# 导入命令模块以注册命令处理器
from . import command as command
from .config import Config
from .credential import ensure_credential_valid
from .scheduler import refresh_dynamic_baselines_on_startup, setup_scheduler

__all__ = ("__plugin_meta__", "command")

__plugin_meta__ = PluginMetadata(
    name="B站动态订阅",
    description="订阅B站UP主动态和直播通知推送",
    usage=(
        "bili help        - 查看帮助图\n"
        "bili sub <UID>   - 为当前群订阅 UP 主\n"
        "bili unsub <UID> - 取消当前群订阅\n"
        "bili list        - 查看当前群订阅列表\n"
        "bili clear [confirm] - 超管清理失效群配置\n"
        "bili login       - 超管二维码登录并自动轮询结果\n"
        "bili new <UID> [count] - 主动查看最新动态"
    ),
    type="application",
    homepage="https://github.com/Misty02600/nonebot-plugin-bili-dynamic",
    config=Config,
    supported_adapters=inherit_supported_adapters(
        "nonebot_plugin_alconna", "nonebot_plugin_uninfo"
    ),
    extra={"author": "Misty02600 <Misty02600@gmail.com>"},
)

driver = get_driver()


@driver.on_startup
async def _startup():
    credential = await ensure_credential_valid()
    await refresh_dynamic_baselines_on_startup(credential)
    setup_scheduler()
    logger.info("B站动态订阅插件已启动")
