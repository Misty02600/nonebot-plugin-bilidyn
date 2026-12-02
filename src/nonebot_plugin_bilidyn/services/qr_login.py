"""二维码登录管理。"""

from __future__ import annotations

import asyncio

from bilibili_api import Credential
from nonebot import logger

from ..infra.qr_login_client import QrCodeLoginClient, QrCodeLoginEvents, QrLoginError


class QrLoginInProgressError(RuntimeError):
    """已有二维码登录正在进行。"""


class QrLoginService:
    """管理进程内唯一的二维码登录会话。"""

    def __init__(self) -> None:
        self._active_login: QrCodeLoginClient | None = None

    async def start(self) -> bytes:
        """启动全局唯一的二维码登录。"""
        if self._active_login is not None:
            raise QrLoginInProgressError

        qr_login = QrCodeLoginClient()
        self._active_login = qr_login
        try:
            return await qr_login.generate_qrcode()
        except BaseException:
            if self._active_login is qr_login:
                self._active_login = None
            raise

    async def poll(
        self,
    ) -> tuple[QrCodeLoginEvents | None, Credential | None]:
        """轮询当前二维码登录状态。"""
        if self._active_login is None:
            return None, None

        state = await self._active_login.check_state()
        if state == QrCodeLoginEvents.DONE:
            return state, self._active_login.get_credential()
        return state, None

    def close(self) -> None:
        """结束当前二维码登录并释放全局占用。"""
        self._active_login = None


_LOGIN_POLL_INTERVAL_SECONDS = 3.0
_LOGIN_TIMEOUT_SECONDS = 180.0


async def wait_for_qr_login_result(
    qr_login_service: QrLoginService,
) -> tuple[str, Credential | None]:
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
        logger.warning(f"查询扫码结果失败：{exc!r}")
        return f"登录失败 {exc}", None
