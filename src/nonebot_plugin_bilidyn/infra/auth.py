"""B 站凭据加载、校验与失效提醒。"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from bilibili_api import Credential
from bilibili_api.exceptions import ResponseCodeException
from nonebot.exception import ActionFailed
from nonebot_plugin_alconna.uniseg import SerializeFailed, UniMessage
from nonebot_plugin_uniref import encode_ref, ref_to_target

from ..core.data_models import CredentialData
from .bili_client import BiliClient
from .data_manager import DataManager

if TYPE_CHECKING:
    from loguru import Logger

_LOGIN_INVALID_NOTIFY_MESSAGE = "B站登录已失效，请执行 bili login 重新登录"


def is_login_invalid_error(exc: Exception) -> bool:
    """判断异常是否代表 B 站登录已失效。"""
    return isinstance(exc, ResponseCodeException) and exc.code == -101


class AuthService:
    """管理当前 B 站凭据及登录失效提醒状态。"""

    def __init__(
        self,
        data_manager: DataManager,
        bili_client: BiliClient,
        *,
        logger: Logger,
    ) -> None:
        self._data_manager = data_manager
        self._bili_client = bili_client
        self._logger = logger
        self._login_invalid_notified = False
        self._login_invalid_notify_lock = asyncio.Lock()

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
            notice_ref = self._data_manager.get_login_notice_ref()
            if notice_ref is None:
                self._logger.warning(f"{message}，但尚无成功登录场景，无法发送提醒")
                return False
            await UniMessage(message).send(target=ref_to_target(notice_ref))
            self._logger.warning(
                f"{message}，已提醒登录场景 {encode_ref(notice_ref)}"
            )
            return True
        except (ActionFailed, SerializeFailed) as exc:
            self._logger.warning(f"{message}，但登录场景当前不可达: {exc!r}")
            return False
        except Exception:
            self._logger.exception(
                "检测到 B 站登录失效，但向登录场景发送提醒失败"
            )
            return False

    def reset_login_invalid_notify_state(self) -> None:
        """在登录恢复后重新允许发送失效提醒。"""
        if self._login_invalid_notified:
            self._logger.info("B站登录状态已恢复，重新启用失效提醒")
        self._login_invalid_notified = False

    def load_credential_data(self) -> tuple[CredentialData | None, str]:
        """按优先级加载当前可用凭据。

        当前仅使用二维码登录持久化结果。

        Returns:
            tuple[CredentialData | None, str]: 凭据数据和来源标识。
        """
        stored = self._data_manager.get_credential_data()
        if stored.is_configured():
            return stored, "stored"
        return None, "none"

    def get_credential(self) -> Credential | None:
        """构造当前凭据对象。

        Returns:
            Credential | None: bilibili-api 使用的凭据对象。
        """
        credential_data, _ = self.load_credential_data()
        if credential_data is None:
            return None
        return self._bili_client.build_credential(credential_data)

    async def ensure_credential_valid(self) -> Credential | None:
        """校验当前凭据，必要时尝试自动刷新。

        Returns:
            Credential | None: 可用凭据；没有可用凭据时返回 None。
        """
        credential_data, source = self.load_credential_data()
        if credential_data is None:
            self._logger.warning(
                "未找到可用的 B 站凭据，如未登录，请超管执行 bili login"
            )
            return None

        credential = self._bili_client.build_credential(credential_data)

        try:
            is_valid = await self._bili_client.check_credential_valid(credential)
        except Exception as exc:
            if is_login_invalid_error(exc):
                await self.notify_login_invalid_once()
                self._logger.warning("启动校验时发现 B 站登录已失效，请重新登录")
                return None
            self._logger.exception("校验 B 站凭据失败")
            return credential

        if not is_valid:
            try:
                if await self._bili_client.check_credential_refresh(credential):
                    await self._bili_client.refresh_credential(credential)
                    refreshed = self._bili_client.dump_credential_data(credential)
                    self._data_manager.save_credential_data(refreshed)
                    source = "refreshed"
                    self._logger.info("B 站凭据已自动刷新并保存")
                else:
                    await self.notify_login_invalid_once()
                    self._logger.warning(
                        "B 站凭据已失效，且当前无法自动刷新，请重新登录"
                    )
                    return None
            except Exception as exc:
                if is_login_invalid_error(exc):
                    await self.notify_login_invalid_once()
                    self._logger.warning(
                        "刷新 B 站凭据时发现登录已失效，请重新登录"
                    )
                else:
                    self._logger.exception("刷新 B 站凭据失败，请重新登录")
                return None

        self.reset_login_invalid_notify_state()

        try:
            self_info = await self._bili_client.get_self_info(credential)
            uid = self_info.get("mid")
            self._logger.info(
                f"B 站凭据可用，当前账号 UID: {uid}，来源: {source}"
            )
        except Exception as exc:
            if is_login_invalid_error(exc):
                await self.notify_login_invalid_once()
                self._logger.warning(
                    "获取登录账号信息时发现 B 站登录已失效，请重新登录"
                )
                return None
            self._logger.exception("B 站凭据已通过校验，但获取账号信息失败")

        return credential
