"""图片下载与缓存。"""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path

import httpx

_DOWNLOAD_TIMEOUT = 15.0


async def download_image(url: str, cache_dir: Path) -> Path | None:
    """下载图片到缓存目录，命中缓存直接返回。"""
    cached, normalized_url, hit = _resolve_cache_target(url, cache_dir)
    if cached is None or hit:
        return cached

    async with httpx.AsyncClient() as client:
        return await _fetch_to_cache(client, normalized_url, cached)


async def download_images(urls: list[str], cache_dir: Path) -> list[Path | None]:
    """并发下载多张图片，并在存在未命中缓存项时复用同一个 HTTP 客户端。"""
    if not urls:
        return []
    targets = [_resolve_cache_target(url, cache_dir) for url in urls]
    results: list[Path | None] = [cached if hit else None for cached, _, hit in targets]
    pending = [
        (index, normalized_url, cached)
        for index, (cached, normalized_url, hit) in enumerate(targets)
        if cached is not None and not hit
    ]
    if not pending:
        return results

    async with httpx.AsyncClient() as client:
        fetched = await asyncio.gather(
            *(
                _fetch_to_cache(client, normalized_url, cached)
                for _, normalized_url, cached in pending
            )
        )
    for (index, _, _), path in zip(pending, fetched, strict=True):
        results[index] = path
    return results


def _resolve_cache_target(url: str, cache_dir: Path) -> tuple[Path | None, str, bool]:
    """计算 URL 对应的缓存路径、规范化链接以及是否已命中缓存。"""
    normalized_url = _normalize_url(url)
    if not normalized_url:
        return None, "", True
    url_hash = hashlib.md5(normalized_url.encode()).hexdigest()
    ext = _guess_ext(normalized_url)
    cached = cache_dir / f"{url_hash}{ext}"
    return cached, normalized_url, cached.exists()


async def _fetch_to_cache(
    client: httpx.AsyncClient, url: str, cached: Path
) -> Path | None:
    """下载图片并写入缓存文件，失败时返回 None。"""
    try:
        resp = await client.get(
            url,
            timeout=_DOWNLOAD_TIMEOUT,
            follow_redirects=True,
        )
        resp.raise_for_status()
        await asyncio.to_thread(cached.parent.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(cached.write_bytes, resp.content)
        return cached
    except Exception:
        return None


def _guess_ext(url: str) -> str:
    """从 URL 猜测文件扩展名。"""
    path = url.split("?")[0].split("#")[0]
    parts = path.split("/")
    if parts and "." in parts[-1]:
        ext = "." + parts[-1].rsplit(".", 1)[-1]
        if len(ext) <= 5:
            return ext
    return ".jpg"


def _normalize_url(url: str) -> str:
    """补全协议相对链接。"""
    value = str(url or "").strip()
    if not value:
        return ""
    if value.startswith("//"):
        return f"https:{value}"
    return value
