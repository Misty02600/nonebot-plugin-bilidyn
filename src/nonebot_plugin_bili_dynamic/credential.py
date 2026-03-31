"""B 站凭据加载与校验。"""

from __future__ import annotations

from bilibili_api import Credential
from bilibili_api import user as bili_user
from nonebot import logger

from .config import plugin_config
from .core.data_models import CredentialData
from .infra.data_manager import data_manager


def load_credential_from_config() -> CredentialData | None:
    """从插件配置读取凭据。

    Returns:
        CredentialData | None: 配置中的凭据，不存在时返回 None。
    """
    credential_config = plugin_config.bili_credential
    credential = CredentialData(
        sessdata=credential_config.sessdata,
        bili_jct=credential_config.bili_jct,
        buvid3=credential_config.buvid3,
        dedeuserid=credential_config.dedeuserid,
        ac_time_value=credential_config.ac_time_value,
    )
    if not credential.is_configured():
        return None
    return credential


def load_credential_data() -> tuple[CredentialData | None, str]:
    """按优先级加载当前可用凭据。

    优先级为：二维码登录持久化结果 > 配置文件。

    Returns:
        tuple[CredentialData | None, str]: 凭据数据和来源标识。
    """
    stored = data_manager.get_credential_data()
    if stored.is_configured():
        return stored, "stored"

    config_credential = load_credential_from_config()
    if config_credential is not None:
        return config_credential, "config"
    return None, "none"


def get_credential() -> Credential | None:
    """构造当前凭据对象。

    Returns:
        Credential | None: bilibili-api 使用的凭据对象。
    """
    credential_data, _ = load_credential_data()
    if credential_data is None:
        return None
    return credential_data.to_credential()


async def ensure_credential_valid() -> Credential | None:
    """校验当前凭据，必要时尝试自动刷新。

    Returns:
        Credential | None: 可用凭据；没有可用凭据时返回 None。
    """
    credential_data, source = load_credential_data()
    if credential_data is None:
        logger.error("未找到可用的 B 站凭据，如未登录，请超管执行 bili login")
        return None

    credential = credential_data.to_credential()

    try:
        is_valid = await credential.check_valid()
    except Exception:
        logger.exception("校验 B 站凭据失败")
        return credential

    if not is_valid:
        try:
            if await credential.check_refresh():
                await credential.refresh()
                refreshed = CredentialData.from_credential(credential)
                data_manager.save_credential_data(refreshed)
                credential_data = refreshed
                source = "refreshed"
                logger.info("B 站凭据已自动刷新并保存")
            else:
                logger.error("B 站凭据已失效，且当前无法自动刷新，请重新登录")
                return None
        except Exception:
            logger.exception("刷新 B 站凭据失败，请重新登录")
            return None

    try:
        self_info = await bili_user.get_self_info(credential)
        uid = self_info.get("mid")
        if source == "config":
            data_manager.save_credential_data(
                CredentialData.from_credential(credential)
            )
        logger.info(f"B 站凭据可用，当前账号 UID: {uid}，来源: {source}")
    except Exception:
        logger.exception("B 站凭据已通过校验，但获取账号信息失败")

    return credential
