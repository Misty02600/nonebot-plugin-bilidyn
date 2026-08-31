"""二维码登录命令处理器。"""

import asyncio

from nonebot.adapters import Bot, Event
from nonebot_plugin_alconna.uniseg import UniMessage

from ...application.follow_sync import activate_login_credential
from ...core.data_models import CredentialData
from ...infra.bili_client import QrCodeLoginEvents
from ...infra.qr_login import cancel_qr_login, poll_qr_login, start_qr_login
from ..matcher import DynamicRoutePolicyDep, bili_login_cmd

_LOGIN_POLL_INTERVAL_SECONDS = 3.0
_LOGIN_TIMEOUT_SECONDS = 180.0


async def _wait_for_qr_login_result(
    operator_id: str,
) -> tuple[str, CredentialData | None]:
    """等待二维码登录结束。"""
    try:
        async with asyncio.timeout(_LOGIN_TIMEOUT_SECONDS):
            while True:
                state, credential = await poll_qr_login(operator_id)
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
        cancel_qr_login(operator_id)
        return "登录失败 二维码已过期", None


@bili_login_cmd.handle()
async def handle_login(
    bot: Bot,
    event: Event,
    route_policy: DynamicRoutePolicyDep,
) -> None:
    operator_id = event.get_user_id()
    image = await start_qr_login(operator_id)
    await (
        UniMessage.image(raw=image) + "\n请使用BiliBili手机APP扫码登录 3分钟有效"
    ).send(target=event, bot=bot)
    message, credential = await _wait_for_qr_login_result(operator_id)
    if credential is not None:
        await activate_login_credential(
            credential,
            dynamic_mode=route_policy.dynamic_mode,
        )
    await bili_login_cmd.finish(message)
