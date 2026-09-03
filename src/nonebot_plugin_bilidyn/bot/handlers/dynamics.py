"""主动查询最新动态的命令处理器。"""

from nonebot import logger
from nonebot.adapters import Bot, Event
from nonebot_plugin_alconna import Query
from nonebot_plugin_alconna.uniseg import UniMessage
from nonebot_plugin_uninfo import Session, UniSession

from ...dependencies import (
    AuthServiceDep,
    BiliClientDep,
    CardRendererDep,
    DataManagerDep,
)
from ...infra.auth import AuthService, is_login_invalid_error
from ...infra.bili_client import BiliClient
from ...infra.data_manager import DataManager
from ...render.messages import CardRenderer
from ..matcher import bili_new_cmd
from ..scene import SubscriptionSceneError, resolve_subscription_context
from ..target_resolution import resolve_uid_input_or_finish

_MAX_QUERY_DYNAMIC_COUNT = 5
_LOGIN_INVALID_FINISH_MESSAGE = "登录已失效，请执行 bili login 重新登录"


async def _fetch_latest_dynamic_messages(
    uid: int,
    data_manager: DataManager,
    bili_client: BiliClient,
    auth_service: AuthService,
    card_renderer: CardRenderer,
    count: int = 1,
) -> list[UniMessage]:
    """主动获取某位 UP 主的最新动态（原插件默认图文样式）。"""
    normalized_count = max(1, min(count, _MAX_QUERY_DYNAMIC_COUNT))
    credential = auth_service.get_credential()
    result = await bili_client.get_user_dynamics_new(uid, credential, offset="")
    if not result:
        return []

    items: list[dict] = result.get("items", [])
    if not items:
        return []

    target = data_manager.get_target(uid)
    messages: list[UniMessage] = []
    for item in items[:normalized_count]:
        built = await card_renderer.build_dynamic_push_message(
            item,
            target,
            str(uid),
        )
        messages.append(built if isinstance(built, UniMessage) else UniMessage(built))
    return messages


@bili_new_cmd.handle()
async def handle_new_dynamic(
    bot: Bot,
    event: Event,
    data_manager: DataManagerDep,
    bili_client: BiliClientDep,
    auth_service: AuthServiceDep,
    card_renderer: CardRendererDep,
    uid: Query[str] = Query("new.uid", ""),
    count: Query[int] = Query("new.count", 1),
    session: Session = UniSession(),
) -> None:
    ref = None
    try:
        int(uid.result.strip())
    except ValueError:
        try:
            ref = resolve_subscription_context(bot, session, event).ref
        except SubscriptionSceneError:
            pass
    resolved_uid = await resolve_uid_input_or_finish(
        uid.result,
        data_manager,
        ref=ref,
    )
    try:
        messages = await _fetch_latest_dynamic_messages(
            resolved_uid,
            data_manager,
            bili_client,
            auth_service,
            card_renderer,
            count.result,
        )
    except Exception as exc:
        if is_login_invalid_error(exc):
            await auth_service.notify_login_invalid_once()
            logger.warning("主动获取最新动态时发现 B 站登录已失效")
            await bili_new_cmd.finish(_LOGIN_INVALID_FINISH_MESSAGE)
        logger.exception("主动获取最新动态失败")
        await bili_new_cmd.finish("获取动态失败，请检查 UID 或登录状态")

    if not messages:
        await bili_new_cmd.finish("未找到动态")

    for msg in messages:
        await msg.send()
    await bili_new_cmd.finish()
