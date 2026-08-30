from types import SimpleNamespace
from typing import ClassVar

import pytest
from nonebug import App


@pytest.mark.asyncio
async def test_plugin_metadata(app: App):
    """测试插件元数据加载是否正常"""
    from nonebot_plugin_bilidyn import __plugin_meta__

    assert __plugin_meta__.name == "B站动态订阅"
    assert __plugin_meta__.type == "application"


@pytest.mark.asyncio
async def test_help_message_returns_text():
    """测试帮助命令直接返回文本帮助。"""
    from nonebot_plugin_bilidyn import USAGE_TEXT
    from nonebot_plugin_bilidyn.handlers.command import _help_message

    message = await _help_message()

    assert isinstance(message, str)
    assert message == USAGE_TEXT


@pytest.mark.asyncio
async def test_group_admin_or_superuser_requires_group(monkeypatch):
    """测试组合权限即使是超管，也必须在群聊里才允许 sub/unsub。"""
    from nonebot_plugin_bilidyn.handlers.command import _group_admin_or_superuser

    async def fake_group(_bot, _event):
        return False

    async def fake_superuser(_bot, _event):
        return True

    async def fake_admin_permission(_bot, _event):
        return True

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.handlers.command.GROUP",
        fake_group,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.handlers.command.SUPERUSER",
        fake_superuser,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.handlers.command.ADMIN",
        lambda: fake_admin_permission,
    )

    allowed = await _group_admin_or_superuser(
        SimpleNamespace(),
        SimpleNamespace(),
        SimpleNamespace(),
    )

    assert allowed is False


@pytest.mark.asyncio
async def test_group_admin_or_superuser_allows_group_admin(monkeypatch):
    """测试组合权限允许群管理员通过。"""
    from nonebot_plugin_bilidyn.handlers.command import _group_admin_or_superuser

    async def fake_group(_bot, _event):
        return True

    async def fake_superuser(_bot, _event):
        return False

    async def fake_admin_permission(_bot, _event):
        return True

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.handlers.command.GROUP",
        fake_group,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.handlers.command.SUPERUSER",
        fake_superuser,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.handlers.command.ADMIN",
        lambda: fake_admin_permission,
    )

    allowed = await _group_admin_or_superuser(
        SimpleNamespace(),
        SimpleNamespace(),
        SimpleNamespace(),
    )

    assert allowed is True


def test_bili_command_supports_remaining_aliases():
    """测试保留的命令别名可用，help 不再保留别名。"""
    from nonebot_plugin_bilidyn.handlers.command import bili_cmd

    command = bili_cmd.command()

    add_result = command.parse("bili add 456")
    unsub_result = command.parse("bili del 789")
    new_result = command.parse("bili new 测试UP 2")
    help_result = command.parse("bili help")
    h_result = command.parse("bili h")
    menu_result = command.parse("bili menu")
    filter_result = command.parse("bili filter show 321")
    atall_result = command.parse("bili aa 321 add 直播")

    assert add_result.matched is True
    assert add_result.query("sub.uid") == 456
    assert unsub_result.matched is True
    assert unsub_result.query("unsub.uid") == "789"
    assert new_result.matched is True
    assert new_result.query("new.uid") == "测试UP"
    assert new_result.query("new.count") == 2
    assert help_result.matched is True
    assert h_result.matched is False
    assert menu_result.matched is False
    assert filter_result.matched is False
    assert atall_result.matched is False


def test_resolve_group_target_matches_current_group_only(monkeypatch, tmp_path):
    """测试名称匹配只在当前群订阅中进行，不回退到其他群。"""
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.handlers.command import resolve_group_target
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager

    manager = DataManager(tmp_path)
    manager.add_group_subscription("10001", TargetState(uid=1, name="测试UP"))
    manager.add_group_subscription("10002", TargetState(uid=2, name="隔壁主播"))

    monkeypatch.setattr("nonebot_plugin_bilidyn.handlers.command.data_manager", manager)

    matched = resolve_group_target("测试UP", "10001")
    missing = resolve_group_target("隔壁主播", "10001")

    assert matched.uid == 1
    assert missing.uid is None
    assert missing.error is not None
    assert "当前群订阅中未找到" in missing.error


def test_resolve_group_target_returns_candidates_for_ambiguous_names(
    monkeypatch, tmp_path
):
    """测试多个接近候选时会返回列表而不是直接自动选中。"""
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.handlers.command import resolve_group_target
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager

    manager = DataManager(tmp_path)
    manager.add_group_subscription("10001", TargetState(uid=1, name="测试UP"))
    manager.add_group_subscription("10001", TargetState(uid=2, name="测试UP备份"))

    monkeypatch.setattr("nonebot_plugin_bilidyn.handlers.command.data_manager", manager)

    result = resolve_group_target("测试UP", "10001")

    assert result.uid == 1

    ambiguous = resolve_group_target("测试", "10001")

    assert ambiguous.uid is None
    assert len(ambiguous.candidates) >= 2
    assert {candidate.uid for candidate in ambiguous.candidates[:2]} == {1, 2}


def test_bind_current_group_target_binds_runtime_target(monkeypatch):
    """测试群聊中会同步绑定当前群的推送目标。"""
    from nonebot_plugin_bilidyn.handlers.command import _bind_current_group_target

    bind_calls: list[tuple[str, object]] = []

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.handlers.command._resolve_group_id",
        lambda session: "10001",
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.handlers.command.get_target",
        lambda event, bot: "target",
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.handlers.command.data_manager.bind_group_target",
        lambda group_id, target: bind_calls.append((group_id, target)),
    )

    group_id = _bind_current_group_target(
        SimpleNamespace(), SimpleNamespace(), SimpleNamespace()
    )

    assert group_id == "10001"
    assert bind_calls == [("10001", "target")]


def test_bind_current_group_target_returns_none_in_private(monkeypatch):
    """测试私聊中不会绑定群推送目标。"""
    from nonebot_plugin_bilidyn.handlers.command import _bind_current_group_target

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.handlers.command._resolve_group_id",
        lambda session: None,
    )

    group_id = _bind_current_group_target(
        SimpleNamespace(), SimpleNamespace(), SimpleNamespace()
    )

    assert group_id is None


def test_load_credential_data_returns_none_without_stored_login(monkeypatch):
    """测试未持久化登录时不会再从插件配置回退。"""
    from nonebot_plugin_bilidyn.core.data_models import CredentialData
    from nonebot_plugin_bilidyn.infra.auth import load_credential_data

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.infra.auth.data_manager.get_credential_data",
        lambda: CredentialData(),
    )

    credential, source = load_credential_data()

    assert credential is None
    assert source == "none"


@pytest.mark.asyncio
async def test_ensure_credential_valid_warns_without_stored_login(monkeypatch):
    """测试未登录是可恢复状态，不会记录 error。"""
    from nonebot_plugin_bilidyn.infra.auth import ensure_credential_valid

    warnings: list[str] = []
    errors: list[str] = []

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.infra.auth.load_credential_data",
        lambda: (None, "none"),
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.infra.auth.logger.warning",
        lambda message: warnings.append(message),
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.infra.auth.logger.error",
        lambda message: errors.append(message),
    )

    result = await ensure_credential_valid()

    assert result is None
    assert errors == []
    assert warnings == ["未找到可用的 B 站凭据，如未登录，请超管执行 bili login"]


def test_get_login_notice_superuser_uses_sorted_first(monkeypatch):
    """测试登录失效提醒只会选用排序后的首个超管。"""
    from nonebot_plugin_bilidyn.infra.auth import get_login_notice_superuser

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.infra.auth.get_superusers",
        lambda: frozenset({"30002", "30001"}),
    )

    assert get_login_notice_superuser() == "30001"


@pytest.mark.asyncio
async def test_notify_login_invalid_once_only_notifies_first_superuser(monkeypatch):
    """测试同一轮登录失效只私聊首个超管一次。"""
    from nonebot_plugin_bilidyn.infra.auth import (
        notify_login_invalid_once,
        reset_login_invalid_notify_state,
    )

    calls: list[tuple[str, dict[str, int | str]]] = []

    class FakeBot:
        async def call_api(self, action: str, **params):
            calls.append((action, params))
            return {"message_id": 1}

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.infra.auth.get_superusers",
        lambda: frozenset({"30002", "30001"}),
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.infra.auth._iter_active_onebot11_bots",
        lambda: [FakeBot()],
    )

    reset_login_invalid_notify_state()
    try:
        first = await notify_login_invalid_once("登录失效")
        second = await notify_login_invalid_once("登录失效")
    finally:
        reset_login_invalid_notify_state()

    assert first is True
    assert second is False
    assert calls == [("send_private_msg", {"user_id": 30001, "message": "登录失效"})]


@pytest.mark.asyncio
async def test_ensure_credential_valid_notifies_when_refresh_unavailable(monkeypatch):
    """测试启动校验发现凭据失效且不可刷新时会触发提醒。"""
    from nonebot_plugin_bilidyn.core.data_models import CredentialData
    from nonebot_plugin_bilidyn.infra.auth import ensure_credential_valid

    notifications: list[str] = []
    warnings: list[str] = []
    errors: list[str] = []

    class FakeCredential:
        async def check_valid(self) -> bool:
            return False

        async def check_refresh(self) -> bool:
            return False

    async def fake_notify(message: str = "") -> bool:
        notifications.append(message)
        return True

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.infra.auth.load_credential_data",
        lambda: (CredentialData(sessdata="sess"), "stored"),
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.infra.auth.build_credential",
        lambda _data: FakeCredential(),
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.infra.auth.notify_login_invalid_once",
        fake_notify,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.infra.auth.logger.warning",
        lambda message: warnings.append(message),
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.infra.auth.logger.error",
        lambda message: errors.append(message),
    )

    result = await ensure_credential_valid()

    assert result is None
    assert len(notifications) == 1
    assert errors == []
    assert warnings == ["B 站凭据已失效，且当前无法自动刷新，请重新登录"]


@pytest.mark.asyncio
async def test_wait_for_qr_login_result_times_out(monkeypatch):
    """测试二维码登录会在超时后结束并清理会话。"""
    from bilibili_api import login_v2

    from nonebot_plugin_bilidyn.handlers.command import _wait_for_qr_login_result

    cleared: list[str] = []

    async def fake_poll_qr_login(user_id: str):
        return login_v2.QrCodeLoginEvents.SCAN, None

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.handlers.command.poll_qr_login",
        fake_poll_qr_login,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.handlers.command.cancel_qr_login",
        lambda user_id: cleared.append(user_id) or True,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.handlers.command._LOGIN_POLL_INTERVAL_SECONDS",
        0.0,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.handlers.command._LOGIN_TIMEOUT_SECONDS",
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

    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager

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

    saved_sub = manager.get_group_subscription("10001", 12345)
    assert saved_sub is not None
    assert saved_sub.uid == 12345

    assert manager.remove_group_subscription("10001", 12345)
    assert not manager.remove_group_subscription("10001", 12345)
    assert manager.list_group_subscriptions("10001") == []


def test_data_manager_update_target_coerces_runtime_numeric_fields(tmp_path):
    """测试运行时更新也会收敛字符串数值字段。"""
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager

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

    from nonebot_plugin_bilidyn.core.data_models import SerializedTarget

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
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager

    manager = DataManager(tmp_path)
    manager.add_group_subscription("10001", TargetState(uid=12345, name="test_up"))

    assert manager.group_exists("10001")
    assert manager.get_target(12345) is not None

    assert manager.delete_group("10001")
    assert not manager.group_exists("10001")
    assert manager.get_target(12345) is None
    assert not manager.delete_group("10001")


@pytest.mark.asyncio
async def test_scan_stale_group_ids_uses_group_scene_intersection(
    monkeypatch, tmp_path
):
    """测试失效群扫描会按当前可访问的群场景求差集。"""
    from nonebot_plugin_alconna.uniseg import Target
    from nonebot_plugin_alconna.uniseg.constraint import SupportAdapter
    from nonebot_plugin_uninfo import Scene, SceneType

    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager
    from nonebot_plugin_bilidyn.runtime.group_runtime import (
        scan_stale_group_ids,
    )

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
        adapter: ClassVar[SimpleNamespace] = SimpleNamespace(
            get_name=lambda: "OneBot V11"
        )

    class FakeFetcher:
        clean_calls: ClassVar[int] = 0
        query_scenes_calls: ClassVar[
            list[tuple[str, SceneType | None, str | None]]
        ] = []
        query_scene_calls: ClassVar[list[str]] = []

        def clean(self):
            type(self).clean_calls += 1

        async def query_scenes(
            self, bot, scene_type: SceneType | None = None, *, parent_scene_id=None
        ):
            type(self).query_scenes_calls.append(
                (bot.self_id, scene_type, parent_scene_id)
            )
            yield Scene(id="10001", type=SceneType.GROUP, name="群 10001")

        async def query_scene(
            self, bot, scene_type: SceneType, scene_id: str, *, parent_scene_id=None
        ):
            type(self).query_scene_calls.append(scene_id)
            raise AssertionError("should reuse batch scene mapping")

    fake_interface = SimpleNamespace(fetcher=FakeFetcher())

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.group_runtime.data_manager",
        manager,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.group_runtime._iter_active_bots",
        lambda: [FakeBot()],
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.group_runtime.get_interface",
        lambda bot: fake_interface,
    )

    report = await scan_stale_group_ids(force_refresh=True)

    assert report.available_self_ids == ["30001"]
    assert report.checkable_group_ids == ["10001", "10002"]
    assert report.checked_group_ids == ["10001", "10002"]
    assert report.stale_group_ids == ["10002"]
    assert report.skipped_group_ids == []
    assert FakeFetcher.clean_calls == 1
    assert FakeFetcher.query_scenes_calls == [("30001", SceneType.GROUP, None)]
    assert FakeFetcher.query_scene_calls == []


@pytest.mark.asyncio
async def test_scan_stale_group_ids_falls_back_to_query_scene(monkeypatch, tmp_path):
    """测试批量群场景查询不可用时，会按单群回退检查。"""
    from nonebot_plugin_alconna.uniseg import Target
    from nonebot_plugin_alconna.uniseg.constraint import SupportAdapter
    from nonebot_plugin_uninfo import Scene, SceneType

    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager
    from nonebot_plugin_bilidyn.runtime.group_runtime import (
        scan_stale_group_ids,
    )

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
        adapter: ClassVar[SimpleNamespace] = SimpleNamespace(
            get_name=lambda: "OneBot V11"
        )

    class FakeFetcher:
        query_scenes_calls: ClassVar[int] = 0
        query_scene_calls: ClassVar[list[str]] = []

        def clean(self):
            return None

        async def query_scenes(
            self, bot, scene_type: SceneType | None = None, *, parent_scene_id=None
        ):
            type(self).query_scenes_calls += 1
            if False:
                yield Scene(id="0", type=SceneType.GROUP, name="unused")
            raise NotImplementedError

        async def query_scene(
            self, bot, scene_type: SceneType, scene_id: str, *, parent_scene_id=None
        ):
            type(self).query_scene_calls.append(scene_id)
            if scene_id == "10001":
                return Scene(id="10001", type=SceneType.GROUP, name="群 10001")
            return None

    fake_interface = SimpleNamespace(fetcher=FakeFetcher())

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.group_runtime.data_manager",
        manager,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.group_runtime._iter_active_bots",
        lambda: [FakeBot()],
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.group_runtime.get_interface",
        lambda bot: fake_interface,
    )

    report = await scan_stale_group_ids(force_refresh=True)

    assert report.available_self_ids == ["30001"]
    assert report.checkable_group_ids == ["10001", "10002"]
    assert report.checked_group_ids == ["10001", "10002"]
    assert report.stale_group_ids == ["10002"]
    assert report.skipped_group_ids == []
    assert FakeFetcher.query_scenes_calls == 1
    assert FakeFetcher.query_scene_calls == ["10001", "10002"]


@pytest.mark.asyncio
async def test_scan_stale_group_ids_skips_groups_without_active_bot(
    monkeypatch, tmp_path
):
    """测试当前没有对应在线 Bot 时群配置只会被跳过，不会误删。"""
    from nonebot_plugin_alconna.uniseg import Target
    from nonebot_plugin_alconna.uniseg.constraint import SupportAdapter

    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager
    from nonebot_plugin_bilidyn.runtime.group_runtime import scan_stale_group_ids

    manager = DataManager(tmp_path)
    manager.add_group_subscription("10001", TargetState(uid=1, name="A"))
    manager.bind_group_target(
        "10001",
        Target("10001", self_id="30001", adapter=SupportAdapter.onebot11),
    )

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.group_runtime.data_manager",
        manager,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.group_runtime._iter_active_bots",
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

    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager
    from nonebot_plugin_bilidyn.runtime.group_runtime import (
        split_sendable_and_stale_group_ids,
    )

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
        "nonebot_plugin_bilidyn.runtime.group_runtime.data_manager",
        manager,
    )

    async def fail_if_called(**_kwargs):
        raise AssertionError("should reuse prefetched mapping")

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.group_runtime.get_accessible_group_ids_by_self_id",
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
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager
    from nonebot_plugin_bilidyn.runtime.group_runtime import cleanup_stale_groups

    manager = DataManager(tmp_path)
    manager.add_group_subscription("10001", TargetState(uid=1, name="A"))
    manager.add_group_subscription("10001", TargetState(uid=2, name="B"))
    manager.add_group_subscription("10002", TargetState(uid=2, name="B"))

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.group_runtime.data_manager",
        manager,
    )

    removed_groups, removed_subscriptions = cleanup_stale_groups(["10001"])

    assert removed_groups == 1
    assert removed_subscriptions == 2
    assert not manager.group_exists("10001")
    assert manager.get_target(1) is None
    assert manager.get_target(2) is not None


@pytest.mark.asyncio
async def test_send_to_groups_warns_on_action_failed(monkeypatch):
    """测试发送遇到 ActionFailed 时会记录 warning 而不是异常日志。"""
    from nonebot.adapters.onebot.v11.exception import ActionFailed
    from nonebot_plugin_alconna.uniseg import UniMessage

    from nonebot_plugin_bilidyn.runtime.scheduler import _send_to_groups

    warnings: list[str] = []
    exceptions: list[str] = []

    async def fake_send(*_args, **_kwargs):
        raise ActionFailed(
            status="failed",
            retcode=1200,
            message="GROUP_NOT_FOUND",
            wording="group missing",
        )

    async def fake_sleep(*_args, **_kwargs):
        return None

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.data_manager.get_group_target",
        lambda group_id: SimpleNamespace(id=group_id),
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.UniMessage.send",
        fake_send,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.logger.warning",
        lambda message: warnings.append(message),
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.logger.exception",
        lambda message: exceptions.append(message),
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.asyncio.sleep",
        fake_sleep,
    )

    await _send_to_groups(
        ["10001"],
        UniMessage("hello"),
        target_label="测试UP(1)",
    )

    assert exceptions == []
    assert len(warnings) == 1
    assert "群 10001 推送失败" in warnings[0]
    assert "target=测试UP(1)" in warnings[0]
    assert "kind=text" in warnings[0]
    assert "GROUP_NOT_FOUND" in warnings[0]


@pytest.mark.asyncio
async def test_check_dynamics_sends_directly_by_config(monkeypatch):
    """测试动态轮询按配置直接发送，不再预取群列表。"""
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.runtime.scheduler import check_dynamics

    target = TargetState(uid=1, name="测试UP", last_dynamic_ts=1)
    send_calls: list[tuple[list[str], str | None]] = []

    async def fake_get_user_dynamics_new(uid: int, credential, *, offset: str = ""):
        assert uid == 1
        assert credential == "credential"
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
                            "pub_ts": 2,
                        },
                        "module_dynamic": {
                            "desc": {"text": "第一条动态"},
                        },
                    },
                }
            ]
        }

    async def fake_send_to_groups(group_ids, message, **kwargs):
        assert message == "rendered"
        send_calls.append((list(group_ids), kwargs.get("target_label")))

    async def fake_render_or_format(*_args, **_kwargs):
        return "rendered"

    async def fake_sleep(*_args, **_kwargs):
        return None

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.get_credential",
        lambda: "credential",
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.time.time",
        lambda: 2,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.data_manager.get_all_targets",
        lambda: [target],
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.get_user_dynamics_new",
        fake_get_user_dynamics_new,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.data_manager.update_target",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.data_manager.apply_target_profile",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.data_manager.get_group_ids_by_target",
        lambda uid: ["10001", "10002"] if uid == 1 else [],
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler._render_or_format",
        fake_render_or_format,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler._send_to_groups",
        fake_send_to_groups,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.asyncio.sleep",
        fake_sleep,
    )

    await check_dynamics()

    assert send_calls == [(["10001", "10002"], "测试UP(1)")]


@pytest.mark.parametrize(
    "dynamic_type",
    ["DYNAMIC_TYPE_LIVE", "DYNAMIC_TYPE_LIVE_RCMD"],
)
@pytest.mark.asyncio
async def test_check_dynamics_filters_live_dynamics_and_advances_baseline(
    monkeypatch,
    dynamic_type: str,
):
    """测试直播类动态只推进基线，不与独立直播通知重复发送。"""
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.runtime.scheduler import check_dynamics

    target = TargetState(uid=1, name="测试UP", last_dynamic_ts=1)
    update_calls: list[tuple[int, int]] = []

    async def fake_get_user_dynamics_new(uid: int, credential, *, offset: str = ""):
        assert uid == 1
        assert credential == "credential"
        assert offset == ""
        return {
            "items": [
                {
                    "type": dynamic_type,
                    "id_str": "111",
                    "modules": {
                        "module_author": {
                            "mid": 1,
                            "name": "测试UP",
                            "pub_ts": 2,
                        },
                        "module_dynamic": {},
                    },
                }
            ]
        }

    def fake_update_target(uid: int, **kwargs):
        update_calls.append((uid, kwargs["last_dynamic_ts"]))

    async def fail_render(*_args, **_kwargs):
        pytest.fail("直播类动态不应进入渲染")

    async def fail_send(*_args, **_kwargs):
        pytest.fail("直播类动态不应发送")

    async def fake_sleep(*_args, **_kwargs):
        return None

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.get_credential",
        lambda: "credential",
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.time.time",
        lambda: 2,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.data_manager.get_all_targets",
        lambda: [target],
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.get_user_dynamics_new",
        fake_get_user_dynamics_new,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.data_manager.update_target",
        fake_update_target,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.data_manager.apply_target_profile",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.data_manager.get_group_ids_by_target",
        lambda _uid: pytest.fail("没有可推送动态时不应查询群列表"),
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler._render_or_format",
        fail_render,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler._send_to_groups",
        fail_send,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.asyncio.sleep",
        fake_sleep,
    )

    await check_dynamics()

    assert update_calls == [(1, 2)]


@pytest.mark.asyncio
async def test_refresh_live_room_ids_on_startup_backfills_missing_ids(monkeypatch):
    """测试启动时仅为缺少直播间 ID 的历史订阅补全数据。"""
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.runtime.scheduler import (
        refresh_live_room_ids_on_startup,
    )

    missing = TargetState(uid=1, name="缺少直播间")
    complete = TargetState(uid=2, name="已有直播间", live_room_id=200)
    requested_uids: list[int] = []
    update_calls: list[tuple[int, int]] = []

    async def fake_get_user_info(uid: int, credential):
        assert credential == "credential"
        requested_uids.append(uid)
        return {"live_room": {"roomid": "3659965"}}

    async def fake_sleep(*_args, **_kwargs):
        return None

    def fake_update_target(uid: int, **kwargs):
        update_calls.append((uid, kwargs["live_room_id"]))

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.data_manager.get_all_targets",
        lambda: [missing, complete],
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.data_manager.update_target",
        fake_update_target,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.get_user_info",
        fake_get_user_info,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.asyncio.sleep",
        fake_sleep,
    )

    await refresh_live_room_ids_on_startup("credential")

    assert requested_uids == [1]
    assert update_calls == [(1, 3659965)]


@pytest.mark.asyncio
async def test_startup_advances_dynamic_watermarks_before_network(
    monkeypatch,
    tmp_path,
):
    """测试启动水位先落盘，且空响应或失败都不会重新暴露历史。"""
    import nonebot_plugin_bilidyn as plugin
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager
    from nonebot_plugin_bilidyn.runtime import dynamic_source, scheduler

    events: list[tuple[str, int | None]] = []
    info_logs: list[str] = []
    exception_logs: list[str] = []
    save_calls: list[int] = []
    sent_ids: list[str] = []

    manager = DataManager(tmp_path)
    manager.upsert_target(TargetState(uid=1, name="UP-1", last_dynamic_ts=1))
    manager.upsert_target(TargetState(uid=2, name="UP-2", last_dynamic_ts=200))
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

    monkeypatch.setattr(plugin, "data_manager", manager)
    monkeypatch.setattr(plugin.time, "time", lambda: 123)
    monkeypatch.setattr(plugin, "ensure_credential_valid", fake_ensure_credential_valid)
    monkeypatch.setattr(plugin, "refresh_live_room_ids_on_startup", fake_refresh_live)
    monkeypatch.setattr(plugin, "sync_followed_targets", fake_sync_follows)
    monkeypatch.setattr(
        plugin, "setup_scheduler", lambda: events.append(("setup", None))
    )
    monkeypatch.setattr(plugin.logger, "info", info_logs.append)

    await plugin._startup()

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

    async def fake_render(item, _target):
        return item["id_str"]

    async def fake_send(_group_ids, message, **_kwargs):
        sent_ids.append(message)

    async def no_sleep(*_args, **_kwargs):
        return None

    monkeypatch.setattr(
        scheduler,
        "get_scheduler_policy",
        lambda: SimpleNamespace(dynamic_mode="per_up"),
    )
    monkeypatch.setattr(scheduler.time, "time", lambda: 124)
    monkeypatch.setattr(scheduler, "get_credential", lambda: "credential")
    monkeypatch.setattr(scheduler, "data_manager", manager)
    monkeypatch.setattr(manager, "get_all_targets", lambda: [target])
    monkeypatch.setattr(manager, "apply_target_profile", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(manager, "get_group_ids_by_target", lambda _uid: ["group"])
    monkeypatch.setattr(scheduler, "get_user_dynamics_new", fake_fetch)
    monkeypatch.setattr(scheduler, "_render_or_format", fake_render)
    monkeypatch.setattr(scheduler, "_send_to_groups", fake_send)
    monkeypatch.setattr(scheduler.logger, "exception", exception_logs.append)
    monkeypatch.setattr(scheduler.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(dynamic_source.asyncio, "sleep", no_sleep)

    await scheduler.check_dynamics()
    assert target.last_dynamic_ts == 123
    await scheduler.check_dynamics()
    assert target.last_dynamic_ts == 123
    await scheduler.check_dynamics()

    assert target.last_dynamic_ts == 124
    assert sent_ids == ["after"]
    assert len(exception_logs) == 1
    assert "dynamic_mode=per_up" in exception_logs[0]
    assert "stop_reason=request_error" in exception_logs[0]


@pytest.mark.asyncio
async def test_check_dynamics_skips_history_when_last_dynamic_ts_missing(monkeypatch):
    """测试缺少动态基线时只建立时间戳，不补发历史动态。"""
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.runtime.scheduler import check_dynamics

    target = TargetState(uid=1, name="测试UP", last_dynamic_ts=0)
    update_calls: list[tuple[int, int]] = []
    send_calls: list[list[str]] = []

    async def fake_get_user_dynamics_new(uid: int, credential, *, offset: str = ""):
        assert uid == 1
        assert credential == "credential"
        assert offset == ""
        return {
            "items": [
                {
                    "type": "DYNAMIC_TYPE_WORD",
                    "id_str": "222",
                    "modules": {
                        "module_author": {
                            "mid": 1,
                            "name": "测试UP",
                            "pub_ts": 5,
                        },
                        "module_dynamic": {
                            "desc": {"text": "第二条动态"},
                        },
                    },
                },
                {
                    "type": "DYNAMIC_TYPE_WORD",
                    "id_str": "111",
                    "modules": {
                        "module_author": {
                            "mid": 1,
                            "name": "测试UP",
                            "pub_ts": 3,
                        },
                        "module_dynamic": {
                            "desc": {"text": "第一条动态"},
                        },
                    },
                },
            ]
        }

    async def fake_send_to_groups(group_ids, _message, **_kwargs):
        send_calls.append(list(group_ids))

    async def fake_sleep(*_args, **_kwargs):
        return None

    def fake_update_target(uid: int, **kwargs):
        update_calls.append((uid, kwargs["last_dynamic_ts"]))

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.get_credential",
        lambda: "credential",
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.data_manager.get_all_targets",
        lambda: [target],
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.get_user_dynamics_new",
        fake_get_user_dynamics_new,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.data_manager.update_target",
        fake_update_target,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler._send_to_groups",
        fake_send_to_groups,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.asyncio.sleep",
        fake_sleep,
    )

    await check_dynamics()

    assert update_calls == [(1, 5)]
    assert send_calls == []


@pytest.mark.asyncio
async def test_check_dynamics_notifies_on_login_invalid(monkeypatch):
    """测试动态轮询遇到 -101 时会触发一次登录失效提醒。"""
    from bilibili_api.exceptions import ResponseCodeException

    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.runtime.scheduler import check_dynamics

    target = TargetState(uid=1, name="测试UP", last_dynamic_ts=1)
    notifications: list[str] = []

    async def fake_get_user_dynamics_new(uid: int, credential, *, offset: str = ""):
        assert uid == 1
        assert credential == "credential"
        assert offset == ""
        raise ResponseCodeException(-101, "expired", {})

    async def fake_notify(message: str = "") -> bool:
        notifications.append(message)
        return True

    async def fake_sleep(*_args, **_kwargs):
        return None

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.get_credential",
        lambda: "credential",
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.data_manager.get_all_targets",
        lambda: [target],
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.get_user_dynamics_new",
        fake_get_user_dynamics_new,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.notify_login_invalid_once",
        fake_notify,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.asyncio.sleep",
        fake_sleep,
    )

    await check_dynamics()

    assert len(notifications) == 1


def test_extract_profile_from_user_info():
    """测试从用户详情中提取原插件风格的资料字段。"""
    from nonebot_plugin_bilidyn.core.profile import (
        extract_live_room_id_from_user_info,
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
        "live_room": {"roomid": "3659965"},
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
    assert extract_live_room_id_from_user_info(info) == 3659965
    assert extract_live_room_id_from_user_info({"live_room": {"roomid": 0}}) is None
    assert "挂件:周年挂件" in format_profile_summary(target)
    assert "装扮:粉丝套装 #NO.42" in format_profile_summary(target)
    assert "粉丝牌:猫芒 Lv.7" in format_profile_summary(target)


@pytest.mark.asyncio
async def test_fetch_latest_dynamic_messages(monkeypatch):
    """测试主动获取最新动态（渲染失败时回退到文本）。"""
    from nonebot_plugin_bilidyn.handlers.command import (
        _fetch_latest_dynamic_messages,
    )

    async def fake_get_user_dynamics_new(uid: int, credential, *, offset: str = ""):
        assert uid == 10001
        assert credential == "credential"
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
        "nonebot_plugin_bilidyn.handlers.command.get_credential",
        lambda: "credential",
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.handlers.command.get_user_dynamics_new",
        fake_get_user_dynamics_new,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.handlers.command.data_manager.get_target",
        lambda uid: None,
    )

    async def fake_render(*_args, **_kwargs):
        raise RuntimeError("render unavailable in test")

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.render_dynamic_card", fake_render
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
async def test_fetch_latest_dynamic_messages_uses_one_msg_style(monkeypatch):
    """测试主动获取最新动态在渲染成功时使用原插件默认图文样式。"""
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.handlers.command import (
        _fetch_latest_dynamic_messages,
    )

    async def fake_get_user_dynamics_new(uid: int, credential, *, offset: str = ""):
        assert uid == 10001
        assert credential == "credential"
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
                }
            ]
        }

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.handlers.command.get_credential",
        lambda: "credential",
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.handlers.command.get_user_dynamics_new",
        fake_get_user_dynamics_new,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.handlers.command.data_manager.get_target",
        lambda uid: TargetState(uid=uid, name="测试UP"),
    )

    async def fake_render(*_args, **_kwargs):
        return b"fake-image"

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.render_dynamic_card", fake_render
    )

    messages = await _fetch_latest_dynamic_messages(10001, 1)

    assert len(messages) == 1
    plain_text = messages[0].extract_plain_text()
    assert "测试UP@动态" in plain_text
    assert "https://t.bilibili.com/111" in plain_text


@pytest.mark.asyncio
async def test_build_live_push_message_uses_one_msg_style(monkeypatch):
    """测试直播开播消息在渲染成功时使用原插件默认图文样式。"""
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.runtime.scheduler import build_live_push_message

    async def fake_render(*_args, **_kwargs):
        return b"fake-live-image"

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.runtime.scheduler.render_live_card", fake_render
    )

    message = await build_live_push_message(
        TargetState(uid=1, name="测试UP", live_room_id=5082),
        "今晚十点开播",
        5082,
        "https://example.com/live-cover.jpg",
        "虚拟主播",
    )

    assert not isinstance(message, str)
    plain_text = message.extract_plain_text()
    assert "测试UP@直播" in plain_text
    assert "https://live.bilibili.com/5082" in plain_text


@pytest.mark.asyncio
async def test_fetch_target_state_uses_live_room_from_user_info(monkeypatch):
    """测试订阅初始化复用直播间信息，并为空动态建立订阅时间基线。"""
    from nonebot_plugin_bilidyn.handlers.command import _fetch_target_state

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.handlers.command.time.time", lambda: 123
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.handlers.command.get_credential",
        lambda: "credential",
    )

    async def fake_get_user_info(uid: int, credential):
        assert uid == 12345
        assert credential == "credential"
        return {
            "name": "测试UP",
            "live_room": {"roomid": "3659965"},
        }

    async def fake_get_user_dynamics_new(
        uid: int,
        credential,
        *,
        offset: str = "",
    ):
        assert uid == 12345
        assert credential == "credential"
        assert offset == ""
        return {"items": []}

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.handlers.command.get_user_info",
        fake_get_user_info,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.handlers.command.get_user_dynamics_new",
        fake_get_user_dynamics_new,
    )

    target = await _fetch_target_state(12345)

    assert target.name == "测试UP"
    assert target.live_room_id == 3659965
    assert target.last_dynamic_ts == 123


@pytest.mark.asyncio
async def test_fetch_target_state_reraises_login_invalid(monkeypatch):
    """测试订阅初始化时不会吞掉用户详情接口的登录失效异常。"""
    from bilibili_api.exceptions import ResponseCodeException

    from nonebot_plugin_bilidyn.handlers.command import _fetch_target_state

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.handlers.command.get_credential",
        lambda: "credential",
    )

    async def fake_get_user_info(uid: int, credential):
        raise ResponseCodeException(-101, "expired", {})

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.handlers.command.get_user_info",
        fake_get_user_info,
    )

    with pytest.raises(ResponseCodeException):
        await _fetch_target_state(12345)


def test_format_live_close_msg_matches_simple_msg():
    """测试直播结束提示与原插件默认 SimpleMsg 对齐。"""
    from nonebot_plugin_bilidyn.runtime.scheduler import _format_live_close_msg

    assert _format_live_close_msg("测试UP") == "测试UP 直播结束啦!"
    assert (
        _format_live_close_msg("测试UP", "1小时2分钟")
        == "测试UP 直播结束啦!\n直播时长: 1小时2分钟"
    )


@pytest.mark.asyncio
async def test_wait_for_qr_login_result_success(monkeypatch):
    """测试二维码登录轮询在成功时返回凭据。"""
    from bilibili_api import login_v2

    from nonebot_plugin_bilidyn.core.data_models import CredentialData
    from nonebot_plugin_bilidyn.handlers.command import _wait_for_qr_login_result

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
        "nonebot_plugin_bilidyn.handlers.command.poll_qr_login",
        fake_poll_qr_login,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.handlers.command.asyncio.sleep", fake_sleep
    )

    message, result = await _wait_for_qr_login_result("20000")

    assert message == "登录成功!"
    assert result == credential
    assert sleep_calls == [3.0, 3.0]


@pytest.mark.asyncio
async def test_wait_for_qr_login_result_timeout(monkeypatch):
    """测试二维码登录轮询在超时时返回提示。"""
    from bilibili_api import login_v2

    from nonebot_plugin_bilidyn.handlers.command import _wait_for_qr_login_result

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
        "nonebot_plugin_bilidyn.handlers.command.poll_qr_login",
        fake_poll_qr_login,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.handlers.command.asyncio.sleep", fake_sleep
    )

    message, result = await _wait_for_qr_login_result("20000")

    assert message == "登录失败 二维码已过期"
    assert result is None
    assert sleep_calls == [3.0]
