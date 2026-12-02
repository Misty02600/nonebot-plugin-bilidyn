"""在轮询开始前准备订阅状态和登录凭据。"""

import time

from nonebot import get_driver, logger

from .runtime import (
    get_auth_service,
    get_config,
    get_storage,
    get_subscription_service,
)


@get_driver().on_startup
async def on_startup() -> None:
    """先推进本地动态水位，再校验凭据、补全直播间号并同步关注。"""
    config = get_config()
    storage = get_storage()
    auth_service = get_auth_service()

    advanced_count = storage.advance_dynamic_watermarks(int(time.time()))
    if advanced_count:
        logger.info(f"已将 {advanced_count} 个订阅目标的动态水位推进到启动时间")

    credential = await auth_service.ensure_credential_valid()
    subscription_service = get_subscription_service()
    await subscription_service.refresh_missing_live_room_ids(credential)
    await subscription_service.sync_followed_targets(
        credential,
        dynamic_mode=config.bili_dynamic_mode,
        trigger="startup",
    )
    logger.info("B站订阅启动准备已完成")
