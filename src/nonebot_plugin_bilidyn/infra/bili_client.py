"""B 站 SDK 适配层。"""

from __future__ import annotations

from bilibili_api import Credential, login_v2
from bilibili_api import dynamic as bili_dynamic
from bilibili_api import live as bili_live
from bilibili_api import user as bili_user

from ..core.data_models import CredentialData, coerce_int

QrCodeLoginEvents = login_v2.QrCodeLoginEvents


def _build_credential(data: CredentialData) -> Credential:
    return Credential(
        sessdata=data.sessdata or None,
        bili_jct=data.bili_jct or None,
        buvid3=data.buvid3 or None,
        buvid4=data.buvid4 or None,
        dedeuserid=data.dedeuserid or None,
        ac_time_value=data.ac_time_value or None,
    )


def _dump_credential_data(credential: Credential) -> CredentialData:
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
        return _dump_credential_data(self._client.get_credential())


class BiliClient:
    """插件使用的 B 站 SDK 访问入口。"""

    def build_credential(self, data: CredentialData) -> Credential:
        return _build_credential(data)

    def dump_credential_data(self, credential: Credential) -> CredentialData:
        return _dump_credential_data(credential)

    def create_qr_login_client(self) -> QrCodeLoginClient:
        return QrCodeLoginClient()

    async def check_credential_valid(self, credential: Credential) -> bool:
        return await credential.check_valid()

    async def check_credential_refresh(self, credential: Credential) -> bool:
        return await credential.check_refresh()

    async def refresh_credential(self, credential: Credential) -> None:
        await credential.refresh()

    async def get_self_info(self, credential: Credential) -> dict:
        return await bili_user.get_self_info(credential)

    async def get_user_info(
        self,
        uid: int,
        credential: Credential | None,
    ) -> dict:
        user = bili_user.User(uid=uid, credential=credential)
        return await user.get_user_info()

    async def get_user_live_info(
        self,
        uid: int,
        credential: Credential | None,
    ) -> dict:
        user = bili_user.User(uid=uid, credential=credential)
        return await user.get_live_info()

    async def get_user_dynamics_new(
        self,
        uid: int,
        credential: Credential | None,
        *,
        offset: str = "",
    ) -> dict | None:
        user = bili_user.User(uid=uid, credential=credential)
        return await user.get_dynamics_new(offset=offset)

    async def get_followed_dynamic_feed(
        self,
        credential: Credential,
        *,
        offset: int | None = None,
    ) -> dict | None:
        return await bili_dynamic.get_dynamic_page_info(
            credential=credential,
            offset=offset,
        )

    async def get_user_relation(self, uid: int, credential: Credential) -> dict:
        user = bili_user.User(uid=uid, credential=credential)
        return await user.get_relation()

    async def follow_user(self, uid: int, credential: Credential) -> dict:
        user = bili_user.User(uid=uid, credential=credential)
        return await user.modify_relation(bili_user.RelationType.SUBSCRIBE)

    async def ensure_user_followed(self, uid: int, credential: Credential) -> bool:
        """确认登录账号已经关注指定 UID。

        Args:
            uid: 需要确认关注的用户 UID。
            credential: 同时包含登录态和 CSRF Token 的 B 站凭据。

        Returns:
            bool: 本次是否实际发起了关注操作；已关注或互粉时返回 ``False``。
        """
        if coerce_int(credential.dedeuserid) == uid:
            return False

        relation_result = await self.get_user_relation(uid, credential)
        relation = relation_result.get("relation", relation_result)
        if not isinstance(relation, dict):
            relation = {}
        attribute = coerce_int(relation.get("attribute", 0))
        if attribute in {2, 6}:
            return False

        await self.follow_user(uid, credential)
        return True

    async def get_live_room_info(
        self,
        room_display_id: int,
        credential: Credential | None,
    ) -> dict | None:
        room = bili_live.LiveRoom(
            room_display_id=room_display_id,
            credential=credential,
        )
        return await room.get_room_info()
