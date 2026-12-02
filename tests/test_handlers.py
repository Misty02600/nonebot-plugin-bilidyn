from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from nonebug import App
from pydantic import ValidationError

from .fake import private_event


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["per_up", "follow_feed"])
async def test_bili_login_handler_activates_credential_for_private_ref(
    monkeypatch, tmp_path, mode
):
    """测试登录处理器保存触发私聊，并始终释放全局登录流程。"""
    from bilibili_api import Credential
    from nonebot_plugin_uninfo import SceneType
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.bot.handlers import login, matcher
    from nonebot_plugin_bilidyn.infra.storage import BiliStorage

    storage = BiliStorage(tmp_path)
    credential = Credential(sessdata="new-session")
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

    async def fake_sync(login_credential, *, dynamic_mode, trigger):
        assert login_credential is credential
        assert dynamic_mode == mode
        assert trigger == "qr_login"
        assert storage.get_credential() is None
        events.append(("sync", mode))

    qr_login_service = SimpleNamespace(
        start=fake_start_qr_login,
        close=fake_close_qr_login,
    )
    from nonebot_plugin_bilidyn.services.auth import AuthService

    notifications = AsyncMock(return_value=True)
    auth_service = AuthService(
        storage,
        SimpleNamespace(),
        notifications,
        subscriptions=SimpleNamespace(sync_followed_targets=fake_sync),
    )
    await auth_service.notify_login_invalid_once()

    monkeypatch.setattr(login.UniMessage, "send", fake_send)
    monkeypatch.setattr(
        login,
        "get_user_ref",
        lambda *_args: notice_ref,
    )
    monkeypatch.setattr(login, "ref_to_target", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        login,
        "wait_for_qr_login_result",
        fake_wait_for_qr_login_result,
    )
    monkeypatch.setattr(matcher.bili_login_cmd, "finish", fake_finish)

    event = private_event("/bili login")
    monkeypatch.setattr(login.runtime, "get_qr_login_service", lambda: qr_login_service)
    monkeypatch.setattr(login.runtime, "get_auth_service", lambda: auth_service)
    monkeypatch.setattr(
        login.runtime, "get_config", lambda: SimpleNamespace(bili_dynamic_mode=mode)
    )
    with pytest.raises(FinishSignal, match="登录成功"):
        await login.handle_login(
            SimpleNamespace(self_id="10000"),
            event,
            session=SimpleNamespace(scene=SimpleNamespace(type=SceneType.PRIVATE)),
        )

    saved = BiliStorage(tmp_path)
    assert saved.get_credential().sessdata == credential.sessdata
    assert saved.get_login_notice_ref() == notice_ref
    assert await auth_service.notify_login_invalid_once()
    notifications.assert_awaited_once()
    assert notifications.await_args.args[0] == notice_ref

    assert events == [
        ("start", None),
        ("qr", "20000"),
        ("wait", None),
        ("sync", mode),
        ("close", None),
    ]


async def test_help_handler_returns_text(app: App):
    from nonebot.adapters.onebot.v11 import Adapter, Bot

    from nonebot_plugin_bilidyn import USAGE_TEXT
    from nonebot_plugin_bilidyn.bot.handlers.matcher import bili_cmd, bili_help_cmd

    event = private_event("/bili help")
    async with app.test_matcher([bili_cmd, bili_help_cmd]) as ctx:
        bot = ctx.create_bot(
            base=Bot,
            adapter=ctx.create_adapter(base=Adapter),
            self_id=str(event.self_id),
        )
        ctx.receive_event(bot, event)
        ctx.should_call_send(event, USAGE_TEXT)
        ctx.should_finished(bili_help_cmd)


async def test_login_denies_non_superuser(app: App):
    from nonebot.adapters.onebot.v11 import Adapter, Bot

    from nonebot_plugin_bilidyn.bot.handlers.matcher import bili_cmd, bili_login_cmd

    event = private_event("/bili login")
    async with app.test_matcher([bili_cmd, bili_login_cmd]) as ctx:
        bot = ctx.create_bot(
            base=Bot,
            adapter=ctx.create_adapter(base=Adapter),
            self_id=str(event.self_id),
        )
        ctx.receive_event(bot, event)
        ctx.should_not_pass_permission(bili_login_cmd)


def test_bili_command_supports_remaining_aliases():
    """测试保留的命令别名可用，help 不再保留别名。"""
    from nonebot_plugin_bilidyn.bot.handlers.matcher import bili_cmd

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


@pytest.mark.asyncio
@pytest.mark.parametrize("command", ["new", "unsub"])
@pytest.mark.parametrize("local_subscription", [False, True])
async def test_command_matches_names_only_in_current_scene(
    monkeypatch, tmp_path, command, local_subscription
):
    from nonebot.exception import FinishedException
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.bot.handlers import dynamics, subscriptions
    from nonebot_plugin_bilidyn.bot.handlers.scene import SubscriptionContext
    from nonebot_plugin_bilidyn.infra.storage import BiliStorage
    from nonebot_plugin_bilidyn.models import TargetState

    manager = BiliStorage(tmp_path)
    context = SubscriptionContext(
        SceneRef("QQClient", SceneKind.GROUP, "10001"), "当前群聊"
    )
    other = SceneRef("QQClient", SceneKind.GROUP, "10002")
    manager.add_destination_subscription(other, TargetState(uid=2, name="隔壁主播"))
    if local_subscription:
        manager.add_destination_subscription(
            context.ref, TargetState(uid=1, name="测试UP")
        )
    module = dynamics if command == "new" else subscriptions
    monkeypatch.setattr(module.runtime, "get_storage", lambda: manager)
    monkeypatch.setattr(module, "resolve_subscription_context", lambda *_: context)
    matcher = (
        dynamics.bili_new_cmd if command == "new" else subscriptions.bili_unsub_cmd
    )
    send = AsyncMock()
    monkeypatch.setattr(matcher, "send", send)
    args = {
        "bot": None,
        "event": None,
        "session": None,
        "uid": SimpleNamespace(result="隔壁主播"),
    }
    if command == "new":
        handler = dynamics.handle_new_dynamic

    else:
        handler = subscriptions.handle_unsub
    with pytest.raises(FinishedException):
        await handler(**args)
    send.assert_awaited_once()
    expected = "未找到" if local_subscription else "没有可用于名称匹配的订阅"
    assert expected in send.await_args.args[0]
    assert manager.has_destination_subscription(other, 2)


@pytest.mark.asyncio
@pytest.mark.parametrize("handler_name", ["handle_sub", "handle_unsub", "handle_list"])
async def test_private_subscription_commands_reject_before_accessing_data(
    monkeypatch, handler_name
):
    from nonebot_plugin_uninfo import SceneType

    from nonebot_plugin_bilidyn.bot.handlers import matcher, subscriptions

    class FinishSignal(Exception):
        pass

    async def fake_finish(message=""):
        raise FinishSignal(message)

    monkeypatch.setattr(matcher.bili_cmd, "finish", fake_finish)
    kwargs = {
        "bot": SimpleNamespace(),
        "event": SimpleNamespace(),
        "session": SimpleNamespace(scene=SimpleNamespace(type=SceneType.PRIVATE)),
    }
    monkeypatch.setattr(
        subscriptions.runtime,
        "get_storage",
        lambda: pytest.fail("拒绝私聊前不应取存储"),
    )

    with pytest.raises(FinishSignal, match="仅支持在群聊或文字频道中管理订阅"):
        await getattr(subscriptions, handler_name)(**kwargs)


@pytest.mark.parametrize("render_fails", [False, True])
async def test_new_numeric_uid_sends_card_or_text_without_scene(
    monkeypatch, tmp_path, render_fails
):
    from nonebot.exception import FinishedException
    from nonebot_plugin_alconna.uniseg import Image, UniMessage

    from nonebot_plugin_bilidyn.bot.handlers import dynamics
    from nonebot_plugin_bilidyn.infra.storage import BiliStorage

    from .fake import dynamic_item

    items = [dynamic_item(123, i, str(i)) for i in range(1, 7)]
    items[0]["modules"]["module_dynamic"]["major"] = {
        "type": "MAJOR_TYPE_ARCHIVE",
        "archive": {"title": "测试视频"},
    }
    fetch = AsyncMock(return_value={"items": items})
    render = AsyncMock(
        side_effect=OSError if render_fails else None, return_value=b"png"
    )
    renderer = SimpleNamespace(render_dynamic_card=render)
    storage = BiliStorage(tmp_path)
    monkeypatch.setattr(dynamics.runtime, "get_storage", lambda: storage)
    monkeypatch.setattr(
        dynamics.runtime,
        "get_bili_client",
        lambda: SimpleNamespace(get_user_dynamics_new=fetch),
    )
    monkeypatch.setattr(dynamics.runtime, "get_card_renderer", lambda: renderer)
    sent = []

    async def capture(message, **kwargs):
        sent.append(message)

    monkeypatch.setattr(UniMessage, "send", capture)
    with pytest.raises(FinishedException):
        await dynamics.handle_new_dynamic(
            None,
            None,
            uid=SimpleNamespace(result=" 123 "),
            count=SimpleNamespace(result=9),
            session=None,
        )
    fetch.assert_awaited_once_with(123, None, offset="")
    assert len(sent) == 5
    for i, message in enumerate(sent, start=1):
        assert message.has(Image) != render_fails
        assert f"https://t.bilibili.com/{i}" in message.extract_plain_text()
    if render_fails:
        assert "测试视频" in sent[0].extract_plain_text()


def test_each_command_registers_its_handler_once():
    from nonebot_plugin_bilidyn.bot.handlers import (
        dynamics,
        help,
        login,
        matcher,
        subscriptions,
    )

    commands = [
        (matcher.bili_help_cmd, help.handle_help),
        (matcher.bili_sub_cmd, subscriptions.handle_sub),
        (matcher.bili_unsub_cmd, subscriptions.handle_unsub),
        (matcher.bili_list_cmd, subscriptions.handle_list),
        (matcher.bili_new_cmd, dynamics.handle_new_dynamic),
        (matcher.bili_login_cmd, login.handle_login),
    ]
    for command, handler in commands:
        assert [dependency.call for dependency in command.handlers].count(handler) == 1


@pytest.mark.parametrize("kind", ["PRIVATE", "GROUP", "GUILD", "CHANNEL_TEXT", None])
async def test_registered_login_only_allows_recognized_private_session(
    app: App, monkeypatch, kind
):
    from nonebot import get_driver
    from nonebot.adapters.onebot.v11 import Adapter, Bot
    from nonebot_plugin_uninfo import Scene, SceneType, Session, User
    from nonebot_plugin_uninfo.params import INFO_FETCHER_MAPPING

    from nonebot_plugin_bilidyn.bot import runtime
    from nonebot_plugin_bilidyn.bot.handlers import matcher
    from nonebot_plugin_bilidyn.services.qr_login import QrLoginInProgressError

    event = private_event("/bili login")
    monkeypatch.setattr(get_driver().config, "superusers", {str(event.user_id)})
    session = (
        None
        if kind is None
        else Session(
            self_id=str(event.self_id),
            adapter=Adapter.get_name(),
            scope="QQClient",
            user=User(str(event.user_id)),
            scene=Scene(str(event.user_id), SceneType[kind]),
        )
    )
    monkeypatch.setitem(
        INFO_FETCHER_MAPPING,
        Adapter.get_name(),
        SimpleNamespace(fetch=AsyncMock(return_value=session)),
    )
    qr = SimpleNamespace(start=AsyncMock(side_effect=QrLoginInProgressError))
    monkeypatch.setattr(runtime, "get_qr_login_service", lambda: qr)
    async with app.test_matcher([matcher.bili_cmd, matcher.bili_login_cmd]) as ctx:
        adapter = ctx.create_adapter(base=Adapter)
        monkeypatch.setattr(type(adapter), "get_name", staticmethod(Adapter.get_name))
        bot = ctx.create_bot(base=Bot, adapter=adapter, self_id=str(event.self_id))
        ctx.receive_event(bot, event)
        ctx.should_pass_permission(matcher.bili_login_cmd)
        if kind == "PRIVATE":
            ctx.should_pass_rule(matcher.bili_login_cmd)
            ctx.should_call_send(event, "已有二维码登录正在进行，请稍后再试")
            ctx.should_finished(matcher.bili_login_cmd)
        else:
            ctx.should_not_pass_rule(matcher.bili_login_cmd)
    assert qr.start.await_count == int(kind == "PRIVATE")


@pytest.mark.parametrize("follow_fails", [False, True])
async def test_follow_feed_subscription_changes_are_persisted(
    monkeypatch, tmp_path, follow_fails
):
    from bilibili_api import Credential
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.bot import runtime
    from nonebot_plugin_bilidyn.bot.handlers import matcher, subscriptions
    from nonebot_plugin_bilidyn.bot.handlers.scene import SubscriptionContext
    from nonebot_plugin_bilidyn.infra.storage import BiliStorage
    from nonebot_plugin_bilidyn.services.subscriptions import SubscriptionService

    storage = BiliStorage(tmp_path)
    storage.save_credential(Credential(sessdata="session"))
    scenes = [
        SceneRef("QQClient", SceneKind.GROUP, "10001"),
        SceneRef("Discord", SceneKind.CHANNEL_TEXT, "30001"),
    ]
    calls = []

    async def user_info(uid, credential):
        calls.append(("fetch", uid))
        return {"name": "UP"}

    async def follow(uid, credential):
        calls.append(("follow", uid))
        assert not BiliStorage(tmp_path).has_target_subscribers(uid)
        if follow_fails:
            raise RuntimeError("follow failed")
        return True

    client = SimpleNamespace(get_user_info=user_info, ensure_user_followed=follow)
    service = SubscriptionService(storage, client)
    monkeypatch.setattr(runtime, "get_storage", lambda: storage)
    monkeypatch.setattr(runtime, "get_subscription_service", lambda: service)
    monkeypatch.setattr(
        runtime, "get_config", lambda: SimpleNamespace(bili_dynamic_mode="follow_feed")
    )
    monkeypatch.setattr(
        subscriptions,
        "resolve_subscription_context",
        lambda bot, session, event: SubscriptionContext(session, "当前群聊"),
    )

    from nonebot.exception import FinishedException

    reply = AsyncMock()
    monkeypatch.setattr(matcher.bili_sub_cmd, "send", reply)
    monkeypatch.setattr(matcher.bili_unsub_cmd, "send", reply)
    for group in scenes:
        with pytest.raises(FinishedException):
            await subscriptions.handle_sub(
                None, None, uid=SimpleNamespace(result=1), session=group
            )
        if follow_fails:
            assert "订阅失败" in reply.await_args.args[0]
            assert not BiliStorage(tmp_path).has_target_subscribers(1)
            assert calls == [("fetch", 1), ("follow", 1)]
            return
        assert BiliStorage(tmp_path).has_destination_subscription(group, 1)
    for group in scenes:
        with pytest.raises(FinishedException):
            await subscriptions.handle_unsub(
                None, None, uid=SimpleNamespace(result="1"), session=group
            )
        assert not BiliStorage(tmp_path).has_destination_subscription(group, 1)
    assert calls == [("fetch", 1), ("follow", 1), ("fetch", 1)]


def test_resolve_subscription_context_uses_uniref_capability(monkeypatch):
    """测试文本频道由 UniRef 的实际解析和发送能力决定是否可订阅。"""
    from nonebot_plugin_uninfo import SceneType
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.bot.handlers.scene import resolve_subscription_context

    ref = SceneRef("FuturePlatform", SceneKind.CHANNEL_TEXT, "channel-1")
    bot = SimpleNamespace(
        self_id="bot-1",
        adapter=SimpleNamespace(get_name=lambda: "Future Adapter"),
    )
    session = SimpleNamespace(scene=SimpleNamespace(type=SceneType.CHANNEL_TEXT))
    target_calls: list[tuple[object, object]] = []

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.handlers.scene.get_scene_ref",
        lambda *_args: ref,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.handlers.scene.ref_to_target",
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

    from nonebot_plugin_bilidyn.bot.handlers.scene import (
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
        "nonebot_plugin_bilidyn.bot.handlers.scene.get_scene_ref",
        lambda *_args: ref,
    )

    def fail_to_build_target(*_args, **_kwargs):
        raise TargetUnavailableError("not routable yet")

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.handlers.scene.ref_to_target",
        fail_to_build_target,
    )

    with pytest.raises(SubscriptionSceneError, match="当前会话暂不支持订阅"):
        resolve_subscription_context(bot, session, SimpleNamespace())


def test_dynamic_mode_config_accepts_only_two_routes():
    """验证动态来源的公开配置值域。"""
    from nonebot_plugin_bilidyn.config import Config

    assert Config(bili_dynamic_mode="per_up").bili_dynamic_mode == "per_up"
    assert Config(bili_dynamic_mode="follow_feed").bili_dynamic_mode == "follow_feed"
    with pytest.raises(ValidationError):
        Config(bili_dynamic_mode="auto")  # type: ignore[arg-type]


def test_render_config_validates_theme_colors():
    """验证多主题色归一化与非法颜色处理。"""
    from nonebot_plugin_bilidyn.config import Config

    assert (
        Config(bili_theme_color="#FB7299； #00A1D6").bili_theme_color
        == "#FB7299;#00A1D6"
    )
    with pytest.raises(ValidationError):
        Config(bili_theme_color="blue")
