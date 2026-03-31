"""动态卡片渲染模块。"""

from __future__ import annotations

import json
from colorsys import hsv_to_rgb, rgb_to_hsv
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from string import hexdigits
from typing import Any

import nonebot_plugin_localstore as store
from nonebot import require

from ..config import plugin_config
from ..core.data_models import TargetState
from .downloader import download_image, download_images
from .models import (
    CardAuthor,
    CardBadge,
    CardBlock,
    CardImage,
    CardLink,
    CardRichNode,
    DynamicCard,
    HelpCard,
    HelpCommand,
    HelpSection,
    HelpToken,
    LiveCard,
)
from .qr import build_qr_code_uri

require("nonebot_plugin_htmlrender")
from nonebot_plugin_htmlrender import template_to_pic  # type: ignore[import-untyped]

_TEMPLATE_DIR = Path(__file__).parent / "templates"
_CACHE_DIR = store.get_cache_dir("nonebot_plugin_bili_dynamic")

_CONTENT_TYPE_MAP: dict[str, str] = {
    "DYNAMIC_TYPE_AV": "视频",
    "DYNAMIC_TYPE_ARTICLE": "专栏",
    "DYNAMIC_TYPE_DRAW": "动态",
    "DYNAMIC_TYPE_WORD": "动态",
    "DYNAMIC_TYPE_FORWARD": "转发",
    "DYNAMIC_TYPE_LIVE": "直播",
    "DYNAMIC_TYPE_LIVE_RCMD": "直播",
    "DYNAMIC_TYPE_MUSIC": "音乐",
    "DYNAMIC_TYPE_PGC": "番剧",
    "DYNAMIC_TYPE_PGC_UNION": "番剧",
    "DYNAMIC_TYPE_COMMON_SQUARE": "动态",
    "DYNAMIC_TYPE_COMMON_VERTICAL": "动态",
    "DYNAMIC_TYPE_UGC_SEASON": "合集",
    "DYNAMIC_TYPE_NONE": "已删除",
}

_LINK_LABEL_MAP: dict[str, str] = {
    "DYNAMIC_TYPE_ARTICLE": "专栏",
    "DYNAMIC_TYPE_AV": "视频",
    "DYNAMIC_TYPE_MUSIC": "音乐",
    "DYNAMIC_TYPE_PGC": "番剧",
    "DYNAMIC_TYPE_PGC_UNION": "番剧",
    "DYNAMIC_TYPE_LIVE": "直播",
    "DYNAMIC_TYPE_LIVE_RCMD": "直播",
}

_LIVE_STATUS_TEXT: dict[int, str] = {
    0: "未开播",
    1: "直播中",
    2: "轮播中",
}

_RICH_TEXT_KIND_MAP: dict[str, str] = {
    "RICH_TEXT_NODE_TYPE_TEXT": "text",
    "RICH_TEXT_NODE_TYPE_EMOJI": "emoji",
    "RICH_TEXT_NODE_TYPE_AT": "at",
    "RICH_TEXT_NODE_TYPE_TOPIC": "topic",
    "RICH_TEXT_NODE_TYPE_WEB": "web",
    "RICH_TEXT_NODE_TYPE_VOTE": "vote",
    "RICH_TEXT_NODE_TYPE_LOTTERY": "lottery",
    "RICH_TEXT_NODE_TYPE_BV": "bv",
    "RICH_TEXT_NODE_TYPE_GOODS": "goods",
}


async def render_dynamic_card(item: dict, target: TargetState | None = None) -> bytes:
    """将 bilibili 动态数据渲染为 PNG 图片。"""
    card = await _build_card(item, target)
    return await template_to_pic(
        template_path=str(_TEMPLATE_DIR),
        template_name="dynamic_card.html.jinja",
        templates={"card": card},
        pages={"viewport": {"width": 800, "height": 100}},
    )


async def render_live_card(
    target: TargetState,
    title: str,
    room_id: int,
    cover_url: str = "",
    area_name: str = "",
) -> bytes:
    """将直播通知渲染为 PNG 图片。"""
    card = await _build_live_card(target, title, room_id, cover_url, area_name)
    return await template_to_pic(
        template_path=str(_TEMPLATE_DIR),
        template_name="live_card.html.jinja",
        templates={"card": card},
        pages={"viewport": {"width": 800, "height": 100}},
    )


async def render_help_card() -> bytes:
    """渲染帮助总览图。"""
    card = _build_help_card()
    return await template_to_pic(
        template_path=str(_TEMPLATE_DIR),
        template_name="help_card.html.jinja",
        templates={"card": card},
        pages={"viewport": {"width": 940, "height": 100}},
    )


def _help_token(text: str, tone: str) -> HelpToken:
    return HelpToken(text=text, tone=tone)


def _help_description(text: str, *aliases: str) -> str:
    if not aliases:
        return text
    return f"{text}\n可用写法：{' / '.join(aliases)}"


def _build_help_card() -> HelpCard:
    """构建当前插件的帮助总览数据。"""
    sections = [
        HelpSection(
            title="订阅",
            commands=[
                HelpCommand(
                    tokens=[
                        _help_token("/bili", "prefix"),
                        _help_token("订阅", "command"),
                        _help_token("uid", "required"),
                    ],
                    description=_help_description(
                        "为当前群订阅指定 UP 主", "订阅", "添加", "sub"
                    ),
                    permission="群管理 / 群主 / 超管",
                ),
                HelpCommand(
                    tokens=[
                        _help_token("/bili", "prefix"),
                        _help_token("取消订阅", "command"),
                        _help_token("uid", "required"),
                    ],
                    description=_help_description(
                        "取消当前群对指定 UP 主的订阅", "取消订阅", "删除", "unsub"
                    ),
                    permission="群管理 / 群主 / 超管",
                ),
                HelpCommand(
                    tokens=[
                        _help_token("/bili", "prefix"),
                        _help_token("列表", "command"),
                    ],
                    description=_help_description(
                        "查看当前群订阅列表", "列表", "订阅列表", "list"
                    ),
                    permission="群聊可用",
                ),
            ],
        ),
        HelpSection(
            title="过滤与提醒",
            commands=[
                HelpCommand(
                    tokens=[
                        _help_token("/bili", "prefix"),
                        _help_token("过滤", "command"),
                        _help_token("查看", "command"),
                        _help_token("uid", "required"),
                    ],
                    description=_help_description(
                        "查看某个订阅在本群的过滤配置",
                        "过滤 查看",
                        "filter show",
                    ),
                    permission="群聊可用",
                ),
                HelpCommand(
                    tokens=[
                        _help_token("/bili", "prefix"),
                        _help_token("过滤", "command"),
                        _help_token("模式", "command"),
                        _help_token("uid", "required"),
                        _help_token("黑名单|白名单", "action"),
                    ],
                    description=_help_description(
                        "切换动态类型过滤模式",
                        "过滤 模式",
                        "filter mode",
                    ),
                    permission="群管理 / 群主 / 超管",
                ),
                HelpCommand(
                    tokens=[
                        _help_token("/bili", "prefix"),
                        _help_token("过滤", "command"),
                        _help_token("类型", "command"),
                        _help_token("uid", "required"),
                        _help_token("添加|删除", "action"),
                        _help_token("动态类型", "required"),
                    ],
                    description=_help_description(
                        "管理动态类型过滤项",
                        "过滤 类型",
                        "filter type",
                    ),
                    permission="群管理 / 群主 / 超管",
                ),
                HelpCommand(
                    tokens=[
                        _help_token("/bili", "prefix"),
                        _help_token("过滤", "command"),
                        _help_token("关键字", "command"),
                        _help_token("uid", "required"),
                        _help_token("添加|删除", "action"),
                        _help_token("关键字", "required"),
                    ],
                    description=_help_description(
                        "管理关键字黑名单",
                        "过滤 关键字",
                        "过滤 关键词",
                        "filter keyword",
                    ),
                    permission="群管理 / 群主 / 超管",
                ),
                HelpCommand(
                    tokens=[
                        _help_token("/bili", "prefix"),
                        _help_token("全体提醒", "command"),
                        _help_token("uid", "required"),
                        _help_token("添加|删除", "action"),
                        _help_token("动态类型", "required"),
                    ],
                    description=_help_description(
                        "控制哪些动态会 @全体成员",
                        "全体提醒",
                        "提醒全体",
                        "atall",
                    ),
                    permission="群管理 / 群主 / 超管",
                ),
            ],
        ),
        HelpSection(
            title="查询",
            commands=[
                HelpCommand(
                    tokens=[
                        _help_token("/bili", "prefix"),
                        _help_token("最新动态", "command"),
                        _help_token("uid", "required"),
                        _help_token("[count]", "optional"),
                    ],
                    description=_help_description(
                        "主动查看某位 UP 主最近动态，默认 1 条，最多 5 条",
                        "最新动态",
                        "new",
                    ),
                    permission="任意会话",
                ),
                HelpCommand(
                    tokens=[
                        _help_token("/bili", "prefix"),
                        _help_token("搜索", "command"),
                        _help_token("keyword", "required"),
                    ],
                    description=_help_description(
                        "搜索 B 站用户并返回 UID 候选", "搜索", "search"
                    ),
                    permission="任意会话",
                ),
            ],
        ),
    ]

    return HelpCard(
        title="",
        sections=sections,
    )


async def _build_live_card(
    target: TargetState,
    title: str,
    room_id: int,
    cover_url: str = "",
    area_name: str = "",
) -> LiveCard:
    """构建 Mirai 风格的直播通知卡片数据。"""
    author = await _build_author_from_target(target)
    cover_path = await _download_optional_image(cover_url)
    url = f"https://live.bilibili.com/{room_id}"
    started_at = target.live_start_ts or int(datetime.now().timestamp())
    ornament_mode = _normalize_ornament_mode(plugin_config.bili_render.card_ornament)
    theme_spec = _resolve_theme_spec(target)
    accent_color = _pick_theme_accent_color(theme_spec)
    return LiveCard(
        author=author,
        top_label="直播" if plugin_config.bili_render.badge.left else "",
        top_right_text=str(room_id) if plugin_config.bili_render.badge.right else "",
        ornament_mode=ornament_mode,
        background_gradient=_build_background_gradient(theme_spec),
        qr_code_uri=build_qr_code_uri(url, accent_color)
        if ornament_mode == "QrCode"
        else "",
        title=title,
        started_at=started_at,
        cover_path=cover_path,
        area_name=area_name,
        url=url,
        footer_text=_render_footer(
            plugin_config.bili_render.live_footer,
            name=target.name,
            uid=target.uid,
            id=room_id,
            time=started_at,
            type_="直播",
        ),
        footer_align=_normalize_footer_align(plugin_config.bili_render.footer_align),
    )


async def _build_author_from_target(target: TargetState) -> CardAuthor:
    """从已存储的 TargetState 构建作者信息。"""
    avatar_path = await _download_optional_image(target.face)
    pendant_path = await _download_optional_image(target.pendant_image)
    nameplate_path = await _download_optional_image(target.nameplate_image)
    decorate_card_path = await _download_optional_image(target.decorate_card_url)

    return CardAuthor(
        name=target.name,
        avatar_path=avatar_path,
        pendant_path=pendant_path,
        nameplate_name=target.nameplate_name,
        nameplate_path=nameplate_path,
        vip_label=target.vip_label,
        vip_nickname_color=target.vip_nickname_color,
        official_desc=target.official_desc,
        fans_medal_name=target.fans_medal_name,
        fans_medal_level=target.fans_medal_level,
        decorate_name=target.decorate_name,
        decorate_card_path=decorate_card_path,
        decorate_type=target.decorate_type,
        decorate_fan_text=target.decorate_fan_text,
        decorate_fan_color=_normalize_color(target.decorate_fan_color),
        decorate_fan_number=target.decorate_fan_number,
    )


async def _build_card(
    item: Mapping[str, Any],
    target: TargetState | None = None,
    *,
    is_forward: bool = False,
) -> DynamicCard:
    """从 bilibili 动态 API 数据构建卡片。"""
    dtype = str(item.get("type") or "DYNAMIC_TYPE_UNKNOWN")
    modules = _as_dict(item.get("modules"))
    author_module = _as_dict(modules.get("module_author"))
    dynamic_module = _as_dict(modules.get("module_dynamic"))
    major = _as_dict(dynamic_module.get("major"))

    author = await _build_author(author_module, target)
    content_type = _CONTENT_TYPE_MAP.get(dtype, "动态")
    timestamp = _to_optional_int(author_module.get("pub_ts"))
    links = _build_links(item, dtype, major)
    did = str(item.get("id_str") or "")
    dynamic_url = f"https://t.bilibili.com/{did}" if did else ""
    qr_url = dynamic_url or (links[0].url if links else "")
    ornament_mode = _normalize_ornament_mode(plugin_config.bili_render.card_ornament)
    top_label = "转发动态" if dtype == "DYNAMIC_TYPE_FORWARD" else "动态"
    if not plugin_config.bili_render.badge.left:
        top_label = ""
    top_right_text = did if plugin_config.bili_render.badge.right else ""
    theme_spec = _resolve_theme_spec(target)
    accent_color = _pick_theme_accent_color(theme_spec)

    blocks: list[CardBlock] = []
    exclusive_placeholder = _is_exclusive_placeholder(author_module, major)
    if exclusive_placeholder:
        blocks.append(_build_default_placeholder_block())
    else:
        dispute = _as_dict(modules.get("module_dispute"))
        dispute_title = str(dispute.get("title") or "")
        if dispute_title:
            blocks.append(
                CardBlock(
                    kind="dispute",
                    title=dispute_title,
                    text=str(dispute.get("desc") or ""),
                )
            )

        topic = _as_dict(dynamic_module.get("topic"))
        topic_name = str(topic.get("name") or "")
        if topic_name:
            blocks.append(CardBlock(kind="topic", text=topic_name))

        desc_block = await _build_rich_text_block(_as_dict(dynamic_module.get("desc")))
        if desc_block is not None:
            blocks.append(desc_block)

        blocks.extend(await _parse_major_blocks(major, is_forward=is_forward))

    if dtype == "DYNAMIC_TYPE_FORWARD":
        orig = item.get("orig")
        if isinstance(orig, Mapping):
            blocks.append(
                CardBlock(
                    kind="repost",
                    nested_card=await _build_card(orig, is_forward=True),
                )
            )

    if not exclusive_placeholder:
        additional_block = await _parse_additional_block(
            _as_dict(dynamic_module.get("additional"))
        )
        if additional_block is not None:
            blocks.append(additional_block)

    return DynamicCard(
        author=author,
        content_type=content_type,
        top_label=top_label,
        top_icon="forward" if dtype == "DYNAMIC_TYPE_FORWARD" else "bilibili",
        top_right_text=top_right_text,
        ornament_mode=ornament_mode,
        background_gradient=_build_background_gradient(theme_spec),
        qr_code_uri=build_qr_code_uri(qr_url, accent_color)
        if ornament_mode == "QrCode"
        else "",
        timestamp=timestamp,
        links=links,
        blocks=blocks,
        footer_text=_render_footer(
            plugin_config.bili_render.dynamic_footer,
            name=author.name if author else "",
            uid=_to_int(author_module.get("mid"), 0),
            id=did,
            time=timestamp,
            type_=content_type,
        ),
        footer_align=_normalize_footer_align(plugin_config.bili_render.footer_align),
    )


async def _build_author(
    author_module: Mapping[str, Any], target: TargetState | None
) -> CardAuthor:
    """构建作者信息，合并 API 数据与存储的资料。"""
    name = str(author_module.get("name") or "")
    face_url = str(author_module.get("face") or "")

    pendant = _as_dict(author_module.get("pendant"))
    pendant_url = str(
        pendant.get("image_enhance")
        or pendant.get("image_enhance_frame")
        or pendant.get("image")
        or ""
    )

    official = _as_dict(author_module.get("official_verify"))
    official_desc = str(official.get("desc") or "")
    official_type = _to_int(official.get("type"), -1)

    vip = _as_dict(author_module.get("vip"))
    vip_label_obj = _as_dict(vip.get("label"))
    vip_label = str(vip_label_obj.get("text") or "")
    vip_nickname_color = str(vip.get("nickname_color") or "")

    decorate = _as_dict(author_module.get("decorate"))
    decorate_name = str(decorate.get("name") or "")
    decorate_card_url = str(decorate.get("card_url") or "")
    decorate_type = _to_optional_int(decorate.get("type"))
    decorate_fan = _as_dict(decorate.get("fan"))
    decorate_fan_text = str(
        decorate_fan.get("num_str")
        or decorate_fan.get("numStr")
        or decorate_fan.get("number")
        or decorate_fan.get("num")
        or ""
    )
    decorate_fan_color = _normalize_color(decorate_fan.get("color"))
    decorate_fan_number = _to_optional_int(
        decorate_fan.get("number") or decorate_fan.get("num")
    )

    icon_badge = _as_dict(author_module.get("icon_badge"))
    icon_badge_text = str(icon_badge.get("text") or "")
    icon_badge_url = str(icon_badge.get("render_img") or icon_badge.get("icon") or "")

    nameplate_name = ""
    nameplate_path: Path | None = None
    paths = await download_images(
        [face_url, pendant_url, decorate_card_url, icon_badge_url], _CACHE_DIR
    )
    avatar_path, pendant_path, decorate_card_path, icon_badge_path = paths

    fans_medal_name = ""
    fans_medal_level = None
    if target:
        if not name:
            name = target.name
        if avatar_path is None and target.face:
            avatar_path = await _download_optional_image(target.face)
        if pendant_path is None and target.pendant_image:
            pendant_path = await _download_optional_image(target.pendant_image)
        if not official_desc and target.official_desc:
            official_desc = target.official_desc
        if not vip_label and target.vip_label:
            vip_label = target.vip_label
        if not vip_nickname_color and target.vip_nickname_color:
            vip_nickname_color = target.vip_nickname_color
        nameplate_name = target.nameplate_name
        if target.nameplate_image:
            nameplate_path = await _download_optional_image(target.nameplate_image)
        fans_medal_name = target.fans_medal_name
        fans_medal_level = target.fans_medal_level
        if not decorate_name and target.decorate_name:
            decorate_name = target.decorate_name
        if decorate_type is None and target.decorate_type is not None:
            decorate_type = target.decorate_type
        if not decorate_fan_text and target.decorate_fan_text:
            decorate_fan_text = target.decorate_fan_text
        if not decorate_fan_color and target.decorate_fan_color:
            decorate_fan_color = _normalize_color(target.decorate_fan_color)
        if decorate_fan_number is None and target.decorate_fan_number is not None:
            decorate_fan_number = target.decorate_fan_number
        if decorate_card_path is None and target.decorate_card_url:
            decorate_card_path = await _download_optional_image(
                target.decorate_card_url
            )

    return CardAuthor(
        name=name,
        avatar_path=avatar_path,
        pendant_path=pendant_path,
        nameplate_name=nameplate_name,
        nameplate_path=nameplate_path,
        icon_badge_path=icon_badge_path,
        icon_badge_text=icon_badge_text,
        vip_label=vip_label,
        vip_nickname_color=vip_nickname_color,
        official_desc=official_desc,
        official_type=official_type,
        fans_medal_name=fans_medal_name,
        fans_medal_level=fans_medal_level,
        decorate_name=decorate_name,
        decorate_card_path=decorate_card_path,
        decorate_type=decorate_type,
        decorate_fan_text=decorate_fan_text,
        decorate_fan_color=decorate_fan_color,
        decorate_fan_number=decorate_fan_number,
    )


async def _parse_major_blocks(
    major: Mapping[str, Any], *, is_forward: bool = False
) -> list[CardBlock]:
    """解析动态 major 卡片。"""
    major_type = str(major.get("type") or "")
    if not major_type:
        return []

    if major_type == "MAJOR_TYPE_ARCHIVE":
        archive = _as_dict(major.get("archive"))
        return [
            await _build_media_block(
                style="compact" if is_forward else "hero",
                title=str(archive.get("title") or ""),
                text=str(archive.get("desc") or "") if not is_forward else "",
                subtitle=str(archive.get("desc") or "") if is_forward else "",
                cover_url=str(archive.get("cover") or ""),
                badge=_badge_from_payload(_as_dict(archive.get("badge")), "视频"),
                right_text=_archive_right_text(archive, include_bvid=True),
                duration_text=str(archive.get("duration_text") or ""),
            )
        ]

    if major_type == "MAJOR_TYPE_BLOCKED":
        blocked = _as_dict(major.get("blocked"))
        return [await _build_blocked_block(blocked)]

    if major_type == "MAJOR_TYPE_DRAW":
        draw = _as_dict(major.get("draw"))
        return [await _build_gallery_block(_extract_image_urls(draw.get("items")))]

    if major_type == "MAJOR_TYPE_ARTICLE":
        article = _as_dict(major.get("article"))
        return [await _build_article_block(article)]

    if major_type == "MAJOR_TYPE_MUSIC":
        music = _as_dict(major.get("music"))
        return [
            await _build_media_block(
                style="compact",
                title=str(music.get("title") or ""),
                subtitle=str(music.get("label") or ""),
                cover_url=str(music.get("cover") or ""),
                badge=CardBadge(text="音乐"),
                right_text=_id_label("au", music.get("id")),
            )
        ]

    if major_type == "MAJOR_TYPE_LIVE":
        live = _as_dict(major.get("live"))
        return [
            await _build_media_block(
                style="compact",
                title=str(live.get("title") or ""),
                subtitle=_concat_parts(
                    str(live.get("desc_first") or ""),
                    str(live.get("desc_second") or ""),
                    sep=" · ",
                ),
                cover_url=str(live.get("cover") or ""),
                badge=_badge_from_payload(_as_dict(live.get("badge")), "直播"),
                right_text=str(live.get("id") or ""),
                status_text=_LIVE_STATUS_TEXT.get(
                    _to_int(live.get("live_state"), -1), ""
                ),
            )
        ]

    if major_type == "MAJOR_TYPE_LIVE_RCMD":
        live_rcmd = _as_dict(major.get("live_rcmd"))
        play_info = _decode_live_play_info(live_rcmd.get("content"))
        status_text = _LIVE_STATUS_TEXT.get(
            _to_int(play_info.get("live_status"), -1), "直播"
        )
        return [
            await _build_media_block(
                style="compact",
                title=str(play_info.get("title") or ""),
                subtitle=_concat_parts(
                    str(play_info.get("parent_area_name") or ""),
                    str(play_info.get("area_name") or ""),
                    sep=" · ",
                ),
                cover_url=str(play_info.get("cover") or ""),
                badge=CardBadge(text=status_text),
                right_text=str(play_info.get("room_id") or ""),
                status_text=status_text,
            )
        ]

    if major_type == "MAJOR_TYPE_PGC":
        pgc = _as_dict(major.get("pgc"))
        stat = _as_dict(pgc.get("stat"))
        subtitle = _concat_parts(
            _stat_text("播放", stat.get("play")),
            _stat_text("弹幕", stat.get("danmaku")),
            sep="  ",
        )
        return [
            await _build_media_block(
                style="compact",
                title=str(pgc.get("title") or ""),
                subtitle=subtitle,
                cover_url=str(pgc.get("cover") or ""),
                badge=_badge_from_payload(_as_dict(pgc.get("badge")), "番剧"),
                right_text=_id_label("ep", pgc.get("epid")),
            )
        ]

    if major_type == "MAJOR_TYPE_UGC_SEASON":
        archive = _as_dict(major.get("ugc_season"))
        return [
            await _build_media_block(
                style="compact",
                title=str(archive.get("title") or ""),
                subtitle=str(archive.get("desc") or ""),
                cover_url=str(archive.get("cover") or ""),
                badge=_badge_from_payload(_as_dict(archive.get("badge")), "合集"),
                right_text=_archive_right_text(archive, include_bvid=False),
                duration_text=str(archive.get("duration_text") or ""),
            )
        ]

    if major_type == "MAJOR_TYPE_COMMON":
        common = _as_dict(major.get("common"))
        return [
            await _build_media_block(
                style="compact",
                title=str(common.get("title") or ""),
                subtitle=str(common.get("desc") or ""),
                extra=str(common.get("label") or ""),
                cover_url=str(common.get("cover") or ""),
                badge=_badge_from_payload(_as_dict(common.get("badge")), "活动"),
            )
        ]

    if major_type == "MAJOR_TYPE_OPUS":
        opus = _as_dict(major.get("opus"))
        blocks: list[CardBlock] = []
        title = str(opus.get("title") or "")
        if title:
            blocks.append(CardBlock(kind="headline", title=title))
        summary_block = await _build_rich_text_block(_as_dict(opus.get("summary")))
        if summary_block is not None:
            blocks.append(summary_block)
        pic_urls = _extract_image_urls(opus.get("pics"))
        if pic_urls:
            blocks.append(await _build_gallery_block(pic_urls))
        return blocks

    if major_type == "MAJOR_TYPE_NONE":
        none_payload = _as_dict(major.get("none"))
        tips = str(none_payload.get("tips") or "该动态内容暂不可用")
        return [CardBlock(kind="info", text=tips)]

    return [
        CardBlock(
            kind="info",
            text=f"暂不支持渲染的动态类型: {major_type}",
        )
    ]


async def _parse_additional_block(
    additional: Mapping[str, Any],
) -> CardBlock | None:
    """解析附加卡片。"""
    additional_type = str(additional.get("type") or "")
    if not additional_type:
        return None

    if additional_type == "ADDITIONAL_TYPE_COMMON":
        common = _as_dict(additional.get("common"))
        return await _build_media_block(
            style="additional",
            label=str(common.get("head_text") or ""),
            title=str(common.get("title") or ""),
            subtitle=str(common.get("desc1") or ""),
            extra=str(common.get("desc2") or ""),
            cover_url=str(common.get("cover") or ""),
        )

    if additional_type == "ADDITIONAL_TYPE_RESERVE":
        reserve = _as_dict(additional.get("reserve"))
        premiere = _as_dict(reserve.get("premiere"))
        desc1 = _as_dict(reserve.get("desc1"))
        desc2 = _as_dict(reserve.get("desc2"))
        desc3 = _as_dict(reserve.get("desc3"))
        label = {
            1: "视频预约",
            2: "直播预约",
            4: "首映预告",
        }.get(_to_int(reserve.get("stype"), 0), "预约")
        return await _build_media_block(
            style="additional",
            label=label,
            title=str(reserve.get("title") or ""),
            subtitle=_concat_parts(
                str(desc1.get("text") or ""),
                str(desc2.get("text") or ""),
                sep="  ",
            ),
            extra=str(desc3.get("text") or ""),
            cover_url=str(premiere.get("cover") or ""),
        )

    if additional_type == "ADDITIONAL_TYPE_VOTE":
        vote = _as_dict(additional.get("vote"))
        return await _build_media_block(
            style="additional",
            label="投票",
            title=str(vote.get("desc") or ""),
            subtitle=f"结束时间 {_format_timestamp(vote.get('end_time'))}",
        )

    if additional_type == "ADDITIONAL_TYPE_UGC":
        ugc = _as_dict(additional.get("ugc"))
        return await _build_media_block(
            style="additional",
            label=str(ugc.get("head_text") or "相关视频"),
            title=str(ugc.get("title") or ""),
            subtitle=_concat_parts(
                f"时长 {ugc.get('duration')}" if ugc.get("duration") else "",
                str(ugc.get("desc_second") or ""),
                sep="  ",
            ),
            cover_url=str(ugc.get("cover") or ""),
        )

    if additional_type == "ADDITIONAL_TYPE_GOODS":
        goods = _as_dict(additional.get("goods"))
        items = _as_list(goods.get("items"))
        if not items:
            return None
        first_item = _as_dict(items[0])
        return await _build_media_block(
            style="additional",
            label=str(goods.get("head_text") or "商品"),
            title=str(first_item.get("name") or ""),
            subtitle=f"{first_item.get('price')} 起" if first_item.get("price") else "",
            cover_url=str(first_item.get("cover") or ""),
        )

    if additional_type == "ADDITIONAL_TYPE_UPOWER_LOTTERY":
        lottery = _as_dict(additional.get("upower_lottery"))
        desc = _as_dict(lottery.get("desc"))
        return await _build_media_block(
            style="additional",
            label="充电抽奖",
            title=str(lottery.get("title") or ""),
            subtitle=str(desc.get("text") or ""),
        )

    return CardBlock(kind="info", text=f"暂不支持的附加卡片: {additional_type}")


async def _build_rich_text_block(
    payload: Mapping[str, Any],
) -> CardBlock | None:
    """构建富文本块。"""
    nodes = await _parse_rich_nodes(payload)
    if not nodes:
        return None
    return CardBlock(kind="richtext", nodes=nodes)


async def _parse_rich_nodes(payload: Mapping[str, Any]) -> list[CardRichNode]:
    """解析富文本节点。"""
    nodes_payload = _as_list(payload.get("rich_text_nodes"))
    if not nodes_payload:
        text = str(payload.get("text") or "")
        return [CardRichNode(kind="text", text=text)] if text else []

    emoji_urls: list[str] = []
    emoji_indexes: list[int] = []
    for index, raw_node in enumerate(nodes_payload):
        node = _as_dict(raw_node)
        if str(node.get("type") or "") != "RICH_TEXT_NODE_TYPE_EMOJI":
            continue
        emoji = _as_dict(node.get("emoji"))
        emoji_url = str(emoji.get("icon_url") or "")
        if emoji_url:
            emoji_urls.append(emoji_url)
            emoji_indexes.append(index)

    emoji_paths = await download_images(emoji_urls, _CACHE_DIR) if emoji_urls else []
    emoji_map = dict(zip(emoji_indexes, emoji_paths))

    result: list[CardRichNode] = []
    for index, raw_node in enumerate(nodes_payload):
        node = _as_dict(raw_node)
        node_type = str(node.get("type") or "")
        text = str(node.get("text") or node.get("orig_text") or "")

        if node_type == "RICH_TEXT_NODE_TYPE_EMOJI":
            path = emoji_map.get(index)
            if path is not None:
                result.append(CardRichNode(kind="emoji", text=text, icon_path=path))
            elif text:
                result.append(CardRichNode(kind="text", text=text))
            continue

        kind = _RICH_TEXT_KIND_MAP.get(node_type, "text")
        if kind == "text" and not text:
            continue
        result.append(CardRichNode(kind=kind, text=text))
    return result


async def _build_gallery_block(urls: list[str]) -> CardBlock:
    """构建图片墙块。"""
    paths = await download_images(urls, _CACHE_DIR)
    images = [CardImage(path=path) for path in paths if path is not None]
    return CardBlock(kind="gallery", images=images)


async def _build_article_block(article: Mapping[str, Any]) -> CardBlock:
    """构建专栏卡片。"""
    cover_urls = [
        str(url) for url in article.get("covers", []) if isinstance(url, str) and url
    ]
    cover_paths = await download_images(cover_urls, _CACHE_DIR)
    images = [CardImage(path=path) for path in cover_paths if path is not None]
    return CardBlock(
        kind="media",
        style="article",
        title=str(article.get("title") or ""),
        text=str(article.get("desc") or ""),
        extra=str(article.get("label") or ""),
        images=images,
        badge=CardBadge(text="专栏"),
        right_text=_id_label("cv", article.get("id")),
    )


async def _build_media_block(
    *,
    style: str,
    title: str,
    subtitle: str = "",
    text: str = "",
    extra: str = "",
    label: str = "",
    cover_url: str = "",
    badge: CardBadge | None = None,
    right_text: str = "",
    duration_text: str = "",
    status_text: str = "",
) -> CardBlock:
    """构建通用媒体块。"""
    cover_path = await _download_optional_image(cover_url)
    return CardBlock(
        kind="media",
        style=style,
        label=label,
        title=title,
        text=text,
        subtitle=subtitle,
        extra=extra,
        cover_path=cover_path,
        badge=badge,
        right_text=right_text,
        duration_text=duration_text,
        status_text=status_text,
    )


async def _build_blocked_block(blocked: Mapping[str, Any]) -> CardBlock:
    """构建包月专属动态占位卡片。"""
    bg_img = _as_dict(blocked.get("bg_img"))
    icon = _as_dict(blocked.get("icon"))
    paths = await download_images(
        [
            str(bg_img.get("img_day") or bg_img.get("img_dark") or ""),
            str(icon.get("img_day") or icon.get("img_dark") or ""),
        ],
        _CACHE_DIR,
    )
    background_path, icon_path = paths
    return CardBlock(
        kind="placeholder",
        title="包月充电专属动态",
        text=str(blocked.get("hint_message") or "请前往 B 站查看完整内容"),
        background_path=background_path,
        icon_path=icon_path,
    )


def _build_default_placeholder_block() -> CardBlock:
    """构建默认专属动态占位卡片。"""
    return CardBlock(
        kind="placeholder",
        title="此动态为专属动态",
        text="请自行查看详情内容",
    )


def _build_links(
    item: Mapping[str, Any], dtype: str, major: Mapping[str, Any]
) -> list[CardLink]:
    """构建底部链接列表。"""
    did = str(item.get("id_str") or "")
    dynamic_url = f"https://t.bilibili.com/{did}" if did else ""

    if dtype == "DYNAMIC_TYPE_FORWARD":
        forward_links: list[CardLink] = []
        if dynamic_url:
            forward_links.append(CardLink("动态", dynamic_url))
        orig = item.get("orig")
        if isinstance(orig, Mapping):
            orig_did = str(orig.get("id_str") or "")
            if orig_did:
                forward_links.append(
                    CardLink("原动态", f"https://t.bilibili.com/{orig_did}")
                )
        return forward_links

    primary_url = _primary_link_url(item, dtype, major)
    primary_label = _LINK_LABEL_MAP.get(dtype)

    links: list[CardLink] = []
    if primary_url and primary_label:
        links.append(CardLink(primary_label, primary_url))
    if dynamic_url and primary_url != dynamic_url:
        links.append(CardLink("动态", dynamic_url))
    return links


def _primary_link_url(
    item: Mapping[str, Any], dtype: str, major: Mapping[str, Any]
) -> str:
    """获取卡片主内容链接。"""
    basic = _as_dict(item.get("basic"))
    basic_jump_url = _normalize_url(basic.get("jump_url"))

    if dtype == "DYNAMIC_TYPE_ARTICLE":
        article = _as_dict(major.get("article"))
        return _normalize_url(article.get("jump_url")) or basic_jump_url

    if dtype == "DYNAMIC_TYPE_AV":
        archive = _as_dict(major.get("archive"))
        return _normalize_url(archive.get("jump_url")) or basic_jump_url

    if dtype == "DYNAMIC_TYPE_MUSIC":
        music = _as_dict(major.get("music"))
        return _normalize_url(music.get("jump_url")) or basic_jump_url

    if dtype in {"DYNAMIC_TYPE_PGC", "DYNAMIC_TYPE_PGC_UNION"}:
        pgc = _as_dict(major.get("pgc"))
        return _normalize_url(pgc.get("jump_url")) or basic_jump_url

    if dtype == "DYNAMIC_TYPE_LIVE":
        live = _as_dict(major.get("live"))
        return _normalize_url(live.get("jump_url")) or basic_jump_url

    if dtype == "DYNAMIC_TYPE_LIVE_RCMD":
        live_rcmd = _as_dict(major.get("live_rcmd"))
        play_info = _decode_live_play_info(live_rcmd.get("content"))
        return _normalize_url(play_info.get("link")) or basic_jump_url

    return ""


def _decode_live_play_info(content: Any) -> dict[str, Any]:
    """解析直播推荐 content 字段。"""
    if isinstance(content, Mapping):
        return _as_dict(_as_dict(content).get("live_play_info"))
    if not isinstance(content, str) or not content:
        return {}
    try:
        payload = json.loads(content)
    except json.JSONDecodeError:
        return {}
    return _as_dict(_as_dict(payload).get("live_play_info"))


def _badge_from_payload(
    payload: Mapping[str, Any], fallback_text: str = ""
) -> CardBadge | None:
    """从接口字段构建徽章。"""
    text = str(payload.get("text") or fallback_text or "")
    if not text:
        return None
    return CardBadge(
        text=text,
        text_color=_normalize_color(payload.get("color")),
        bg_color=_normalize_color(payload.get("bg_color")),
    )


def _archive_right_text(
    payload: Mapping[str, Any], *, include_bvid: bool = True
) -> str:
    """构建视频类右上角标识。"""
    aid = payload.get("aid")
    bvid = str(payload.get("bvid") or "")
    parts = [f"av{aid}" if aid else ""]
    if include_bvid:
        parts.append(bvid)
    return "  |  ".join(part for part in parts if part)


def _extract_image_urls(raw_items: Any) -> list[str]:
    """从不同图片列表结构中提取 URL。"""
    urls: list[str] = []
    for raw_item in _as_list(raw_items):
        item = _as_dict(raw_item)
        url = str(item.get("src") or item.get("url") or "")
        if url:
            urls.append(url)
    return urls


def _stat_text(label: str, value: Any) -> str:
    """拼接统计文案。"""
    text = str(value or "").strip()
    return f"{label}: {text}" if text else ""


def _id_label(prefix: str, value: Any) -> str:
    """构建 ID 徽标。"""
    text = str(value or "").strip()
    return f"{prefix}{text}" if text else ""


def _concat_parts(*parts: str, sep: str = " · ") -> str:
    """拼接非空文本。"""
    clean_parts = [part.strip() for part in parts if part and part.strip()]
    return sep.join(clean_parts)


def _format_timestamp(value: Any) -> str:
    """格式化 Unix 时间戳。"""
    timestamp = _to_optional_int(value)
    if timestamp is None:
        return ""
    return datetime.fromtimestamp(timestamp).strftime("%Y年%m月%d日 %H:%M:%S")


async def _download_optional_image(url: str) -> Path | None:
    """按需下载图片。"""
    return await download_image(url, _CACHE_DIR) if url else None


def _is_exclusive_placeholder(
    author_module: Mapping[str, Any], major: Mapping[str, Any]
) -> bool:
    """判断是否应该渲染为通用专属动态占位。"""
    icon_badge = _as_dict(author_module.get("icon_badge"))
    return (
        str(icon_badge.get("text") or "") == "专属动态"
        and str(major.get("type") or "") != "MAJOR_TYPE_BLOCKED"
    )


def _normalize_url(value: Any) -> str:
    """补全 B 站常见的 // 链接。"""
    url = str(value or "").strip()
    if not url:
        return ""
    if url.startswith("//"):
        return f"https:{url}"
    if url.startswith("/"):
        return f"https://www.bilibili.com{url}"
    return url


def _normalize_color(value: Any) -> str:
    """将接口颜色字段标准化为 #RRGGBB。"""
    if isinstance(value, bool):
        return ""
    if isinstance(value, int):
        return f"#{value & 0xFFFFFF:06x}"

    color = str(value or "").strip()
    if not color:
        return ""
    if color.startswith("#"):
        return color
    if color.isdecimal():
        return f"#{int(color) & 0xFFFFFF:06x}"
    if color.lower().startswith("0x"):
        color = color[2:]
    if len(color) == 8:
        color = color[-6:]
    if len(color) == 6 and all(char in hexdigits for char in color):
        return f"#{color}"
    return ""


def _normalize_ornament_mode(value: Any) -> str:
    mode = str(value or "").strip()
    if mode in {"FanCard", "QrCode", "None"}:
        return mode
    return "FanCard"


def _normalize_footer_align(value: Any) -> str:
    align = str(value or "").strip().lower()
    if align in {"left", "center", "right"}:
        return align
    return "left"


def _render_footer(
    template: str,
    *,
    name: str,
    uid: int,
    id: int | str,
    time: int | None,
    type_: str,
) -> str:
    if not template:
        return ""
    return (
        template.replace("{name}", name)
        .replace("{uid}", str(uid))
        .replace("{id}", str(id))
        .replace("{time}", _format_timestamp(time))
        .replace("{type}", type_)
    )


def _resolve_theme_spec(target: TargetState | None) -> str:
    if target is not None and target.theme_color.strip():
        return target.theme_color
    return plugin_config.bili_render.default_color


def _pick_theme_accent_color(theme_spec: str) -> str:
    colors = _resolve_theme_colors(theme_spec)
    return colors[0] if colors else "#00a1d6"


def _build_background_gradient(theme_spec: str) -> str:
    colors = _resolve_theme_colors(theme_spec)
    if not colors:
        colors = ["#d3edfa"]
    if len(colors) == 1:
        colors = _generate_single_color_gradient(colors[0])
    stops: list[str] = []
    if len(colors) == 1:
        stops.append(f"{colors[0]} 0%")
    else:
        for index, color in enumerate(colors):
            percent = round(index * 100 / (len(colors) - 1))
            stops.append(f"{color} {percent}%")
    return f"linear-gradient(160deg, {', '.join(stops)})"


def _resolve_theme_colors(theme_spec: str) -> list[str]:
    raw_colors = [
        _normalize_color(part)
        for part in str(theme_spec or "").replace("；", ";").split(";")
        if part.strip()
    ]
    colors = [color for color in raw_colors if color]
    if not colors:
        normalized_default = _normalize_color(plugin_config.bili_render.default_color)
        colors = [normalized_default] if normalized_default else ["#d3edfa"]
    return [_apply_color_generator(color) for color in colors]


def _apply_color_generator(color: str) -> str:
    normalized = _normalize_color(color)
    if not normalized:
        return ""
    red = int(normalized[1:3], 16) / 255.0
    green = int(normalized[3:5], 16) / 255.0
    blue = int(normalized[5:7], 16) / 255.0
    hue, saturation, value = rgb_to_hsv(red, green, blue)
    generator = plugin_config.bili_render.color_generator
    if generator.lock_sb:
        saturation = generator.saturation
        value = generator.brightness
    rgb = hsv_to_rgb(hue, saturation, value)
    return "#{:02x}{:02x}{:02x}".format(
        int(round(rgb[0] * 255)),
        int(round(rgb[1] * 255)),
        int(round(rgb[2] * 255)),
    )


def _generate_single_color_gradient(color: str) -> list[str]:
    normalized = _normalize_color(color)
    if not normalized:
        return ["#d3edfa"]
    red = int(normalized[1:3], 16) / 255.0
    green = int(normalized[3:5], 16) / 255.0
    blue = int(normalized[5:7], 16) / 255.0
    hue, saturation, value = rgb_to_hsv(red, green, blue)
    generator = plugin_config.bili_render.color_generator
    if generator.lock_sb:
        saturation = generator.saturation
        value = generator.brightness
    step = (generator.hue_step % 360) / 360.0
    colors: list[str] = []
    for multiplier in (1, 0, -1):
        shifted_hue = (hue + multiplier * step) % 1.0
        rgb = hsv_to_rgb(shifted_hue, saturation, value)
        colors.append(
            "#{:02x}{:02x}{:02x}".format(
                int(round(rgb[0] * 255)),
                int(round(rgb[1] * 255)),
                int(round(rgb[2] * 255)),
            )
        )
    return colors


def _pick_qr_color(author: CardAuthor | None, default: str) -> str:
    """优先使用昵称主题色，缺失时回退到固定色。"""
    if author is None:
        return default
    color = _normalize_color(author.vip_nickname_color)
    return color or default


def _to_optional_int(value: Any) -> int | None:
    """安全转换为可选整数。"""
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _to_int(value: Any, default: int) -> int:
    """安全转换为整数。"""
    parsed = _to_optional_int(value)
    return default if parsed is None else parsed


def _as_dict(value: Any) -> dict[str, Any]:
    """将 Mapping 安全收敛为 dict。"""
    return dict(value) if isinstance(value, Mapping) else {}


def _as_list(value: Any) -> list[Any]:
    """将 list 安全收敛为列表。"""
    return list(value) if isinstance(value, list) else []
