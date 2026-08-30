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


@pytest.mark.asyncio
async def test_following_login_account_itself_is_a_noop(monkeypatch):
    """测试登录账号订阅自身时不会调用关系或关注接口。"""
    from nonebot_plugin_bilidyn.infra import bili_client

    async def unexpected_call(*_args, **_kwargs):
        pytest.fail("登录账号自身不应调用关系接口")

    monkeypatch.setattr(bili_client, "get_user_relation", unexpected_call)
    monkeypatch.setattr(bili_client, "follow_user", unexpected_call)

    credential = SimpleNamespace(dedeuserid="123")

    assert await bili_client.ensure_user_followed(123, credential) is False


@pytest.mark.asyncio
async def test_per_up_route_paginates_and_applies_six_hour_cutoff(monkeypatch):
    """测试逐 UP 路线跨页、正序投递和固定追赶窗口。"""
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.runtime import dynamic_source, scheduler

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

    async def fake_send(_group_ids, message, **kwargs):
        send_calls.append((kwargs["target_label"], message))

    async def no_sleep(*_args, **_kwargs):
        return None

    monkeypatch.setattr(scheduler.plugin_config.bili_check, "dynamic_mode", "per_up")
    monkeypatch.setattr(scheduler.time, "time", lambda: 100_000)
    monkeypatch.setattr(scheduler, "get_credential", lambda: "credential")
    monkeypatch.setattr(scheduler.data_manager, "get_all_targets", lambda: targets)
    monkeypatch.setattr(scheduler, "get_user_dynamics_new", fake_fetch)
    monkeypatch.setattr(scheduler.data_manager, "update_target", fake_update)
    monkeypatch.setattr(
        scheduler.data_manager, "apply_target_profile", lambda *_args, **_kwargs: None
    )
    monkeypatch.setattr(
        scheduler.data_manager,
        "get_group_ids_by_target",
        lambda uid: [f"group-{uid}"],
    )
    monkeypatch.setattr(scheduler, "_render_or_format", fake_render)
    monkeypatch.setattr(scheduler, "_send_to_groups", fake_send)
    monkeypatch.setattr(scheduler.logger, "warning", warnings.append)
    monkeypatch.setattr(scheduler.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(dynamic_source.asyncio, "sleep", no_sleep)

    await scheduler.check_dynamics()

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
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.runtime import dynamic_source, scheduler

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

    async def fake_send(_group_ids, message, **_kwargs):
        send_calls.append(message)

    async def no_sleep(*_args, **_kwargs):
        return None

    monkeypatch.setattr(
        scheduler.plugin_config.bili_check, "dynamic_mode", "follow_feed"
    )
    monkeypatch.setattr(scheduler.time, "time", lambda: 100)
    monkeypatch.setattr(scheduler, "get_credential", lambda: "credential")
    monkeypatch.setattr(scheduler.data_manager, "get_all_targets", lambda: targets)
    monkeypatch.setattr(scheduler, "get_followed_dynamic_feed", fake_feed)
    monkeypatch.setattr(scheduler, "get_user_dynamics_new", fake_per_up)
    monkeypatch.setattr(scheduler.data_manager, "update_target", fake_update)
    monkeypatch.setattr(
        scheduler.data_manager, "apply_target_profile", lambda *_args, **_kwargs: None
    )
    monkeypatch.setattr(
        scheduler.data_manager, "get_group_ids_by_target", lambda uid: [str(uid)]
    )
    monkeypatch.setattr(scheduler, "_render_or_format", fake_render)
    monkeypatch.setattr(scheduler, "_send_to_groups", fake_send)
    monkeypatch.setattr(scheduler.logger, "warning", warnings.append)
    monkeypatch.setattr(scheduler.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(dynamic_source.asyncio, "sleep", no_sleep)

    await scheduler.check_dynamics()
    if not cursor_anomaly:
        await scheduler.check_dynamics()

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


@pytest.mark.parametrize(
    "case",
    ["reuse_and_delete", "new_follow_failure", "startup_follow_failure"],
)
@pytest.mark.asyncio
async def test_follow_feed_lifecycle_is_follow_only(monkeypatch, case: str):
    """测试首次关注、复用、失败回滚和启动关注失败边界。"""
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.handlers import command
    from nonebot_plugin_bilidyn.runtime import scheduler

    monkeypatch.setattr(
        scheduler.plugin_config.bili_check,
        "dynamic_mode",
        "follow_feed",
    )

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

        monkeypatch.setattr(scheduler.data_manager, "get_all_targets", lambda: targets)
        monkeypatch.setattr(scheduler, "ensure_user_followed", fake_ensure)
        monkeypatch.setattr(scheduler.asyncio, "sleep", no_sleep)
        monkeypatch.setattr(scheduler.logger, "warning", warnings.append)

        result = await scheduler.sync_followed_targets_on_startup("credential")

        assert result is None
        assert follow_calls == [1, 2, 3]
        assert len(warnings) == 1
        assert "uid=2" in warnings[0]
        assert "action=continue_follow_feed" in warnings[0]
        assert not hasattr(scheduler, "_follow_feed_fallback_uids")
        return

    target = TargetState(uid=1, name="UP-1")
    current_group = ["group-1"]
    subscriptions: set[str] = set()
    events: list[str] = []

    class FinishSignal(Exception):
        pass

    class FakeDataManager:
        def get_target(self, _uid: int):
            return target if subscriptions else None

        def add_group_subscription(self, group_id: str, _target: TargetState):
            subscriptions.add(group_id)
            events.append(f"save:{group_id}")
            return True

        def remove_group_subscription(self, group_id: str, _uid: int):
            subscriptions.discard(group_id)
            events.append(f"remove:{group_id}")
            return True

    async def fake_fetch(_uid: int):
        events.append("fetch")
        return target

    async def fake_ensure(_uid: int, _credential):
        events.append("follow")
        if case == "new_follow_failure":
            raise RuntimeError("follow failed")

    async def fake_finish(message=""):
        raise FinishSignal(message)

    async def fake_resolve(_query: str, *, group_id: str | None):
        assert group_id == current_group[0]
        return 1

    monkeypatch.setattr(command, "data_manager", FakeDataManager())
    monkeypatch.setattr(
        command,
        "_bind_current_group_target",
        lambda *_args, **_kwargs: current_group[0],
    )
    monkeypatch.setattr(command, "_fetch_target_state", fake_fetch)
    monkeypatch.setattr(command, "get_credential", lambda: "credential")
    monkeypatch.setattr(command, "ensure_user_followed", fake_ensure)
    monkeypatch.setattr(command, "_resolve_uid_input_or_finish", fake_resolve)
    monkeypatch.setattr(command.bili_sub_cmd, "finish", fake_finish)
    monkeypatch.setattr(command.bili_unsub_cmd, "finish", fake_finish)
    monkeypatch.setattr(command.logger, "exception", lambda _message: None)

    with pytest.raises(FinishSignal):
        await command.handle_sub(
            SimpleNamespace(),
            SimpleNamespace(),
            uid=SimpleNamespace(result=1),
            session=SimpleNamespace(),
        )

    if case == "new_follow_failure":
        assert subscriptions == set()
        assert events == ["fetch", "follow"]
        return

    current_group[0] = "group-2"
    with pytest.raises(FinishSignal):
        await command.handle_sub(
            SimpleNamespace(),
            SimpleNamespace(),
            uid=SimpleNamespace(result=1),
            session=SimpleNamespace(),
        )

    for group_id in ("group-1", "group-2"):
        current_group[0] = group_id
        with pytest.raises(FinishSignal):
            await command.handle_unsub(
                SimpleNamespace(),
                SimpleNamespace(),
                uid=SimpleNamespace(result="1"),
                session=SimpleNamespace(),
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
