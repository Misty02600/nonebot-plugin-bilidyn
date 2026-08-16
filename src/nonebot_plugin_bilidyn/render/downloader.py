"""图片下载与缓存。"""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path

import httpx
from nonebot import logger

_DOWNLOAD_TIMEOUT = 15.0


async def download_image(url: str, cache_dir: Path) -> Path | None:
    """下载图片到缓存目录，命中缓存直接返回。"""
    normalized_url = _normalize_url(url)
    if not normalized_url:
        return None

    url_hash = hashlib.md5(normalized_url.encode()).hexdigest()
    ext = _guess_ext(normalized_url)
    cached = cache_dir / f"{url_hash}{ext}"

    if cached.exists():
        return cached

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                normalized_url,
                timeout=_DOWNLOAD_TIMEOUT,
                follow_redirects=True,
            )
            resp.raise_for_status()
            await asyncio.to_thread(cache_dir.mkdir, parents=True, exist_ok=True)
            await asyncio.to_thread(cached.write_bytes, resp.content)
            return cached
    except Exception:
        logger.debug(f"下载图片失败: {normalized_url}")
        return None


async def download_images(urls: list[str], cache_dir: Path) -> list[Path | None]:
    """并发下载多张图片。"""
    tasks = [download_image(url, cache_dir) for url in urls]
    return list(await asyncio.gather(*tasks))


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
