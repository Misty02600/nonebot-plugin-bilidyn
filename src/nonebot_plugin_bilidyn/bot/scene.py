"""命令所处会话的场景识别与群推送目标绑定。"""

from nonebot.adapters import Bot, Event
from nonebot_plugin_alconna.uniseg import get_target
from nonebot_plugin_uninfo import Session

from ..infra.data_manager import data_manager


def resolve_group_id(session: Session) -> str | None:
    if session.group:
        return session.group.id
    return None


def bind_current_group_target(session: Session, event: Event, bot: Bot) -> str | None:
    """识别当前群聊，并保存后续主动推送所需的目标。"""
    group_id = resolve_group_id(session)
    if group_id is None:
        return None
    data_manager.bind_group_target(group_id, get_target(event, bot))
    return group_id
