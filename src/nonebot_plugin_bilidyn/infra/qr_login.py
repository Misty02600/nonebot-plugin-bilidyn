"""二维码登录管理。"""

from __future__ import annotations

from ..core.data_models import CredentialData
from .bili_client import BiliClient
from .qr_login_client import QrCodeLoginClient, QrCodeLoginEvents


class QrLoginInProgressError(RuntimeError):
    """已有二维码登录正在进行。"""


class QrLoginService:
    """管理进程内唯一的二维码登录会话。"""

    def __init__(self, bili_client: BiliClient) -> None:
        self._bili_client = bili_client
        self._active_login: QrCodeLoginClient | None = None

    async def start(self) -> bytes:
        """启动全局唯一的二维码登录。"""
        if self._active_login is not None:
            raise QrLoginInProgressError

        qr_login = self._bili_client.create_qr_login_client()
        self._active_login = qr_login
        try:
            await qr_login.generate_qrcode()
            return qr_login.get_qrcode_picture_bytes()
        except BaseException:
            if self._active_login is qr_login:
                self._active_login = None
            raise

    async def poll(
        self,
    ) -> tuple[QrCodeLoginEvents | None, CredentialData | None]:
        """轮询当前二维码登录状态。"""
        if self._active_login is None:
            return None, None

        state = await self._active_login.check_state()
        if state == QrCodeLoginEvents.DONE:
            return state, self._active_login.get_credential_data()
        return state, None

    def close(self) -> None:
        """结束当前二维码登录并释放全局占用。"""
        self._active_login = None
