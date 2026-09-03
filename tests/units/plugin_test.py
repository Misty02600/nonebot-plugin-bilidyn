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
    assert __plugin_meta__.supported_adapters == {
        "nonebot.adapters.discord",
        "nonebot.adapters.feishu",
        "nonebot.adapters.milky",
        "nonebot.adapters.onebot.v11",
        "nonebot.adapters.qq",
        "nonebot.adapters.telegram",
    }


@pytest.mark.asyncio
async def test_help_handler_returns_text(monkeypatch):
    """测试帮助命令直接返回文本帮助。"""
    from nonebot_plugin_bilidyn import USAGE_TEXT
    from nonebot_plugin_bilidyn.bot import matcher
    from nonebot_plugin_bilidyn.bot.handlers.help import handle_help

    class FinishSignal(Exception):
        pass

    async def fake_finish(message: str):
        raise FinishSignal(message)

    monkeypatch.setattr(matcher.bili_help_cmd, "finish", fake_finish)

    with pytest.raises(FinishSignal) as exc_info:
        await handle_help()

    assert exc_info.value.args == (USAGE_TEXT,)


def test_bili_command_supports_remaining_aliases():
    """测试保留的命令别名可用，help 不再保留别名。"""
    from nonebot_plugin_bilidyn.bot.matcher import bili_cmd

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


def test_login_matcher_only_accepts_private_sessions():
    """测试二维码登录命令仅匹配私聊会话。"""
    from nonebot_plugin_uninfo import SceneType

    from nonebot_plugin_bilidyn.bot.matcher import _is_private_session

    private = SimpleNamespace(scene=SimpleNamespace(type=SceneType.PRIVATE))
    group = SimpleNamespace(scene=SimpleNamespace(type=SceneType.GROUP))

    assert _is_private_session(private)
    assert not _is_private_session(group)
    assert not _is_private_session(None)


def test_resolve_target_matches_current_ref_only(monkeypatch, tmp_path):
    """测试名称匹配只在当前订阅归属中进行。"""
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.bot.target_resolution import (
        resolve_subscription_target,
    )
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager

    first_ref = SceneRef("QQClient", SceneKind.GROUP, "10001")
    second_ref = SceneRef("QQClient", SceneKind.GROUP, "10002")
    manager = DataManager(tmp_path)
    manager.add_destination_subscription(
        first_ref,
        TargetState(uid=1, name="测试UP"),
    )
    manager.add_destination_subscription(
        second_ref,
        TargetState(uid=2, name="隔壁主播"),
    )

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.target_resolution.data_manager", manager
    )

    matched = resolve_subscription_target("测试UP", ref=first_ref)
    missing = resolve_subscription_target("隔壁主播", ref=first_ref)

    assert matched.uid == 1
    assert missing.uid is None
    assert missing.error is not None
    assert "当前群订阅中未找到" in missing.error


def test_resolve_group_target_returns_candidates_for_ambiguous_names(
    monkeypatch, tmp_path
):
    """测试多个接近候选时会返回列表而不是直接自动选中。"""
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.bot.target_resolution import (
        resolve_subscription_target,
    )
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager

    ref = SceneRef("QQClient", SceneKind.GROUP, "10001")
    manager = DataManager(tmp_path)
    manager.add_destination_subscription(
        ref,
        TargetState(uid=1, name="测试UP"),
    )
    manager.add_destination_subscription(
        ref,
        TargetState(uid=2, name="测试UP备份"),
    )

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.target_resolution.data_manager", manager
    )

    result = resolve_subscription_target("测试UP", ref=ref)

    assert result.uid == 1

    ambiguous = resolve_subscription_target("测试", ref=ref)

    assert ambiguous.uid is None
    assert len(ambiguous.candidates) >= 2
    assert {candidate.uid for candidate in ambiguous.candidates[:2]} == {1, 2}


def test_resolve_subscription_context_uses_uniref_capability(monkeypatch):
    """测试文本频道由 UniRef 的实际解析和发送能力决定是否可订阅。"""
    from nonebot_plugin_uninfo import SceneType
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.bot.scene import resolve_subscription_context

    ref = SceneRef("FuturePlatform", SceneKind.CHANNEL_TEXT, "channel-1")
    bot = SimpleNamespace(
        self_id="bot-1",
        adapter=SimpleNamespace(get_name=lambda: "Future Adapter"),
    )
    session = SimpleNamespace(scene=SimpleNamespace(type=SceneType.CHANNEL_TEXT))
    target_calls: list[tuple[object, object]] = []

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.scene.get_scene_ref",
        lambda *_args: ref,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.scene.ref_to_target",
        lambda actual_ref, *, bot: target_calls.append((actual_ref, bot)),
    )

    context = resolve_subscription_context(bot, session, SimpleNamespace())

    assert context.ref == ref
    assert context.label == "当前频道"
    assert target_calls == [(ref, bot)]


def test_resolve_subscription_context_rejects_unroutable_scene(monkeypatch):
    """测试 UniRef 暂时无法发送的场景走统一的不支持提示。"""
    from nonebot_plugin_uninfo import SceneType
    from nonebot_plugin_uniref import SceneKind, SceneRef, TargetUnavailableError

    from nonebot_plugin_bilidyn.bot.scene import (
        SubscriptionSceneError,
        resolve_subscription_context,
    )

    ref = SceneRef("FuturePlatform", SceneKind.CHANNEL_TEXT, "channel-1")
    bot = SimpleNamespace(
        self_id="bot-1",
        adapter=SimpleNamespace(get_name=lambda: "Future Adapter"),
    )
    session = SimpleNamespace(scene=SimpleNamespace(type=SceneType.CHANNEL_TEXT))

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.scene.get_scene_ref",
        lambda *_args: ref,
    )

    def fail_to_build_target(*_args, **_kwargs):
        raise TargetUnavailableError("not routable yet")

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.scene.ref_to_target",
        fail_to_build_target,
    )

    with pytest.raises(SubscriptionSceneError, match="当前会话暂不支持订阅"):
        resolve_subscription_context(bot, session, SimpleNamespace())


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


@pytest.mark.asyncio
async def test_notify_login_invalid_once_uses_last_login_ref(monkeypatch):
    """测试同一轮登录失效只向最后一次登录场景提醒一次。"""
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.infra import auth
    from nonebot_plugin_bilidyn.infra.auth import (
        notify_login_invalid_once,
        reset_login_invalid_notify_state,
    )

    notice_ref = UserRef("QQClient", "30001")
    target = object()
    calls: list[tuple[str, object]] = []

    async def fake_send(message, *, target):
        calls.append((str(message), target))

    monkeypatch.setattr(
        auth.data_manager,
        "get_login_notice_ref",
        lambda: notice_ref,
    )
    monkeypatch.setattr(
        auth, "ref_to_target", lambda ref: target if ref == notice_ref else None
    )
    monkeypatch.setattr(auth.UniMessage, "send", fake_send)

    reset_login_invalid_notify_state()
    try:
        first = await notify_login_invalid_once("登录失效")
        second = await notify_login_invalid_once("登录失效")
    finally:
        reset_login_invalid_notify_state()

    assert first is True
    assert second is False
    assert calls == [("登录失效", target)]


@pytest.mark.asyncio
async def test_public_live_success_does_not_reset_login_invalid_notice(monkeypatch):
    """测试公开直播接口成功不会被误判为登录恢复。"""
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.bot import polling
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra import auth

    notice_ref = UserRef("QQClient", "30001")
    target = object()
    sent: list[str] = []

    async def fake_send(message, *, target: object) -> None:
        sent.append(str(message))

    async def fake_get_live_room_info(room_id: int, credential: object):
        assert room_id == 100
        assert credential == "expired-credential"
        return {"room_info": {"live_status": 0}}

    async def fake_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(auth.data_manager, "get_login_notice_ref", lambda: notice_ref)
    monkeypatch.setattr(auth, "ref_to_target", lambda ref: target)
    monkeypatch.setattr(auth.UniMessage, "send", fake_send)
    monkeypatch.setattr(polling, "get_credential", lambda: "expired-credential")
    monkeypatch.setattr(
        polling.data_manager,
        "get_all_targets",
        lambda: [TargetState(uid=1, name="测试UP", live_room_id=100)],
    )
    monkeypatch.setattr(polling, "get_live_room_info", fake_get_live_room_info)
    monkeypatch.setattr(polling.asyncio, "sleep", fake_sleep)

    auth.reset_login_invalid_notify_state()
    try:
        assert await auth.notify_login_invalid_once("登录失效") is True
        await polling.check_lives()
        assert await auth.notify_login_invalid_once("登录失效") is False
    finally:
        auth.reset_login_invalid_notify_state()

    assert sent == ["登录失效"]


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
    """测试二维码登录会在超时后结束等待。"""
    from bilibili_api import login_v2

    from nonebot_plugin_bilidyn.bot.handlers.login import _wait_for_qr_login_result

    async def fake_poll_qr_login():
        return login_v2.QrCodeLoginEvents.SCAN, None

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.handlers.login.poll_qr_login",
        fake_poll_qr_login,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.handlers.login._LOGIN_POLL_INTERVAL_SECONDS",
        0.0,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.handlers.login._LOGIN_TIMEOUT_SECONDS",
        0.01,
    )

    message, credential = await _wait_for_qr_login_result()

    assert message == "登录失败 二维码已过期"
    assert credential is None


@pytest.mark.asyncio
async def test_qr_login_is_global_single_flight(monkeypatch):
    """测试二维码登录完成凭据启用前不会被另一流程覆盖。"""
    from nonebot_plugin_bilidyn.core.data_models import CredentialData
    from nonebot_plugin_bilidyn.infra import qr_login

    credential = CredentialData(sessdata="new-session")

    class FakeQrLoginClient:
        async def generate_qrcode(self) -> None:
            return None

        def get_qrcode_picture_bytes(self) -> bytes:
            return b"qr-image"

        async def check_state(self):
            return qr_login.QrCodeLoginEvents.DONE

        def get_credential_data(self) -> CredentialData:
            return credential

    monkeypatch.setattr(qr_login, "QrCodeLoginClient", FakeQrLoginClient)
    qr_login.close_qr_login()
    try:
        assert await qr_login.start_qr_login() == b"qr-image"
        with pytest.raises(qr_login.QrLoginInProgressError):
            await qr_login.start_qr_login()

        state, result = await qr_login.poll_qr_login()
        assert state is qr_login.QrCodeLoginEvents.DONE
        assert result is credential

        with pytest.raises(qr_login.QrLoginInProgressError):
            await qr_login.start_qr_login()
    finally:
        qr_login.close_qr_login()

    assert await qr_login.start_qr_login() == b"qr-image"
    qr_login.close_qr_login()


@pytest.mark.asyncio
async def test_data_manager_operations(tmp_path):
    """测试统一订阅归属的增删。"""
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager

    ref = SceneRef("QQClient", SceneKind.GROUP, "10001")
    manager = DataManager(tmp_path)
    target = TargetState(
        uid=12345, name="test_up", live_room_id=67890, last_dynamic_ts=100
    )

    assert manager.add_destination_subscription(ref, target)
    assert not manager.add_destination_subscription(ref, target)

    subs = manager.list_destination_subscriptions(ref)
    assert len(subs) == 1
    assert subs[0][0].uid == 12345
    assert subs[0][0].name == "test_up"

    saved_sub = manager.get_destination_subscription(ref, 12345)
    assert saved_sub is not None
    assert saved_sub.uid == 12345

    assert manager.remove_destination_subscription(ref, 12345)
    assert not manager.remove_destination_subscription(ref, 12345)
    assert manager.list_destination_subscriptions(ref) == []


def test_data_manager_persists_user_ref_subscriptions(tmp_path):
    """测试私聊订阅按 UserRef 隔离，并能从磁盘恢复。"""
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager

    first_user = UserRef(namespace="QQClient", id="10001")
    second_user = UserRef(namespace="Telegram", id="10001")
    target = TargetState(uid=12345, name="test_up")
    manager = DataManager(tmp_path)

    assert manager.add_destination_subscription(first_user, target)
    assert not manager.add_destination_subscription(first_user, target)
    assert manager.list_destination_subscriptions(second_user) == []

    restored = DataManager(tmp_path)
    assert restored.get_destination_refs_by_target(12345) == [first_user]
    assert restored.list_destination_subscriptions(first_user)[0][0].uid == 12345

    assert restored.remove_destination_subscription(first_user, 12345)
    assert restored.get_destination_refs_by_target(12345) == []
    assert restored.get_target(12345) is None


def test_data_manager_persists_login_notice_ref(tmp_path):
    """测试新登录保存提醒场景，凭据刷新和清空不会覆盖该场景。"""
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.core.data_models import CredentialData
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager

    notice_ref = UserRef("QQClient", "10001")
    manager = DataManager(tmp_path)
    manager.save_login_credential(
        CredentialData(sessdata="initial"),
        notice_ref,
    )

    restored = DataManager(tmp_path)
    assert restored.get_credential_data().sessdata == "initial"
    assert restored.get_login_notice_ref() == notice_ref

    restored.save_credential_data(CredentialData(sessdata="refreshed"))
    refreshed = DataManager(tmp_path)
    assert refreshed.get_credential_data().sessdata == "refreshed"
    assert refreshed.get_login_notice_ref() == notice_ref

    refreshed.clear_credential_data()
    cleared = DataManager(tmp_path)
    assert not cleared.get_credential_data().is_configured()
    assert cleared.get_login_notice_ref() == notice_ref


def test_duplicate_subscription_repairs_missing_target(tmp_path):
    """测试已有关系不会阻止修复丢失的目标状态。"""
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager

    ref = UserRef("QQClient", "10001")
    manager = DataManager(tmp_path)
    manager.add_destination_subscription(
        ref,
        TargetState(uid=12345, name="old-name"),
    )

    manager._targets.pop("12345")
    manager.save_targets()

    assert not manager.add_destination_subscription(
        ref,
        TargetState(uid=12345, name="new-name"),
    )
    repaired = manager.get_target(12345)
    assert repaired is not None
    assert repaired.name == "new-name"


def test_uniref_private_route_roundtrip():
    """测试项目依赖的 UniRef 编解码和私聊路由契约。"""
    from nonebot_plugin_alconna.uniseg import SerializeFailed
    from nonebot_plugin_uniref import (
        TargetUnavailableError,
        UserRef,
        decode_ref,
        encode_ref,
        ref_to_target,
    )

    ref = UserRef(namespace="QQClient", id="10001")

    assert decode_ref(encode_ref(ref)) == ref
    target = ref_to_target(ref)
    assert target.id == "10001"
    assert target.private is True
    assert target.channel is False
    assert target.selector is not None
    assert issubclass(TargetUnavailableError, SerializeFailed)


@pytest.mark.asyncio
async def test_private_subscription_uses_user_ref(monkeypatch):
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.bot import matcher
    from nonebot_plugin_bilidyn.bot.handlers import subscriptions
    from nonebot_plugin_bilidyn.bot.scene import SubscriptionContext
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.policies import DynamicRoutePolicy

    user_ref = UserRef(namespace="QQClient", id="10001")
    context = SubscriptionContext(user_ref, "当前私聊")
    target = TargetState(uid=12345, name="test_up")
    saved: list[tuple[UserRef, int]] = []

    class FinishSignal(Exception):
        pass

    class FakeDataManager:
        def has_target_subscribers(self, _uid: int):
            return False

        def add_destination_subscription(
            self,
            ref: UserRef,
            saved_target: TargetState,
        ) -> bool:
            saved.append((ref, saved_target.uid))
            return True

    async def fake_fetch(_uid: int) -> TargetState:
        return target

    async def fake_finish(message=""):
        raise FinishSignal(message)

    monkeypatch.setattr(subscriptions, "data_manager", FakeDataManager())
    monkeypatch.setattr(
        subscriptions,
        "resolve_subscription_context",
        lambda *_args: context,
    )
    monkeypatch.setattr(subscriptions, "_fetch_target_state", fake_fetch)
    monkeypatch.setattr(matcher.bili_sub_cmd, "finish", fake_finish)

    with pytest.raises(FinishSignal, match="已订阅 test_up"):
        await subscriptions.handle_sub(
            SimpleNamespace(),
            SimpleNamespace(),
            DynamicRoutePolicy(dynamic_mode="per_up"),
            uid=SimpleNamespace(result=12345),
            session=SimpleNamespace(),
        )

    assert saved == [(user_ref, 12345)]


@pytest.mark.asyncio
async def test_channel_subscription_uses_scene_ref(monkeypatch):
    """测试可路由文本频道与其他订阅归属共用保存路径。"""
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.bot import matcher
    from nonebot_plugin_bilidyn.bot.handlers import subscriptions
    from nonebot_plugin_bilidyn.bot.scene import SubscriptionContext
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.policies import DynamicRoutePolicy

    ref = SceneRef("Discord", SceneKind.CHANNEL_TEXT, "channel-1")
    context = SubscriptionContext(ref, "当前频道")
    saved: list[tuple[object, int]] = []

    class FinishSignal(Exception):
        pass

    class FakeDataManager:
        def has_target_subscribers(self, _uid: int):
            return False

        def add_destination_subscription(self, actual_ref, target):
            saved.append((actual_ref, target.uid))
            return True

    async def fake_finish(message=""):
        raise FinishSignal(message)

    async def fake_fetch(uid: int):
        return TargetState(uid=uid, name="test_up")

    monkeypatch.setattr(subscriptions, "data_manager", FakeDataManager())
    monkeypatch.setattr(
        subscriptions,
        "resolve_subscription_context",
        lambda *_args: context,
    )
    monkeypatch.setattr(subscriptions, "_fetch_target_state", fake_fetch)
    monkeypatch.setattr(matcher.bili_sub_cmd, "finish", fake_finish)

    with pytest.raises(FinishSignal, match="已订阅 test_up"):
        await subscriptions.handle_sub(
            SimpleNamespace(),
            SimpleNamespace(),
            DynamicRoutePolicy(dynamic_mode="per_up"),
            uid=SimpleNamespace(result=12345),
            session=SimpleNamespace(),
        )

    assert saved == [(ref, 12345)]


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


def test_destination_save_failure_is_retryable(monkeypatch, tmp_path):
    """测试归属保存失败后不会留下无法通过重试修复的订阅。"""
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager

    ref = UserRef("QQClient", "10001")
    target = TargetState(uid=12345, name="test_up")
    manager = DataManager(tmp_path)
    original_save = manager.save_destinations

    def fail_save():
        raise OSError("disk unavailable")

    monkeypatch.setattr(manager, "save_destinations", fail_save)
    with pytest.raises(OSError, match="disk unavailable"):
        manager.add_destination_subscription(ref, target)

    assert manager.get_destination(ref) is None
    assert manager.get_target(12345) is not None
    assert manager.get_all_targets() == []

    monkeypatch.setattr(manager, "save_destinations", original_save)
    assert manager.add_destination_subscription(ref, target)
    assert manager.get_all_targets() == [target]


def test_delete_destination_removes_only_unused_targets(tmp_path):
    """测试删除归属时只回收不再被其他归属引用的目标。"""
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager

    first_ref = SceneRef("QQClient", SceneKind.GROUP, "10001")
    second_ref = SceneRef("QQClient", SceneKind.GROUP, "10002")
    manager = DataManager(tmp_path)
    manager.add_destination_subscription(
        first_ref,
        TargetState(uid=1, name="A"),
    )
    manager.add_destination_subscription(
        first_ref,
        TargetState(uid=2, name="B"),
    )
    manager.add_destination_subscription(
        second_ref,
        TargetState(uid=2, name="B"),
    )

    assert manager.delete_destination(first_ref)
    assert manager.get_destination(first_ref) is None
    assert manager.get_target(1) is None
    assert manager.get_target(2) is not None
    assert not manager.delete_destination(first_ref)


@pytest.mark.asyncio
async def test_scan_stale_group_refs_uses_group_scene_intersection(
    monkeypatch, tmp_path
):
    """测试失效群扫描会按当前可访问的群场景求差集。"""
    from nonebot_plugin_uninfo import Scene, SceneType
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.bot.group_cleanup import (
        scan_stale_group_refs,
    )
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager

    first_ref = SceneRef("QQClient", SceneKind.GROUP, "10001")
    second_ref = SceneRef("QQClient", SceneKind.GROUP, "10002")
    manager = DataManager(tmp_path)
    manager.add_destination_subscription(
        first_ref,
        TargetState(uid=1, name="A"),
    )
    manager.add_destination_subscription(
        second_ref,
        TargetState(uid=2, name="B"),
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
        "nonebot_plugin_bilidyn.bot.group_cleanup.data_manager",
        manager,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.group_cleanup._iter_active_bots",
        lambda: [FakeBot()],
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.group_cleanup.get_interface",
        lambda bot: fake_interface,
    )

    report = await scan_stale_group_refs(force_refresh=True)

    assert report.checked_refs == [first_ref, second_ref]
    assert report.stale_refs == [second_ref]
    assert report.skipped_refs == []
    assert FakeFetcher.clean_calls == 1
    assert FakeFetcher.query_scenes_calls == [("30001", SceneType.GROUP, None)]
    assert FakeFetcher.query_scene_calls == []


@pytest.mark.asyncio
async def test_scan_stale_group_refs_accepts_any_compatible_bot(monkeypatch, tmp_path):
    """测试同一命名空间内任一兼容 Bot 可访问时不会把群判为失效。"""
    from nonebot_plugin_uninfo import Scene, SceneType
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.bot.group_cleanup import scan_stale_group_refs
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager

    ref = SceneRef("QQClient", SceneKind.GROUP, "10001")
    manager = DataManager(tmp_path)
    manager.add_destination_subscription(ref, TargetState(uid=1, name="A"))

    class FakeBot:
        def __init__(self, self_id: str, adapter_name: str):
            self.self_id = self_id
            self.adapter = SimpleNamespace(get_name=lambda: adapter_name)

    class FakeFetcher:
        def __init__(self, group_ids: set[str]):
            self.group_ids = group_ids

        def clean(self):
            return None

        async def query_scenes(
            self, bot, scene_type: SceneType | None = None, *, parent_scene_id=None
        ):
            for group_id in self.group_ids:
                yield Scene(id=group_id, type=SceneType.GROUP, name=group_id)

        async def query_scene(self, *_args, **_kwargs):
            raise AssertionError("should reuse batch scene mapping")

    onebot = FakeBot("onebot", "OneBot V11")
    milky = FakeBot("milky", "Milky")
    discord = FakeBot("discord", "Discord")
    interfaces = {
        "onebot": SimpleNamespace(fetcher=FakeFetcher(set())),
        "milky": SimpleNamespace(fetcher=FakeFetcher({"10001"})),
    }

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.group_cleanup.data_manager",
        manager,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.group_cleanup._iter_active_bots",
        lambda: [onebot, milky, discord],
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.group_cleanup.get_interface",
        lambda bot: interfaces[bot.self_id],
    )

    report = await scan_stale_group_refs()

    assert report.checked_refs == [ref]
    assert report.stale_refs == []
    assert report.skipped_refs == []


@pytest.mark.asyncio
async def test_scan_stale_group_refs_falls_back_to_query_scene(monkeypatch, tmp_path):
    """测试批量群场景查询不可用时，会按单群回退检查。"""
    from nonebot_plugin_uninfo import Scene, SceneType
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.bot.group_cleanup import (
        scan_stale_group_refs,
    )
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager

    first_ref = SceneRef("QQClient", SceneKind.GROUP, "10001")
    second_ref = SceneRef("QQClient", SceneKind.GROUP, "10002")
    manager = DataManager(tmp_path)
    manager.add_destination_subscription(
        first_ref,
        TargetState(uid=1, name="A"),
    )
    manager.add_destination_subscription(
        second_ref,
        TargetState(uid=2, name="B"),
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
        "nonebot_plugin_bilidyn.bot.group_cleanup.data_manager",
        manager,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.group_cleanup._iter_active_bots",
        lambda: [FakeBot()],
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.group_cleanup.get_interface",
        lambda bot: fake_interface,
    )

    report = await scan_stale_group_refs(force_refresh=True)

    assert report.checked_refs == [first_ref, second_ref]
    assert report.stale_refs == [second_ref]
    assert report.skipped_refs == []
    assert FakeFetcher.query_scenes_calls == 1
    assert FakeFetcher.query_scene_calls == ["10001", "10002"]


@pytest.mark.asyncio
async def test_scan_stale_group_refs_skips_groups_without_active_bot(
    monkeypatch, tmp_path
):
    """测试当前没有对应在线 Bot 时群配置只会被跳过，不会误删。"""
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.bot.group_cleanup import scan_stale_group_refs
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager

    ref = SceneRef("QQClient", SceneKind.GROUP, "10001")
    manager = DataManager(tmp_path)
    manager.add_destination_subscription(
        ref,
        TargetState(uid=1, name="A"),
    )

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.group_cleanup.data_manager",
        manager,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.group_cleanup._iter_active_bots",
        lambda: [],
    )

    report = await scan_stale_group_refs(force_refresh=True)

    assert report.checked_refs == []
    assert report.stale_refs == []
    assert report.skipped_refs == [ref]


def test_cleanup_stale_groups_removes_configs_and_unused_targets(monkeypatch, tmp_path):
    """测试清理失效群会删除归属和无引用目标状态。"""
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.bot.group_cleanup import cleanup_stale_groups
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager

    first_ref = SceneRef("QQClient", SceneKind.GROUP, "10001")
    second_ref = SceneRef("QQClient", SceneKind.GROUP, "10002")
    manager = DataManager(tmp_path)
    manager.add_destination_subscription(first_ref, TargetState(uid=1, name="A"))
    manager.add_destination_subscription(first_ref, TargetState(uid=2, name="B"))
    manager.add_destination_subscription(second_ref, TargetState(uid=2, name="B"))

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.group_cleanup.data_manager",
        manager,
    )

    removed_groups, removed_subscriptions = cleanup_stale_groups([first_ref])

    assert removed_groups == 1
    assert removed_subscriptions == 2
    assert manager.get_destination(first_ref) is None
    assert manager.get_target(1) is None
    assert manager.get_target(2) is not None


@pytest.mark.asyncio
async def test_send_to_destinations_warns_on_action_failed(monkeypatch):
    """测试发送遇到 ActionFailed 时会记录 warning 而不是异常日志。"""
    from nonebot.adapters.onebot.v11.exception import ActionFailed
    from nonebot_plugin_alconna.uniseg import UniMessage
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.bot.polling import _send_to_destinations

    warnings: list[str] = []
    exceptions: list[str] = []
    ref = UserRef("QQClient", "10001")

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
        "nonebot_plugin_bilidyn.bot.polling.ref_to_target",
        lambda actual_ref: SimpleNamespace(id=actual_ref.id),
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.UniMessage.send",
        fake_send,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.logger.warning",
        lambda message: warnings.append(message),
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.logger.exception",
        lambda message: exceptions.append(message),
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.asyncio.sleep",
        fake_sleep,
    )

    await _send_to_destinations(
        [ref],
        UniMessage("hello"),
        target_label="测试UP(1)",
    )

    assert exceptions == []
    assert len(warnings) == 1
    assert "订阅归属 user:QQClient:10001 推送失败" in warnings[0]
    assert "target=测试UP(1)" in warnings[0]
    assert "kind=text" in warnings[0]
    assert "GROUP_NOT_FOUND" in warnings[0]


@pytest.mark.asyncio
async def test_send_to_destinations_uses_uniref_bot_selection(monkeypatch):
    """测试推送只用 Ref 重建 Target，由 UniRef 选择兼容 Bot。"""
    from nonebot_plugin_alconna.uniseg import UniMessage
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.bot.polling import _send_to_destinations

    user_ref = UserRef(namespace="QQClient", id="10001")
    rebuilt_target = SimpleNamespace(id="10001", private=True)
    sent_targets: list[object] = []
    rebuild_calls: list[object] = []

    async def fake_send(*_args, **kwargs):
        sent_targets.append(kwargs["target"])

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.ref_to_target",
        lambda ref: rebuild_calls.append(ref) or rebuilt_target,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.UniMessage.send",
        fake_send,
    )

    await _send_to_destinations([user_ref], UniMessage("hello"))

    assert rebuild_calls == [user_ref]
    assert sent_targets == [rebuilt_target]


@pytest.mark.asyncio
async def test_send_to_destinations_waits_only_between_destinations(monkeypatch):
    """测试连续推送仅在相邻接收方之间等待。"""
    from nonebot_plugin_alconna.uniseg import UniMessage
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.bot.polling import _send_to_destinations

    refs = [UserRef("QQClient", str(user_id)) for user_id in range(1, 4)]
    events: list[tuple[str, str | float]] = []

    async def fake_send(*_args, **kwargs):
        events.append(("send", kwargs["target"].id))

    async def fake_sleep(seconds: float):
        events.append(("sleep", seconds))

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.ref_to_target",
        lambda ref: SimpleNamespace(id=ref.id),
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.UniMessage.send",
        fake_send,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.asyncio.sleep",
        fake_sleep,
    )

    await _send_to_destinations(refs, UniMessage("hello"))

    assert events == [
        ("send", "1"),
        ("sleep", 0.5),
        ("send", "2"),
        ("sleep", 0.5),
        ("send", "3"),
    ]


@pytest.mark.asyncio
async def test_check_dynamics_sends_directly_by_config(monkeypatch):
    """测试动态轮询按配置直接发送，不再预取群列表。"""
    from nonebot_plugin_bilidyn.bot.polling import check_dynamics
    from nonebot_plugin_bilidyn.core.data_models import TargetState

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

    async def fake_send_to_destinations(destinations, message, **kwargs):
        assert message == "rendered"
        send_calls.append((list(destinations), kwargs.get("target_label")))

    async def fake_build_dynamic_push_message(*_args, **_kwargs):
        return "rendered"

    async def fake_sleep(*_args, **_kwargs):
        return None

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.get_credential",
        lambda: "credential",
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.time.time",
        lambda: 2,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.data_manager.get_all_targets",
        lambda: [target],
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.get_user_dynamics_new",
        fake_get_user_dynamics_new,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.data_manager.update_target",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.data_manager.apply_target_profile",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.data_manager.get_destination_refs_by_target",
        lambda uid: ["destination-1", "destination-2"] if uid == 1 else [],
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.build_dynamic_push_message",
        fake_build_dynamic_push_message,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling._send_to_destinations",
        fake_send_to_destinations,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.asyncio.sleep",
        fake_sleep,
    )

    await check_dynamics()

    assert send_calls == [(["destination-1", "destination-2"], "测试UP(1)")]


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
    from nonebot_plugin_bilidyn.bot.polling import check_dynamics
    from nonebot_plugin_bilidyn.core.data_models import TargetState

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
        "nonebot_plugin_bilidyn.bot.polling.get_credential",
        lambda: "credential",
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.time.time",
        lambda: 2,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.data_manager.get_all_targets",
        lambda: [target],
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.get_user_dynamics_new",
        fake_get_user_dynamics_new,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.data_manager.update_target",
        fake_update_target,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.data_manager.apply_target_profile",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.data_manager.get_destination_refs_by_target",
        lambda _uid: pytest.fail("没有可推送动态时不应查询订阅归属"),
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.build_dynamic_push_message",
        fail_render,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling._send_to_destinations",
        fail_send,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.asyncio.sleep",
        fake_sleep,
    )

    await check_dynamics()

    assert update_calls == [(1, 2)]


@pytest.mark.asyncio
async def test_refresh_missing_live_room_ids_backfills_missing_ids(monkeypatch):
    """测试启动时仅为缺少直播间 ID 的历史订阅补全数据。"""
    from nonebot_plugin_bilidyn.application.live_room_sync import (
        refresh_missing_live_room_ids,
    )
    from nonebot_plugin_bilidyn.core.data_models import TargetState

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
        "nonebot_plugin_bilidyn.application.live_room_sync.data_manager.get_all_targets",
        lambda: [missing, complete],
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.application.live_room_sync.data_manager.update_target",
        fake_update_target,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.application.live_room_sync.get_user_info",
        fake_get_user_info,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.application.live_room_sync.asyncio.sleep",
        fake_sleep,
    )

    await refresh_missing_live_room_ids("credential")

    assert requested_uids == [1]
    assert update_calls == [(1, 3659965)]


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

    monkeypatch.setattr(lifecycle, "data_manager", manager)
    monkeypatch.setattr(lifecycle.time, "time", lambda: 123)
    monkeypatch.setattr(
        lifecycle, "ensure_credential_valid", fake_ensure_credential_valid
    )
    monkeypatch.setattr(lifecycle, "refresh_missing_live_room_ids", fake_refresh_live)
    monkeypatch.setattr(lifecycle, "sync_followed_targets", fake_sync_follows)
    monkeypatch.setattr(
        lifecycle, "setup_scheduler", lambda: events.append(("setup", None))
    )
    monkeypatch.setattr(lifecycle.logger, "info", info_logs.append)

    await lifecycle.startup()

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

    async def fake_send(_destinations, message, **_kwargs):
        sent_ids.append(message)

    async def no_sleep(*_args, **_kwargs):
        return None

    monkeypatch.setattr(
        polling,
        "get_scheduler_policy",
        lambda: SimpleNamespace(dynamic_mode="per_up"),
    )
    monkeypatch.setattr(polling.time, "time", lambda: 124)
    monkeypatch.setattr(polling, "get_credential", lambda: "credential")
    monkeypatch.setattr(polling, "data_manager", manager)
    monkeypatch.setattr(manager, "get_all_targets", lambda: [target])
    monkeypatch.setattr(manager, "apply_target_profile", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        manager,
        "get_destination_refs_by_target",
        lambda _uid: ["destination"],
    )
    monkeypatch.setattr(polling, "get_user_dynamics_new", fake_fetch)
    monkeypatch.setattr(polling, "build_dynamic_push_message", fake_render)
    monkeypatch.setattr(polling, "_send_to_destinations", fake_send)
    monkeypatch.setattr(polling.logger, "exception", exception_logs.append)
    monkeypatch.setattr(polling.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(dynamic_collection.asyncio, "sleep", no_sleep)

    await polling.check_dynamics()
    assert target.last_dynamic_ts == 123
    await polling.check_dynamics()
    assert target.last_dynamic_ts == 123
    await polling.check_dynamics()

    assert target.last_dynamic_ts == 124
    assert sent_ids == ["after"]
    assert len(exception_logs) == 1
    assert "dynamic_mode=per_up" in exception_logs[0]
    assert "stop_reason=request_error" in exception_logs[0]


@pytest.mark.asyncio
async def test_check_dynamics_skips_history_when_last_dynamic_ts_missing(monkeypatch):
    """测试缺少动态基线时只建立时间戳，不补发历史动态。"""
    from nonebot_plugin_bilidyn.bot.polling import check_dynamics
    from nonebot_plugin_bilidyn.core.data_models import TargetState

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

    async def fake_send_to_destinations(destinations, _message, **_kwargs):
        send_calls.append(list(destinations))

    async def fake_sleep(*_args, **_kwargs):
        return None

    def fake_update_target(uid: int, **kwargs):
        update_calls.append((uid, kwargs["last_dynamic_ts"]))

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.get_credential",
        lambda: "credential",
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.data_manager.get_all_targets",
        lambda: [target],
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.get_user_dynamics_new",
        fake_get_user_dynamics_new,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.data_manager.update_target",
        fake_update_target,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling._send_to_destinations",
        fake_send_to_destinations,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.asyncio.sleep",
        fake_sleep,
    )

    await check_dynamics()

    assert update_calls == [(1, 5)]
    assert send_calls == []


@pytest.mark.asyncio
async def test_check_dynamics_notifies_on_login_invalid(monkeypatch):
    """测试动态轮询遇到 -101 时会触发一次登录失效提醒。"""
    from bilibili_api.exceptions import ResponseCodeException

    from nonebot_plugin_bilidyn.bot.polling import check_dynamics
    from nonebot_plugin_bilidyn.core.data_models import TargetState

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
        "nonebot_plugin_bilidyn.bot.polling.get_credential",
        lambda: "credential",
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.data_manager.get_all_targets",
        lambda: [target],
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.get_user_dynamics_new",
        fake_get_user_dynamics_new,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.notify_login_invalid_once",
        fake_notify,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.asyncio.sleep",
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
    from nonebot_plugin_bilidyn.bot.handlers.dynamics import (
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
        "nonebot_plugin_bilidyn.bot.handlers.dynamics.get_credential",
        lambda: "credential",
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.handlers.dynamics.get_user_dynamics_new",
        fake_get_user_dynamics_new,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.handlers.dynamics.data_manager.get_target",
        lambda uid: None,
    )

    async def fake_render(*_args, **_kwargs):
        raise RuntimeError("render unavailable in test")

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.render.messages.render_dynamic_card", fake_render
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
    from nonebot_plugin_bilidyn.bot.handlers.dynamics import (
        _fetch_latest_dynamic_messages,
    )
    from nonebot_plugin_bilidyn.core.data_models import TargetState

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
        "nonebot_plugin_bilidyn.bot.handlers.dynamics.get_credential",
        lambda: "credential",
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.handlers.dynamics.get_user_dynamics_new",
        fake_get_user_dynamics_new,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.handlers.dynamics.data_manager.get_target",
        lambda uid: TargetState(uid=uid, name="测试UP"),
    )

    async def fake_render(*_args, **_kwargs):
        return b"fake-image"

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.render.messages.render_dynamic_card", fake_render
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
    from nonebot_plugin_bilidyn.render.messages import build_live_push_message

    async def fake_render(*_args, **_kwargs):
        return b"fake-live-image"

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.render.messages.render_live_card", fake_render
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
    from nonebot_plugin_bilidyn.bot.handlers.subscriptions import _fetch_target_state

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.handlers.subscriptions.time.time", lambda: 123
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.handlers.subscriptions.get_credential",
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
        "nonebot_plugin_bilidyn.bot.handlers.subscriptions.get_user_info",
        fake_get_user_info,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.handlers.subscriptions.get_user_dynamics_new",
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

    from nonebot_plugin_bilidyn.bot.handlers.subscriptions import _fetch_target_state

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.handlers.subscriptions.get_credential",
        lambda: "credential",
    )

    async def fake_get_user_info(uid: int, credential):
        raise ResponseCodeException(-101, "expired", {})

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.handlers.subscriptions.get_user_info",
        fake_get_user_info,
    )

    with pytest.raises(ResponseCodeException):
        await _fetch_target_state(12345)


def test_format_live_close_message_matches_simple_msg():
    """测试直播结束提示与原插件默认 SimpleMsg 对齐。"""
    from nonebot_plugin_bilidyn.render.messages import format_live_close_message

    assert format_live_close_message("测试UP") == "测试UP 直播结束啦!"
    assert (
        format_live_close_message("测试UP", "1小时2分钟")
        == "测试UP 直播结束啦!\n直播时长: 1小时2分钟"
    )


@pytest.mark.asyncio
async def test_wait_for_qr_login_result_success(monkeypatch):
    """测试二维码登录轮询在成功时返回凭据。"""
    from bilibili_api import login_v2

    from nonebot_plugin_bilidyn.bot.handlers.login import _wait_for_qr_login_result
    from nonebot_plugin_bilidyn.core.data_models import CredentialData

    credential = CredentialData(sessdata="sess")
    states = iter(
        [
            (login_v2.QrCodeLoginEvents.SCAN, None),
            (login_v2.QrCodeLoginEvents.CONF, None),
            (login_v2.QrCodeLoginEvents.DONE, credential),
        ]
    )
    sleep_calls: list[float] = []

    async def fake_poll_qr_login():
        return next(states)

    async def fake_sleep(seconds: float) -> None:
        sleep_calls.append(seconds)

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.handlers.login.poll_qr_login",
        fake_poll_qr_login,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.handlers.login.asyncio.sleep", fake_sleep
    )

    message, result = await _wait_for_qr_login_result()

    assert message == "登录成功!"
    assert result == credential
    assert sleep_calls == [3.0, 3.0]


@pytest.mark.asyncio
async def test_wait_for_qr_login_result_timeout(monkeypatch):
    """测试二维码登录轮询在超时时返回提示。"""
    from bilibili_api import login_v2

    from nonebot_plugin_bilidyn.bot.handlers.login import _wait_for_qr_login_result

    states = iter(
        [
            (login_v2.QrCodeLoginEvents.SCAN, None),
            (login_v2.QrCodeLoginEvents.TIMEOUT, None),
        ]
    )
    sleep_calls: list[float] = []

    async def fake_poll_qr_login():
        return next(states)

    async def fake_sleep(seconds: float) -> None:
        sleep_calls.append(seconds)

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.handlers.login.poll_qr_login",
        fake_poll_qr_login,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.handlers.login.asyncio.sleep", fake_sleep
    )

    message, result = await _wait_for_qr_login_result()

    assert message == "登录失败 二维码已过期"
    assert result is None
    assert sleep_calls == [3.0]
