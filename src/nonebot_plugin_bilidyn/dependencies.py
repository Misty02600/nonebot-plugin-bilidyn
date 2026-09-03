"""插件运行时依赖的集中组装与提供。"""

from pathlib import Path
from typing import Annotated

import nonebot_plugin_localstore as store
from nonebot import get_plugin_config, logger
from nonebot.params import Depends

from .application.follow_sync import FollowSyncService
from .application.live_room_sync import LiveRoomSyncService
from .config import CheckConfig, Config, RenderConfig
from .infra.auth import AuthService
from .infra.bili_client import BiliClient
from .infra.data_manager import DataManager
from .infra.qr_login import QrLoginService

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
        logger.warning(
            "配置的字体文件格式不受支持：{}，将使用默认字体",
            font_path,
        )
        return None

    try:
        font_path = font_path.resolve(strict=True)
        if not font_path.is_file() or font_path.stat().st_size == 0:
            raise OSError
        with font_path.open("rb") as file:
            file.read(1)
    except OSError:
        logger.warning("配置的字体文件不可用：{}，将使用默认字体", font_path)
        return None

    return font_path.as_uri()


_plugin_config = get_plugin_config(Config)
_data_manager = DataManager(store.get_data_dir("nonebot_plugin_bilidyn"))
_bili_client = BiliClient()
_auth_service = AuthService(_data_manager, _bili_client)
_qr_login_service = QrLoginService(_bili_client)
_follow_sync_service = FollowSyncService(
    _data_manager,
    _bili_client,
    _auth_service,
)
_live_room_sync_service = LiveRoomSyncService(_data_manager, _bili_client)
_render_font_uri = _resolve_render_font_uri(_plugin_config.bili_render.font_file)


def get_check_config() -> CheckConfig:
    return _plugin_config.bili_check


def get_render_config() -> RenderConfig:
    return _plugin_config.bili_render


def get_render_font_uri() -> str | None:
    return _render_font_uri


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


CheckConfigDep = Annotated[CheckConfig, Depends(get_check_config)]
DataManagerDep = Annotated[DataManager, Depends(get_data_manager)]
BiliClientDep = Annotated[BiliClient, Depends(get_bili_client)]
AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
QrLoginServiceDep = Annotated[QrLoginService, Depends(get_qr_login_service)]
FollowSyncServiceDep = Annotated[
    FollowSyncService,
    Depends(get_follow_sync_service),
]
