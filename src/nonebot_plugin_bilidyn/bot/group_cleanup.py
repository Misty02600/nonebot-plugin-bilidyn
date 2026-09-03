"""群订阅归属的可达性检测与显式清理。"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import TypeAlias

from nonebot import get_bots, logger
from nonebot.adapters import Bot
from nonebot_plugin_uninfo import SceneType, get_interface
from nonebot_plugin_uniref import (
    SceneRef,
    TargetUnavailableError,
    encode_ref,
    ref_to_target,
)

from ..infra.data_manager import data_manager

_BotIdentity: TypeAlias = tuple[str, str]


@dataclass(slots=True)
class GroupReachabilityScan:
    """群订阅归属的可达性扫描结果。"""

    stale_refs: list[SceneRef]
    checked_refs: list[SceneRef]
    skipped_refs: list[SceneRef]


def _iter_active_bots() -> list[Bot]:
    return list(get_bots().values())


def _bot_identity(bot: Bot) -> _BotIdentity:
    return bot.adapter.get_name(), str(bot.self_id)


def _bot_can_route(ref: SceneRef, bot: Bot) -> bool:
    """判断在线 Bot 是否位于该 Ref 允许的路由范围内。"""
    try:
        ref_to_target(ref, bot=bot)
    except (TargetUnavailableError, TypeError, ValueError):
        return False
    return True


async def _fetch_group_ids_for_bot(
    bot: Bot,
    *,
    force_refresh: bool = False,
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
        logger.exception(f"读取 Bot {bot.self_id} 的群场景列表失败，本轮改用逐群检查")
        return None


async def _check_group_reachability(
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


def _configured_group_refs(refs: Iterable[SceneRef] | None) -> list[SceneRef]:
    if refs is None:
        result = [ref for ref, _ in data_manager.list_group_destinations()]
    else:
        result = [ref for ref in refs if data_manager.get_destination(ref) is not None]
    return sorted(result, key=encode_ref)


async def scan_stale_group_refs(
    refs: Iterable[SceneRef] | None = None,
    *,
    force_refresh: bool = False,
) -> GroupReachabilityScan:
    """扫描当前配置中能够确认失效的群订阅归属。

    同一 Ref 可能由多个在线 Bot 路由。只有所有兼容 Bot 都能完成检查且均不再
    访问该群时，才把它判定为失效；任一兼容 Bot 可访问或无法检查都会阻止误删。
    """
    configured_refs = _configured_group_refs(refs)
    active_bots = _iter_active_bots()
    compatible_bots_by_ref = {
        ref: [bot for bot in active_bots if _bot_can_route(ref, bot)]
        for ref in configured_refs
    }
    compatible_bots = {
        _bot_identity(bot): bot
        for bots in compatible_bots_by_ref.values()
        for bot in bots
    }
    group_ids_by_bot = {
        _bot_identity(bot): await _fetch_group_ids_for_bot(
            bot,
            force_refresh=force_refresh,
        )
        for bot in compatible_bots.values()
    }

    stale_refs: list[SceneRef] = []
    checked_refs: list[SceneRef] = []
    skipped_refs: list[SceneRef] = []

    for ref in configured_refs:
        ref_bots = compatible_bots_by_ref[ref]
        if not ref_bots:
            skipped_refs.append(ref)
            continue

        reachable = False
        uncertain = False
        checked_any = False
        for bot in ref_bots:
            group_ids = group_ids_by_bot[_bot_identity(bot)]
            if group_ids is not None:
                checked_any = True
                if ref.id in group_ids:
                    reachable = True
                    break
                continue

            supported, exists = await _check_group_reachability(bot, ref.id)
            if not supported or exists is None:
                uncertain = True
                continue
            checked_any = True
            if exists:
                reachable = True
                break

        if reachable:
            checked_refs.append(ref)
        elif uncertain or not checked_any:
            skipped_refs.append(ref)
        else:
            checked_refs.append(ref)
            stale_refs.append(ref)

    return GroupReachabilityScan(
        stale_refs=stale_refs,
        checked_refs=checked_refs,
        skipped_refs=skipped_refs,
    )


def cleanup_stale_groups(refs: Iterable[SceneRef]) -> tuple[int, int]:
    """删除失效群订阅归属，并返回归属数与订阅数。"""
    removed_groups = 0
    removed_subscriptions = 0
    for ref in refs:
        destination = data_manager.get_destination(ref)
        if destination is None:
            continue
        removed_subscriptions += len(destination.subscriptions)
        if data_manager.delete_destination(ref):
            removed_groups += 1
    return removed_groups, removed_subscriptions
