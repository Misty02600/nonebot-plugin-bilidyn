"""订阅场景识别与主动发送 Bot 路由。"""

from dataclasses import dataclass

from nonebot.adapters import Bot, Event
from nonebot_plugin_uninfo import SceneType, Session
from nonebot_plugin_uniref import (
    RefUnavailableError,
    TargetUnavailableError,
    get_scene_ref,
    ref_to_target,
)

from ...models import SubscriptionRef

_SUBSCRIBABLE_SCENE_TYPES = frozenset({SceneType.GROUP, SceneType.CHANNEL_TEXT})


class SubscriptionSceneError(ValueError):
    """当前事件不能形成稳定且可发送的订阅归属。"""


@dataclass(frozen=True, slots=True)
class SubscriptionContext:
    """当前事件对应的订阅归属。"""

    ref: SubscriptionRef
    label: str


def resolve_subscription_context(
    bot: Bot,
    session: Session,
    event: Event,
) -> SubscriptionContext:
    """把当前事件解析为可持久化、可主动发送的订阅归属。

    Raises:
        SubscriptionSceneError: 当前场景种类不支持订阅，或 UniRef 暂时无法
            为它建立稳定且可发送的引用。
    """
    scene_type = session.scene.type
    if scene_type not in _SUBSCRIBABLE_SCENE_TYPES:
        raise SubscriptionSceneError("仅支持在群聊或文字频道中管理订阅")

    try:
        ref = get_scene_ref(bot, session, event)
        label = "当前群聊" if scene_type is SceneType.GROUP else "当前频道"
        ref_to_target(ref, bot=bot)
    except (
        RefUnavailableError,
        TargetUnavailableError,
        TypeError,
        ValueError,
    ) as exc:
        raise SubscriptionSceneError("当前会话暂不支持订阅") from exc

    return SubscriptionContext(
        ref=ref,
        label=label,
    )
