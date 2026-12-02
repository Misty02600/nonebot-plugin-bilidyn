"""订阅、退订和订阅列表命令处理器。"""

from nonebot import logger
from nonebot.adapters import Bot, Event
from nonebot_plugin_alconna import Query
from nonebot_plugin_uninfo import Session, UniSession

from ...models import is_login_invalid_error
from ...services.subscriptions import (
    MissingCredentialError,
    TargetResolutionError,
    match_target_name,
)
from .. import runtime
from ..messages import format_profile_summary
from .matcher import bili_cmd, bili_list_cmd, bili_sub_cmd, bili_unsub_cmd
from .scene import (
    SubscriptionContext,
    SubscriptionSceneError,
    resolve_subscription_context,
)

_LOGIN_INVALID_FINISH_MESSAGE = "登录已失效，请执行 bili login 重新登录"


async def _require_subscription_context(
    bot: Bot,
    event: Event,
    session: Session,
) -> SubscriptionContext:
    """识别订阅所属的会话；不支持当前场景时向用户说明并结束命令。"""
    try:
        return resolve_subscription_context(bot, session, event)
    except SubscriptionSceneError as exc:
        logger.warning(f"识别订阅场景失败：{exc!r}")
        await bili_cmd.finish(str(exc))


@bili_list_cmd.handle()
async def handle_list(
    bot: Bot,
    event: Event,
    session: Session = UniSession(),
) -> None:
    context = await _require_subscription_context(bot, event, session)
    subscriptions = runtime.get_storage().list_destination_subscriptions(context.ref)
    if not subscriptions:
        await bili_list_cmd.finish(f"{context.label}没有任何订阅")

    lines = [f"{context.label}的订阅列表："]
    for index, target in enumerate(subscriptions, start=1):
        status = " 🔴直播中" if target.is_living else ""
        lines.append(f"{index}. {target.name}({target.uid}){status}")
        summary = format_profile_summary(target)
        if summary:
            lines.append(f"   {summary}")
    await bili_list_cmd.finish("\n".join(lines))


@bili_sub_cmd.handle()
async def handle_sub(
    bot: Bot,
    event: Event,
    uid: Query[int] = Query("sub.uid", 0),
    session: Session = UniSession(),
) -> None:
    context = await _require_subscription_context(bot, event, session)

    if uid.result <= 0:
        await bili_sub_cmd.finish("UP 主 UID 必须是正整数")

    try:
        added, target = await runtime.get_subscription_service().subscribe(
            context.ref, uid.result, runtime.get_config().bili_dynamic_mode
        )
    except MissingCredentialError as exc:
        logger.warning(f"订阅 UP 主 {uid.result} 失败：{exc!r}")
        await bili_sub_cmd.finish("订阅失败，请检查 UID 或登录状态")
    except Exception as exc:
        if is_login_invalid_error(exc):
            await runtime.get_auth_service().notify_login_invalid_once()
            logger.warning(f"订阅 UP 主 {uid.result} 时登录已失效：{exc!r}")
            await bili_sub_cmd.finish(_LOGIN_INVALID_FINISH_MESSAGE)
        logger.exception(f"订阅 UP 主 {uid.result} 失败")
        await bili_sub_cmd.finish("订阅失败，请检查 UID 或登录状态")

    if added:
        await bili_sub_cmd.finish(f"已订阅 {target.name}({target.uid})")
    await bili_sub_cmd.finish(f"{context.label}已经订阅过 {uid.result}")


@bili_unsub_cmd.handle()
async def handle_unsub(
    bot: Bot,
    event: Event,
    uid: Query[str] = Query("unsub.uid", ""),
    session: Session = UniSession(),
) -> None:
    context = await _require_subscription_context(bot, event, session)
    storage = runtime.get_storage()
    query = uid.result.strip()
    if not query:
        await bili_unsub_cmd.finish("请输入 UID 或当前会话已订阅的名称")
    try:
        resolved_uid = int(query)
    except ValueError:
        subscriptions = storage.list_destination_subscriptions(context.ref)
        if not subscriptions:
            await bili_unsub_cmd.finish(
                f"{context.label}没有可用于名称匹配的订阅，请改用 UID"
            )
        names = {target.uid: target.name for target in subscriptions}
        try:
            resolved_uid = match_target_name(query, names)
        except TargetResolutionError as exc:
            await bili_unsub_cmd.finish(str(exc))

    removed = storage.remove_destination_subscription(context.ref, resolved_uid)

    if removed:
        await bili_unsub_cmd.finish(f"已取消订阅 {resolved_uid}")
    await bili_unsub_cmd.finish(f"{context.label}未订阅 {resolved_uid}")
