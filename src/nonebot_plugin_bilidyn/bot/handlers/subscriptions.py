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
from ...infra.auth import (
    get_credential,
    is_login_invalid_error,
    notify_login_invalid_once,
    reset_login_invalid_notify_state,
)
from ...infra.bili_client import (
    ensure_user_followed,
    get_user_dynamics_new,
    get_user_info,
)
from ...infra.data_manager import data_manager
from ..matcher import (
    DynamicRoutePolicyDep,
    bili_list_cmd,
    bili_sub_cmd,
    bili_unsub_cmd,
)
from ..scene import bind_current_group_target
from ..target_resolution import resolve_uid_input_or_finish

_LOGIN_INVALID_FINISH_MESSAGE = "登录已失效，请执行 bili login 重新登录"


async def _fetch_target_state(uid: int) -> TargetState:
    """拉取并初始化订阅目标状态。"""
    subscribed_ts = int(time.time())
    credential = get_credential()
    info = await get_user_info(uid, credential)
    reset_login_invalid_notify_state()
    profile = extract_profile_from_user_info(info)
    live_room_id = extract_live_room_id_from_user_info(info)

    last_dynamic_ts = subscribed_ts
    try:
        dynamics = await get_user_dynamics_new(uid, credential, offset="")
        reset_login_invalid_notify_state()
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


def _format_group_subs(group_id: str) -> str:
    subs = data_manager.list_group_subscriptions(group_id)
    if not subs:
        return f"群 {group_id} 当前没有任何订阅"
    lines = [f"群 {group_id} 的订阅列表："]
    for index, (target, _) in enumerate(subs, start=1):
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
    session: Session = UniSession(),
) -> None:
    group_id = bind_current_group_target(session, event, bot)
    assert group_id is not None
    await bili_list_cmd.finish(_format_group_subs(group_id))


@bili_sub_cmd.handle()
async def handle_sub(
    bot: Bot,
    event: Event,
    route_policy: DynamicRoutePolicyDep,
    uid: Query[int] = Query("sub.uid", 0),
    session: Session = UniSession(),
) -> None:
    group_id = bind_current_group_target(session, event, bot)
    assert group_id is not None
    try:
        is_first_global_subscription = data_manager.get_target(uid.result) is None
        target = await _fetch_target_state(uid.result)
        if (
            route_policy.dynamic_mode == "follow_feed"
            and is_first_global_subscription
            and data_manager.get_target(uid.result) is None
        ):
            credential = get_credential()
            if credential is None:
                raise RuntimeError("关注流订阅缺少有效的 B 站登录凭据")
            await ensure_user_followed(uid.result, credential)
            reset_login_invalid_notify_state()
        added = data_manager.add_group_subscription(group_id, target)
    except Exception as exc:
        if is_login_invalid_error(exc):
            await notify_login_invalid_once()
            logger.warning("群订阅时发现 B 站登录已失效")
            await bili_sub_cmd.finish(_LOGIN_INVALID_FINISH_MESSAGE)
        logger.exception("群订阅失败")
        await bili_sub_cmd.finish("订阅失败，请检查 UID 或登录状态")

    if added:
        await bili_sub_cmd.finish(f"已订阅 {target.name}({target.uid})")
    await bili_sub_cmd.finish(f"本群已经订阅过 {uid.result}")


@bili_unsub_cmd.handle()
async def handle_unsub(
    bot: Bot,
    event: Event,
    uid: Query[str] = Query("unsub.uid", ""),
    session: Session = UniSession(),
) -> None:
    group_id = bind_current_group_target(session, event, bot)
    assert group_id is not None
    resolved_uid = await resolve_uid_input_or_finish(
        uid.result,
        group_id=group_id,
    )

    removed = data_manager.remove_group_subscription(group_id, resolved_uid)

    if removed:
        await bili_unsub_cmd.finish(f"已取消订阅 {resolved_uid}")
    await bili_unsub_cmd.finish(f"本群未订阅 {resolved_uid}")
