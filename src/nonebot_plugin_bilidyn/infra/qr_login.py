"""二维码登录管理。"""

from __future__ import annotations

from dataclasses import dataclass

from ..core.data_models import CredentialData
from .bili_client import QrCodeLoginClient, QrCodeLoginEvents


@dataclass(slots=True)
class QrLoginSession:
    """二维码登录会话。"""

    login: QrCodeLoginClient


_sessions: dict[str, QrLoginSession] = {}


async def start_qr_login(user_id: str) -> bytes:
    """启动二维码登录。

    Args:
        user_id: 操作者用户 ID。

    Returns:
        bytes: 二维码图片二进制内容。
    """
    qr_login = QrCodeLoginClient()
    await qr_login.generate_qrcode()
    _sessions[user_id] = QrLoginSession(login=qr_login)
    return qr_login.get_qrcode_picture_bytes()


async def poll_qr_login(
    user_id: str,
) -> tuple[QrCodeLoginEvents | None, CredentialData | None]:
    """轮询二维码登录状态。

    Args:
        user_id: 操作者用户 ID。

    Returns:
        tuple[QrCodeLoginEvents | None, CredentialData | None]: 状态与登录成功后的凭据。
    """
    session = _sessions.get(user_id)
    if session is None:
        return None, None

    state = await session.login.check_state()
    if state == QrCodeLoginEvents.DONE:
        credential = session.login.get_credential_data()
        _sessions.pop(user_id, None)
        return state, credential
    if state == QrCodeLoginEvents.TIMEOUT:
        _sessions.pop(user_id, None)
    return state, None


def cancel_qr_login(user_id: str) -> bool:
    """取消二维码登录。"""
    return _sessions.pop(user_id, None) is not None
