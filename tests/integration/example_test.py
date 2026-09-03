"""集成测试。"""

from types import SimpleNamespace

import pytest
from nonebot.adapters.onebot.v11 import GroupMessageEvent, Message, PrivateMessageEvent
from nonebot.adapters.onebot.v11.event import Sender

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


def _create_group_event(message: str, group_id: int = 10001) -> GroupMessageEvent:
    """构造群聊消息事件。"""
    return GroupMessageEvent(
        time=0,
        self_id=10000,
        post_type="message",
        sub_type="normal",
        user_id=20000,
        message_type="group",
        message_id=next(_msg_ids),
        message=Message(message),
        original_message=Message(message),
        raw_message=message,
        font=0,
        sender=Sender(user_id=20000, nickname="tester", role="admin"),
        to_me=True,
        group_id=group_id,
    )


@pytest.mark.asyncio
async def test_startup_runs_credential_check_before_scheduler(monkeypatch):
    """测试插件启动时先推进本地水位，再执行网络步骤并注册任务。"""
    from nonebot_plugin_bilidyn.bot import lifecycle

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

    def fake_setup_scheduler() -> None:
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
    monkeypatch.setattr(lifecycle, "get_data_manager", lambda: data_manager)
    monkeypatch.setattr(lifecycle, "get_auth_service", lambda: auth_service)
    monkeypatch.setattr(
        lifecycle,
        "get_live_room_sync_service",
        lambda: live_room_sync_service,
    )
    monkeypatch.setattr(
        lifecycle,
        "get_follow_sync_service",
        lambda: follow_sync_service,
    )
    monkeypatch.setattr(lifecycle.time, "time", lambda: 123)
    monkeypatch.setattr(lifecycle, "setup_scheduler", fake_setup_scheduler)

    await lifecycle.startup()

    assert calls == [
        "watermark:123",
        "credential",
        "live-rooms:credential",
        "follows:credential",
        "scheduler",
    ]


@pytest.mark.asyncio
async def test_bili_login_handler_activates_credential_for_private_ref(monkeypatch):
    """测试登录处理器保存触发私聊，并始终释放全局登录流程。"""
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.bot import matcher
    from nonebot_plugin_bilidyn.bot.handlers import login
    from nonebot_plugin_bilidyn.bot.scene import SubscriptionContext
    from nonebot_plugin_bilidyn.config import CheckConfig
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
            CheckConfig(dynamic_mode="per_up"),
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
