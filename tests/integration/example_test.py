"""集成测试。"""

import pytest
from nonebot.adapters.onebot.v11 import Adapter as OneBotV11Adapter
from nonebot.adapters.onebot.v11 import Bot as OneBotV11Bot
from nonebot.adapters.onebot.v11 import GroupMessageEvent, Message, PrivateMessageEvent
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
    import nonebot_plugin_bilidyn as plugin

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

    async def fake_refresh_live_room_ids_on_startup(credential):
        calls.append(f"live-rooms:{credential}")

    async def fake_sync_followed_targets_on_startup(credential):
        calls.append(f"follows:{credential}")

    def fake_setup_scheduler() -> None:
        calls.append("scheduler")

    monkeypatch.setattr(plugin, "data_manager", FakeDataManager())
    monkeypatch.setattr(plugin.time, "time", lambda: 123)
    monkeypatch.setattr(plugin, "ensure_credential_valid", fake_ensure_credential_valid)
    monkeypatch.setattr(
        plugin,
        "sync_followed_targets_on_startup",
        fake_sync_followed_targets_on_startup,
    )
    monkeypatch.setattr(
        plugin,
        "refresh_live_room_ids_on_startup",
        fake_refresh_live_room_ids_on_startup,
    )
    monkeypatch.setattr(plugin, "setup_scheduler", fake_setup_scheduler)

    await plugin._startup()

    assert calls == [
        "watermark:123",
        "credential",
        "live-rooms:credential",
        "follows:credential",
        "scheduler",
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("message", ["bili", "bili help"])
async def test_bili_help_command_with_nonebug(app: App, message: str):
    """测试 bili 根命令和 help 子命令均返回帮助文本。"""
    from nonebot_plugin_bilidyn import USAGE_TEXT, command

    async with app.test_matcher([command.bili_cmd, command.bili_help_cmd]) as ctx:
        adapter = ctx.create_adapter(base=OneBotV11Adapter)
        bot = ctx.create_bot(base=OneBotV11Bot, adapter=adapter, self_id="10000")
        event = _create_private_event(message)

        ctx.receive_event(bot, event)
        ctx.should_call_send(event, USAGE_TEXT)
        ctx.should_finished(command.bili_help_cmd)
