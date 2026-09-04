"""动态与直播推送消息构造。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from nonebot_plugin_alconna.uniseg import Image, UniMessage

from ..core.data_models import TargetState
from ..core.profile import format_profile_summary
from . import render_dynamic_card, render_live_card

if TYPE_CHECKING:
    from loguru import Logger

_DYNAMIC_TYPE_TEXT: dict[str, str] = {
    "DYNAMIC_TYPE_WORD": "动态",
    "DYNAMIC_TYPE_DRAW": "动态",
    "DYNAMIC_TYPE_FORWARD": "转发动态",
    "DYNAMIC_TYPE_AV": "视频",
    "DYNAMIC_TYPE_ARTICLE": "专栏",
    "DYNAMIC_TYPE_MUSIC": "音乐",
    "DYNAMIC_TYPE_LIVE": "直播",
    "DYNAMIC_TYPE_LIVE_RCMD": "直播",
    "DYNAMIC_TYPE_PGC": "番剧",
    "DYNAMIC_TYPE_PGC_UNION": "番剧",
    "DYNAMIC_TYPE_COMMON_SQUARE": "动态",
    "DYNAMIC_TYPE_UGC_SEASON": "合集",
    "DYNAMIC_TYPE_NONE": "已删除",
}


def format_dynamic_message(
    item: dict,
    target_name: str,
    target: TargetState | None = None,
) -> str:
    """格式化动态消息为推送文本。

    Args:
        item: bilibili-api 返回的单条动态数据。
        target_name: 兜底使用的 UP 主名称。
        target: 可选的订阅目标资料，用于补充文本摘要。

    Returns:
        可直接发送的动态文本。
    """
    dtype = item.get("type", "DYNAMIC_TYPE_UNKNOWN")
    type_text = _DYNAMIC_TYPE_TEXT.get(dtype, "动态")

    modules = item.get("modules", {})
    author = modules.get("module_author", {})
    name = author.get("name", target_name)
    pub_time = author.get("pub_time", "")

    dynamic_module = modules.get("module_dynamic", {})
    desc = dynamic_module.get("desc", {})
    text = desc.get("text", "") if desc else ""

    major = dynamic_module.get("major", {})
    major_text = ""
    if major:
        major_type = major.get("type", "")
        if major_type == "MAJOR_TYPE_ARCHIVE":
            title = major.get("archive", {}).get("title", "")
            major_text = f"\n📺 {title}"
        elif major_type == "MAJOR_TYPE_ARTICLE":
            title = major.get("article", {}).get("title", "")
            major_text = f"\n📝 {title}"
        elif major_type == "MAJOR_TYPE_DRAW":
            items = major.get("draw", {}).get("items", [])
            if items:
                major_text = f"\n🖼️ 共{len(items)}张图片"

    dynamic_id = item.get("id_str", "")
    link = f"https://t.bilibili.com/{dynamic_id}" if dynamic_id else ""

    summary = format_profile_summary(target) if target is not None else ""

    parts = [f"【{name}】发布了{type_text}"]
    if summary:
        parts.append(summary)
    if pub_time:
        parts.append(pub_time)
    if text:
        content = text[:200] + ("..." if len(text) > 200 else "")
        parts.append(content)
    if major_text:
        parts.append(major_text)
    if link:
        parts.append(link)
    return "\n".join(parts)


def _format_dynamic_push_message(item: dict, target_name: str) -> str:
    dtype = item.get("type", "DYNAMIC_TYPE_UNKNOWN")
    type_text = _DYNAMIC_TYPE_TEXT.get(dtype, "动态")
    author = item.get("modules", {}).get("module_author", {})
    name = author.get("name", target_name) or target_name
    dynamic_id = item.get("id_str", "")
    parts = [f"{name}@{type_text}"]
    if dynamic_id:
        parts.append(f"https://t.bilibili.com/{dynamic_id}")
    return "\n".join(parts)


def _format_live_message(target: TargetState, title: str, room_id: int) -> str:
    parts = [f"【{target.name}】正在直播！"]
    summary = format_profile_summary(target)
    if summary:
        parts.append(summary)
    parts.append(f"标题: {title}")
    parts.append(f"https://live.bilibili.com/{room_id}")
    return "\n".join(parts)


def format_live_close_message(target_name: str, duration: str = "") -> str:
    message = f"{target_name} 直播结束啦!"
    if duration:
        message += f"\n直播时长: {duration}"
    return message


@dataclass(frozen=True, slots=True)
class CardRenderer:
    """使用启动配置构造动态与直播推送消息。"""

    theme_color: str
    font_uri: str | None = None
    logger: Logger = field(kw_only=True, repr=False, compare=False)

    async def build_dynamic_push_message(
        self,
        item: dict,
        target: TargetState | None,
        fallback_name: str = "",
    ) -> str | UniMessage:
        """生成动态卡片消息，并在渲染失败时回退到文本。"""
        target_name = (
            item.get("modules", {}).get("module_author", {}).get("name", "")
            or (target.name if target is not None else "")
            or fallback_name
        )
        try:
            image_bytes = await render_dynamic_card(
                item,
                target,
                theme_color=self.theme_color,
                font_uri=self.font_uri,
            )
            return (
                UniMessage(Image(raw=image_bytes))
                + "\n"
                + _format_dynamic_push_message(item, target_name)
            )
        except Exception as exc:
            self.logger.debug(f"动态图片渲染失败，回退到文本: {exc!r}")
            return format_dynamic_message(item, target_name, target)

    async def build_live_push_message(
        self,
        target: TargetState,
        title: str,
        room_id: int,
        cover: str = "",
        area_name: str = "",
    ) -> str | UniMessage:
        """生成直播卡片消息，并在渲染失败时回退到文本。"""
        try:
            image_bytes = await render_live_card(
                target,
                title,
                room_id,
                cover,
                area_name,
                theme_color=self.theme_color,
                font_uri=self.font_uri,
            )
            return (
                UniMessage(Image(raw=image_bytes))
                + "\n"
                + f"{target.name}@直播\nhttps://live.bilibili.com/{room_id}"
            )
        except Exception as exc:
            self.logger.debug(f"直播图片渲染失败，回退到文本: {exc!r}")
            return _format_live_message(target, title, room_id)
