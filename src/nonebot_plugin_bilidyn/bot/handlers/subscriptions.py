"""订阅、退订和订阅列表命令处理器。"""

import time

from nonebot import logger
from nonebot.adapters import Bot, Event
from nonebot_plugin_alconna import Query
from nonebot_plugin_uninfo import Session, UniSession

from ...core.data_models import TargetState, coerce_int
from ...core.profile import (
    extract_live_room_id_from_user_info,
    extract_profile_from_user_info,
    format_profile_summary,
)
from ...dependencies import (
    AuthServiceDep,
    BiliClientDep,
    CheckConfigDep,
    DataManagerDep,
)
from ...infra.auth import AuthService, is_login_invalid_error
from ...infra.bili_client import BiliClient
from ...infra.data_manager import DataManager
from ..matcher import (
    bili_cmd,
    bili_list_cmd,
    bili_sub_cmd,
    bili_unsub_cmd,
)
from ..scene import (
    SubscriptionContext,
    SubscriptionSceneError,
    resolve_subscription_context,
)
from ..target_resolution import resolve_uid_input_or_finish

_LOGIN_INVALID_FINISH_MESSAGE = "登录已失效，请执行 bili login 重新登录"


async def _fetch_target_state(
    uid: int,
    auth_service: AuthService,
    bili_client: BiliClient,
) -> TargetState:
    """拉取并初始化订阅目标状态。"""
    subscribed_ts = int(time.time())
    credential = auth_service.get_credential()
    info = await bili_client.get_user_info(uid, credential)
    profile = extract_profile_from_user_info(info)
    live_room_id = extract_live_room_id_from_user_info(info)

    last_dynamic_ts = subscribed_ts
    try:
        dynamics = await bili_client.get_user_dynamics_new(uid, credential, offset="")
        items = dynamics.get("items", []) if dynamics else []
        if items:
            fetched_dynamic_ts = coerce_int(
                items[0].get("modules", {}).get("module_author", {}).get("pub_ts", 0)
            )
            if fetched_dynamic_ts > 0:
                last_dynamic_ts = fetched_dynamic_ts
    except Exception as exc:
        if is_login_invalid_error(exc):
            raise
        logger.exception("初始化动态时间戳失败")

    return profile.to_target_state(
        uid=uid,
        fallback_name=str(info.get("name") or uid),
        live_room_id=live_room_id,
        last_dynamic_ts=last_dynamic_ts,
    )


async def _require_subscription_context(
    bot: Bot,
    event: Event,
    session: Session,
) -> SubscriptionContext:
    try:
        return resolve_subscription_context(bot, session, event)
    except SubscriptionSceneError as exc:
        detail = exc.__cause__ or exc
        logger.warning(f"无法建立当前订阅归属: {detail}")
        await bili_cmd.finish(str(exc))
        raise RuntimeError("unreachable") from exc


def _format_subscriptions(
    context: SubscriptionContext,
    data_manager: DataManager,
) -> str:
    subscriptions = data_manager.list_destination_subscriptions(context.ref)
    if not subscriptions:
        return f"{context.label}没有任何订阅"

    lines = [f"{context.label}的订阅列表："]
    for index, (target, _) in enumerate(subscriptions, start=1):
        status = " 🔴直播中" if target.is_living else ""
        lines.append(f"{index}. {target.name}({target.uid}){status}")
        summary = format_profile_summary(target)
        if summary:
            lines.append(f"   {summary}")
    return "\n".join(lines)


@bili_list_cmd.handle()
async def handle_list(
    bot: Bot,
    event: Event,
    data_manager: DataManagerDep,
    session: Session = UniSession(),
) -> None:
    context = await _require_subscription_context(bot, event, session)
    await bili_list_cmd.finish(_format_subscriptions(context, data_manager))


@bili_sub_cmd.handle()
async def handle_sub(
    bot: Bot,
    event: Event,
    check_config: CheckConfigDep,
    data_manager: DataManagerDep,
    bili_client: BiliClientDep,
    auth_service: AuthServiceDep,
    uid: Query[int] = Query("sub.uid", 0),
    session: Session = UniSession(),
) -> None:
    context = await _require_subscription_context(bot, event, session)

    try:
        is_first_global_subscription = not data_manager.has_target_subscribers(
            uid.result
        )
        target = await _fetch_target_state(
            uid.result,
            auth_service,
            bili_client,
        )
        if (
            check_config.dynamic_mode == "follow_feed"
            and is_first_global_subscription
            and not data_manager.has_target_subscribers(uid.result)
        ):
            credential = auth_service.get_credential()
            if credential is None:
                raise RuntimeError("关注流订阅缺少有效的 B 站登录凭据")
            await bili_client.ensure_user_followed(uid.result, credential)
        added = data_manager.add_destination_subscription(
            context.ref,
            target,
        )
    except Exception as exc:
        if is_login_invalid_error(exc):
            await auth_service.notify_login_invalid_once()
            logger.warning("订阅时发现 B 站登录已失效")
            await bili_sub_cmd.finish(_LOGIN_INVALID_FINISH_MESSAGE)
        logger.exception("订阅失败")
        await bili_sub_cmd.finish("订阅失败，请检查 UID 或登录状态")

    if added:
        await bili_sub_cmd.finish(f"已订阅 {target.name}({target.uid})")
    await bili_sub_cmd.finish(f"{context.label}已经订阅过 {uid.result}")


@bili_unsub_cmd.handle()
async def handle_unsub(
    bot: Bot,
    event: Event,
    data_manager: DataManagerDep,
    uid: Query[str] = Query("unsub.uid", ""),
    session: Session = UniSession(),
) -> None:
    context = await _require_subscription_context(bot, event, session)
    resolved_uid = await resolve_uid_input_or_finish(
        uid.result,
        data_manager,
        ref=context.ref,
    )
    removed = data_manager.remove_destination_subscription(context.ref, resolved_uid)

    if removed:
        await bili_unsub_cmd.finish(f"已取消订阅 {resolved_uid}")
    await bili_unsub_cmd.finish(f"{context.label}未订阅 {resolved_uid}")
