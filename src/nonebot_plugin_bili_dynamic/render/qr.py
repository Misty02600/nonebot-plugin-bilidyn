"""二维码渲染辅助。"""

from __future__ import annotations

from base64 import b64encode
from io import BytesIO
from typing import cast

import qrcode
from PIL import Image, ImageColor
from qrcode.constants import ERROR_CORRECT_M
from qrcode.image.pil import PilImage


def build_qr_code_uri(url: str, color: str, size: int = 120) -> str:
    """生成适合模板直接引用的二维码 data URI。"""
    if not url:
        return ""

    fill_color = _normalize_fill_color(color)
    qr = qrcode.QRCode(
        border=0,
        box_size=10,
        error_correction=ERROR_CORRECT_M,
    )
    qr.add_data(url)
    qr.make(fit=True)

    image = qr.make_image(
        image_factory=PilImage,
        fill_color=(0, 0, 0),
        back_color=(255, 255, 255),
    )
    rgba = image.get_image().convert("RGBA")
    pixels: list[tuple[int, int, int, int]] = []
    width, height = rgba.size
    for y in range(height):
        for x in range(width):
            red, green, blue, _alpha = cast(
                tuple[int, int, int, int], rgba.getpixel((x, y))
            )
            if red < 128 and green < 128 and blue < 128:
                pixels.append((*fill_color, 255))
            else:
                pixels.append((255, 255, 255, 0))
    rgba.putdata(pixels)
    qr_image = rgba.resize((size, size), Image.Resampling.NEAREST)

    buffer = BytesIO()
    qr_image.save(buffer, format="PNG")
    encoded = b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def _normalize_fill_color(color: str) -> tuple[int, int, int]:
    try:
        raw_fill = ImageColor.getrgb(color)
    except ValueError:
        raw_fill = ImageColor.getrgb("#00a1d6")

    fill = (raw_fill[0], raw_fill[1], raw_fill[2])

    if sum(fill) > 382:
        fill = (
            max(0, int(fill[0] * 0.72)),
            max(0, int(fill[1] * 0.72)),
            max(0, int(fill[2] * 0.72)),
        )
    return fill
