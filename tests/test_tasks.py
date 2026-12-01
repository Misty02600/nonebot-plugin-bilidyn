from functools import partial
from types import SimpleNamespace

import pytest
from nonebot import logger


@pytest.mark.asyncio
async def test_startup_runs_credential_check_before_scheduler(monkeypatch):
    """测试插件启动时先推进本地水位，再执行网络步骤并注册任务。"""
    from nonebot_plugin_bilidyn.bot import lifecycle
    from nonebot_plugin_bilidyn.config import Config
    from nonebot_plugin_bilidyn.render.messages import CardRenderer

    calls: list[str] = []

    class FakeDataManager:
        def get_all_targets(self):
            return []

        def advance_dynamic_watermarks(self, minimum_ts: int):
            calls.append(f"watermark:{minimum_ts}")
            return 0

    async def fake_ensure_credential_valid():
        calls.append("credential")
        return "credential"

    async def fake_refresh_live_room_ids(credential):
        calls.append(f"live-rooms:{credential}")

    async def fake_sync_followed_targets(
        credential,
        *,
        dynamic_mode: str,
        trigger: str,
    ):
        assert dynamic_mode == "per_up"
        assert trigger == "startup"
        calls.append(f"follows:{credential}")

    def fake_setup_scheduler(*_args) -> None:
        calls.append("scheduler")

    data_manager = FakeDataManager()
    auth_service = SimpleNamespace(
        ensure_credential_valid=fake_ensure_credential_valid,
    )
    live_room_sync_service = SimpleNamespace(
        refresh_missing_live_room_ids=fake_refresh_live_room_ids,
    )
    follow_sync_service = SimpleNamespace(
        sync_followed_targets=fake_sync_followed_targets,
    )
    monkeypatch.setattr(lifecycle.time, "time", lambda: 123)
    monkeypatch.setattr(lifecycle, "setup_scheduler", fake_setup_scheduler)

    await lifecycle.startup(
        Config(),
        data_manager,  # type: ignore[arg-type]
        SimpleNamespace(),  # type: ignore[arg-type]
        auth_service,  # type: ignore[arg-type]
        follow_sync_service,  # type: ignore[arg-type]
        live_room_sync_service,  # type: ignore[arg-type]
        CardRenderer("#D3EDFA", logger=logger),
    )

    assert calls == [
        "watermark:123",
        "credential",
        "live-rooms:credential",
        "follows:credential",
        "scheduler",
    ]


@pytest.mark.asyncio
async def test_startup_advances_dynamic_watermarks_before_network(
    monkeypatch,
    tmp_path,
):
    """测试启动水位先落盘，且空响应或失败都不会重新暴露历史。"""
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.application import (
        dynamic_collection as dynamic_collection,
    )
    from nonebot_plugin_bilidyn.bot import lifecycle
    from nonebot_plugin_bilidyn.bot import polling as polling
    from nonebot_plugin_bilidyn.config import Config
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager

    events: list[tuple[str, int | None]] = []
    info_logs: list[str] = []
    exception_logs: list[str] = []
    save_calls: list[int] = []
    sent_ids: list[str] = []

    manager = DataManager(tmp_path)
    ref = UserRef("QQClient", "10001")
    manager.add_destination_subscription(
        ref,
        TargetState(uid=1, name="UP-1", last_dynamic_ts=1),
    )
    manager.add_destination_subscription(
        ref,
        TargetState(uid=2, name="UP-2", last_dynamic_ts=200),
    )
    target = manager.get_target(1)
    assert target is not None

    original_advance = manager.advance_dynamic_watermarks

    def advance_dynamic_watermarks(minimum_ts: int):
        events.append(("watermark", minimum_ts))
        return original_advance(minimum_ts)

    monkeypatch.setattr(
        manager, "advance_dynamic_watermarks", advance_dynamic_watermarks
    )
    monkeypatch.setattr(manager, "save_targets", lambda: save_calls.append(1))

    async def fake_ensure_credential_valid():
        events.append(("network", None))
        return "credential"

    async def fake_refresh_live(_credential):
        events.append(("live", None))

    async def fake_sync_follows(_credential, *, dynamic_mode: str, trigger: str):
        assert dynamic_mode == "per_up"
        assert trigger == "startup"
        events.append(("follow", None))

    auth_service = SimpleNamespace(
        ensure_credential_valid=fake_ensure_credential_valid,
    )
    live_room_sync_service = SimpleNamespace(
        refresh_missing_live_room_ids=fake_refresh_live,
    )
    follow_sync_service = SimpleNamespace(
        sync_followed_targets=fake_sync_follows,
    )
    monkeypatch.setattr(lifecycle.time, "time", lambda: 123)
    monkeypatch.setattr(
        lifecycle,
        "setup_scheduler",
        lambda *_args: events.append(("setup", None)),
    )
    monkeypatch.setattr(lifecycle.logger, "info", info_logs.append)

    await lifecycle.startup(
        Config(),
        manager,
        SimpleNamespace(),  # type: ignore[arg-type]
        auth_service,  # type: ignore[arg-type]
        follow_sync_service,  # type: ignore[arg-type]
        live_room_sync_service,  # type: ignore[arg-type]
        SimpleNamespace(),  # type: ignore[arg-type]
    )

    assert events == [
        ("watermark", 123),
        ("network", None),
        ("live", None),
        ("follow", None),
        ("setup", None),
    ]
    assert target.last_dynamic_ts == 123
    untouched_target = manager.get_target(2)
    assert untouched_target is not None
    assert untouched_target.last_dynamic_ts == 200
    assert save_calls == [1]
    assert any("action=advance_startup_watermark" in message for message in info_logs)

    responses: list[dict | Exception] = [
        {"items": []},
        RuntimeError("temporary failure"),
        {
            "items": [
                {
                    "type": "DYNAMIC_TYPE_WORD",
                    "id_str": "after",
                    "modules": {
                        "module_author": {
                            "mid": 1,
                            "name": "UP-1",
                            "pub_ts": 124,
                        }
                    },
                },
                {
                    "type": "DYNAMIC_TYPE_WORD",
                    "id_str": "same-second",
                    "modules": {
                        "module_author": {
                            "mid": 1,
                            "name": "UP-1",
                            "pub_ts": 123,
                        }
                    },
                },
                {
                    "type": "DYNAMIC_TYPE_WORD",
                    "id_str": "before",
                    "modules": {
                        "module_author": {
                            "mid": 1,
                            "name": "UP-1",
                            "pub_ts": 122,
                        }
                    },
                },
            ],
            "has_more": False,
        },
    ]

    async def fake_fetch(_uid: int, _credential, *, offset: str = ""):
        assert offset == ""
        response = responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    async def fake_render(item, _target, **_kwargs):
        return item["id_str"]

    card_renderer = SimpleNamespace(build_dynamic_push_message=fake_render)

    async def fake_send(_destinations, message, **_kwargs):
        sent_ids.append(message)

    async def no_sleep(*_args, **_kwargs):
        return None

    monkeypatch.setattr(polling.time, "time", lambda: 124)
    poll_auth_service = SimpleNamespace(get_credential=lambda: "credential")
    poll_bili_client = SimpleNamespace(get_user_dynamics_new=fake_fetch)
    monkeypatch.setattr(manager, "get_all_targets", lambda: [target])
    monkeypatch.setattr(manager, "apply_target_profile", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        manager,
        "get_destination_refs_by_target",
        lambda _uid: ["destination"],
    )
    monkeypatch.setattr(polling, "_send_to_destinations", fake_send)
    monkeypatch.setattr(polling.logger, "exception", exception_logs.append)
    monkeypatch.setattr(polling.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(dynamic_collection.asyncio, "sleep", no_sleep)

    await polling.check_dynamics(
        Config(),
        manager,
        poll_bili_client,  # type: ignore[arg-type]
        poll_auth_service,  # type: ignore[arg-type]
        card_renderer,  # type: ignore[arg-type]
    )
    assert target.last_dynamic_ts == 123
    await polling.check_dynamics(
        Config(),
        manager,
        poll_bili_client,  # type: ignore[arg-type]
        poll_auth_service,  # type: ignore[arg-type]
        card_renderer,  # type: ignore[arg-type]
    )
    assert target.last_dynamic_ts == 123
    await polling.check_dynamics(
        Config(),
        manager,
        poll_bili_client,  # type: ignore[arg-type]
        poll_auth_service,  # type: ignore[arg-type]
        card_renderer,  # type: ignore[arg-type]
    )

    assert target.last_dynamic_ts == 124
    assert sent_ids == ["after"]
    assert len(exception_logs) == 1
    assert "dynamic_mode=per_up" in exception_logs[0]
    assert "stop_reason=request_error" in exception_logs[0]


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


def test_scheduler_binds_runtime_dependencies(monkeypatch):
    from nonebot_plugin_bilidyn.bot import scheduler as scheduler_module
    from nonebot_plugin_bilidyn.config import Config

    jobs: dict[str, partial] = {}

    def fake_add_job(func, _trigger, **kwargs):
        jobs[kwargs["id"]] = func

    monkeypatch.setattr(scheduler_module.scheduler, "add_job", fake_add_job)

    config = Config()
    data_manager = SimpleNamespace()
    bili_client = SimpleNamespace()
    auth_service = SimpleNamespace()
    card_renderer = SimpleNamespace()

    scheduler_module.setup_scheduler(
        config,
        data_manager,  # type: ignore[arg-type]
        bili_client,  # type: ignore[arg-type]
        auth_service,  # type: ignore[arg-type]
        card_renderer,  # type: ignore[arg-type]
    )

    dynamic_job = jobs["bili_check_dynamics"]
    assert dynamic_job.func is scheduler_module.check_dynamics
    assert dynamic_job.args == (
        config,
        data_manager,
        bili_client,
        auth_service,
        card_renderer,
    )

    live_job = jobs["bili_check_lives"]
    assert live_job.func is scheduler_module.check_lives
    assert live_job.args == (
        data_manager,
        bili_client,
        auth_service,
        card_renderer,
    )

    refresh_job = jobs["bili_refresh_intervals"]
    assert refresh_job.func is scheduler_module._refresh_intervals
    assert refresh_job.args == (config,)
