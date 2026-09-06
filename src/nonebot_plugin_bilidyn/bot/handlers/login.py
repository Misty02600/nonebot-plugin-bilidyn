"""二维码登录命令处理器。"""

import asyncio

from nonebot import logger
from nonebot.adapters import Bot, Event
from nonebot_plugin_alconna.uniseg import UniMessage
from nonebot_plugin_uninfo import Session, UniSession
from nonebot_plugin_uniref import UserRef

from ...core.data_models import CredentialData
from ...infra.qr_login import QrLoginInProgressError, QrLoginService
from ...infra.qr_login_client import QrCodeLoginEvents, QrLoginError
from ..dependencies import (
    FollowSyncServiceDep,
    QrLoginServiceDep,
    dynamic_mode,
)
from ..matcher import bili_login_cmd
from ..scene import SubscriptionSceneError, resolve_subscription_context

_LOGIN_POLL_INTERVAL_SECONDS = 3.0
_LOGIN_TIMEOUT_SECONDS = 180.0


async def _wait_for_qr_login_result(
    qr_login_service: QrLoginService,
) -> tuple[str, CredentialData | None]:
    """等待二维码登录结束。"""
    try:
        async with asyncio.timeout(_LOGIN_TIMEOUT_SECONDS):
            while True:
                state, credential = await qr_login_service.poll()
                if state is None:
                    return "登录失败 登录会话已结束", None
                if state == QrCodeLoginEvents.DONE:
                    if credential is None:
                        return "登录失败 未获取到凭据", None
                    return "登录成功!", credential
                if state == QrCodeLoginEvents.TIMEOUT:
                    return "登录失败 二维码已过期", None
                await asyncio.sleep(_LOGIN_POLL_INTERVAL_SECONDS)
    except TimeoutError:
        return "登录失败 二维码已过期", None
    except QrLoginError as exc:
        logger.warning(f"二维码登录失败: {exc}")
        return f"登录失败 {exc}", None


@bili_login_cmd.handle()
async def handle_login(
    bot: Bot,
    event: Event,
    qr_login_service: QrLoginServiceDep,
    follow_sync_service: FollowSyncServiceDep,
    session: Session = UniSession(),
) -> None:
    try:
        context = resolve_subscription_context(bot, session, event)
    except SubscriptionSceneError:
        await bili_login_cmd.finish("当前私聊暂不支持二维码登录")

    if not isinstance(context.ref, UserRef):
        await bili_login_cmd.finish("请在私聊中执行 bili login")

    try:
        image = await qr_login_service.start()
    except QrLoginInProgressError:
        await bili_login_cmd.finish("已有二维码登录正在进行，请稍后再试")
    except QrLoginError as exc:
        logger.warning(f"二维码生成失败: {exc}")
        await bili_login_cmd.finish(f"登录失败 {exc}")

    try:
        await (
            UniMessage.image(raw=image) + "\n请使用BiliBili手机APP扫码登录 3分钟有效"
        ).send(target=event, bot=bot)
        message, credential = await _wait_for_qr_login_result(qr_login_service)
        if credential is not None:
            await follow_sync_service.activate_login_credential(
                credential,
                dynamic_mode=dynamic_mode,
                notice_ref=context.ref,
            )
    finally:
        qr_login_service.close()

    await bili_login_cmd.finish(message)
