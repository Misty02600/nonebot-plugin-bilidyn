"""B 站用户资料细节提取。"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..models import ProfileDetails


def extract_profile_from_user_info(info: Mapping[str, Any]) -> ProfileDetails:
    """从用户详情接口提取展示相关字段。

    Args:
        info: bilibili-api 返回的用户详情字典。

    Returns:
        ProfileDetails: 提取后的内部资料模型。
    """
    pendant = _as_mapping(info.get("pendant"))
    official = _as_mapping(info.get("official"))
    vip = _as_mapping(info.get("vip"))
    vip_label = _as_mapping(vip.get("label"))
    decorate = _as_mapping(info.get("decorate"))
    decorate_fan = _as_mapping(decorate.get("fan"))
    nameplate = _as_mapping(info.get("nameplate"))
    fans_medal = _as_mapping(info.get("fans_medal"))
    medal = _as_mapping(fans_medal.get("medal"))

    return ProfileDetails(
        name=str(info.get("name") or ""),
        face=str(info.get("face") or ""),
        pendant_name=str(pendant.get("name") or ""),
        pendant_image=str(
            pendant.get("image_enhance")
            or pendant.get("image_enhance_frame")
            or pendant.get("image")
            or ""
        ),
        official_desc=str(official.get("title") or official.get("desc") or ""),
        vip_label=str(vip_label.get("text") or ""),
        vip_nickname_color=str(vip.get("nickname_color") or ""),
        decorate_name=str(decorate.get("name") or ""),
        decorate_card_url=str(decorate.get("card_url") or ""),
        decorate_type=_to_optional_int(decorate.get("type")),
        decorate_fan_text=str(
            decorate_fan.get("num_str")
            or decorate_fan.get("numStr")
            or decorate_fan.get("number")
            or decorate_fan.get("num")
            or ""
        ),
        decorate_fan_color=str(decorate_fan.get("color") or ""),
        decorate_fan_number=_to_optional_int(
            decorate_fan.get("number") or decorate_fan.get("num")
        ),
        nameplate_name=str(nameplate.get("name") or ""),
        nameplate_image=str(nameplate.get("image") or ""),
        fans_medal_name=str(
            medal.get("medal_name") or fans_medal.get("medal_name") or ""
        ),
        fans_medal_level=_to_optional_int(
            medal.get("level") or fans_medal.get("level")
        ),
    )


def extract_live_room_id_from_user_info(info: Mapping[str, Any]) -> int | None:
    """从用户详情接口提取直播间 ID。

    Args:
        info: bilibili-api 返回的用户详情字典。

    Returns:
        int | None: 有效直播间 ID；用户没有直播间或字段无效时返回 None。
    """
    live_room = _as_mapping(info.get("live_room"))
    live_room_id = _to_optional_int(live_room.get("roomid"))
    return live_room_id if live_room_id is not None and live_room_id > 0 else None


def extract_profile_from_author(author: Mapping[str, Any]) -> ProfileDetails:
    """从动态作者模块提取展示相关字段。

    Args:
        author: 动态项中的 module_author 字典。

    Returns:
        ProfileDetails: 提取后的内部资料模型。
    """
    pendant = _as_mapping(author.get("pendant"))
    official = _as_mapping(author.get("official_verify"))
    vip = _as_mapping(author.get("vip"))
    vip_label = _as_mapping(vip.get("label"))
    decorate = _as_mapping(author.get("decorate"))
    decorate_fan = _as_mapping(decorate.get("fan"))

    return ProfileDetails(
        name=str(author.get("name") or ""),
        face=str(author.get("face") or ""),
        pendant_name=str(pendant.get("name") or ""),
        pendant_image=str(
            pendant.get("image_enhance")
            or pendant.get("image_enhance_frame")
            or pendant.get("image")
            or ""
        ),
        official_desc=str(official.get("desc") or ""),
        vip_label=str(vip_label.get("text") or ""),
        vip_nickname_color=str(vip.get("nickname_color") or ""),
        decorate_name=str(decorate.get("name") or ""),
        decorate_card_url=str(decorate.get("card_url") or ""),
        decorate_type=_to_optional_int(decorate.get("type")),
        decorate_fan_text=str(
            decorate_fan.get("num_str")
            or decorate_fan.get("numStr")
            or decorate_fan.get("number")
            or decorate_fan.get("num")
            or ""
        ),
        decorate_fan_color=str(decorate_fan.get("color") or ""),
        decorate_fan_number=_to_optional_int(
            decorate_fan.get("number") or decorate_fan.get("num")
        ),
    )


def _to_optional_int(value: object) -> int | None:
    """将可解析的整数字段转为 int，缺失或格式不符时返回 None。"""
    if value is None or value == "":
        return None
    try:
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, int):
            return value
        if isinstance(value, str):
            return int(value)
        return None
    except (TypeError, ValueError):
        return None


def _as_mapping(value: object) -> Mapping[str, Any]:
    """以映射读取资料字段，字段不是映射时返回空字典。"""
    if isinstance(value, Mapping):
        return value
    return {}
