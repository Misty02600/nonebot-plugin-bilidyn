"""命令定义与事件处理。"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Annotated

from arclet.alconna import Alconna, Args, Subcommand
from nonebot import logger
from nonebot.adapters import Bot, Event
from nonebot.params import Depends
from nonebot.permission import SUPERUSER, Permission
from nonebot_plugin_alconna import Query, on_alconna
from nonebot_plugin_alconna.uniseg import UniMessage, get_target
from nonebot_plugin_uninfo import ADMIN, GROUP, Session, UniSession

from ..application.follow_sync import activate_login_credential
from ..core.data_models import (
    CredentialData,
    TargetState,
    coerce_int,
)
from ..core.profile import (
    extract_live_room_id_from_user_info,
    extract_profile_from_user_info,
    format_profile_summary,
)
from ..dependencies import get_dynamic_route_policy
from ..infra.auth import (
    get_credential,
    is_login_invalid_error,
    notify_login_invalid_once,
    reset_login_invalid_notify_state,
)
from ..infra.bili_client import (
    QrCodeLoginEvents,
    ensure_user_followed,
    get_user_dynamics_new,
    get_user_info,
)
from ..infra.data_manager import data_manager
from ..infra.qr_login import cancel_qr_login, poll_qr_login, start_qr_login
from ..policies import DynamicRoutePolicy
from ..runtime.group_runtime import cleanup_stale_groups, scan_stale_group_ids
from ..runtime.scheduler import build_dynamic_push_message

_LOGIN_POLL_INTERVAL_SECONDS = 3.0
_LOGIN_TIMEOUT_SECONDS = 180.0
_MAX_QUERY_DYNAMIC_COUNT = 5
_LOGIN_INVALID_FINISH_MESSAGE = "登录已失效，请执行 bili login 重新登录"
_MAX_CANDIDATES = 5
_SCORE_CUTOFF = 40.0
_AUTO_SELECT_SCORE = 88.0
_AUTO_SELECT_MARGIN = 8.0

bili_cmd = on_alconna(
    Alconna(
        "bili",
        Subcommand(
            "sub",
            Args["uid", int],
            alias=["add"],
            help_text="订阅当前群的 UP 主",
        ),
        Subcommand(
            "unsub",
            Args["uid", str],
            alias=["del"],
            help_text="取消当前群订阅",
        ),
        Subcommand(
            "list",
            help_text="查看当前群订阅列表",
        ),
        Subcommand(
            "clear",
            Args["confirm?", str],
            help_text="清理当前已失效的群推送配置",
        ),
        Subcommand("login", help_text="发起二维码登录"),
        Subcommand(
            "new",
            Args["uid", str]["count?", int],
            help_text="主动查看某位 UP 的最新动态",
        ),
        Subcommand("help", help_text="查看帮助文本"),
    ),
    block=False,
    auto_send_output=True,
)


async def _group_admin_or_superuser(
    bot: Bot,
    event: Event,
    session: Session | None = UniSession(),
) -> bool:
    if not await GROUP(bot, event) or session is None:
        return False
    return await SUPERUSER(bot, event) or await ADMIN()(bot, event)


GROUP_ADMIN_OR_SUPERUSER = Permission(_group_admin_or_superuser)
DynamicRoutePolicyDep = Annotated[
    DynamicRoutePolicy,
    Depends(get_dynamic_route_policy),
]

bili_help_cmd = bili_cmd.dispatch("help", or_not=True, block=True)
bili_new_cmd = bili_cmd.dispatch("new", block=True)
bili_list_cmd = bili_cmd.dispatch("list", permission=GROUP, block=True)
bili_login_cmd = bili_cmd.dispatch("login", permission=SUPERUSER, block=True)
bili_clear_cmd = bili_cmd.dispatch("clear", permission=SUPERUSER, block=True)
bili_sub_cmd = bili_cmd.dispatch(
    "sub",
    permission=GROUP_ADMIN_OR_SUPERUSER,
    block=True,
)
bili_unsub_cmd = bili_cmd.dispatch(
    "unsub",
    permission=GROUP_ADMIN_OR_SUPERUSER,
    block=True,
)


def _resolve_group_id(session: Session) -> str | None:
    if session.group:
        return session.group.id
    return None


def _help_text() -> str:
    from .. import USAGE_TEXT

    return USAGE_TEXT


async def _help_message() -> str | UniMessage:
    """返回纯文本帮助。"""
    return _help_text()


@dataclass(slots=True)
class UserMatchCandidate:
    """模糊匹配候选。"""

    uid: int
    name: str
    score: float


@dataclass(slots=True)
class UserResolveResult:
    """用户输入解析结果。"""

    uid: int | None = None
    error: str | None = None
    candidates: list[UserMatchCandidate] = field(default_factory=list)


def resolve_group_target(query: str, group_id: str | None) -> UserResolveResult:
    """将 UID / 名称解析为当前群内的订阅目标 UID。"""
    from rapidfuzz import fuzz, process

    normalized = query.strip()
    if not normalized:
        return UserResolveResult(error="请输入 UID 或当前群已订阅的名称")

    try:
        return UserResolveResult(uid=int(normalized))
    except ValueError:
        pass

    if group_id is None:
        return UserResolveResult(error="当前仅支持在群聊中按名称匹配，请改用 UID")

    subscriptions = data_manager.list_group_subscriptions(group_id)
    if not subscriptions:
        return UserResolveResult(error="当前群没有可用于名称匹配的订阅，请改用 UID")

    exact_matches = [
        UserMatchCandidate(uid=target.uid, name=target.name, score=100.0)
        for target, _ in subscriptions
        if target.name == normalized
    ]
    if len(exact_matches) == 1:
        return UserResolveResult(uid=exact_matches[0].uid)
    if len(exact_matches) > 1:
        return UserResolveResult(candidates=exact_matches)

    choices = {target.uid: target.name for target, _ in subscriptions}
    matches = process.extract(
        normalized,
        choices,
        scorer=fuzz.WRatio,
        processor=None,
        limit=_MAX_CANDIDATES,
        score_cutoff=_SCORE_CUTOFF,
    )
    if not matches:
        return UserResolveResult(
            error=f"当前群订阅中未找到与“{normalized}”接近的用户，请改用 UID"
        )

    candidates = [
        UserMatchCandidate(uid=int(uid), name=str(name), score=float(score))
        for name, score, uid in matches
    ]
    top = candidates[0]
    runner_up = candidates[1] if len(candidates) > 1 else None
    if top.score >= _AUTO_SELECT_SCORE and (
        runner_up is None or top.score - runner_up.score >= _AUTO_SELECT_MARGIN
    ):
        return UserResolveResult(uid=top.uid)

    return UserResolveResult(candidates=candidates)


async def _wait_for_qr_login_result(
    operator_id: str,
) -> tuple[str, CredentialData | None]:
    """等待二维码登录结束。"""
    try:
        async with asyncio.timeout(_LOGIN_TIMEOUT_SECONDS):
            while True:
                state, credential = await poll_qr_login(operator_id)
                if state is None:
                    return "登录失败 登录会话已结束", None
                if state == QrCodeLoginEvents.DONE:
                    if credential is None:
                        return "登录失败 未获取到凭据", None
                    return "登录成功!", credential
                if state == QrCodeLoginEvents.TIMEOUT:
                    return "登录失败 二维码已过期", None
                await asyncio.sleep(_LOGIN_POLL_INTERVAL_SECONDS)
    except TimeoutError:
        cancel_qr_login(operator_id)
        return "登录失败 二维码已过期", None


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


async def _fetch_latest_dynamic_messages(uid: int, count: int = 1) -> list[UniMessage]:
    """主动获取某位 UP 主的最新动态（原插件默认图文样式）。"""
    normalized_count = max(1, min(count, _MAX_QUERY_DYNAMIC_COUNT))
    credential = get_credential()
    result = await get_user_dynamics_new(uid, credential, offset="")
    reset_login_invalid_notify_state()
    if not result:
        return []

    items: list[dict] = result.get("items", [])
    if not items:
        return []

    target = data_manager.get_target(uid)
    messages: list[UniMessage] = []
    for item in items[:normalized_count]:
        built = await build_dynamic_push_message(item, target, str(uid))
        messages.append(built if isinstance(built, UniMessage) else UniMessage(built))
    return messages


def _format_group_subs(group_id: str) -> str:
    """格式化群订阅列表。"""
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


def _is_confirm_text(text: str) -> bool:
    """判断是否为确认清理指令。"""
    return text.strip().lower() in {"confirm", "yes", "y", "确定"}


def _format_clear_preview(
    stale_group_ids: list[str], skipped_group_ids: list[str]
) -> str:
    """格式化失效群预览信息。"""
    lines = ["发现以下失效群配置：", ""]
    for group_id in stale_group_ids:
        group = data_manager.get_group(group_id)
        lines.append(f"- {group_id} ({len(group.subscriptions)} 个订阅)")
    if skipped_group_ids:
        lines.extend(
            [
                "",
                (
                    f"另有 {len(skipped_group_ids)} 个群因未绑定群聊推送目标、"
                    "当前适配器暂不支持非侵入式检查，或对应 Bot 当前未在线，本次未检查。"
                ),
            ]
        )
    lines.extend(["", "如需删除，请执行 `bili clear confirm`"])
    return "\n".join(lines)


def _format_resolve_candidates(
    query: str,
    candidates: list[UserMatchCandidate],
) -> str:
    """格式化模糊匹配候选列表。"""
    lines = [f"“{query}”存在多个匹配项，请改用 UID："]
    for candidate in candidates:
        lines.append(
            f"- {candidate.name} (UID: {candidate.uid}, 匹配度: {candidate.score:.1f})"
        )
    return "\n".join(lines)


async def _resolve_uid_input_or_finish(
    raw_uid: str,
    *,
    group_id: str | None,
) -> int:
    """解析 UID 输入；非数字时仅在当前群订阅中做模糊匹配。"""
    result: UserResolveResult = resolve_group_target(raw_uid, group_id)
    if result.uid is not None:
        return result.uid
    if result.candidates:
        await bili_cmd.finish(_format_resolve_candidates(raw_uid, result.candidates))
    await bili_cmd.finish(result.error or "无法解析输入的用户，请改用 UID")
    raise RuntimeError("unreachable")


def _bind_current_group_target(session: Session, event: Event, bot: Bot) -> str | None:
    """绑定当前群的推送目标。"""
    group_id = _resolve_group_id(session)
    if group_id is None:
        return None
    data_manager.bind_group_target(group_id, get_target(event, bot))
    return group_id


@bili_help_cmd.handle()
async def handle_help() -> None:
    await bili_help_cmd.finish(await _help_message())


@bili_login_cmd.handle()
async def handle_login(
    bot: Bot,
    event: Event,
    route_policy: DynamicRoutePolicyDep,
) -> None:
    operator_id = event.get_user_id()
    image = await start_qr_login(operator_id)
    await (
        UniMessage.image(raw=image) + "\n请使用BiliBili手机APP扫码登录 3分钟有效"
    ).send(target=event, bot=bot)
    message, credential = await _wait_for_qr_login_result(operator_id)
    if credential is not None:
        await activate_login_credential(
            credential,
            dynamic_mode=route_policy.dynamic_mode,
        )
    await bili_login_cmd.finish(message)


@bili_new_cmd.handle()
async def handle_new_dynamic(
    uid: Query[str] = Query("new.uid", ""),
    count: Query[int] = Query("new.count", 1),
    session: Session = UniSession(),
) -> None:
    resolved_uid = await _resolve_uid_input_or_finish(
        uid.result,
        group_id=_resolve_group_id(session),
    )
    try:
        messages = await _fetch_latest_dynamic_messages(resolved_uid, count.result)
    except Exception as exc:
        if is_login_invalid_error(exc):
            await notify_login_invalid_once()
            logger.warning("主动获取最新动态时发现 B 站登录已失效")
            await bili_new_cmd.finish(_LOGIN_INVALID_FINISH_MESSAGE)
        logger.exception("主动获取最新动态失败")
        await bili_new_cmd.finish("获取动态失败，请检查 UID 或登录状态")

    if not messages:
        await bili_new_cmd.finish("未找到动态")

    for msg in messages:
        await msg.send()
    await bili_new_cmd.finish()


@bili_list_cmd.handle()
async def handle_list(
    bot: Bot,
    event: Event,
    session: Session = UniSession(),
) -> None:
    group_id = _bind_current_group_target(session, event, bot)
    assert group_id is not None
    await bili_list_cmd.finish(_format_group_subs(group_id))


@bili_clear_cmd.handle()
async def handle_clear(
    confirm: Query[str] = Query("clear.confirm", ""),
) -> None:
    report = await scan_stale_group_ids(force_refresh=True)
    if report.checkable_group_ids and not report.available_self_ids:
        await bili_clear_cmd.finish("当前没有可用的群场景检查能力，无法确认失效群配置")

    if not report.stale_group_ids:
        if report.skipped_group_ids:
            await bili_clear_cmd.finish(
                "未找到失效的群配置\n"
                f"有 {len(report.skipped_group_ids)} 个群因未绑定群聊推送目标、"
                "当前适配器暂不支持非侵入式检查，或对应 Bot 当前未在线，本次未检查"
            )
        await bili_clear_cmd.finish("未找到失效的群配置")

    if not _is_confirm_text(confirm.result):
        await bili_clear_cmd.finish(
            _format_clear_preview(report.stale_group_ids, report.skipped_group_ids)
        )

    removed_groups, removed_subscriptions = cleanup_stale_groups(report.stale_group_ids)
    lines = [
        f"已清理 {removed_groups} 个失效群配置",
        f"共移除 {removed_subscriptions} 条订阅关系",
    ]
    if report.skipped_group_ids:
        lines.append(f"另有 {len(report.skipped_group_ids)} 个群未检查，原因同预览提示")
    await bili_clear_cmd.finish("\n".join(lines))


@bili_sub_cmd.handle()
async def handle_sub(
    bot: Bot,
    event: Event,
    route_policy: DynamicRoutePolicyDep,
    uid: Query[int] = Query("sub.uid", 0),
    session: Session = UniSession(),
) -> None:
    group_id = _bind_current_group_target(session, event, bot)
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
    group_id = _bind_current_group_target(session, event, bot)
    assert group_id is not None
    resolved_uid = await _resolve_uid_input_or_finish(uid.result, group_id=group_id)

    if data_manager.remove_group_subscription(group_id, resolved_uid):
        await bili_unsub_cmd.finish(f"已取消订阅 {resolved_uid}")
    await bili_unsub_cmd.finish(f"本群未订阅 {resolved_uid}")
