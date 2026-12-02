from itertools import count

from nonebot.adapters.onebot.v11 import Message, PrivateMessageEvent
from nonebot.adapters.onebot.v11.event import Sender

_msg_ids = count(1)


def private_event(message: str) -> PrivateMessageEvent:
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


def dynamic_item(uid: int, pub_ts: int, dynamic_id: str) -> dict:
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
