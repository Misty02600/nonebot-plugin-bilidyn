"""构造动态与直播推送消息，投递登录失效提醒。"""

from __future__ import annotations

from nonebot import logger
from nonebot.exception import ActionFailed
from nonebot_plugin_alconna.uniseg import Image, SerializeFailed, UniMessage
from nonebot_plugin_uniref import UserRef, encode_ref, ref_to_target

from ..infra.render.cards import CardRenderer
from ..models import TargetState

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


def format_profile_summary(target: TargetState) -> str:
    """格式化当前目标的资料摘要。

    Args:
        target: 目标状态。

    Returns:
        str: 文本摘要；若无可展示信息则返回空字符串。
    """
    parts: list[str] = []
    if target.pendant_name:
        parts.append(f"挂件:{target.pendant_name}")
    if target.official_desc:
        parts.append(f"认证:{target.official_desc}")
    if target.vip_label:
        parts.append(f"会员:{target.vip_label}")
    if target.decorate_name:
        decorate = target.decorate_name
        decorate_fan = target.decorate_fan_text
        if not decorate_fan and target.decorate_fan_number is not None:
            decorate_fan = str(target.decorate_fan_number)
        if decorate_fan:
            decorate = f"{decorate} #{decorate_fan}"
        parts.append(f"装扮:{decorate}")
    if target.nameplate_name:
        parts.append(f"铭牌:{target.nameplate_name}")
    if target.fans_medal_name:
        fans_medal = target.fans_medal_name
        if target.fans_medal_level is not None:
            fans_medal = f"{fans_medal} Lv.{target.fans_medal_level}"
        parts.append(f"粉丝牌:{fans_medal}")
    return " | ".join(parts)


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


def format_live_close_message(target_name: str, duration: str = "") -> str:
    message = f"{target_name} 直播结束啦!"
    if duration:
        message += f"\n直播时长: {duration}"
    return message


async def build_dynamic_push_message(
    item: dict,
    target: TargetState | None,
    renderer: CardRenderer,
    fallback_name: str = "",
) -> str | UniMessage:
    """生成动态卡片消息，渲染失败时回退到文本。"""
    target_name = (
        item.get("modules", {}).get("module_author", {}).get("name", "")
        or (target.name if target is not None else "")
        or fallback_name
    )
    try:
        image_bytes = await renderer.render_dynamic_card(item, target)
        dtype = item.get("type", "DYNAMIC_TYPE_UNKNOWN")
        type_text = _DYNAMIC_TYPE_TEXT.get(dtype, "动态")
        dynamic_id = item.get("id_str", "")
        caption_parts = [f"{target_name}@{type_text}"]
        if dynamic_id:
            caption_parts.append(f"https://t.bilibili.com/{dynamic_id}")
        return UniMessage(Image(raw=image_bytes)) + "\n" + "\n".join(caption_parts)
    except Exception as exc:
        logger.debug(f"动态卡片渲染失败，改用文本：{exc!r}")
        return format_dynamic_message(item, target_name, target)


async def build_live_push_message(
    target: TargetState,
    title: str,
    room_id: int,
    renderer: CardRenderer,
    cover: str = "",
    area_name: str = "",
) -> str | UniMessage:
    """生成直播卡片消息，渲染失败时回退到文本。"""
    try:
        image_bytes = await renderer.render_live_card(
            target,
            title,
            room_id,
            cover,
            area_name,
        )
        return (
            UniMessage(Image(raw=image_bytes))
            + "\n"
            + f"{target.name}@直播\nhttps://live.bilibili.com/{room_id}"
        )
    except Exception as exc:
        logger.debug(f"直播间 {room_id} 渲染失败，改用文本：{exc!r}")
        parts = [f"【{target.name}】正在直播！"]
        summary = format_profile_summary(target)
        if summary:
            parts.append(summary)
        parts.append(f"标题: {title}")
        parts.append(f"https://live.bilibili.com/{room_id}")
        return "\n".join(parts)


async def send_login_notice(notice_ref: UserRef, message: str) -> bool:
    """投递提醒并记录目标是否可达。"""
    try:
        await UniMessage(message).send(target=ref_to_target(notice_ref))
        logger.info(f"已向 {encode_ref(notice_ref)} 发送登录失效提醒")
        return True
    except (ActionFailed, SerializeFailed) as exc:
        logger.warning(f"向 {encode_ref(notice_ref)} 发送登录失效提醒失败：{exc!r}")
        return False
    except Exception:
        logger.exception(f"向 {encode_ref(notice_ref)} 发送登录失效提醒失败")
        return False
