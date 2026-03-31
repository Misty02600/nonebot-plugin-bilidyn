from types import SimpleNamespace
from typing import ClassVar

import pytest
from nonebug import App


@pytest.mark.asyncio
async def test_plugin_metadata(app: App):
    """测试插件元数据加载是否正常"""
    from nonebot_plugin_bili_dynamic import __plugin_meta__

    assert __plugin_meta__.name == "B站动态订阅"
    assert __plugin_meta__.type == "application"


@pytest.mark.asyncio
async def test_help_message_falls_back_to_text(monkeypatch):
    """测试帮助图渲染失败时会回退到文本帮助。"""
    from nonebot_plugin_bili_dynamic.command import _help_message

    async def fake_render_help_card() -> bytes:
        raise RuntimeError("render failed")

    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.command.render_help_card",
        fake_render_help_card,
    )

    message = await _help_message()

    assert isinstance(message, str)
    assert "sub" in message
    assert "help" in message


def test_bili_command_supports_chinese_aliases():
    """测试子指令支持中文别名写法。"""
    from nonebot_plugin_bili_dynamic.command import bili_cmd

    command = bili_cmd.command()

    sub_result = command.parse("bili 订阅 123")
    add_result = command.parse("bili 添加 456")
    unsub_result = command.parse("bili 取消订阅 789")
    filter_result = command.parse("bili 过滤 查看 321")
    search_result = command.parse("bili 搜索 测试用户")

    assert sub_result.matched is True
    assert sub_result.query("sub.uid") == 123
    assert add_result.matched is True
    assert add_result.query("sub.uid") == 456
    assert unsub_result.matched is True
    assert unsub_result.query("unsub.uid") == 789
    assert filter_result.matched is True
    assert filter_result.query("filter.show.uid") == 321
    assert search_result.matched is True
    assert search_result.query("search.keyword") == "测试用户"


def test_bind_current_group_target_binds_runtime_target(monkeypatch):
    """测试群聊中会同步绑定当前群的推送目标。"""
    from nonebot_plugin_bili_dynamic.command import _bind_current_group_target

    bind_calls: list[tuple[str, object]] = []

    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.command._resolve_group_id",
        lambda session: "10001",
    )
    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.command.get_target",
        lambda event, bot: "target",
    )
    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.command.data_manager.bind_group_target",
        lambda group_id, target: bind_calls.append((group_id, target)),
    )

    group_id = _bind_current_group_target(
        SimpleNamespace(), SimpleNamespace(), SimpleNamespace()
    )

    assert group_id == "10001"
    assert bind_calls == [("10001", "target")]


def test_bind_current_group_target_returns_none_in_private(monkeypatch):
    """测试私聊中不会绑定群推送目标。"""
    from nonebot_plugin_bili_dynamic.command import _bind_current_group_target

    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.command._resolve_group_id",
        lambda session: None,
    )

    group_id = _bind_current_group_target(
        SimpleNamespace(), SimpleNamespace(), SimpleNamespace()
    )

    assert group_id is None


def test_load_credential_data_prefers_config(monkeypatch):
    """测试未持久化登录时会回退到插件配置。"""
    from nonebot_plugin_bili_dynamic.core.data_models import CredentialData
    from nonebot_plugin_bili_dynamic.credential import load_credential_data

    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.credential.data_manager.get_credential_data",
        lambda: CredentialData(),
    )
    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.credential.plugin_config.bili_credential",
        SimpleNamespace(
            sessdata="sess",
            bili_jct="csrf",
            buvid3="buvid3",
            dedeuserid="123",
            ac_time_value="",
        ),
    )

    credential, source = load_credential_data()

    assert credential is not None
    assert credential.sessdata == "sess"
    assert source == "config"


@pytest.mark.asyncio
async def test_wait_for_qr_login_result_times_out(monkeypatch):
    """测试二维码登录会在超时后结束并清理会话。"""
    from bilibili_api import login_v2

    from nonebot_plugin_bili_dynamic.command import _wait_for_qr_login_result

    cleared: list[str] = []

    async def fake_poll_qr_login(user_id: str):
        return login_v2.QrCodeLoginEvents.SCAN, None

    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.command.poll_qr_login",
        fake_poll_qr_login,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.command.cancel_qr_login",
        lambda user_id: cleared.append(user_id) or True,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.command._LOGIN_POLL_INTERVAL_SECONDS",
        0.0,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.command._LOGIN_TIMEOUT_SECONDS",
        0.01,
    )

    message, credential = await _wait_for_qr_login_result("20000")

    assert message == "登录失败 二维码已过期"
    assert credential is None
    assert cleared == ["20000"]


@pytest.mark.asyncio
async def test_data_manager_operations(tmp_path):
    """测试 DataManager 的群订阅增删。"""
    from nonebot_plugin_alconna.uniseg import Target

    from nonebot_plugin_bili_dynamic.core.data_models import (
        DynamicFilterType,
        FilterMode,
        TargetState,
    )
    from nonebot_plugin_bili_dynamic.infra.data_manager import DataManager

    manager = DataManager(tmp_path)
    target = TargetState(
        uid=12345, name="test_up", live_room_id=67890, last_dynamic_ts=100
    )

    assert manager.add_group_subscription("10001", target)
    assert not manager.add_group_subscription("10001", target)

    subs = manager.list_group_subscriptions("10001")
    assert len(subs) == 1
    assert subs[0][0].uid == 12345
    assert subs[0][0].name == "test_up"

    manager.bind_group_target("10001", Target.group("10001"))
    push_target = manager.get_group_target("10001")
    assert push_target is not None
    assert push_target.id == "10001"

    assert manager.set_filter_mode("10001", 12345, FilterMode.WHITE_LIST)
    assert manager.add_filter_type("10001", 12345, DynamicFilterType.VIDEO)
    assert manager.add_keyword("10001", 12345, "测试")

    saved_sub = manager.get_group_subscription("10001", 12345)
    assert saved_sub is not None
    assert saved_sub.dynamic_filter.type_filter.mode is FilterMode.WHITE_LIST
    assert DynamicFilterType.VIDEO in saved_sub.dynamic_filter.type_filter.types
    assert "测试" in saved_sub.dynamic_filter.keyword_blacklist

    assert manager.remove_filter_type("10001", 12345, DynamicFilterType.VIDEO)
    assert manager.remove_keyword("10001", 12345, "测试")

    assert manager.remove_group_subscription("10001", 12345)
    assert not manager.remove_group_subscription("10001", 12345)
    assert manager.list_group_subscriptions("10001") == []


def test_data_manager_update_target_coerces_runtime_numeric_fields(tmp_path):
    """测试运行时更新也会收敛字符串数值字段。"""
    from nonebot_plugin_bili_dynamic.core.data_models import TargetState
    from nonebot_plugin_bili_dynamic.infra.data_manager import DataManager

    manager = DataManager(tmp_path)
    manager.upsert_target(TargetState(uid=12345, name="test_up"))

    manager.update_target(
        12345,
        last_dynamic_ts="200",
        live_room_id="67890",
        is_living="true",
        live_start_ts="456",
    )

    target = manager.get_target(12345)
    assert target is not None
    assert target.last_dynamic_ts == 200
    assert target.live_room_id == 67890
    assert target.is_living is True
    assert target.live_start_ts == 456


def test_serialized_target_from_target_persists_enum_values():
    """测试持久化 Target 时会写入规范的枚举值。"""
    from nonebot_plugin_alconna.uniseg import Target
    from nonebot_plugin_alconna.uniseg.constraint import SupportAdapter, SupportScope

    from nonebot_plugin_bili_dynamic.core.data_models import SerializedTarget

    serialized = SerializedTarget.from_target(
        Target(
            "10001",
            self_id="30001",
            scope=SupportScope.qq_client,
            adapter=SupportAdapter.onebot11,
        )
    )

    assert serialized.scope == "QQClient"
    assert serialized.adapter == "OneBot V11"
    restored = serialized.to_target()
    assert restored.scope == "QQClient"
    assert restored.adapter == "OneBot V11"


def test_data_manager_delete_group_removes_group_file_and_unused_target(tmp_path):
    """测试删除群配置时会同时清理无引用的目标状态。"""
    from nonebot_plugin_bili_dynamic.core.data_models import TargetState
    from nonebot_plugin_bili_dynamic.infra.data_manager import DataManager

    manager = DataManager(tmp_path)
    manager.add_group_subscription("10001", TargetState(uid=12345, name="test_up"))

    assert manager.group_exists("10001")
    assert manager.get_target(12345) is not None

    assert manager.delete_group("10001")
    assert not manager.group_exists("10001")
    assert manager.get_target(12345) is None
    assert not manager.delete_group("10001")


@pytest.mark.asyncio
async def test_scan_stale_group_ids_uses_group_list_intersection(monkeypatch, tmp_path):
    """测试失效群扫描会按 OneBot11 当前群列表求差集。"""
    from nonebot_plugin_alconna.uniseg import Target
    from nonebot_plugin_alconna.uniseg.constraint import SupportAdapter

    from nonebot_plugin_bili_dynamic.core.data_models import TargetState
    from nonebot_plugin_bili_dynamic.group_runtime import (
        scan_stale_group_ids,
    )
    from nonebot_plugin_bili_dynamic.infra.data_manager import DataManager

    manager = DataManager(tmp_path)
    manager.add_group_subscription("10001", TargetState(uid=1, name="A"))
    manager.add_group_subscription("10002", TargetState(uid=2, name="B"))
    manager.bind_group_target(
        "10001",
        Target("10001", self_id="30001", adapter=SupportAdapter.onebot11),
    )
    manager.bind_group_target(
        "10002",
        Target("10002", self_id="30001", adapter=SupportAdapter.onebot11),
    )

    class FakeBot:
        self_id: ClassVar[str] = "30001"
        get_group_list_calls: ClassVar[int] = 0
        call_api_calls: ClassVar[list[tuple[str, dict[str, bool]]]] = []

        async def get_group_list(self):
            type(self).get_group_list_calls += 1
            return [{"group_id": 10001}]

        async def call_api(self, action: str, **params):
            type(self).call_api_calls.append((action, params))
            return [{"group_id": 10001}]

    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.group_runtime.data_manager",
        manager,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.group_runtime._iter_active_onebot11_bots",
        lambda: [FakeBot()],
    )

    report = await scan_stale_group_ids(force_refresh=True)

    assert report.available_self_ids == ["30001"]
    assert report.checkable_group_ids == ["10001", "10002"]
    assert report.checked_group_ids == ["10001", "10002"]
    assert report.stale_group_ids == ["10002"]
    assert report.skipped_group_ids == []
    assert FakeBot.get_group_list_calls == 0
    assert FakeBot.call_api_calls == [("get_group_list", {"no_cache": True})]


@pytest.mark.asyncio
async def test_scan_stale_group_ids_skips_groups_without_active_bot(
    monkeypatch, tmp_path
):
    """测试当前没有对应在线 Bot 时群配置只会被跳过，不会误删。"""
    from nonebot_plugin_alconna.uniseg import Target
    from nonebot_plugin_alconna.uniseg.constraint import SupportAdapter

    from nonebot_plugin_bili_dynamic.core.data_models import TargetState
    from nonebot_plugin_bili_dynamic.group_runtime import scan_stale_group_ids
    from nonebot_plugin_bili_dynamic.infra.data_manager import DataManager

    manager = DataManager(tmp_path)
    manager.add_group_subscription("10001", TargetState(uid=1, name="A"))
    manager.bind_group_target(
        "10001",
        Target("10001", self_id="30001", adapter=SupportAdapter.onebot11),
    )

    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.group_runtime.data_manager",
        manager,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.group_runtime._iter_active_onebot11_bots",
        lambda: [],
    )

    report = await scan_stale_group_ids(force_refresh=True)

    assert report.available_self_ids == []
    assert report.checkable_group_ids == ["10001"]
    assert report.checked_group_ids == []
    assert report.stale_group_ids == []
    assert report.skipped_group_ids == ["10001"]


@pytest.mark.asyncio
async def test_split_sendable_and_stale_group_ids_reuses_prefetched_mapping(
    monkeypatch, tmp_path
):
    """测试已预取的群列表会在本轮内直接复用。"""
    from nonebot_plugin_alconna.uniseg import Target
    from nonebot_plugin_alconna.uniseg.constraint import SupportAdapter

    from nonebot_plugin_bili_dynamic.core.data_models import TargetState
    from nonebot_plugin_bili_dynamic.group_runtime import (
        split_sendable_and_stale_group_ids,
    )
    from nonebot_plugin_bili_dynamic.infra.data_manager import DataManager

    manager = DataManager(tmp_path)
    manager.add_group_subscription("10001", TargetState(uid=1, name="A"))
    manager.add_group_subscription("10002", TargetState(uid=2, name="B"))
    manager.bind_group_target(
        "10001",
        Target("10001", self_id="30001", adapter=SupportAdapter.onebot11),
    )
    manager.bind_group_target(
        "10002",
        Target("10002", self_id="30001", adapter=SupportAdapter.onebot11),
    )

    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.group_runtime.data_manager",
        manager,
    )

    async def fail_if_called(**_kwargs):
        raise AssertionError("should reuse prefetched mapping")

    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.group_runtime.get_accessible_group_ids_by_self_id",
        fail_if_called,
    )

    sendable, stale = await split_sendable_and_stale_group_ids(
        ["10001", "10002"],
        accessible_group_ids_by_self_id={"30001": {"10001"}},
    )

    assert sendable == ["10001"]
    assert stale == ["10002"]


def test_cleanup_stale_groups_removes_configs_and_unused_targets(monkeypatch, tmp_path):
    """测试清理失效群会删除群文件和无引用目标状态。"""
    from nonebot_plugin_bili_dynamic.core.data_models import TargetState
    from nonebot_plugin_bili_dynamic.group_runtime import cleanup_stale_groups
    from nonebot_plugin_bili_dynamic.infra.data_manager import DataManager

    manager = DataManager(tmp_path)
    manager.add_group_subscription("10001", TargetState(uid=1, name="A"))
    manager.add_group_subscription("10001", TargetState(uid=2, name="B"))
    manager.add_group_subscription("10002", TargetState(uid=2, name="B"))

    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.group_runtime.data_manager",
        manager,
    )

    removed_groups, removed_subscriptions = cleanup_stale_groups(["10001"])

    assert removed_groups == 1
    assert removed_subscriptions == 2
    assert not manager.group_exists("10001")
    assert manager.get_target(1) is None
    assert manager.get_target(2) is not None


@pytest.mark.asyncio
async def test_check_dynamics_prefetches_group_list_once_per_run(monkeypatch):
    """测试动态轮询每轮只预取一次群列表。"""
    from nonebot_plugin_bili_dynamic.core.data_models import FilterMode, TargetState
    from nonebot_plugin_bili_dynamic.scheduler import check_dynamics

    target = TargetState(uid=1, name="测试UP", last_dynamic_ts=0)
    subscription = SimpleNamespace(
        dynamic_filter=SimpleNamespace(
            type_filter=SimpleNamespace(mode=FilterMode.BLACK_LIST, types=set()),
            keyword_blacklist=[],
        ),
        at_all_types=set(),
    )
    fetch_calls = 0
    send_calls: list[tuple[list[str], dict[str, set[str]] | None]] = []

    class FakeUser:
        def __init__(self, uid: int, credential):
            assert uid == 1
            assert credential == "credential"

        async def get_dynamics_new(self, offset: str = ""):
            assert offset == ""
            return {
                "items": [
                    {
                        "type": "DYNAMIC_TYPE_WORD",
                        "id_str": "111",
                        "modules": {
                            "module_author": {
                                "mid": 1,
                                "name": "测试UP",
                                "pub_ts": 1,
                            },
                            "module_dynamic": {
                                "desc": {"text": "第一条动态"},
                            },
                        },
                    }
                ]
            }

    async def fake_get_accessible_group_ids_by_self_id(**_kwargs):
        nonlocal fetch_calls
        fetch_calls += 1
        return {"30001": {"10001", "10002"}}

    async def fake_send_to_groups(group_ids, message, **kwargs):
        assert message == "rendered"
        send_calls.append((list(group_ids), kwargs.get("accessible_group_ids_by_self_id")))

    async def fake_render_or_format(*_args, **_kwargs):
        return "rendered"

    async def fake_sleep(*_args, **_kwargs):
        return None

    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.scheduler.get_credential",
        lambda: "credential",
    )
    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.scheduler.data_manager.get_all_targets",
        lambda: [target],
    )
    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.scheduler.bili_user.User",
        FakeUser,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.scheduler.data_manager.update_target",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.scheduler.data_manager.apply_target_profile",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.scheduler.data_manager.get_group_ids_by_target",
        lambda uid: ["10001", "10002"] if uid == 1 else [],
    )
    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.scheduler.data_manager.get_group_subscription",
        lambda _group_id, _uid: subscription,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.scheduler._render_or_format",
        fake_render_or_format,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.scheduler.get_accessible_group_ids_by_self_id",
        fake_get_accessible_group_ids_by_self_id,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.scheduler._send_to_groups",
        fake_send_to_groups,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.scheduler.asyncio.sleep",
        fake_sleep,
    )

    await check_dynamics()

    assert fetch_calls == 1
    assert send_calls == [
        (["10001"], {"30001": {"10001", "10002"}}),
        (["10002"], {"30001": {"10001", "10002"}}),
    ]


def test_extract_profile_from_user_info():
    """测试从用户详情中提取原插件风格的资料字段。"""
    from nonebot_plugin_bili_dynamic.profile import (
        extract_profile_from_user_info,
        format_profile_summary,
    )

    info = {
        "name": "测试UP",
        "face": "https://example.com/face.jpg",
        "pendant": {"name": "周年挂件", "image": "https://example.com/pendant.png"},
        "official": {"title": "个人认证"},
        "vip": {"nickname_color": "#fb7299", "label": {"text": "年度大会员"}},
        "decorate": {
            "name": "粉丝套装",
            "card_url": "https://example.com/card.png",
            "type": 3,
            "fan": {"number": 42, "num_str": "NO.42", "color": 65450},
        },
        "nameplate": {"name": "百舰", "image": "https://example.com/nameplate.png"},
        "fans_medal": {"medal": {"medal_name": "猫芒", "level": 7}},
    }

    profile = extract_profile_from_user_info(info)
    target = profile.to_target_state(
        uid=1, fallback_name="测试UP", live_room_id=None, last_dynamic_ts=0
    )

    assert profile.pendant_name == "周年挂件"
    assert profile.vip_label == "年度大会员"
    assert profile.decorate_name == "粉丝套装"
    assert profile.decorate_type == 3
    assert profile.decorate_fan_text == "NO.42"
    assert profile.decorate_fan_color == "65450"
    assert profile.fans_medal_name == "猫芒"
    assert "挂件:周年挂件" in format_profile_summary(target)
    assert "装扮:粉丝套装 #NO.42" in format_profile_summary(target)
    assert "粉丝牌:猫芒 Lv.7" in format_profile_summary(target)


@pytest.mark.asyncio
async def test_fetch_latest_dynamic_messages(monkeypatch):
    """测试主动获取最新动态（渲染失败时回退到文本）。"""
    from nonebot_plugin_bili_dynamic.command import _fetch_latest_dynamic_messages

    class FakeUser:
        def __init__(self, uid: int, credential):
            assert uid == 10001
            assert credential == "credential"

        async def get_dynamics_new(self, offset: str = ""):
            assert offset == ""
            return {
                "items": [
                    {
                        "type": "DYNAMIC_TYPE_WORD",
                        "id_str": "111",
                        "modules": {
                            "module_author": {
                                "name": "测试UP",
                                "pub_time": "2026-03-13 18:00:00",
                            },
                            "module_dynamic": {
                                "desc": {"text": "第一条动态"},
                            },
                        },
                    },
                    {
                        "type": "DYNAMIC_TYPE_AV",
                        "id_str": "222",
                        "modules": {
                            "module_author": {
                                "name": "测试UP",
                                "pub_time": "2026-03-13 17:00:00",
                            },
                            "module_dynamic": {
                                "desc": {"text": "第二条动态"},
                                "major": {
                                    "type": "MAJOR_TYPE_ARCHIVE",
                                    "archive": {"title": "测试视频"},
                                },
                            },
                        },
                    },
                ]
            }

    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.command.get_credential", lambda: "credential"
    )
    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.command.bili_user.User", FakeUser
    )
    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.command.data_manager.get_target",
        lambda uid: None,
    )

    async def fake_render(*_args, **_kwargs):
        raise RuntimeError("render unavailable in test")

    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.command.render_dynamic_card", fake_render
    )

    messages = await _fetch_latest_dynamic_messages(10001, 3)

    assert len(messages) == 2
    text0 = str(messages[0])
    text1 = str(messages[1])
    assert "测试UP" in text0
    assert "111" in text0
    assert "测试UP" in text1
    assert "测试视频" in text1


@pytest.mark.asyncio
async def test_wait_for_qr_login_result_success(monkeypatch):
    """测试二维码登录轮询在成功时返回凭据。"""
    from bilibili_api import login_v2

    from nonebot_plugin_bili_dynamic.command import _wait_for_qr_login_result
    from nonebot_plugin_bili_dynamic.core.data_models import CredentialData

    credential = CredentialData(sessdata="sess")
    states = iter(
        [
            (login_v2.QrCodeLoginEvents.SCAN, None),
            (login_v2.QrCodeLoginEvents.CONF, None),
            (login_v2.QrCodeLoginEvents.DONE, credential),
        ]
    )
    sleep_calls: list[float] = []

    async def fake_poll_qr_login(user_id: str):
        assert user_id == "20000"
        return next(states)

    async def fake_sleep(seconds: float) -> None:
        sleep_calls.append(seconds)

    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.command.poll_qr_login",
        fake_poll_qr_login,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.command.asyncio.sleep", fake_sleep
    )

    message, result = await _wait_for_qr_login_result("20000")

    assert message == "登录成功!"
    assert result == credential
    assert sleep_calls == [3.0, 3.0]


@pytest.mark.asyncio
async def test_wait_for_qr_login_result_timeout(monkeypatch):
    """测试二维码登录轮询在超时时返回提示。"""
    from bilibili_api import login_v2

    from nonebot_plugin_bili_dynamic.command import _wait_for_qr_login_result

    states = iter(
        [
            (login_v2.QrCodeLoginEvents.SCAN, None),
            (login_v2.QrCodeLoginEvents.TIMEOUT, None),
        ]
    )
    sleep_calls: list[float] = []

    async def fake_poll_qr_login(user_id: str):
        assert user_id == "20000"
        return next(states)

    async def fake_sleep(seconds: float) -> None:
        sleep_calls.append(seconds)

    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.command.poll_qr_login",
        fake_poll_qr_login,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.command.asyncio.sleep", fake_sleep
    )

    message, result = await _wait_for_qr_login_result("20000")

    assert message == "登录失败 二维码已过期"
    assert result is None
    assert sleep_calls == [3.0]
