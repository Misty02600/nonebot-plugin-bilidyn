"""B 站凭据加载与校验。"""

from __future__ import annotations

import asyncio
from typing import Any, Protocol, cast

from bilibili_api import Credential
from bilibili_api.exceptions import ResponseCodeException
from nonebot import get_bots, logger

from ..core.data_models import CredentialData
from ..dependencies import get_superusers
from .bili_client import (
    build_credential,
    check_credential_refresh,
    check_credential_valid,
    dump_credential_data,
    get_self_info,
    refresh_credential,
)
from .data_manager import data_manager

_LOGIN_INVALID_NOTIFY_MESSAGE = "B站登录已失效，请超管执行 bili login 重新登录"
_login_invalid_notified = False
_login_invalid_notify_lock = asyncio.Lock()


class _PrivateMessageBot(Protocol):
    async def call_api(self, api: str, **data: Any) -> Any: ...


def _get_onebot11_bot_class():
    try:
        from nonebot.adapters.onebot.v11 import Bot as OneBotV11Bot
    except Exception:
        return None
    return OneBotV11Bot


def _iter_active_onebot11_bots() -> list[_PrivateMessageBot]:
    onebot11_bot = _get_onebot11_bot_class()
    if onebot11_bot is None:
        return []
    return [
        cast(_PrivateMessageBot, bot)
        for bot in get_bots().values()
        if isinstance(bot, onebot11_bot)
    ]


def get_login_notice_superuser() -> str | None:
    """返回用于接收登录失效提醒的超管 ID。"""
    superusers = get_superusers()
    if not superusers:
        return None
    return sorted(superusers)[0]


def is_login_invalid_error(exc: Exception) -> bool:
    """判断异常是否代表 B 站登录已失效。"""
    return isinstance(exc, ResponseCodeException) and exc.code == -101


async def notify_login_invalid_once(
    message: str = _LOGIN_INVALID_NOTIFY_MESSAGE,
) -> bool:
    """在当前失效周期内仅提醒一次超管重新登录。"""
    global _login_invalid_notified

    async with _login_invalid_notify_lock:
        if _login_invalid_notified:
            return False
        _login_invalid_notified = True

    superuser = get_login_notice_superuser()
    if superuser is None:
        logger.warning(f"{message}，但当前未配置 SUPERUSERS，无法发送私聊提醒")
        return False

    try:
        user_id = int(superuser)
    except ValueError:
        logger.warning(
            f"{message}，但首个 SUPERUSER {superuser!r} 不是数字，无法发送私聊提醒"
        )
        return False

    bots = _iter_active_onebot11_bots()
    if not bots:
        logger.warning(
            f"{message}，但当前没有可用的 OneBot V11 连接，无法私聊超管 {superuser}"
        )
        return False

    try:
        await bots[0].call_api("send_private_msg", user_id=user_id, message=message)
        logger.warning(f"{message}，已提醒首个超管 {superuser}")
        return True
    except Exception:
        logger.exception(f"检测到 B 站登录失效，但私聊超管 {superuser} 失败")
        return False


def reset_login_invalid_notify_state() -> None:
    """在登录恢复后重新允许发送失效提醒。"""
    global _login_invalid_notified

    if _login_invalid_notified:
        logger.info("B站登录状态已恢复，重新启用失效提醒")
    _login_invalid_notified = False


def load_credential_data() -> tuple[CredentialData | None, str]:
    """按优先级加载当前可用凭据。

    当前仅使用二维码登录持久化结果。

    Returns:
        tuple[CredentialData | None, str]: 凭据数据和来源标识。
    """
    stored = data_manager.get_credential_data()
    if stored.is_configured():
        return stored, "stored"
    return None, "none"


def get_credential() -> Credential | None:
    """构造当前凭据对象。

    Returns:
        Credential | None: bilibili-api 使用的凭据对象。
    """
    credential_data, _ = load_credential_data()
    if credential_data is None:
        return None
    return build_credential(credential_data)


async def ensure_credential_valid() -> Credential | None:
    """校验当前凭据，必要时尝试自动刷新。

    Returns:
        Credential | None: 可用凭据；没有可用凭据时返回 None。
    """
    credential_data, source = load_credential_data()
    if credential_data is None:
        logger.warning("未找到可用的 B 站凭据，如未登录，请超管执行 bili login")
        return None

    credential = build_credential(credential_data)

    try:
        is_valid = await check_credential_valid(credential)
    except Exception as exc:
        if is_login_invalid_error(exc):
            await notify_login_invalid_once()
            logger.warning("启动校验时发现 B 站登录已失效，请重新登录")
            return None
        logger.exception("校验 B 站凭据失败")
        return credential

    if not is_valid:
        try:
            if await check_credential_refresh(credential):
                await refresh_credential(credential)
                refreshed = dump_credential_data(credential)
                data_manager.save_credential_data(refreshed)
                credential_data = refreshed
                source = "refreshed"
                logger.info("B 站凭据已自动刷新并保存")
            else:
                await notify_login_invalid_once()
                logger.warning("B 站凭据已失效，且当前无法自动刷新，请重新登录")
                return None
        except Exception as exc:
            if is_login_invalid_error(exc):
                await notify_login_invalid_once()
                logger.warning("刷新 B 站凭据时发现登录已失效，请重新登录")
            else:
                logger.exception("刷新 B 站凭据失败，请重新登录")
            return None

    reset_login_invalid_notify_state()

    try:
        self_info = await get_self_info(credential)
        uid = self_info.get("mid")
        logger.info(f"B 站凭据可用，当前账号 UID: {uid}，来源: {source}")
    except Exception as exc:
        if is_login_invalid_error(exc):
            await notify_login_invalid_once()
            logger.warning("获取登录账号信息时发现 B 站登录已失效，请重新登录")
            return None
        logger.exception("B 站凭据已通过校验，但获取账号信息失败")

    return credential
