"""动态来源的分页收集与追赶边界。"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from ..models import DynamicCollection, DynamicFetchError, coerce_int, dynamic_pub_ts

MAX_DYNAMIC_PAGES = 50
_REQUEST_INTERVAL_SECONDS = 1.0

DynamicPageFetcher = Callable[..., Awaitable[dict | None]]


def _response_items(result: dict | None) -> list[dict]:
    """从分页响应中保留字典形式的动态条目。"""
    if not result:
        return []
    items = result.get("items")
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]


def _item_author_uid(item: dict) -> int:
    """提取用于按订阅目标归类的作者 UID，缺失时返回零。"""
    return coerce_int(item.get("modules", {}).get("module_author", {}).get("mid", 0))


def _item_key(item: dict) -> tuple[object, ...]:
    """优先用动态 ID 去重，缺失时改用作者、发布时间和动态类型。"""
    dynamic_id = str(item.get("id_str") or "").strip()
    if dynamic_id:
        return ("id", dynamic_id)
    return (
        "fallback",
        _item_author_uid(item),
        dynamic_pub_ts(item),
        str(item.get("type") or ""),
    )


def _record_item(
    collection: DynamicCollection,
    item: dict,
    expected_uids: set[int],
    *,
    forced_uid: int | None = None,
) -> None:
    """记录最新动态，仅将晚于截止时间的条目加入候选。"""
    uid = forced_uid if forced_uid is not None else _item_author_uid(item)
    if uid not in expected_uids:
        return

    pub_ts = dynamic_pub_ts(item)
    if pub_ts <= 0:
        return

    if pub_ts > collection.latest_seen_ts.get(uid, 0):
        collection.latest_seen_ts[uid] = pub_ts
        collection.latest_item_by_uid[uid] = item

    cutoff = collection.effective_cutoffs[uid]
    if pub_ts > cutoff:
        collection.candidates_by_uid.setdefault(uid, []).append(item)


def _page_tail_ts(items: list[dict]) -> int:
    """取该页最后一个有效发布时间，没有有效时间时返回零。"""
    timestamps = [
        timestamp for item in items if (timestamp := dynamic_pub_ts(item)) > 0
    ]
    return timestamps[-1] if timestamps else 0


def _normalize_feed_offset(value: object) -> int | None:
    """仅接受能转成正整数的分页游标，布尔值不作游标。"""
    if isinstance(value, bool):
        return None
    offset = coerce_int(value)
    return offset if offset > 0 else None


async def collect_user_dynamic_pages(
    uid: int,
    baseline: int,
    cutoff_ts: int,
    credential: object,
    fetch_page: DynamicPageFetcher,
    *,
    request_interval: float = _REQUEST_INTERVAL_SECONDS,
) -> DynamicCollection:
    """按单个 UID 的游标读取动态，直到安全停止边界。

    Args:
        uid: 订阅目标 UID。
        baseline: 周期开始时该 UID 的持久化水位。
        cutoff_ts: 候选动态发布时间的下限，不包含该秒。
        credential: 透传给 SDK 适配函数的登录凭据。
        fetch_page: 接受 ``uid``、``credential`` 和 ``offset`` 的分页函数。
        request_interval: 同一 UID 连续翻页之间的等待秒数。

    Returns:
        DynamicCollection: 候选、最新观察时间和分页完整性。

    Raises:
        DynamicFetchError: 请求失败时携带失败前已经完成的页数。
    """
    collection = DynamicCollection({uid: baseline}, {uid: cutoff_ts})
    expected_uids = {uid}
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
        if page_tail_ts > 0 and page_tail_ts <= cutoff_ts:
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
    cutoffs: dict[int, int],
    credential: object,
    fetch_page: DynamicPageFetcher,
    *,
    request_interval: float = _REQUEST_INTERVAL_SECONDS,
) -> DynamicCollection:
    """从聚合关注流第一页开始按响应游标收集本地目标动态。

    Args:
        baselines: 本轮所有聚合目标 UID 及其周期开始水位。
        cutoffs: 每个目标 UID 的发布时间下限，不包含该秒。
        credential: 透传给 SDK 适配函数的登录凭据。
        fetch_page: 接受 ``credential`` 和 ``offset`` 的聚合分页函数。
        request_interval: 聚合流连续翻页之间的等待秒数。

    Returns:
        DynamicCollection: 已按本地 UID 过滤的候选和分页完整性。

    Raises:
        DynamicFetchError: 请求失败时携带失败前已经完成的页数。
    """
    collection = DynamicCollection(baselines.copy(), cutoffs.copy())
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
