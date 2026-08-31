"""历史订阅直播间信息补全。"""

import asyncio

from bilibili_api import Credential
from nonebot import logger

from ..core.profile import extract_live_room_id_from_user_info
from ..infra.auth import is_login_invalid_error, reset_login_invalid_notify_state
from ..infra.bili_client import get_user_info
from ..infra.data_manager import data_manager


async def refresh_missing_live_room_ids(
    credential: Credential | None = None,
) -> None:
    """为缺少直播间 ID 的已有订阅补全数据。"""
    targets = [
        target for target in data_manager.get_all_targets() if not target.live_room_id
    ]

    for target in targets:
        try:
            info = await get_user_info(target.uid, credential)
            reset_login_invalid_notify_state()
            live_room_id = extract_live_room_id_from_user_info(info)
            if live_room_id is None:
                logger.debug(f"{target.name}({target.uid}) 没有可用的直播间")
            else:
                data_manager.update_target(target.uid, live_room_id=live_room_id)
                logger.info(
                    f"启动时已补全 {target.name}({target.uid}) 的直播间 ID: "
                    f"{live_room_id}"
                )
        except Exception as exc:
            if is_login_invalid_error(exc):
                logger.warning("启动补全直播间信息时发现 B 站登录已失效，跳过本轮补全")
                return
            logger.exception(f"启动补全 {target.name}({target.uid}) 直播间信息失败")

        await asyncio.sleep(1)
