"""二维码登录管理。"""

from __future__ import annotations

from ..core.data_models import CredentialData
from .bili_client import QrCodeLoginClient, QrCodeLoginEvents


class QrLoginInProgressError(RuntimeError):
    """已有二维码登录正在进行。"""


_active_login: QrCodeLoginClient | None = None


async def start_qr_login() -> bytes:
    """启动全局唯一的二维码登录。"""
    global _active_login

    if _active_login is not None:
        raise QrLoginInProgressError

    qr_login = QrCodeLoginClient()
    _active_login = qr_login
    try:
        await qr_login.generate_qrcode()
        return qr_login.get_qrcode_picture_bytes()
    except BaseException:
        if _active_login is qr_login:
            _active_login = None
        raise


async def poll_qr_login() -> tuple[QrCodeLoginEvents | None, CredentialData | None]:
    """轮询当前二维码登录状态。"""
    if _active_login is None:
        return None, None

    state = await _active_login.check_state()
    if state == QrCodeLoginEvents.DONE:
        return state, _active_login.get_credential_data()
    return state, None


def close_qr_login() -> None:
    """结束当前二维码登录并释放全局占用。"""
    global _active_login

    _active_login = None
