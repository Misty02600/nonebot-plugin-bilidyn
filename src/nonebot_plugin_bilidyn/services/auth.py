"""B 站凭据加载、校验与失效提醒。"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from bilibili_api import Credential
from nonebot import logger
from nonebot_plugin_uniref import UserRef

from ..config import DynamicMode
from ..infra.bili_client import BiliClient
from ..infra.storage import BiliStorage
from ..models import is_login_invalid_error
from .subscriptions import SubscriptionService

_LOGIN_INVALID_NOTIFY_MESSAGE = "B站登录已失效，请执行 bili login 重新登录"


class AuthService:
    """管理当前 B 站凭据及登录失效提醒状态。"""

    def __init__(
        self,
        storage: BiliStorage,
        bili_client: BiliClient,
        send_notice: Callable[[UserRef, str], Awaitable[bool]],
        *,
        subscriptions: SubscriptionService,
    ) -> None:
        self._storage = storage
        self._bili_client = bili_client
        self._subscriptions = subscriptions
        self._send_notice = send_notice
        self._login_invalid_notified = False
        self._login_invalid_notify_lock = asyncio.Lock()

    async def activate_login(
        self, credential: Credential, notice_ref: UserRef, dynamic_mode: DynamicMode
    ) -> None:
        """用新账号同步关注，凭据和提醒目标保存成功后再开启下一轮失效提醒。"""
        await self._subscriptions.sync_followed_targets(
            credential, dynamic_mode=dynamic_mode, trigger="qr_login"
        )
        self._storage.save_login_credential(credential, notice_ref)
        self.reset_login_invalid_notify_state()

    async def notify_login_invalid_once(
        self,
        message: str = _LOGIN_INVALID_NOTIFY_MESSAGE,
    ) -> bool:
        """在当前失效周期内仅向最后一次登录场景提醒一次。"""
        async with self._login_invalid_notify_lock:
            if self._login_invalid_notified:
                return False
            self._login_invalid_notified = True

        try:
            notice_ref = self._storage.get_login_notice_ref()
            if notice_ref is None:
                logger.warning("登录已失效，尚无私聊目标可接收提醒")
                return False
            return await self._send_notice(notice_ref, message)
        except Exception:
            logger.exception("发送登录失效提醒失败")
            return False

    def reset_login_invalid_notify_state(self) -> None:
        """在登录恢复后重新允许发送失效提醒。"""
        if self._login_invalid_notified:
            logger.info("B 站登录已恢复")
        self._login_invalid_notified = False

    async def ensure_credential_valid(self) -> Credential | None:
        """校验当前凭据，必要时尝试自动刷新。

        Returns:
            Credential | None: 可用凭据；没有可用凭据时返回 None。
        """
        credential = self._storage.get_credential()
        if credential is None:
            logger.warning("尚未登录 B 站，请超级用户执行 bili login")
            return None

        try:
            is_valid = await self._bili_client.check_credential_valid(credential)
        except Exception as exc:
            if is_login_invalid_error(exc):
                await self.notify_login_invalid_once()
                logger.warning(f"校验 B 站登录时凭据已失效：{exc!r}")
                return None
            logger.warning(f"校验 B 站凭据失败：{exc!r}")
            return credential

        if not is_valid:
            try:
                if await self._bili_client.check_credential_refresh(credential):
                    await self._bili_client.refresh_credential(credential)
                    self._storage.save_credential(credential)
                    logger.info("B 站凭据已自动刷新并保存")
                else:
                    await self.notify_login_invalid_once()
                    logger.warning("B 站凭据已失效，且当前无法自动刷新，请重新登录")
                    return None
            except Exception as exc:
                if is_login_invalid_error(exc):
                    await self.notify_login_invalid_once()
                    logger.warning(f"刷新 B 站凭据时登录已失效：{exc!r}")
                else:
                    logger.warning(f"刷新 B 站凭据失败：{exc!r}")
                return None

        self.reset_login_invalid_notify_state()

        try:
            await self._bili_client.get_self_info(credential)
            logger.debug("B 站登录校验通过")
        except Exception as exc:
            if is_login_invalid_error(exc):
                await self.notify_login_invalid_once()
                logger.warning(f"获取当前账号时登录已失效：{exc!r}")
                return None
            logger.warning(f"获取 B 站当前账号失败：{exc!r}")

        return credential
