"""订阅检查和持久化共用的目标与分页结果。"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Annotated, TypeAlias

import msgspec
from bilibili_api.exceptions import ResponseCodeException
from nonebot_plugin_uniref import SceneRef, UserRef

UID = Annotated[int, msgspec.Meta(gt=0)]


def coerce_int(value: object, default: int = 0) -> int:
    """将运行时输入或接口返回值收敛为整数。"""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return default
        try:
            return int(stripped)
        except ValueError:
            try:
                return int(float(stripped))
            except ValueError:
                return default
    return default


def dynamic_pub_ts(item: dict) -> int:
    """提取用于比较动态水位的发布时间，缺失时返回零。"""
    return coerce_int(item.get("modules", {}).get("module_author", {}).get("pub_ts", 0))


class TargetState(msgspec.Struct, omit_defaults=True):
    """订阅目标的共享状态。"""

    uid: UID
    name: str
    face: str = ""
    pendant_name: str = ""
    pendant_image: str = ""
    official_desc: str = ""
    vip_label: str = ""
    vip_nickname_color: str = ""
    decorate_name: str = ""
    decorate_card_url: str = ""
    decorate_type: int | None = None
    decorate_fan_text: str = ""
    decorate_fan_color: str = ""
    decorate_fan_number: int | None = None
    nameplate_name: str = ""
    nameplate_image: str = ""
    fans_medal_name: str = ""
    fans_medal_level: int | None = None
    live_room_id: int | None = None
    last_dynamic_ts: int = 0
    is_living: bool = False
    live_start_ts: int | None = None


class ProfileDetails(msgspec.Struct, omit_defaults=True):
    """UP 主展示资料的内部模型。"""

    name: str = ""
    face: str = ""
    pendant_name: str = ""
    pendant_image: str = ""
    official_desc: str = ""
    vip_label: str = ""
    vip_nickname_color: str = ""
    decorate_name: str = ""
    decorate_card_url: str = ""
    decorate_type: int | None = None
    decorate_fan_text: str = ""
    decorate_fan_color: str = ""
    decorate_fan_number: int | None = None
    nameplate_name: str = ""
    nameplate_image: str = ""
    fans_medal_name: str = ""
    fans_medal_level: int | None = None

    def apply_to_target(self, target: "TargetState") -> None:
        """将当前资料合并到目标状态。"""
        for field_name in self.__struct_fields__:
            value = getattr(self, field_name)
            if value in {"", None}:
                continue
            setattr(target, field_name, value)

    def to_target_state(
        self,
        uid: int,
        fallback_name: str,
        live_room_id: int | None,
        last_dynamic_ts: int,
    ) -> "TargetState":
        """基于资料构造完整目标状态。"""
        return TargetState(
            uid=uid,
            name=self.name or fallback_name,
            face=self.face,
            pendant_name=self.pendant_name,
            pendant_image=self.pendant_image,
            official_desc=self.official_desc,
            vip_label=self.vip_label,
            vip_nickname_color=self.vip_nickname_color,
            decorate_name=self.decorate_name,
            decorate_card_url=self.decorate_card_url,
            decorate_type=self.decorate_type,
            decorate_fan_text=self.decorate_fan_text,
            decorate_fan_color=self.decorate_fan_color,
            decorate_fan_number=self.decorate_fan_number,
            nameplate_name=self.nameplate_name,
            nameplate_image=self.nameplate_image,
            fans_medal_name=self.fans_medal_name,
            fans_medal_level=self.fans_medal_level,
            live_room_id=live_room_id,
            last_dynamic_ts=last_dynamic_ts,
        )


class DynamicFetchError(Exception):
    """携带失败前已完成页数的动态请求异常。"""

    def __init__(self, pages: int, cause: Exception) -> None:
        super().__init__("动态分页请求失败")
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
    pages: int = 0
    stop_reason: str = "not_started"
    complete: bool = False


def is_login_invalid_error(exc: Exception) -> bool:
    """判断异常是否代表 B 站登录已失效。"""
    return isinstance(exc, ResponseCodeException) and exc.code == -101


SubscriptionRef: TypeAlias = UserRef | SceneRef


@dataclass
class DynamicUpdate:
    target: TargetState
    items: list[dict]


@dataclass
class LiveStarted:
    target: TargetState
    room_id: int
    title: str
    cover: str
    area_name: str


@dataclass
class LiveEnded:
    target: TargetState
    duration_seconds: int | None


class CredentialStatus(Enum):
    INVALID = "invalid"
    FOLLOW_FEED_AVAILABLE = "follow_feed_available"
