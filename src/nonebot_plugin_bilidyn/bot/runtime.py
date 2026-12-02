"""NoneBot 运行时依赖的集中组装与提供。"""

from functools import cache

import nonebot_plugin_localstore as store
from nonebot import get_plugin_config

from .. import config
from ..infra import bili_client, storage
from ..infra.render.cards import CardRenderer
from ..services import auth, qr_login, subscriptions
from . import messages


@cache
def get_config() -> config.Config:
    return get_plugin_config(config.Config)


@cache
def get_card_renderer() -> CardRenderer:
    settings = get_config()
    return CardRenderer.from_settings(
        cache_dir=store.get_cache_dir("nonebot_plugin_bilidyn"),
        theme_color=settings.bili_theme_color,
        font_file=settings.bili_font_file,
        fonts_dir=store.get_plugin_config_dir() / "fonts",
    )


@cache
def get_storage() -> storage.BiliStorage:
    return storage.BiliStorage(store.get_data_dir("nonebot_plugin_bilidyn"))


@cache
def get_bili_client() -> bili_client.BiliClient:
    return bili_client.BiliClient()


@cache
def get_subscription_service() -> subscriptions.SubscriptionService:
    return subscriptions.SubscriptionService(get_storage(), get_bili_client())


@cache
def get_auth_service() -> auth.AuthService:
    return auth.AuthService(
        get_storage(),
        get_bili_client(),
        messages.send_login_notice,
        subscriptions=get_subscription_service(),
    )


@cache
def get_qr_login_service() -> qr_login.QrLoginService:
    return qr_login.QrLoginService()
