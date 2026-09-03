"""NoneBot 命令、生命周期与主动任务接入层。"""

from functools import partial

from nonebot import get_driver

from ..dependencies import (
    get_auth_service,
    get_bili_client,
    get_card_renderer,
    get_check_config,
    get_data_manager,
    get_follow_sync_service,
    get_live_room_sync_service,
)
from . import handlers as handlers
from . import lifecycle as lifecycle
from . import matcher as matcher

get_driver().on_startup(
    partial(
        lifecycle.startup,
        get_check_config(),
        get_data_manager(),
        get_bili_client(),
        get_auth_service(),
        get_follow_sync_service(),
        get_live_room_sync_service(),
        get_card_renderer(),
    )
)

__all__ = ("handlers", "lifecycle", "matcher")
