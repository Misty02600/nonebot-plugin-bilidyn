from types import SimpleNamespace

import pytest
from pydantic import ValidationError


def _dynamic_item(uid: int, pub_ts: int, dynamic_id: str) -> dict:
    return {
        "type": "DYNAMIC_TYPE_WORD",
        "id_str": dynamic_id,
        "modules": {
            "module_author": {
                "mid": uid,
                "name": f"UP-{uid}",
                "pub_ts": pub_ts,
            },
            "module_dynamic": {"desc": {"text": dynamic_id}},
        },
    }


def test_dynamic_mode_config_accepts_only_two_routes():
    """测试动态来源默认值和公开配置值域。"""
    from nonebot_plugin_bilidyn.config import CheckConfig

    assert CheckConfig().dynamic_mode == "per_up"
    assert CheckConfig(dynamic_mode="per_up").dynamic_mode == "per_up"
    assert CheckConfig(dynamic_mode="follow_feed").dynamic_mode == "follow_feed"
    with pytest.raises(ValidationError):
        CheckConfig(dynamic_mode="auto")  # type: ignore[arg-type]


def test_render_config_validates_theme_colors():
    """测试卡片主题色和字体文件配置。"""
    from nonebot_plugin_bilidyn.config import RenderConfig

    assert RenderConfig().theme_color == "#D3EDFA"
    assert RenderConfig().font_file is None
    assert (
        RenderConfig(theme_color="#FB7299； #00A1D6").theme_color == "#FB7299;#00A1D6"
    )
    assert RenderConfig(font_file="custom.ttf").font_file == "custom.ttf"
    with pytest.raises(ValidationError):
        RenderConfig(theme_color="blue")


@pytest.mark.asyncio
async def test_following_login_account_itself_is_a_noop(monkeypatch):
    """测试登录账号订阅自身时不会调用关系或关注接口。"""
    from nonebot_plugin_bilidyn.infra.bili_client import BiliClient

    bili_client = BiliClient()

    async def unexpected_call(*_args, **_kwargs):
        pytest.fail("登录账号自身不应调用关系接口")

    monkeypatch.setattr(bili_client, "get_user_relation", unexpected_call)
    monkeypatch.setattr(bili_client, "follow_user", unexpected_call)

    credential = SimpleNamespace(dedeuserid="123")

    assert await bili_client.ensure_user_followed(123, credential) is False


@pytest.mark.parametrize("attribute", [2, 6])
@pytest.mark.asyncio
async def test_existing_relation_is_not_followed_again(monkeypatch, attribute: int):
    """测试已关注或互粉的目标不会重复发起关注。"""
    from nonebot_plugin_bilidyn.infra.bili_client import BiliClient

    bili_client = BiliClient()

    async def fake_relation(_uid: int, _credential):
        return {"relation": {"attribute": attribute}}

    async def unexpected_follow(*_args, **_kwargs):
        pytest.fail("已有关注关系不应重复调用关注接口")

    monkeypatch.setattr(bili_client, "get_user_relation", fake_relation)
    monkeypatch.setattr(bili_client, "follow_user", unexpected_follow)

    credential = SimpleNamespace(dedeuserid="999")

    assert await bili_client.ensure_user_followed(123, credential) is False


@pytest.mark.asyncio
async def test_qr_login_syncs_targets_before_persisting_credential(monkeypatch):
    """测试二维码新凭据先完成关注同步，再保存并启用。"""
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.application.follow_sync import FollowSyncService
    from nonebot_plugin_bilidyn.core.data_models import CredentialData

    credential_data = CredentialData(sessdata="new-session")
    notice_ref = UserRef("QQClient", "10001")
    sdk_credential = object()
    events: list[tuple[str, object]] = []

    def fake_build(data: CredentialData):
        assert data is credential_data
        events.append(("build", data))
        return sdk_credential

    async def fake_sync(credential, *, dynamic_mode: str, trigger: str):
        assert credential is sdk_credential
        assert dynamic_mode == "follow_feed"
        assert trigger == "qr_login"
        events.append(("sync", trigger))

    def fake_save(data: CredentialData, ref: UserRef):
        assert data is credential_data
        assert ref == notice_ref
        events.append(("save", data))

    service = FollowSyncService(
        SimpleNamespace(save_login_credential=fake_save),  # type: ignore[arg-type]
        SimpleNamespace(build_credential=fake_build),  # type: ignore[arg-type]
        SimpleNamespace(
            reset_login_invalid_notify_state=lambda: events.append(
                ("reset", "notify_state")
            )
        ),  # type: ignore[arg-type]
    )
    monkeypatch.setattr(service, "sync_followed_targets", fake_sync)

    await service.activate_login_credential(
        credential_data,
        dynamic_mode="follow_feed",
        notice_ref=notice_ref,
    )

    assert [name for name, _value in events] == ["build", "sync", "save", "reset"]


@pytest.mark.asyncio
async def test_per_up_route_paginates_and_applies_six_hour_cutoff(monkeypatch):
    """测试逐 UP 路线跨页、正序投递和固定追赶窗口。"""
    from nonebot_plugin_bilidyn.application import (
        dynamic_collection as dynamic_collection,
    )
    from nonebot_plugin_bilidyn.bot import polling as polling
    from nonebot_plugin_bilidyn.config import CheckConfig
    from nonebot_plugin_bilidyn.core.data_models import TargetState

    targets = [
        TargetState(uid=1, name="UP-1", last_dynamic_ts=70_000),
        TargetState(uid=2, name="UP-2", last_dynamic_ts=70_000),
    ]
    fetch_calls: list[tuple[int, str]] = []
    update_calls: list[tuple[int, int]] = []
    send_calls: list[tuple[str, str]] = []
    warnings: list[str] = []

    async def fake_fetch(uid: int, credential, *, offset: str = ""):
        assert credential == "credential"
        fetch_calls.append((uid, offset))
        if uid == 2:
            return {"items": [_dynamic_item(2, 85_000, "uid2")], "has_more": False}
        if offset == "":
            return {
                "items": [
                    _dynamic_item(1, 99_000, "newest"),
                    _dynamic_item(1, 90_000, "middle"),
                ],
                "has_more": True,
                "offset": "next",
            }
        assert offset == "next"
        return {
            "items": [
                _dynamic_item(1, 80_000, "inside-window"),
                _dynamic_item(1, 78_400, "equal-cutoff"),
            ],
            "has_more": True,
            "offset": "unused",
        }

    def fake_update(uid: int, **kwargs):
        value = kwargs["last_dynamic_ts"]
        update_calls.append((uid, value))
        next(target for target in targets if target.uid == uid).last_dynamic_ts = value

    async def fake_render(item, _target):
        return item["id_str"]

    async def fake_send(_destinations, message, **kwargs):
        send_calls.append((kwargs["target_label"], message))

    async def no_sleep(*_args, **_kwargs):
        return None

    data_manager = SimpleNamespace(
        get_all_targets=lambda: targets,
        update_target=fake_update,
        apply_target_profile=lambda *_args, **_kwargs: None,
        get_destination_refs_by_target=lambda uid: [f"destination-{uid}"],
    )
    bili_client = SimpleNamespace(get_user_dynamics_new=fake_fetch)
    auth_service = SimpleNamespace(get_credential=lambda: "credential")

    monkeypatch.setattr(
        polling,
        "get_check_config",
        lambda: CheckConfig(dynamic_mode="per_up"),
    )
    monkeypatch.setattr(polling.time, "time", lambda: 100_000)
    monkeypatch.setattr(polling, "get_data_manager", lambda: data_manager)
    monkeypatch.setattr(polling, "get_bili_client", lambda: bili_client)
    monkeypatch.setattr(polling, "get_auth_service", lambda: auth_service)
    monkeypatch.setattr(polling, "build_dynamic_push_message", fake_render)
    monkeypatch.setattr(polling, "_send_to_destinations", fake_send)
    monkeypatch.setattr(polling.logger, "warning", warnings.append)
    monkeypatch.setattr(polling.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(dynamic_collection.asyncio, "sleep", no_sleep)

    await polling.check_dynamics()

    assert fetch_calls == [(1, ""), (1, "next"), (2, "")]
    assert update_calls == [(1, 99_000), (2, 85_000)]
    assert send_calls == [
        ("UP-1(1)", "inside-window"),
        ("UP-1(1)", "middle"),
        ("UP-1(1)", "newest"),
        ("UP-2(2)", "uid2"),
    ]
    assert len(warnings) == 1
    assert "stop_reason=catchup_cutoff" in warnings[0]
    assert "discarded={1: 1}" in warnings[0]


@pytest.mark.parametrize("cursor_anomaly", [False, True])
@pytest.mark.asyncio
async def test_follow_feed_route_resets_offset_and_falls_back_safely(
    monkeypatch,
    cursor_anomaly: bool,
):
    """测试关注流过滤、游标重置和异常时逐 UP 兜底。"""
    from nonebot_plugin_bilidyn.application import (
        dynamic_collection as dynamic_collection,
    )
    from nonebot_plugin_bilidyn.bot import polling as polling
    from nonebot_plugin_bilidyn.config import CheckConfig
    from nonebot_plugin_bilidyn.core.data_models import TargetState

    targets = [TargetState(uid=1, name="UP-1", last_dynamic_ts=90)]
    if not cursor_anomaly:
        targets.append(TargetState(uid=2, name="UP-2", last_dynamic_ts=90))

    feed_offsets: list[int | None] = []
    per_up_calls: list[tuple[int, str]] = []
    send_calls: list[str] = []
    warnings: list[str] = []

    async def fake_feed(credential, *, offset=None):
        assert credential == "credential"
        feed_offsets.append(offset)
        if cursor_anomaly:
            return {
                "items": [_dynamic_item(1, 100, "aggregate-only")],
                "has_more": True,
                "offset": 10,
            }
        if offset is None:
            return {
                "items": [
                    _dynamic_item(1, 100, "uid1"),
                    _dynamic_item(999, 95, "unrelated"),
                ],
                "has_more": True,
                "offset": "123",
            }
        assert offset == 123
        return {
            "items": [
                _dynamic_item(2, 99, "uid2"),
                _dynamic_item(999, 89, "unrelated-old"),
            ],
            "has_more": True,
            "offset": "unused",
        }

    async def fake_per_up(uid: int, credential, *, offset: str = ""):
        assert cursor_anomaly
        assert credential == "credential"
        per_up_calls.append((uid, offset))
        return {"items": [_dynamic_item(uid, 101, "fallback")], "has_more": False}

    def fake_update(uid: int, **kwargs):
        value = kwargs["last_dynamic_ts"]
        next(target for target in targets if target.uid == uid).last_dynamic_ts = value

    async def fake_render(item, _target):
        return item["id_str"]

    async def fake_send(_destinations, message, **_kwargs):
        send_calls.append(message)

    async def no_sleep(*_args, **_kwargs):
        return None

    data_manager = SimpleNamespace(
        get_all_targets=lambda: targets,
        update_target=fake_update,
        apply_target_profile=lambda *_args, **_kwargs: None,
        get_destination_refs_by_target=lambda uid: [str(uid)],
    )
    bili_client = SimpleNamespace(
        get_followed_dynamic_feed=fake_feed,
        get_user_dynamics_new=fake_per_up,
    )
    auth_service = SimpleNamespace(
        get_credential=lambda: "credential",
        reset_login_invalid_notify_state=lambda: None,
    )

    monkeypatch.setattr(
        polling,
        "get_check_config",
        lambda: CheckConfig(dynamic_mode="follow_feed"),
    )
    monkeypatch.setattr(polling.time, "time", lambda: 100)
    monkeypatch.setattr(polling, "get_data_manager", lambda: data_manager)
    monkeypatch.setattr(polling, "get_bili_client", lambda: bili_client)
    monkeypatch.setattr(polling, "get_auth_service", lambda: auth_service)
    monkeypatch.setattr(polling, "build_dynamic_push_message", fake_render)
    monkeypatch.setattr(polling, "_send_to_destinations", fake_send)
    monkeypatch.setattr(polling.logger, "warning", warnings.append)
    monkeypatch.setattr(polling.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(dynamic_collection.asyncio, "sleep", no_sleep)

    await polling.check_dynamics()
    if not cursor_anomaly:
        await polling.check_dynamics()

    if cursor_anomaly:
        assert feed_offsets == [None, 10]
        assert per_up_calls == [(1, "")]
        assert send_calls == ["fallback"]
        assert any("stop_reason=repeated_offset" in message for message in warnings)
    else:
        assert feed_offsets == [None, 123, None]
        assert per_up_calls == []
        assert send_calls == ["uid1", "uid2"]
        assert warnings == []


@pytest.mark.asyncio
async def test_follow_feed_without_credential_skips_cycle(monkeypatch):
    """测试关注流缺少凭据时不会请求聚合流或逐 UP 接口。"""
    from nonebot_plugin_bilidyn.bot import polling as polling
    from nonebot_plugin_bilidyn.config import CheckConfig
    from nonebot_plugin_bilidyn.core.data_models import TargetState

    warnings: list[str] = []

    async def unexpected_call(*_args, **_kwargs):
        pytest.fail("缺少凭据时不应发起动态请求")

    data_manager = SimpleNamespace(
        get_all_targets=lambda: [TargetState(uid=1, name="UP-1", last_dynamic_ts=100)]
    )
    bili_client = SimpleNamespace()
    auth_service = SimpleNamespace(get_credential=lambda: None)

    monkeypatch.setattr(
        polling,
        "get_check_config",
        lambda: CheckConfig(dynamic_mode="follow_feed"),
    )
    monkeypatch.setattr(polling, "get_data_manager", lambda: data_manager)
    monkeypatch.setattr(polling, "get_bili_client", lambda: bili_client)
    monkeypatch.setattr(polling, "get_auth_service", lambda: auth_service)
    monkeypatch.setattr(polling, "collect_followed_dynamic_pages", unexpected_call)
    monkeypatch.setattr(polling, "_check_per_up_targets", unexpected_call)
    monkeypatch.setattr(polling.logger, "warning", warnings.append)

    await polling.check_dynamics()

    assert len(warnings) == 1
    assert "stop_reason=missing_credential" in warnings[0]
    assert "action=skip_cycle" in warnings[0]


@pytest.mark.parametrize(
    "case",
    ["reuse_and_delete", "new_follow_failure", "startup_follow_failure"],
)
@pytest.mark.asyncio
async def test_follow_feed_lifecycle_is_follow_only(monkeypatch, case: str):
    """测试首次关注、复用、失败回滚和启动关注失败边界。"""
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.application import follow_sync
    from nonebot_plugin_bilidyn.application.follow_sync import FollowSyncService
    from nonebot_plugin_bilidyn.bot import matcher
    from nonebot_plugin_bilidyn.bot.handlers import (
        subscriptions as subscription_handlers,
    )
    from nonebot_plugin_bilidyn.bot.scene import SubscriptionContext
    from nonebot_plugin_bilidyn.config import CheckConfig
    from nonebot_plugin_bilidyn.core.data_models import TargetState

    if case == "startup_follow_failure":
        targets = [
            TargetState(uid=1, name="UP-1"),
            TargetState(uid=2, name="UP-2"),
            TargetState(uid=3, name="UP-3"),
        ]
        follow_calls: list[int] = []
        warnings: list[str] = []

        async def fake_ensure(uid: int, _credential):
            follow_calls.append(uid)
            if uid == 2:
                raise RuntimeError("follow failed")

        async def no_sleep(*_args, **_kwargs):
            return None

        service = FollowSyncService(
            SimpleNamespace(get_all_targets=lambda: targets),  # type: ignore[arg-type]
            SimpleNamespace(ensure_user_followed=fake_ensure),  # type: ignore[arg-type]
            SimpleNamespace(),  # type: ignore[arg-type]
        )
        monkeypatch.setattr(follow_sync.asyncio, "sleep", no_sleep)
        monkeypatch.setattr(follow_sync.logger, "warning", warnings.append)

        result = await service.sync_followed_targets(
            "credential",
            dynamic_mode="follow_feed",
            trigger="startup",
        )

        assert result is None
        assert follow_calls == [1, 2, 3]
        assert len(warnings) == 1
        assert "uid=2" in warnings[0]
        assert "trigger=startup" in warnings[0]
        assert "action=continue_follow_feed" in warnings[0]
        assert not hasattr(follow_sync, "_follow_feed_fallback_uids")
        return

    target = TargetState(uid=1, name="UP-1")
    current_ref = [SceneRef("QQClient", SceneKind.GROUP, "group-1")]
    subscriptions: set[SceneRef] = set()
    events: list[str] = []
    group_session = SimpleNamespace()

    class FinishSignal(Exception):
        pass

    class FakeDataManager:
        def has_target_subscribers(self, _uid: int):
            return bool(subscriptions)

        def add_destination_subscription(
            self,
            ref: SceneRef,
            _target: TargetState,
        ):
            subscriptions.add(ref)
            events.append(f"save:{ref.id}")
            return True

        def remove_destination_subscription(self, ref: SceneRef, _uid: int):
            subscriptions.discard(ref)
            events.append(f"remove:{ref.id}")
            return True

    async def fake_fetch(_uid: int, *_services):
        events.append("fetch")
        return target

    async def fake_ensure(_uid: int, _credential):
        events.append("follow")
        if case == "new_follow_failure":
            raise RuntimeError("follow failed")

    async def fake_finish(message=""):
        raise FinishSignal(message)

    async def fake_resolve(
        _query: str,
        _data_manager,
        *,
        ref,
    ):
        assert ref == current_ref[0]
        return 1

    data_manager = FakeDataManager()
    bili_client = SimpleNamespace(ensure_user_followed=fake_ensure)
    auth_service = SimpleNamespace(get_credential=lambda: "credential")
    monkeypatch.setattr(
        subscription_handlers,
        "resolve_subscription_context",
        lambda *_args, **_kwargs: SubscriptionContext(
            current_ref[0],
            "当前群聊",
        ),
    )
    monkeypatch.setattr(subscription_handlers, "_fetch_target_state", fake_fetch)
    monkeypatch.setattr(
        subscription_handlers, "resolve_uid_input_or_finish", fake_resolve
    )
    monkeypatch.setattr(matcher.bili_sub_cmd, "finish", fake_finish)
    monkeypatch.setattr(matcher.bili_unsub_cmd, "finish", fake_finish)
    monkeypatch.setattr(
        subscription_handlers.logger, "exception", lambda _message: None
    )
    with pytest.raises(FinishSignal):
        await subscription_handlers.handle_sub(
            SimpleNamespace(),
            SimpleNamespace(),
            CheckConfig(dynamic_mode="follow_feed"),
            data_manager,
            bili_client,
            auth_service,
            uid=SimpleNamespace(result=1),
            session=group_session,
        )

    if case == "new_follow_failure":
        assert subscriptions == set()
        assert events == ["fetch", "follow"]
        return

    current_ref[0] = SceneRef("QQClient", SceneKind.GROUP, "group-2")
    with pytest.raises(FinishSignal):
        await subscription_handlers.handle_sub(
            SimpleNamespace(),
            SimpleNamespace(),
            CheckConfig(dynamic_mode="follow_feed"),
            data_manager,
            bili_client,
            auth_service,
            uid=SimpleNamespace(result=1),
            session=group_session,
        )

    for group_id in ("group-1", "group-2"):
        current_ref[0] = SceneRef("QQClient", SceneKind.GROUP, group_id)
        with pytest.raises(FinishSignal):
            await subscription_handlers.handle_unsub(
                SimpleNamespace(),
                SimpleNamespace(),
                data_manager,
                uid=SimpleNamespace(result="1"),
                session=group_session,
            )

    assert events == [
        "fetch",
        "follow",
        "save:group-1",
        "fetch",
        "save:group-2",
        "remove:group-1",
        "remove:group-2",
    ]
    assert subscriptions == set()
