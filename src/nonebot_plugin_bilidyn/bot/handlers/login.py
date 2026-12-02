"""二维码登录命令处理器。"""

from nonebot import logger
from nonebot.adapters import Bot, Event
from nonebot_plugin_alconna.uniseg import UniMessage
from nonebot_plugin_uninfo import SceneType, Session, UniSession
from nonebot_plugin_uniref import (
    RefUnavailableError,
    TargetUnavailableError,
    get_user_ref,
    ref_to_target,
)

from ...infra.qr_login_client import QrLoginError
from ...services.qr_login import QrLoginInProgressError, wait_for_qr_login_result
from .. import runtime
from .matcher import bili_login_cmd


@bili_login_cmd.handle()
async def handle_login(
    bot: Bot,
    event: Event,
    session: Session = UniSession(),
) -> None:
    if session.scene.type is not SceneType.PRIVATE:
        await bili_login_cmd.finish("请在私聊中执行 bili login")

    try:
        notice_ref = get_user_ref(bot, session, event)
        ref_to_target(notice_ref, bot=bot)
    except (RefUnavailableError, TargetUnavailableError, TypeError, ValueError):
        await bili_login_cmd.finish("当前私聊暂不支持二维码登录")

    qr_login_service = runtime.get_qr_login_service()
    try:
        image = await qr_login_service.start()
    except QrLoginInProgressError:
        await bili_login_cmd.finish("已有二维码登录正在进行，请稍后再试")
    except QrLoginError as exc:
        logger.warning(f"生成登录二维码失败：{exc!r}")
        await bili_login_cmd.finish(f"登录失败 {exc}")

    try:
        await (
            UniMessage.image(raw=image) + "\n请使用BiliBili手机APP扫码登录 3分钟有效"
        ).send(target=event, bot=bot)
        message, credential = await wait_for_qr_login_result(qr_login_service)
        if credential is not None:
            await runtime.get_auth_service().activate_login(
                credential, notice_ref, runtime.get_config().bili_dynamic_mode
            )
    finally:
        qr_login_service.close()

    await bili_login_cmd.finish(message)
