"""B 站关注关系同步用例。"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Literal

from bilibili_api import Credential
from nonebot_plugin_uniref import UserRef

from ..config import DynamicMode
from ..core.data_models import CredentialData
from ..infra.auth import AuthService, is_login_invalid_error
from ..infra.bili_client import BiliClient
from ..infra.data_manager import DataManager

if TYPE_CHECKING:
    from loguru import Logger

FollowSyncTrigger = Literal["startup", "qr_login"]


class FollowSyncService:
    """同步关注关系并启用二维码登录得到的新凭据。"""

    def __init__(
        self,
        data_manager: DataManager,
        bili_client: BiliClient,
        auth_service: AuthService,
        *,
        logger: Logger,
    ) -> None:
        self._data_manager = data_manager
        self._bili_client = bili_client
        self._auth_service = auth_service
        self._logger = logger

    async def sync_followed_targets(
        self,
        credential: Credential | None,
        *,
        dynamic_mode: DynamicMode,
        trigger: FollowSyncTrigger,
    ) -> None:
        """在关注流模式下尝试补齐已有目标的关注关系。

        Args:
            credential: 用于查询和修改关注关系的 B 站凭据。
            dynamic_mode: 当前动态获取路线。
            trigger: 发起同步的运行阶段，用于区分启动和二维码换号日志。
        """
        if dynamic_mode != "follow_feed":
            return

        trigger_label = "启动" if trigger == "startup" else "二维码登录"
        targets = self._data_manager.get_all_targets()
        if not targets:
            return
        if credential is None:
            self._logger.warning(
                f"{trigger_label}关注同步缺少有效凭据，跳过补关注: "
                "dynamic_mode=follow_feed, "
                f"trigger={trigger}, "
                f"uids={sorted(target.uid for target in targets)}, "
                "stop_reason=missing_credential, action=skip_follow_sync"
            )
            return

        for index, target in enumerate(targets):
            try:
                followed = await self._bili_client.ensure_user_followed(
                    target.uid,
                    credential,
                )
                if followed:
                    self._logger.info(
                        f"{trigger_label}关注同步已关注 {target.name}({target.uid}): "
                        f"dynamic_mode=follow_feed, trigger={trigger}, "
                        f"uid={target.uid}, action=follow"
                    )
            except Exception as exc:
                if is_login_invalid_error(exc):
                    self._logger.warning(
                        f"{trigger_label}关注同步发现 B 站登录已失效，停止补关注: "
                        f"dynamic_mode=follow_feed, trigger={trigger}, "
                        f"uid={target.uid}, "
                        "stop_reason=login_invalid, action=stop_follow_sync"
                    )
                    break
                self._logger.warning(
                    f"{trigger_label}关注同步失败，{target.name}({target.uid}) "
                    "仍使用关注流: "
                    f"dynamic_mode=follow_feed, trigger={trigger}, uid={target.uid}, "
                    "stop_reason=follow_failed, action=continue_follow_feed, "
                    f"error={exc!r}"
                )

            if index + 1 < len(targets):
                await asyncio.sleep(1)

    async def activate_login_credential(
        self,
        credential: CredentialData,
        *,
        dynamic_mode: DynamicMode,
        notice_ref: UserRef,
    ) -> None:
        """先同步新账号关注，再持久化凭据及登录场景。"""
        await self.sync_followed_targets(
            self._bili_client.build_credential(credential),
            dynamic_mode=dynamic_mode,
            trigger="qr_login",
        )
        self._data_manager.save_login_credential(credential, notice_ref)
        self._auth_service.reset_login_invalid_notify_state()
