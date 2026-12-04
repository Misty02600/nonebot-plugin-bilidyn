"""B 站 SDK 适配层。"""

from __future__ import annotations

from bilibili_api import Credential
from bilibili_api import dynamic as bili_dynamic
from bilibili_api import live as bili_live
from bilibili_api import user as bili_user

from ..models import DynamicCollection, coerce_int
from .dynamic_collection import (
    collect_followed_dynamic_pages,
    collect_user_dynamic_pages,
)


class BiliClient:
    """插件使用的 B 站 SDK 访问入口。"""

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
            _type=bili_dynamic.DynamicType.ALL,
            offset=offset,
        )

    async def collect_user_dynamics(
        self,
        uid: int,
        baseline: int,
        credential: Credential | None,
        *,
        cutoff_ts: int,
    ) -> DynamicCollection:
        """收集单个 UP 主发布时间晚于 cutoff_ts 的动态；缺少历史水位时只读首页。"""
        return await collect_user_dynamic_pages(
            uid, baseline, cutoff_ts, credential, self.get_user_dynamics_new
        )

    async def collect_followed_dynamics(
        self,
        baselines: dict[int, int],
        credential: Credential,
        *,
        cutoffs: dict[int, int],
    ) -> DynamicCollection:
        """从关注流收集目标动态；cutoffs 和 baselines 须覆盖相同 UID。"""
        return await collect_followed_dynamic_pages(
            baselines, cutoffs, credential, self.get_followed_dynamic_feed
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
