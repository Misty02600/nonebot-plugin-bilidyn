"""命令处理。"""

from __future__ import annotations

import asyncio
from typing import Literal

from arclet.alconna import Alconna, Args, Subcommand
from bilibili_api import login_v2
from bilibili_api import user as bili_user
from nonebot import logger
from nonebot.adapters import Bot, Event
from nonebot_plugin_alconna import Query, on_alconna
from nonebot_plugin_alconna.uniseg import Image, UniMessage, get_target
from nonebot_plugin_uninfo import Session, UniSession

from .config import SUPERUSERS
from .core.data_models import (
    CredentialData,
    DynamicFilterType,
    FilterMode,
    TargetState,
    coerce_int,
    coerce_optional_int,
)
from .credential import (
    get_credential,
    is_login_invalid_error,
    notify_login_invalid_once,
    reset_login_invalid_notify_state,
)
from .group_runtime import cleanup_stale_groups, scan_stale_group_ids
from .infra.data_manager import data_manager
from .login import cancel_qr_login, poll_qr_login, start_qr_login
from .profile import extract_profile_from_user_info, format_profile_summary
from .render import render_help_card
from .scheduler import build_dynamic_push_message
from .user_resolver import UserMatchCandidate, UserResolveResult, resolve_group_target

_LOGIN_POLL_INTERVAL_SECONDS = 3.0
_LOGIN_TIMEOUT_SECONDS = 180.0
_MAX_QUERY_DYNAMIC_COUNT = 5
_LOGIN_INVALID_FINISH_MESSAGE = "登录已失效，请执行 bili login 重新登录"

bili_cmd = on_alconna(
    Alconna(
        "bili",
        Subcommand(
            "sub",
            Args["uid", int],
            alias=["add", "订阅", "添加"],
            help_text="订阅当前群的 UP 主",
        ),
        Subcommand(
            "unsub",
            Args["uid", str],
            alias=["del", "取消订阅", "删除"],
            help_text="取消当前群订阅",
        ),
        Subcommand(
            "list",
            alias=["列表", "订阅列表"],
            help_text="查看当前群订阅列表",
        ),
        Subcommand(
            "clear",
            Args["confirm?", str],
            alias=["清理"],
            help_text="清理 OneBot11 已失效的群配置",
        ),
        Subcommand("login", alias=["登录"], help_text="发起二维码登录"),
        Subcommand(
            "new",
            Args["uid", str]["count?", int],
            alias=["最新动态"],
            help_text="主动查看某位 UP 的最新动态",
        ),
        Subcommand("help", alias=["h", "menu", "帮助"], help_text="查看帮助图"),
        Subcommand(
            "filter",
            Subcommand(
                "show",
                Args["uid", str],
                alias=["查看"],
                help_text="查看某个订阅的过滤配置",
            ),
            Subcommand(
                "mode",
                Args["uid", str]["mode", str],
                alias=["模式"],
                help_text="设置过滤模式",
            ),
            Subcommand(
                "type", Args["uid", str]["action", str]["dynamic_type", str],
                alias=["类型"],
                help_text="增删动态类型过滤项",
            ),
            Subcommand(
                "keyword", Args["uid", str]["action", str]["keyword", str],
                alias=["关键字", "关键词"],
                help_text="增删关键字黑名单",
            ),
            alias=["过滤"],
            help_text="管理订阅过滤器",
        ),
        Subcommand(
            "atall",
            Args["uid", str]["action", str]["dynamic_type", str],
            alias=["aa", "at全体", "全体提醒", "提醒全体"],
            help_text="管理 @全体成员 的动态类型",
        ),
    ),
    block=True,
    auto_send_output=True,
)


def _is_superuser(event: Event) -> bool:
    return event.get_user_id() in SUPERUSERS


def _is_group_manager(session: Session, event: Event) -> bool:
    if _is_superuser(event):
        return True
    if session.scene.is_private:
        return False
    if not session.member or not session.member.role:
        return False
    return session.member.role.id in {"ADMINISTRATOR", "OWNER"}


def _resolve_group_id(session: Session) -> str | None:
    if session.group:
        return session.group.id
    return None


def _help_text() -> str:
    return bili_cmd.command().get_help()


async def _help_message() -> str | UniMessage:
    """优先返回帮助图，失败时回退纯文本帮助。"""
    try:
        image_bytes = await render_help_card()
    except Exception:
        logger.debug("帮助图渲染失败，回退到文本帮助", exc_info=True)
        return _help_text()
    return UniMessage(Image(raw=image_bytes))


async def _wait_for_qr_login_result(
    operator_id: str,
) -> tuple[str, CredentialData | None]:
    """等待二维码登录结束。

    Args:
        operator_id: 发起登录的操作者用户 ID。

    Returns:
        tuple[str, CredentialData | None]: 最终提示文本与登录成功后的凭据。
    """
    try:
        async with asyncio.timeout(_LOGIN_TIMEOUT_SECONDS):
            while True:
                state, credential = await poll_qr_login(operator_id)
                if state is None:
                    return "登录失败 登录会话已结束", None
                if state == login_v2.QrCodeLoginEvents.DONE:
                    if credential is None:
                        return "登录失败 未获取到凭据", None
                    return "登录成功!", credential
                if state == login_v2.QrCodeLoginEvents.TIMEOUT:
                    return "登录失败 二维码已过期", None
                await asyncio.sleep(_LOGIN_POLL_INTERVAL_SECONDS)
    except TimeoutError:
        cancel_qr_login(operator_id)
        return "登录失败 二维码已过期", None


async def _fetch_target_state(uid: int) -> TargetState:
    """拉取并初始化订阅目标状态。

    Args:
        uid: UP 主 UID。

    Returns:
        TargetState: 初始化后的目标状态。
    """
    credential = get_credential()
    user = bili_user.User(uid=uid, credential=credential)
    info = await user.get_user_info()
    reset_login_invalid_notify_state()
    profile = extract_profile_from_user_info(info)

    live_room_id: int | None = None
    try:
        live_info = await user.get_live_info()
        room_info = live_info.get("live_room", {})
        if room_info:
            live_room_id = coerce_optional_int(room_info.get("roomid"))
        reset_login_invalid_notify_state()
    except Exception as exc:
        if is_login_invalid_error(exc):
            raise
        logger.exception("获取直播间信息失败")

    last_dynamic_ts = 0
    try:
        dynamics = await user.get_dynamics_new(offset="")
        reset_login_invalid_notify_state()
        items = dynamics.get("items", []) if dynamics else []
        if items:
            last_dynamic_ts = coerce_int(
                items[0].get("modules", {}).get("module_author", {}).get("pub_ts", 0)
            )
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
    """主动获取某位 UP 主的最新动态（原插件默认图文样式）。

    Args:
        uid: UP 主 UID。
        count: 需要返回的动态条数。

    Returns:
        list[UniMessage]: 已渲染的动态消息列表。
    """
    normalized_count = max(1, min(count, _MAX_QUERY_DYNAMIC_COUNT))
    credential = get_credential()
    user = bili_user.User(uid=uid, credential=credential)
    result = await user.get_dynamics_new(offset="")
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
        messages.append(
            built if isinstance(built, UniMessage) else UniMessage(built)
        )
    return messages


def _format_group_subs(group_id: str) -> str:
    """格式化群订阅列表。

    Args:
        group_id: 群号。

    Returns:
        str: 可直接发送的订阅列表文本。
    """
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


def _parse_filter_mode(text: str) -> FilterMode | None:
    """解析过滤模式。

    Args:
        text: 用户输入。

    Returns:
        FilterMode | None: 解析结果。
    """
    normalized = text.strip().lower()
    mapping = {
        "黑名单": FilterMode.BLACK_LIST,
        "black": FilterMode.BLACK_LIST,
        "blacklist": FilterMode.BLACK_LIST,
        "白名单": FilterMode.WHITE_LIST,
        "white": FilterMode.WHITE_LIST,
        "whitelist": FilterMode.WHITE_LIST,
    }
    return mapping.get(normalized)


def _parse_filter_action(text: str) -> Literal["add", "remove"] | None:
    """解析过滤命令动作。

    Args:
        text: 用户输入。

    Returns:
        Literal["add", "remove"] | None: 解析结果。
    """
    normalized = text.strip().lower()
    if normalized in {"add", "新增", "添加"}:
        return "add"
    if normalized in {"remove", "rm", "del", "delete", "删除", "移除"}:
        return "remove"
    return None


def _parse_dynamic_filter_type(text: str) -> DynamicFilterType | None:
    """解析动态类型过滤枚举。

    Args:
        text: 用户输入。

    Returns:
        DynamicFilterType | None: 解析结果。
    """
    normalized = text.strip().lower()
    aliases = {
        "动态": DynamicFilterType.DYNAMIC,
        "dynamic": DynamicFilterType.DYNAMIC,
        "转发动态": DynamicFilterType.FORWARD,
        "forward": DynamicFilterType.FORWARD,
        "视频": DynamicFilterType.VIDEO,
        "video": DynamicFilterType.VIDEO,
        "专栏": DynamicFilterType.ARTICLE,
        "article": DynamicFilterType.ARTICLE,
        "音乐": DynamicFilterType.MUSIC,
        "music": DynamicFilterType.MUSIC,
        "直播": DynamicFilterType.LIVE,
        "live": DynamicFilterType.LIVE,
    }
    return aliases.get(normalized)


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
                    f"另有 {len(skipped_group_ids)} 个群因未绑定推送目标、"
                    "并非 OneBot11 群，或对应 Bot 当前未在线，本次未检查。"
                ),
            ]
        )
    lines.extend(["", "如需删除，请执行 `bili clear confirm`"])
    return "\n".join(lines)


def _format_filter_config(group_id: str, uid: int) -> str:
    """格式化某个订阅的过滤配置。

    Args:
        group_id: 群号。
        uid: UP 主 UID。

    Returns:
        str: 过滤配置文本。
    """
    subscription = data_manager.get_group_subscription(group_id, uid)
    target = data_manager.get_target(uid)
    if subscription is None or target is None:
        return f"本群未订阅 {uid}"

    type_filter = subscription.dynamic_filter.type_filter
    type_values = sorted(item.value for item in type_filter.types)
    keywords = sorted(subscription.dynamic_filter.keyword_blacklist)
    lines = [f"{target.name}({uid}) 的过滤配置："]
    lines.append(f"模式: {type_filter.mode.value}")
    lines.append(f"类型过滤: {'、'.join(type_values) if type_values else '无'}")
    lines.append(f"关键字黑名单: {'、'.join(keywords) if keywords else '无'}")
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
    """绑定当前群的推送目标。

    Args:
        session: UniInfo 会话对象。
        event: 当前事件。
        bot: 当前机器人。

    Returns:
        str | None: 绑定后的群号，若非群聊则返回 None。
    """
    group_id = _resolve_group_id(session)
    if group_id is None:
        return None
    data_manager.bind_group_target(group_id, get_target(event, bot))
    return group_id


@bili_cmd.assign("$main")
async def handle_help() -> None:
    await bili_cmd.finish(await _help_message())


@bili_cmd.assign("help")
async def handle_help_subcommand() -> None:
    await bili_cmd.finish(await _help_message())


@bili_cmd.assign("login")
async def handle_login(bot: Bot, event: Event) -> None:
    if not _is_superuser(event):
        await bili_cmd.finish("只有超管可以执行登录")
    operator_id = event.get_user_id()
    image = await start_qr_login(operator_id)
    await (
        UniMessage(Image(raw=image)) + "\n请使用BiliBili手机APP扫码登录 3分钟有效"
    ).send(target=event, bot=bot)
    message, credential = await _wait_for_qr_login_result(operator_id)
    if credential is not None:
        data_manager.save_credential_data(credential)
        reset_login_invalid_notify_state()
    await bili_cmd.finish(message)


@bili_cmd.assign("new")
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
            await bili_cmd.finish(_LOGIN_INVALID_FINISH_MESSAGE)
        logger.exception("主动获取最新动态失败")
        await bili_cmd.finish("获取动态失败，请检查 UID 或登录状态")

    if not messages:
        await bili_cmd.finish("未找到动态")

    for msg in messages:
        await msg.send()
    await bili_cmd.finish()


@bili_cmd.assign("list")
async def handle_list(
    bot: Bot,
    event: Event,
    session: Session = UniSession(),
) -> None:
    group_id = _bind_current_group_target(session, event, bot)
    if group_id is None:
        await bili_cmd.finish("订阅列表仅支持群聊中使用")
    await bili_cmd.finish(_format_group_subs(group_id))


@bili_cmd.assign("clear")
async def handle_clear(
    event: Event,
    confirm: Query[str] = Query("clear.confirm", ""),
) -> None:
    if not _is_superuser(event):
        await bili_cmd.finish("只有超管可以清理失效群配置")

    report = await scan_stale_group_ids(force_refresh=True)
    if report.checkable_group_ids and not report.available_self_ids:
        await bili_cmd.finish("当前没有可用的 OneBot V11 连接，无法检查失效群配置")

    if not report.stale_group_ids:
        if report.skipped_group_ids:
            await bili_cmd.finish(
                "未找到失效的群配置\n"
                f"有 {len(report.skipped_group_ids)} 个群因未绑定推送目标、"
                "并非 OneBot11 群，或对应 Bot 当前未在线，本次未检查"
            )
        await bili_cmd.finish("未找到失效的群配置")

    if not _is_confirm_text(confirm.result):
        await bili_cmd.finish(
            _format_clear_preview(report.stale_group_ids, report.skipped_group_ids)
        )

    removed_groups, removed_subscriptions = cleanup_stale_groups(report.stale_group_ids)
    lines = [
        f"已清理 {removed_groups} 个失效群配置",
        f"共移除 {removed_subscriptions} 条订阅关系",
    ]
    if report.skipped_group_ids:
        lines.append(f"另有 {len(report.skipped_group_ids)} 个群未检查，原因同预览提示")
    await bili_cmd.finish("\n".join(lines))


@bili_cmd.assign("sub")
async def handle_sub(
    bot: Bot,
    event: Event,
    uid: Query[int] = Query("sub.uid", 0),
    session: Session = UniSession(),
) -> None:
    group_id = _bind_current_group_target(session, event, bot)
    if group_id is None:
        await bili_cmd.finish("订阅命令仅支持群聊中使用")
    if not _is_group_manager(session, event):
        await bili_cmd.finish("只有群管理员、群主或超管可以管理订阅")
    try:
        target = await _fetch_target_state(uid.result)
        added = data_manager.add_group_subscription(group_id, target)
    except Exception as exc:
        if is_login_invalid_error(exc):
            await notify_login_invalid_once()
            logger.warning("群订阅时发现 B 站登录已失效")
            await bili_cmd.finish(_LOGIN_INVALID_FINISH_MESSAGE)
        logger.exception("群订阅失败")
        await bili_cmd.finish("订阅失败，请检查 UID 或登录状态")

    if added:
        await bili_cmd.finish(f"已订阅 {target.name}({target.uid})")
    await bili_cmd.finish(f"本群已经订阅过 {uid.result}")


@bili_cmd.assign("unsub")
async def handle_unsub(
    bot: Bot,
    event: Event,
    uid: Query[str] = Query("unsub.uid", ""),
    session: Session = UniSession(),
) -> None:
    group_id = _bind_current_group_target(session, event, bot)
    if group_id is None:
        await bili_cmd.finish("订阅命令仅支持群聊中使用")
    if not _is_group_manager(session, event):
        await bili_cmd.finish("只有群管理员、群主或超管可以管理订阅")
    resolved_uid = await _resolve_uid_input_or_finish(uid.result, group_id=group_id)

    if data_manager.remove_group_subscription(group_id, resolved_uid):
        await bili_cmd.finish(f"已取消订阅 {resolved_uid}")
    await bili_cmd.finish(f"本群未订阅 {resolved_uid}")


@bili_cmd.assign("filter.show")
async def handle_filter_show(
    bot: Bot,
    event: Event,
    session: Session = UniSession(),
    uid: Query[str] = Query("filter.show.uid", ""),
) -> None:
    group_id = _bind_current_group_target(session, event, bot)
    if group_id is None:
        await bili_cmd.finish("过滤命令仅支持群聊中使用")
    resolved_uid = await _resolve_uid_input_or_finish(uid.result, group_id=group_id)
    await bili_cmd.finish(_format_filter_config(group_id, resolved_uid))


@bili_cmd.assign("filter.mode")
async def handle_filter_mode(
    bot: Bot,
    event: Event,
    session: Session = UniSession(),
    uid: Query[str] = Query("filter.mode.uid", ""),
    mode: Query[str] = Query("filter.mode.mode", ""),
) -> None:
    group_id = _bind_current_group_target(session, event, bot)
    if group_id is None:
        await bili_cmd.finish("过滤命令仅支持群聊中使用")
    if not _is_group_manager(session, event):
        await bili_cmd.finish("只有群管理员、群主或超管可以管理过滤器")
    resolved_uid = await _resolve_uid_input_or_finish(uid.result, group_id=group_id)
    parsed_mode = _parse_filter_mode(mode.result)
    if parsed_mode is None:
        await bili_cmd.finish("模式仅支持 黑名单/白名单")
    if not data_manager.set_filter_mode(group_id, resolved_uid, parsed_mode):
        await bili_cmd.finish(f"本群未订阅 {resolved_uid}")
    await bili_cmd.finish(
        f"已将 {resolved_uid} 的过滤模式设置为 {parsed_mode.value}"
    )


@bili_cmd.assign("filter.type")
async def handle_filter_type(
    bot: Bot,
    event: Event,
    session: Session = UniSession(),
    uid: Query[str] = Query("filter.type.uid", ""),
    action: Query[str] = Query("filter.type.action", ""),
    dynamic_type: Query[str] = Query("filter.type.dynamic_type", ""),
) -> None:
    group_id = _bind_current_group_target(session, event, bot)
    if group_id is None:
        await bili_cmd.finish("过滤命令仅支持群聊中使用")
    if not _is_group_manager(session, event):
        await bili_cmd.finish("只有群管理员、群主或超管可以管理过滤器")
    resolved_uid = await _resolve_uid_input_or_finish(uid.result, group_id=group_id)
    parsed_action = _parse_filter_action(action.result)
    if parsed_action is None:
        await bili_cmd.finish("操作仅支持 add/remove")
    parsed_type = _parse_dynamic_filter_type(dynamic_type.result)
    if parsed_type is None:
        await bili_cmd.finish("类型仅支持 动态/转发动态/视频/专栏/音乐/直播")
    if parsed_action == "add":
        if not data_manager.add_filter_type(group_id, resolved_uid, parsed_type):
            await bili_cmd.finish(f"本群未订阅 {resolved_uid}")
        await bili_cmd.finish(
            f"已为 {resolved_uid} 添加类型过滤: {parsed_type.value}"
        )
    if not data_manager.remove_filter_type(group_id, resolved_uid, parsed_type):
        await bili_cmd.finish(f"本群未订阅 {resolved_uid}")
    await bili_cmd.finish(f"已为 {resolved_uid} 移除类型过滤: {parsed_type.value}")


@bili_cmd.assign("filter.keyword")
async def handle_filter_keyword(
    bot: Bot,
    event: Event,
    session: Session = UniSession(),
    uid: Query[str] = Query("filter.keyword.uid", ""),
    action: Query[str] = Query("filter.keyword.action", ""),
    keyword: Query[str] = Query("filter.keyword.keyword", ""),
) -> None:
    group_id = _bind_current_group_target(session, event, bot)
    if group_id is None:
        await bili_cmd.finish("过滤命令仅支持群聊中使用")
    if not _is_group_manager(session, event):
        await bili_cmd.finish("只有群管理员、群主或超管可以管理过滤器")
    resolved_uid = await _resolve_uid_input_or_finish(uid.result, group_id=group_id)
    parsed_action = _parse_filter_action(action.result)
    if parsed_action is None:
        await bili_cmd.finish("操作仅支持 add/remove")
    if parsed_action == "add":
        if not data_manager.add_keyword(group_id, resolved_uid, keyword.result):
            await bili_cmd.finish(f"本群未订阅 {resolved_uid}")
        await bili_cmd.finish(
            f"已为 {resolved_uid} 添加关键字黑名单: {keyword.result}"
        )
    if not data_manager.remove_keyword(group_id, resolved_uid, keyword.result):
        await bili_cmd.finish(f"本群未订阅 {resolved_uid}")
    await bili_cmd.finish(f"已为 {resolved_uid} 移除关键字黑名单: {keyword.result}")


@bili_cmd.assign("atall")
async def handle_atall(
    bot: Bot,
    event: Event,
    session: Session = UniSession(),
    uid: Query[str] = Query("atall.uid", ""),
    action: Query[str] = Query("atall.action", ""),
    dynamic_type: Query[str] = Query("atall.dynamic_type", ""),
) -> None:
    group_id = _bind_current_group_target(session, event, bot)
    if group_id is None:
        await bili_cmd.finish("该命令仅支持群聊使用")
    if not _is_group_manager(session, event):
        await bili_cmd.finish("只有群管理员、群主或超管可以管理 @全体")
    resolved_uid = await _resolve_uid_input_or_finish(uid.result, group_id=group_id)
    parsed_action = _parse_filter_action(action.result)
    if parsed_action is None:
        await bili_cmd.finish("操作仅支持 add/remove")
    parsed_type = _parse_dynamic_filter_type(dynamic_type.result)
    if parsed_type is None:
        await bili_cmd.finish("类型仅支持 动态/转发动态/视频/专栏/音乐/直播")
    if parsed_action == "add":
        if not data_manager.add_at_all_type(group_id, resolved_uid, parsed_type):
            await bili_cmd.finish(f"本群未订阅 {resolved_uid}")
        await bili_cmd.finish(f"已为 {resolved_uid} 开启 @全体: {parsed_type.value}")
    if not data_manager.remove_at_all_type(group_id, resolved_uid, parsed_type):
        await bili_cmd.finish(f"本群未订阅 {resolved_uid}")
    await bili_cmd.finish(f"已为 {resolved_uid} 关闭 @全体: {parsed_type.value}")
