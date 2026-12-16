"""基于 takumi-py 的卡片模板渲染引擎。"""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cache, lru_cache
from pathlib import Path
from typing import Any

from nonebot import logger
from takumi_py import FontResource, ImageResource, Renderer, TemplateRenderer

TEMPLATE_DIR = Path(__file__).parent / "templates"
_IMAGE_CACHE_MAX_BYTES = 32 * 1024 * 1024
_CUSTOM_FONT_FAMILY = "BilidynCustom"
_SYSTEM_FONT_FAMILY = "BilidynSystem"
_SYSTEM_FONT_SUFFIXES = frozenset({".ttf", ".otf", ".ttc", ".otc", ".woff2", ".woff"})

_RUNTIME_LOCK = threading.Lock()


@dataclass(frozen=True, slots=True)
class _TakumiRuntime:
    """缓存的 Takumi 模板渲染器及对应字体回退链。"""

    templates: TemplateRenderer
    font_families: list[str]


@cache
def _load_stylesheet(stylesheet_name: str) -> str:
    """按文件名缓存模板对应的 CSS 文本。"""
    return (TEMPLATE_DIR / stylesheet_name).read_text(encoding="utf-8")


@cache
def _discover_system_font_files() -> tuple[Path, ...]:
    """按操作系统探测常见中文字体作为回退，Linux 优先复用 fontconfig。"""
    if sys.platform == "win32":
        fonts_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        yahei = tuple(
            path
            for name in ("msyhl.ttc", "msyh.ttc", "msyhbd.ttc")
            if (path := fonts_dir / name).is_file()
        )
        if yahei:
            return yahei
        for name in ("simhei.ttf", "simsun.ttc", "Deng.ttf", "Dengb.ttf"):
            if (path := fonts_dir / name).is_file():
                return (path,)
        return ()

    if sys.platform == "darwin":
        for raw in (
            "/System/Library/Fonts/PingFang.ttc",
            "/System/Library/Fonts/Hiragino Sans GB.ttc",
            "/System/Library/Fonts/STHeiti Medium.ttc",
            "/System/Library/Fonts/STHeiti Light.ttc",
            "/Library/Fonts/Arial Unicode.ttf",
        ):
            if (path := Path(raw)).is_file():
                return (path,)
        return ()

    fc_match = shutil.which("fc-match")
    if fc_match:
        found: list[Path] = []
        seen: set[Path] = set()
        for pattern in ("sans-serif:lang=zh-cn", "sans-serif:lang=zh-cn:weight=bold"):
            try:
                proc = subprocess.run(
                    [fc_match, "-f", "%{file}\n", pattern],
                    capture_output=True,
                    text=True,
                    timeout=3,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError):
                break
            raw_path = proc.stdout.strip()
            if raw_path:
                candidate = Path(raw_path)
                if (
                    candidate.is_file()
                    and candidate.suffix.lower() in _SYSTEM_FONT_SUFFIXES
                    and candidate not in seen
                ):
                    seen.add(candidate)
                    found.append(candidate)
        if found:
            return tuple(found)

    for raw in (
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "/usr/share/fonts/wenquanyi/wqy-zenhei/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
    ):
        if (path := Path(raw)).is_file():
            return (path,)
    return ()


@cache
def _load_system_font_bytes() -> tuple[bytes, ...]:
    """读取并缓存系统中文字体字节，避免为不同自定义字体重复读盘。"""
    font_files = _discover_system_font_files()
    if not font_files:
        logger.warning(
            "未找到可用系统中文字体，中文可能显示异常；Linux 请安装中文字体（如 fonts-noto-cjk）"
        )
        return ()

    blobs: list[bytes] = []
    for path in font_files:
        try:
            data = path.read_bytes()
        except OSError as exc:
            logger.warning(f"读取系统字体 {path} 失败，已跳过：{exc!r}")
            continue
        if data:
            blobs.append(data)
    return tuple(blobs)


def _build_system_font_resources() -> list[FontResource]:
    """将已缓存的系统字体字节封装为 Takumi 字体资源。"""
    return [
        FontResource(
            data=data,
            name=_SYSTEM_FONT_FAMILY,
            generic_family="sans-serif",
        )
        for data in _load_system_font_bytes()
    ]


@lru_cache(maxsize=4)
def _build_runtime(font_path: Path | None) -> _TakumiRuntime:
    """为指定可选自定义字体构建并缓存 Takumi 渲染实例，自定义字体不可用时自动回退。"""
    system_fonts = _build_system_font_resources()
    fallback_families = (
        [_SYSTEM_FONT_FAMILY, "sans-serif"] if system_fonts else ["sans-serif"]
    )

    if font_path is not None:
        try:
            custom_data = font_path.read_bytes()
            if not custom_data:
                raise OSError("字体文件为空")
            custom_font = FontResource(
                data=custom_data,
                name=_CUSTOM_FONT_FAMILY,
                generic_family="sans-serif",
            )
            renderer = Renderer(
                load_default_fonts=True,
                fonts=[custom_font, *system_fonts],
                cache_max_bytes=_IMAGE_CACHE_MAX_BYTES,
            )
            return _TakumiRuntime(
                templates=TemplateRenderer(TEMPLATE_DIR, renderer=renderer),
                font_families=[_CUSTOM_FONT_FAMILY, *fallback_families],
            )
        except Exception as exc:
            logger.warning(f"加载自定义字体 {font_path} 失败，将回退默认字体：{exc!r}")

    renderer = Renderer(
        load_default_fonts=True,
        fonts=system_fonts or None,
        cache_max_bytes=_IMAGE_CACHE_MAX_BYTES,
    )
    return _TakumiRuntime(
        templates=TemplateRenderer(TEMPLATE_DIR, renderer=renderer),
        font_families=fallback_families,
    )


def _get_runtime(font_path: Path | None) -> _TakumiRuntime:
    """线程安全地获取或初始化 Takumi 渲染实例。"""
    with _RUNTIME_LOCK:
        return _build_runtime(font_path)


def _load_image_resources(image_paths: Sequence[Path]) -> list[ImageResource]:
    """按去重后的本地路径读取图片字节，供模板中的 file:// 地址内联渲染。"""
    resources: list[ImageResource] = []
    seen: set[Path] = set()
    for path in image_paths:
        if path in seen:
            continue
        seen.add(path)
        try:
            data = path.read_bytes()
        except OSError as exc:
            logger.warning(f"读取缓存图片 {path} 失败，已跳过：{exc!r}")
            continue
        if not data:
            continue
        resources.append(ImageResource(src=path.as_uri(), data=data, cache="none"))
    return resources


def _render_template_sync(
    *,
    template_name: str,
    stylesheet_name: str,
    context: Mapping[str, Any],
    image_paths: Sequence[Path],
    font_path: Path | None,
    width: int,
    device_pixel_ratio: float,
) -> bytes:
    """在工作线程中执行同步模板渲染与 PNG 编码。"""
    runtime = _get_runtime(font_path)
    stylesheet = _load_stylesheet(stylesheet_name)
    images = _load_image_resources(image_paths)
    # takumi-py 的 width 按物理像素截断，需乘以 DPR 与逻辑布局宽度对齐。
    return runtime.templates.render(
        template_name,
        dict(context),
        stylesheets=[stylesheet],
        width=round(width * device_pixel_ratio),
        height=None,
        device_pixel_ratio=device_pixel_ratio,
        format="png",
        images=images or None,
        font_families=runtime.font_families,
        lang="zh-CN",
    )


async def render_template_to_png(
    *,
    template_name: str,
    stylesheet_name: str,
    context: Mapping[str, Any],
    image_paths: Sequence[Path] = (),
    font_path: Path | None = None,
    width: int = 800,
    device_pixel_ratio: float = 2.0,
) -> bytes:
    """异步将 Jinja2 卡片模板与本地图片资源渲染为 PNG 字节。

    Args:
        template_name: 位于 ``templates/`` 下的 Jinja2 模板文件名。
        stylesheet_name: 位于 ``templates/`` 下的 CSS 文件名。
        context: 传入模板的上下文变量映射。
        image_paths: 模板中通过 ``file://`` URI 引用的本地图片路径集合。
        font_path: 可选自定义字体文件路径，为 ``None`` 时使用系统字体回退。
        width: 逻辑画布宽度（像素），会按 ``device_pixel_ratio`` 缩放输出。
        device_pixel_ratio: 设备像素比，默认 ``2.0``。

    Returns:
        渲染完成的 PNG 图片字节。
    """
    return await asyncio.to_thread(
        _render_template_sync,
        template_name=template_name,
        stylesheet_name=stylesheet_name,
        context=context,
        image_paths=tuple(image_paths),
        font_path=font_path,
        width=width,
        device_pixel_ratio=device_pixel_ratio,
    )
