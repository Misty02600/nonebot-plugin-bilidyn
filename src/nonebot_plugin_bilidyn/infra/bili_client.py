"""B 站 SDK 适配层。"""

from __future__ import annotations

from bilibili_api import Credential, login_v2
from bilibili_api import live as bili_live
from bilibili_api import user as bili_user

from ..core.data_models import CredentialData

QrCodeLoginEvents = login_v2.QrCodeLoginEvents


def build_credential(data: CredentialData) -> Credential:
    """将持久化凭据转换为 bilibili_api.Credential。"""
    return Credential(
        sessdata=data.sessdata or None,
        bili_jct=data.bili_jct or None,
        buvid3=data.buvid3 or None,
        buvid4=data.buvid4 or None,
        dedeuserid=data.dedeuserid or None,
        ac_time_value=data.ac_time_value or None,
    )


def dump_credential_data(credential: Credential) -> CredentialData:
    """从 bilibili_api.Credential 提取可持久化数据。"""
    return CredentialData(
        sessdata=credential.sessdata or "",
        bili_jct=credential.bili_jct or "",
        buvid3=credential.buvid3 or "",
        buvid4=credential.buvid4 or "",
        dedeuserid=credential.dedeuserid or "",
        ac_time_value=credential.ac_time_value or "",
    )


class QrCodeLoginClient:
    """对 bilibili_api 二维码登录流程的轻量封装。"""

    def __init__(self) -> None:
        self._client = login_v2.QrCodeLogin()

    async def generate_qrcode(self) -> None:
        await self._client.generate_qrcode()

    def get_qrcode_picture_bytes(self) -> bytes:
        return self._client.get_qrcode_picture().content

    async def check_state(self) -> login_v2.QrCodeLoginEvents:
        return await self._client.check_state()

    def get_credential_data(self) -> CredentialData:
        return dump_credential_data(self._client.get_credential())


async def check_credential_valid(credential: Credential) -> bool:
    return await credential.check_valid()


async def check_credential_refresh(credential: Credential) -> bool:
    return await credential.check_refresh()


async def refresh_credential(credential: Credential) -> None:
    await credential.refresh()


async def get_self_info(credential: Credential) -> dict:
    return await bili_user.get_self_info(credential)


async def get_user_info(uid: int, credential: Credential | None) -> dict:
    user = bili_user.User(uid=uid, credential=credential)
    return await user.get_user_info()


async def get_user_live_info(uid: int, credential: Credential | None) -> dict:
    user = bili_user.User(uid=uid, credential=credential)
    return await user.get_live_info()


async def get_user_dynamics_new(
    uid: int,
    credential: Credential | None,
    *,
    offset: str = "",
) -> dict | None:
    user = bili_user.User(uid=uid, credential=credential)
    return await user.get_dynamics_new(offset=offset)


async def get_live_room_info(
    room_display_id: int,
    credential: Credential | None,
) -> dict | None:
    room = bili_live.LiveRoom(room_display_id=room_display_id, credential=credential)
    return await room.get_room_info()
