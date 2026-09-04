def test_runtime_dependencies_are_shared_instances():
    """测试 composition root 为各入口提供同一组运行时服务。"""
    from nonebot import logger

    from nonebot_plugin_bilidyn.bot.dependencies import (
        dynamic_mode,
        get_auth_service,
        get_bili_client,
        get_card_renderer,
        get_check_config,
        get_data_manager,
        get_follow_sync_service,
        get_live_room_sync_service,
        get_qr_login_service,
    )
    from nonebot_plugin_bilidyn.config import Config
    from nonebot_plugin_bilidyn.infra.auth import AuthService
    from nonebot_plugin_bilidyn.infra.bili_client import BiliClient
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager
    from nonebot_plugin_bilidyn.infra.qr_login import QrLoginService
    from nonebot_plugin_bilidyn.render.messages import CardRenderer

    assert isinstance(get_data_manager(), DataManager)
    assert isinstance(get_bili_client(), BiliClient)
    assert isinstance(get_auth_service(), AuthService)
    assert isinstance(get_qr_login_service(), QrLoginService)
    assert isinstance(get_check_config(), Config)
    assert isinstance(get_card_renderer(), CardRenderer)

    assert get_data_manager() is get_data_manager()
    assert get_bili_client() is get_bili_client()
    assert get_auth_service() is get_auth_service()
    assert get_qr_login_service() is get_qr_login_service()
    assert get_follow_sync_service() is get_follow_sync_service()
    assert get_live_room_sync_service() is get_live_room_sync_service()
    assert get_card_renderer() is get_card_renderer()
    assert dynamic_mode == get_check_config().bili_dynamic_mode
    assert get_card_renderer().theme_color == get_check_config().bili_theme_color
    assert get_card_renderer().logger is logger
