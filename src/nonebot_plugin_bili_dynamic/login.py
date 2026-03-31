"""二维码登录管理。"""

from __future__ import annotations

from dataclasses import dataclass

from bilibili_api import login_v2

from .core.data_models import CredentialData


@dataclass(slots=True)
class QrLoginSession:
    """二维码登录会话。"""

    login: login_v2.QrCodeLogin


_sessions: dict[str, QrLoginSession] = {}


async def start_qr_login(user_id: str) -> bytes:
    """启动二维码登录。

    Args:
        user_id: 操作者用户 ID。

    Returns:
        bytes: 二维码图片二进制内容。
    """
    qr_login = login_v2.QrCodeLogin()
    await qr_login.generate_qrcode()
    _sessions[user_id] = QrLoginSession(login=qr_login)
    return qr_login.get_qrcode_picture().content


async def poll_qr_login(
    user_id: str,
) -> tuple[login_v2.QrCodeLoginEvents | None, CredentialData | None]:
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
    if state == login_v2.QrCodeLoginEvents.DONE:
        credential = CredentialData.from_credential(session.login.get_credential())
        _sessions.pop(user_id, None)
        return state, credential
    if state == login_v2.QrCodeLoginEvents.TIMEOUT:
        _sessions.pop(user_id, None)
    return state, None


def cancel_qr_login(user_id: str) -> bool:
    """取消二维码登录。"""
    return _sessions.pop(user_id, None) is not None
