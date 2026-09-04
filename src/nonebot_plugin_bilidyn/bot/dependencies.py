"""NoneBot 运行时依赖的集中组装与提供。"""

from pathlib import Path
from typing import Annotated

import nonebot_plugin_localstore as store
from nonebot import get_plugin_config, logger
from nonebot.params import Depends

from ..application.follow_sync import FollowSyncService
from ..application.live_room_sync import LiveRoomSyncService
from ..config import Config, DynamicMode
from ..infra.auth import AuthService
from ..infra.bili_client import BiliClient
from ..infra.data_manager import DataManager
from ..infra.qr_login import QrLoginService
from ..render.messages import CardRenderer

_SUPPORTED_FONT_SUFFIXES = {".otf", ".ttf", ".woff", ".woff2"}


def _resolve_render_font_uri(font_file: str | None) -> str | None:
    if not font_file or not (value := font_file.strip()):
        return None

    configured_path = Path(value)
    if configured_path.is_absolute():
        font_path = configured_path
    elif configured_path.name == value:
        font_path = store.get_plugin_config_dir() / "fonts" / configured_path
    else:
        font_path = Path.cwd() / configured_path

    if font_path.suffix.lower() not in _SUPPORTED_FONT_SUFFIXES:
        logger.warning(f"配置的字体文件格式不受支持：{font_path}，将使用默认字体")
        return None

    try:
        font_path = font_path.resolve(strict=True)
        if not font_path.is_file() or font_path.stat().st_size == 0:
            raise OSError
        with font_path.open("rb") as file:
            file.read(1)
    except OSError:
        logger.warning(f"配置的字体文件不可用：{font_path}，将使用默认字体")
        return None

    return font_path.as_uri()


_plugin_config = get_plugin_config(Config)
dynamic_mode: DynamicMode = _plugin_config.bili_dynamic_mode
_data_manager = DataManager(store.get_data_dir("nonebot_plugin_bilidyn"))
_bili_client = BiliClient()
_auth_service = AuthService(_data_manager, _bili_client, logger=logger)
_qr_login_service = QrLoginService(_bili_client)
_follow_sync_service = FollowSyncService(
    _data_manager,
    _bili_client,
    _auth_service,
    logger=logger,
)
_live_room_sync_service = LiveRoomSyncService(
    _data_manager,
    _bili_client,
    logger=logger,
)
_card_renderer = CardRenderer(
    theme_color=_plugin_config.bili_theme_color,
    font_uri=_resolve_render_font_uri(_plugin_config.bili_font_file),
    logger=logger,
)


def get_check_config() -> Config:
    return _plugin_config


def get_card_renderer() -> CardRenderer:
    return _card_renderer


def get_data_manager() -> DataManager:
    return _data_manager


def get_bili_client() -> BiliClient:
    return _bili_client


def get_auth_service() -> AuthService:
    return _auth_service


def get_qr_login_service() -> QrLoginService:
    return _qr_login_service


def get_follow_sync_service() -> FollowSyncService:
    return _follow_sync_service


def get_live_room_sync_service() -> LiveRoomSyncService:
    return _live_room_sync_service


CardRendererDep = Annotated[CardRenderer, Depends(get_card_renderer)]
DataManagerDep = Annotated[DataManager, Depends(get_data_manager)]
BiliClientDep = Annotated[BiliClient, Depends(get_bili_client)]
AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
QrLoginServiceDep = Annotated[QrLoginService, Depends(get_qr_login_service)]
FollowSyncServiceDep = Annotated[
    FollowSyncService,
    Depends(get_follow_sync_service),
]
