"""动态来源的分页收集与追赶边界。"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from ..core.data_models import coerce_int

CATCHUP_WINDOW_SECONDS = 6 * 60 * 60
MAX_DYNAMIC_PAGES = 50
_REQUEST_INTERVAL_SECONDS = 1.0

DynamicPageFetcher = Callable[..., Awaitable[dict | None]]


class DynamicFetchError(Exception):
    """携带失败前已完成页数的动态请求异常。"""

    def __init__(self, pages: int, cause: Exception):
        super().__init__(str(cause))
        self.pages = pages
        self.cause = cause


@dataclass(slots=True)
class DynamicCollection:
    """一次完整或中止的动态收集结果。"""

    baselines: dict[int, int]
    effective_cutoffs: dict[int, int]
    candidates_by_uid: dict[int, list[dict]] = field(default_factory=dict)
    latest_seen_ts: dict[int, int] = field(default_factory=dict)
    latest_item_by_uid: dict[int, dict] = field(default_factory=dict)
    received_by_uid: dict[int, int] = field(default_factory=dict)
    discarded_by_uid: dict[int, int] = field(default_factory=dict)
    pages: int = 0
    stop_reason: str = "not_started"
    complete: bool = False


def _effective_cutoff(baseline: int, cycle_started_ts: int) -> int:
    if baseline <= 0:
        return cycle_started_ts
    return max(baseline, cycle_started_ts - CATCHUP_WINDOW_SECONDS)


def _new_collection(
    baselines: dict[int, int],
    cycle_started_ts: int,
) -> DynamicCollection:
    normalized = {uid: coerce_int(value) for uid, value in baselines.items()}
    return DynamicCollection(
        baselines=normalized,
        effective_cutoffs={
            uid: _effective_cutoff(value, cycle_started_ts)
            for uid, value in normalized.items()
        },
    )


def _response_items(result: dict | None) -> list[dict]:
    if not result:
        return []
    items = result.get("items")
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]


def _item_author_uid(item: dict) -> int:
    return coerce_int(item.get("modules", {}).get("module_author", {}).get("mid", 0))


def _item_pub_ts(item: dict) -> int:
    return coerce_int(item.get("modules", {}).get("module_author", {}).get("pub_ts", 0))


def _item_key(item: dict) -> tuple[object, ...]:
    dynamic_id = str(item.get("id_str") or "").strip()
    if dynamic_id:
        return ("id", dynamic_id)
    return (
        "fallback",
        _item_author_uid(item),
        _item_pub_ts(item),
        str(item.get("type") or ""),
    )


def _record_item(
    collection: DynamicCollection,
    item: dict,
    expected_uids: set[int],
    *,
    forced_uid: int | None = None,
) -> None:
    uid = forced_uid if forced_uid is not None else _item_author_uid(item)
    if uid not in expected_uids:
        return

    collection.received_by_uid[uid] = collection.received_by_uid.get(uid, 0) + 1
    pub_ts = _item_pub_ts(item)
    if pub_ts <= 0:
        return

    if pub_ts > collection.latest_seen_ts.get(uid, 0):
        collection.latest_seen_ts[uid] = pub_ts
        collection.latest_item_by_uid[uid] = item

    baseline = collection.baselines[uid]
    cutoff = collection.effective_cutoffs[uid]
    if pub_ts > cutoff:
        collection.candidates_by_uid.setdefault(uid, []).append(item)
    elif cutoff > baseline and pub_ts > baseline:
        collection.discarded_by_uid[uid] = collection.discarded_by_uid.get(uid, 0) + 1


def _page_tail_ts(items: list[dict]) -> int:
    timestamps = [timestamp for item in items if (timestamp := _item_pub_ts(item)) > 0]
    return timestamps[-1] if timestamps else 0


def _normalize_feed_offset(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    offset = coerce_int(value)
    return offset if offset > 0 else None


async def collect_user_dynamic_pages(
    uid: int,
    baseline: int,
    cycle_started_ts: int,
    credential: object,
    fetch_page: DynamicPageFetcher,
    *,
    request_interval: float = _REQUEST_INTERVAL_SECONDS,
) -> DynamicCollection:
    """按单个 UID 的游标读取动态，直到安全停止边界。

    Args:
        uid: 订阅目标 UID。
        baseline: 周期开始时该 UID 的持久化水位。
        cycle_started_ts: 本轮检测开始的秒级时间戳。
        credential: 透传给 SDK 适配函数的登录凭据。
        fetch_page: 接受 ``uid``、``credential`` 和 ``offset`` 的分页函数。
        request_interval: 同一 UID 连续翻页之间的等待秒数。

    Returns:
        DynamicCollection: 候选、最新观察时间和分页完整性。

    Raises:
        DynamicFetchError: 请求失败时携带失败前已经完成的页数。
    """
    collection = _new_collection({uid: baseline}, cycle_started_ts)
    expected_uids = {uid}
    cutoff = collection.effective_cutoffs[uid]
    offset = ""
    seen_offsets = {offset}
    seen_items: set[tuple[object, ...]] = set()

    for page_number in range(1, MAX_DYNAMIC_PAGES + 1):
        try:
            result = await fetch_page(uid, credential, offset=offset)
        except Exception as exc:
            raise DynamicFetchError(collection.pages, exc) from exc

        collection.pages = page_number
        items = _response_items(result)
        if not items:
            collection.complete = True
            collection.stop_reason = "empty"
            return collection

        new_item_count = 0
        for item in items:
            key = _item_key(item)
            if key in seen_items:
                continue
            seen_items.add(key)
            new_item_count += 1
            _record_item(collection, item, expected_uids, forced_uid=uid)

        if baseline <= 0:
            collection.complete = True
            collection.stop_reason = "missing_baseline"
            return collection

        page_tail_ts = _page_tail_ts(items)
        if page_tail_ts > 0 and page_tail_ts <= cutoff:
            collection.complete = True
            collection.stop_reason = "catchup_cutoff"
            return collection

        if not bool(result and result.get("has_more")):
            collection.complete = True
            collection.stop_reason = "end_of_feed"
            return collection

        next_offset = str(result.get("offset") or "").strip() if result else ""
        if not next_offset:
            collection.stop_reason = "empty_offset"
            return collection
        if next_offset in seen_offsets:
            collection.stop_reason = "repeated_offset"
            return collection
        if new_item_count == 0:
            collection.stop_reason = "no_progress"
            return collection

        offset = next_offset
        seen_offsets.add(offset)
        if request_interval > 0:
            await asyncio.sleep(request_interval)

    collection.stop_reason = "max_pages"
    return collection


async def collect_followed_dynamic_pages(
    baselines: dict[int, int],
    cycle_started_ts: int,
    credential: object,
    fetch_page: DynamicPageFetcher,
    *,
    request_interval: float = _REQUEST_INTERVAL_SECONDS,
) -> DynamicCollection:
    """从聚合关注流第一页开始按响应游标收集本地目标动态。

    Args:
        baselines: 本轮所有聚合目标 UID 及其周期开始水位。
        cycle_started_ts: 本轮检测开始的秒级时间戳。
        credential: 透传给 SDK 适配函数的登录凭据。
        fetch_page: 接受 ``credential`` 和 ``offset`` 的聚合分页函数。
        request_interval: 聚合流连续翻页之间的等待秒数。

    Returns:
        DynamicCollection: 已按本地 UID 过滤的候选和分页完整性。

    Raises:
        DynamicFetchError: 请求失败时携带失败前已经完成的页数。
    """
    collection = _new_collection(baselines, cycle_started_ts)
    expected_uids = set(baselines)
    if not expected_uids:
        collection.complete = True
        collection.stop_reason = "no_targets"
        return collection

    global_cutoff = min(collection.effective_cutoffs.values())
    offset: int | None = None
    seen_offsets: set[int] = set()
    seen_items: set[tuple[object, ...]] = set()

    for page_number in range(1, MAX_DYNAMIC_PAGES + 1):
        try:
            result = await fetch_page(credential, offset=offset)
        except Exception as exc:
            raise DynamicFetchError(collection.pages, exc) from exc

        collection.pages = page_number
        items = _response_items(result)
        if not items:
            collection.complete = True
            collection.stop_reason = "empty"
            return collection

        new_item_count = 0
        for item in items:
            key = _item_key(item)
            if key in seen_items:
                continue
            seen_items.add(key)
            new_item_count += 1
            _record_item(collection, item, expected_uids)

        page_tail_ts = _page_tail_ts(items)
        if page_tail_ts > 0 and page_tail_ts <= global_cutoff:
            collection.complete = True
            collection.stop_reason = "catchup_cutoff"
            return collection

        if not bool(result and result.get("has_more")):
            collection.complete = True
            collection.stop_reason = "end_of_feed"
            return collection

        next_offset = _normalize_feed_offset(result.get("offset") if result else None)
        if next_offset is None:
            collection.stop_reason = "empty_offset"
            return collection
        if next_offset in seen_offsets or next_offset == offset:
            collection.stop_reason = "repeated_offset"
            return collection
        if new_item_count == 0:
            collection.stop_reason = "no_progress"
            return collection

        offset = next_offset
        seen_offsets.add(offset)
        if request_interval > 0:
            await asyncio.sleep(request_interval)

    collection.stop_reason = "max_pages"
    return collection
