"""历史订阅直播间信息补全。"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from bilibili_api import Credential

from ..core.profile import extract_live_room_id_from_user_info
from ..infra.auth import is_login_invalid_error
from ..infra.bili_client import BiliClient
from ..infra.data_manager import DataManager

if TYPE_CHECKING:
    from loguru import Logger


class LiveRoomSyncService:
    """补全历史订阅缺失的直播间信息。"""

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

    async def refresh_missing_live_room_ids(
        self,
        credential: Credential | None = None,
    ) -> None:
        targets = [
            target
            for target in self._data_manager.get_all_targets()
            if not target.live_room_id
        ]

        for target in targets:
            try:
                info = await self._bili_client.get_user_info(target.uid, credential)
                live_room_id = extract_live_room_id_from_user_info(info)
                if live_room_id is None:
                    self._logger.debug(
                        f"{target.name}({target.uid}) 没有可用的直播间"
                    )
                else:
                    self._data_manager.update_target(
                        target.uid,
                        live_room_id=live_room_id,
                    )
                    self._logger.info(
                        f"启动时已补全 {target.name}({target.uid}) 的直播间 ID: "
                        f"{live_room_id}"
                    )
            except Exception as exc:
                if is_login_invalid_error(exc):
                    self._logger.warning(
                        "启动补全直播间信息时发现 B 站登录已失效，跳过本轮补全"
                    )
                    return
                self._logger.exception(
                    f"启动补全 {target.name}({target.uid}) 直播间信息失败"
                )

            await asyncio.sleep(1)
