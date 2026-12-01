from types import SimpleNamespace

import pytest
from nonebot import logger
from nonebot.adapters.onebot.v11 import Message, PrivateMessageEvent
from nonebot.adapters.onebot.v11.event import Sender
from nonebug import App

_msg_ids = iter(range(1_000_000))


def _create_private_event(message: str) -> PrivateMessageEvent:
    """构造私聊消息事件。"""
    return PrivateMessageEvent(
        time=0,
        self_id=10000,
        post_type="message",
        sub_type="friend",
        user_id=20000,
        message_type="private",
        message_id=next(_msg_ids),
        message=Message(message),
        original_message=Message(message),
        raw_message=message,
        font=0,
        sender=Sender(user_id=20000, nickname="tester"),
        to_me=True,
    )


@pytest.mark.asyncio
async def test_bili_login_handler_activates_credential_for_private_ref(monkeypatch):
    """测试登录处理器保存触发私聊，并始终释放全局登录流程。"""
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.bot import matcher
    from nonebot_plugin_bilidyn.bot.handlers import login
    from nonebot_plugin_bilidyn.bot.scene import SubscriptionContext
    from nonebot_plugin_bilidyn.core.data_models import CredentialData

    credential = CredentialData(sessdata="new-session")
    notice_ref = UserRef("QQClient", "20000")
    events: list[tuple[str, object]] = []

    class FinishSignal(Exception):
        pass

    async def fake_start_qr_login() -> bytes:
        events.append(("start", None))
        return b"qr-image"

    async def fake_send(_message, *, target, bot) -> None:
        assert target.get_user_id() == "20000"
        assert bot.self_id == "10000"
        events.append(("qr", target.get_user_id()))

    async def fake_finish(message: str) -> None:
        raise FinishSignal(message)

    async def fake_wait_for_qr_login_result(_service):
        events.append(("wait", None))
        return "登录成功!", credential

    def fake_close_qr_login() -> None:
        events.append(("close", None))

    async def fake_activate_login_credential(
        data: CredentialData,
        *,
        dynamic_mode: str,
        notice_ref: UserRef,
    ) -> None:
        assert data is credential
        assert dynamic_mode == "per_up"
        assert notice_ref == UserRef("QQClient", "20000")
        events.append(("activate", dynamic_mode))

    qr_login_service = SimpleNamespace(
        start=fake_start_qr_login,
        close=fake_close_qr_login,
    )
    follow_sync_service = SimpleNamespace(
        activate_login_credential=fake_activate_login_credential,
    )
    monkeypatch.setattr(login.UniMessage, "send", fake_send)
    monkeypatch.setattr(
        login,
        "resolve_subscription_context",
        lambda *_args: SubscriptionContext(notice_ref, "当前私聊"),
    )
    monkeypatch.setattr(
        login,
        "_wait_for_qr_login_result",
        fake_wait_for_qr_login_result,
    )
    monkeypatch.setattr(matcher.bili_login_cmd, "finish", fake_finish)

    event = _create_private_event("/bili login")
    with pytest.raises(FinishSignal, match="登录成功"):
        await login.handle_login(
            SimpleNamespace(self_id="10000"),
            event,
            qr_login_service,
            follow_sync_service,
            SimpleNamespace(),
        )

    assert events == [
        ("start", None),
        ("qr", "20000"),
        ("wait", None),
        ("activate", "per_up"),
        ("close", None),
    ]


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

    matched = resolve_subscription_target("测试UP", manager, ref=first_ref)
    missing = resolve_subscription_target("隔壁主播", manager, ref=first_ref)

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

    result = resolve_subscription_target("测试UP", manager, ref=ref)

    assert result.uid == 1

    ambiguous = resolve_subscription_target("测试", manager, ref=ref)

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

    async def fake_fetch(_uid: int, *_services) -> TargetState:
        return target

    async def fake_finish(message=""):
        raise FinishSignal(message)

    data_manager = FakeDataManager()
    bili_client = SimpleNamespace()
    auth_service = SimpleNamespace()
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
            data_manager,
            bili_client,
            auth_service,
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

    async def fake_fetch(uid: int, *_services):
        return TargetState(uid=uid, name="test_up")

    data_manager = FakeDataManager()
    bili_client = SimpleNamespace()
    auth_service = SimpleNamespace()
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
            data_manager,
            bili_client,
            auth_service,
            uid=SimpleNamespace(result=12345),
            session=SimpleNamespace(),
        )

    assert saved == [(ref, 12345)]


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
    from nonebot_plugin_bilidyn.render.messages import CardRenderer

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

    data_manager = SimpleNamespace(get_target=lambda uid: None)
    bili_client = SimpleNamespace(get_user_dynamics_new=fake_get_user_dynamics_new)
    auth_service = SimpleNamespace(get_credential=lambda: "credential")
    debug_logs: list[str] = []

    async def fake_render(*_args, **_kwargs):
        raise RuntimeError("render unavailable in test")

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.render.messages.render_dynamic_card", fake_render
    )

    messages = await _fetch_latest_dynamic_messages(
        10001,
        data_manager,  # type: ignore[arg-type]
        bili_client,  # type: ignore[arg-type]
        auth_service,  # type: ignore[arg-type]
        CardRenderer(
            "#D3EDFA",
            logger=SimpleNamespace(debug=debug_logs.append),  # type: ignore[arg-type]
        ),
        3,
    )

    assert len(messages) == 2
    assert len(debug_logs) == 2
    assert all(
        "RuntimeError('render unavailable in test')" in log for log in debug_logs
    )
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
    from nonebot_plugin_bilidyn.render.messages import CardRenderer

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

    data_manager = SimpleNamespace(
        get_target=lambda uid: TargetState(uid=uid, name="测试UP")
    )
    bili_client = SimpleNamespace(get_user_dynamics_new=fake_get_user_dynamics_new)
    auth_service = SimpleNamespace(get_credential=lambda: "credential")

    async def fake_render(*_args, **_kwargs):
        return b"fake-image"

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.render.messages.render_dynamic_card", fake_render
    )

    messages = await _fetch_latest_dynamic_messages(
        10001,
        data_manager,  # type: ignore[arg-type]
        bili_client,  # type: ignore[arg-type]
        auth_service,  # type: ignore[arg-type]
        CardRenderer("#D3EDFA", logger=logger),
        1,
    )

    assert len(messages) == 1
    plain_text = messages[0].extract_plain_text()
    assert "测试UP@动态" in plain_text
    assert "https://t.bilibili.com/111" in plain_text


@pytest.mark.asyncio
async def test_fetch_target_state_uses_live_room_from_user_info(monkeypatch):
    """测试订阅初始化复用直播间信息，并直接使用订阅时间基线。"""
    from nonebot_plugin_bilidyn.bot.handlers.subscriptions import _fetch_target_state

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.handlers.subscriptions.time.time", lambda: 123
    )

    async def fake_get_user_info(uid: int, credential):
        assert uid == 12345
        assert credential == "credential"
        return {
            "name": "测试UP",
            "live_room": {"roomid": "3659965"},
        }

    dynamic_fetch_count = 0

    async def fake_get_user_dynamics_new(
        uid: int,
        credential,
        *,
        offset: str = "",
    ):
        nonlocal dynamic_fetch_count
        dynamic_fetch_count += 1
        assert uid == 12345
        assert credential == "credential"
        assert offset == ""
        return {
            "items": [
                {"modules": {"module_author": {"pub_ts": 999}}},
            ]
        }

    auth_service = SimpleNamespace(get_credential=lambda: "credential")
    bili_client = SimpleNamespace(
        get_user_info=fake_get_user_info,
        get_user_dynamics_new=fake_get_user_dynamics_new,
    )

    target = await _fetch_target_state(
        12345,
        auth_service,  # type: ignore[arg-type]
        bili_client,  # type: ignore[arg-type]
    )

    assert target.name == "测试UP"
    assert target.live_room_id == 3659965
    assert target.last_dynamic_ts == 123
    assert dynamic_fetch_count == 0


@pytest.mark.asyncio
async def test_fetch_target_state_reraises_login_invalid(monkeypatch):
    """测试订阅初始化时不会吞掉用户详情接口的登录失效异常。"""
    from bilibili_api.exceptions import ResponseCodeException

    from nonebot_plugin_bilidyn.bot.handlers.subscriptions import _fetch_target_state

    async def fake_get_user_info(uid: int, credential):
        raise ResponseCodeException(-101, "expired", {})

    with pytest.raises(ResponseCodeException):
        await _fetch_target_state(
            12345,
            SimpleNamespace(get_credential=lambda: "credential"),  # type: ignore[arg-type]
            SimpleNamespace(get_user_info=fake_get_user_info),  # type: ignore[arg-type]
        )
