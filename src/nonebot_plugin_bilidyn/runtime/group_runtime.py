"""群推送目标可达性检测与失效配置清理。"""

from __future__ import annotations

import time
from collections.abc import Iterable
from dataclasses import dataclass

from nonebot import get_bots, logger
from nonebot.adapters import Bot
from nonebot_plugin_alconna.uniseg import Target
from nonebot_plugin_uninfo import SceneType, get_interface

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


def _iter_active_bots() -> list[Bot]:
    return list(get_bots().values())


def _resolve_checkable_target(group_id: str) -> Target | None:
    group = data_manager.get_group(group_id)
    serialized_target = group.push_target
    if (
        serialized_target is None
        or serialized_target.private
        or serialized_target.channel
        or not serialized_target.self_id
    ):
        return None
    return serialized_target.to_target()


async def _fetch_group_ids_for_bot(
    bot: Bot, *, force_refresh: bool = False
) -> set[str] | None:
    interface = get_interface(bot)
    if interface is None:
        return None
    if force_refresh:
        interface.fetcher.clean()
    try:
        return {
            scene.id
            async for scene in interface.fetcher.query_scenes(bot, SceneType.GROUP)
        }
    except NotImplementedError:
        return None
    except Exception:
        logger.exception(
            f"读取 Bot {bot.self_id} 的群场景列表失败，本轮将跳过基于列表的失效群检查"
        )
        return None


async def _check_group_target_reachability(
    bot: Bot,
    group_id: str,
) -> tuple[bool, bool | None]:
    interface = get_interface(bot)
    if interface is None:
        return False, None
    try:
        scene = await interface.fetcher.query_scene(bot, SceneType.GROUP, group_id)
    except NotImplementedError:
        return False, None
    except Exception:
        logger.exception(
            f"查询 Bot {bot.self_id} 下群 {group_id} 的可达性失败，本轮将跳过该群"
        )
        return True, None
    return True, scene is not None


async def get_accessible_group_ids_by_self_id(
    *, force_refresh: bool = False
) -> dict[str, set[str]]:
    """读取当前在线 Bot 可确认访问的群场景列表。"""
    result: dict[str, set[str]] = {}
    for bot in _iter_active_bots():
        group_ids = await _fetch_group_ids_for_bot(bot, force_refresh=force_refresh)
        if group_ids is not None:
            result[str(bot.self_id)] = group_ids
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

    active_bots = {str(bot.self_id): bot for bot in _iter_active_bots()}
    available_self_ids = set(accessible)
    stale_group_ids: list[str] = []
    checkable_group_ids: list[str] = []
    checked_group_ids: list[str] = []
    skipped_group_ids: list[str] = []

    for group_id in configured_group_ids:
        target = _resolve_checkable_target(group_id)
        if target is None:
            skipped_group_ids.append(group_id)
            continue
        self_id = str(target.self_id)
        checkable_group_ids.append(group_id)
        bot = active_bots.get(self_id)
        if bot is None:
            skipped_group_ids.append(group_id)
            continue
        group_list = accessible.get(self_id)
        if group_list is not None:
            available_self_ids.add(self_id)
            checked_group_ids.append(group_id)
            if target.id not in group_list:
                stale_group_ids.append(group_id)
            continue
        supported, exists = await _check_group_target_reachability(bot, target.id)
        if not supported or exists is None:
            skipped_group_ids.append(group_id)
            continue
        available_self_ids.add(self_id)
        checked_group_ids.append(group_id)
        if not exists:
            stale_group_ids.append(group_id)

    return GroupReachabilityScan(
        stale_group_ids=sorted(stale_group_ids),
        checkable_group_ids=sorted(checkable_group_ids),
        checked_group_ids=sorted(checked_group_ids),
        skipped_group_ids=sorted(skipped_group_ids),
        available_self_ids=sorted(available_self_ids),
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
        target = _resolve_checkable_target(group_id)
        if target is None:
            sendable.append(group_id)
            continue
        self_id = str(target.self_id)
        group_list = accessible.get(self_id)
        if group_list is None or target.id in group_list:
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
