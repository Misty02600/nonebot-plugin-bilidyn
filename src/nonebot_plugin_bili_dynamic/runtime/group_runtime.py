"""OneBot V11 群可达性检测与失效群清理。"""

from __future__ import annotations

import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from nonebot import get_bots

from ..infra.data_manager import data_manager

_stale_warning_cache: dict[str, float] = {}
_STALE_WARNING_TTL_SECONDS = 3600.0


@dataclass(slots=True)
class GroupReachabilityScan:
    """群可达性扫描结果。"""

    stale_group_ids: list[str]
    checkable_group_ids: list[str]
    checked_group_ids: list[str]
    skipped_group_ids: list[str]
    available_self_ids: list[str]


def _get_onebot11_bot_class():
    try:
        from nonebot.adapters.onebot.v11 import Bot as OneBotV11Bot
    except Exception:
        return None
    return OneBotV11Bot


def _iter_active_onebot11_bots() -> list[Any]:
    onebot11_bot = _get_onebot11_bot_class()
    if onebot11_bot is None:
        return []
    return [bot for bot in get_bots().values() if isinstance(bot, onebot11_bot)]


def _resolve_checkable_self_id(group_id: str) -> str | None:
    group = data_manager.get_group(group_id)
    target = group.push_target
    if target is None or target.private or target.channel or not target.self_id:
        return None
    if (target.adapter or "").strip().lower() != "onebot v11":
        return None
    return str(target.self_id)


async def _fetch_group_ids_for_bot(
    bot: Any, *, force_refresh: bool = False
) -> set[str]:
    if force_refresh:
        try:
            result = await bot.call_api("get_group_list", no_cache=True)
        except (AttributeError, TypeError):
            result = await bot.get_group_list()
    else:
        result = await bot.get_group_list()
    group_ids = {
        str(item.get("group_id"))
        for item in result
        if isinstance(item, dict) and item.get("group_id") is not None
    }
    return group_ids


async def get_accessible_group_ids_by_self_id(
    *, force_refresh: bool = False
) -> dict[str, set[str]]:
    """读取当前在线 OneBot V11 Bot 可访问的群列表。"""
    result: dict[str, set[str]] = {}
    for bot in _iter_active_onebot11_bots():
        result[str(bot.self_id)] = await _fetch_group_ids_for_bot(
            bot, force_refresh=force_refresh
        )
    return result


async def scan_stale_group_ids(
    group_ids: Iterable[str] | None = None,
    *,
    accessible_group_ids_by_self_id: dict[str, set[str]] | None = None,
    force_refresh: bool = False,
) -> GroupReachabilityScan:
    """扫描当前配置中的失效群。"""
    configured_group_ids = (
        list(group_ids) if group_ids is not None else data_manager.list_group_ids()
    )
    accessible = accessible_group_ids_by_self_id
    if accessible is None:
        accessible = await get_accessible_group_ids_by_self_id(
            force_refresh=force_refresh
        )

    stale_group_ids: list[str] = []
    checkable_group_ids: list[str] = []
    checked_group_ids: list[str] = []
    skipped_group_ids: list[str] = []

    for group_id in configured_group_ids:
        self_id = _resolve_checkable_self_id(group_id)
        if self_id is None:
            skipped_group_ids.append(group_id)
            continue
        checkable_group_ids.append(group_id)
        group_list = accessible.get(self_id)
        if group_list is None:
            skipped_group_ids.append(group_id)
            continue
        checked_group_ids.append(group_id)
        if group_id not in group_list:
            stale_group_ids.append(group_id)

    return GroupReachabilityScan(
        stale_group_ids=sorted(stale_group_ids),
        checkable_group_ids=sorted(checkable_group_ids),
        checked_group_ids=sorted(checked_group_ids),
        skipped_group_ids=sorted(skipped_group_ids),
        available_self_ids=sorted(accessible),
    )


async def split_sendable_and_stale_group_ids(
    group_ids: Iterable[str],
    *,
    accessible_group_ids_by_self_id: dict[str, set[str]] | None = None,
) -> tuple[list[str], list[str]]:
    """拆分出当前可发送和确定失效的群号。"""
    ordered_group_ids = [str(group_id) for group_id in group_ids]
    accessible = accessible_group_ids_by_self_id
    if accessible is None:
        accessible = await get_accessible_group_ids_by_self_id()

    sendable: list[str] = []
    stale: list[str] = []

    for group_id in ordered_group_ids:
        self_id = _resolve_checkable_self_id(group_id)
        if self_id is None:
            sendable.append(group_id)
            continue
        group_list = accessible.get(self_id)
        if group_list is None or group_id in group_list:
            sendable.append(group_id)
            continue
        stale.append(group_id)

    return sendable, stale


def should_warn_stale_group(group_id: str) -> bool:
    """判断当前是否需要再次记录失效群警告。"""
    now = time.time()
    last_warning = _stale_warning_cache.get(group_id)
    if last_warning is not None and now - last_warning < _STALE_WARNING_TTL_SECONDS:
        return False
    _stale_warning_cache[group_id] = now
    return True


def cleanup_stale_groups(group_ids: Iterable[str]) -> tuple[int, int]:
    """删除失效群配置并返回删除的群数与订阅数。"""
    removed_groups = 0
    removed_subscriptions = 0
    for group_id in group_ids:
        if not data_manager.group_exists(group_id):
            continue
        removed_subscriptions += len(data_manager.get_group(group_id).subscriptions)
        if data_manager.delete_group(group_id):
            removed_groups += 1
    return removed_groups, removed_subscriptions
