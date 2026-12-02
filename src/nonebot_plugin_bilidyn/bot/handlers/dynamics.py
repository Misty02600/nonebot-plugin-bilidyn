"""主动查询最新动态的命令处理器。"""

from nonebot import logger
from nonebot.adapters import Bot, Event
from nonebot_plugin_alconna import Query
from nonebot_plugin_alconna.uniseg import UniMessage
from nonebot_plugin_uninfo import Session, UniSession

from ...infra.bili_client import BiliClient
from ...infra.render.cards import CardRenderer
from ...infra.storage import BiliStorage
from ...models import is_login_invalid_error
from ...services.subscriptions import (
    TargetResolutionError,
    match_target_name,
)
from .. import runtime
from ..messages import build_dynamic_push_message
from .matcher import bili_new_cmd
from .scene import SubscriptionSceneError, resolve_subscription_context

_MAX_QUERY_DYNAMIC_COUNT = 5
_LOGIN_INVALID_FINISH_MESSAGE = "登录已失效，请执行 bili login 重新登录"


async def _fetch_latest_dynamic_messages(
    uid: int,
    storage: BiliStorage,
    bili_client: BiliClient,
    renderer: CardRenderer,
    count: int = 1,
) -> list[UniMessage]:
    """主动获取某位 UP 主的最新动态（原插件默认图文样式）。"""
    normalized_count = max(1, min(count, _MAX_QUERY_DYNAMIC_COUNT))
    credential = storage.get_credential()
    result = await bili_client.get_user_dynamics_new(uid, credential, offset="")
    if not result:
        return []

    items: list[dict] = result.get("items", [])
    if not items:
        return []

    target = storage.get_target(uid)
    messages: list[UniMessage] = []
    for item in items[:normalized_count]:
        built = await build_dynamic_push_message(
            item,
            target,
            renderer,
            str(uid),
        )
        messages.append(built if isinstance(built, UniMessage) else UniMessage(built))
    return messages


@bili_new_cmd.handle()
async def handle_new_dynamic(
    bot: Bot,
    event: Event,
    uid: Query[str] = Query("new.uid", ""),
    count: Query[int] = Query("new.count", 1),
    session: Session = UniSession(),
) -> None:
    storage = runtime.get_storage()
    bili_client = runtime.get_bili_client()
    renderer = runtime.get_card_renderer()
    query = uid.result.strip()
    if not query:
        await bili_new_cmd.finish("请输入 UID 或当前会话已订阅的名称")
    try:
        resolved_uid = int(query)
    except ValueError:
        try:
            context = resolve_subscription_context(bot, session, event)
        except SubscriptionSceneError:
            await bili_new_cmd.finish("当前会话无法按名称匹配，请改用 UID")
        subscriptions = storage.list_destination_subscriptions(context.ref)
        if not subscriptions:
            await bili_new_cmd.finish(
                f"{context.label}没有可用于名称匹配的订阅，请改用 UID"
            )
        names = {target.uid: target.name for target in subscriptions}
        try:
            resolved_uid = match_target_name(query, names)
        except TargetResolutionError as exc:
            await bili_new_cmd.finish(str(exc))

    try:
        messages = await _fetch_latest_dynamic_messages(
            resolved_uid,
            storage,
            bili_client,
            renderer,
            count.result,
        )
    except Exception as exc:
        if is_login_invalid_error(exc):
            await runtime.get_auth_service().notify_login_invalid_once()
            logger.warning(f"查询 UP 主 {resolved_uid} 的最新动态时登录已失效：{exc!r}")
            await bili_new_cmd.finish(_LOGIN_INVALID_FINISH_MESSAGE)
        logger.exception(f"查询 UP 主 {resolved_uid} 的最新动态失败")
        await bili_new_cmd.finish("获取动态失败，请检查 UID 或登录状态")

    if not messages:
        await bili_new_cmd.finish("未找到动态")

    for msg in messages:
        await msg.send()
    await bili_new_cmd.finish()
