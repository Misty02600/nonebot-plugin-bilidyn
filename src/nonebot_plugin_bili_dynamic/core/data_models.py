"""领域数据模型。"""

from __future__ import annotations

from enum import Enum, StrEnum

import msgspec
from bilibili_api import Credential
from nonebot_plugin_alconna.uniseg import Target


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


def coerce_optional_int(value: object) -> int | None:
    """将可选数值字段收敛为整数或 ``None``。"""
    if value in {"", None}:
        return None
    return coerce_int(value)


def coerce_bool(value: object) -> bool:
    """将运行时输入或接口返回值收敛为布尔值。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


class DynamicFilterType(StrEnum):
    """动态类型过滤枚举。"""

    DYNAMIC = "动态"
    FORWARD = "转发动态"
    VIDEO = "视频"
    ARTICLE = "专栏"
    MUSIC = "音乐"
    LIVE = "直播"


class FilterMode(StrEnum):
    """过滤模式枚举。"""

    WHITE_LIST = "白名单"
    BLACK_LIST = "黑名单"


class TypeFilter(msgspec.Struct, omit_defaults=True):
    """类型过滤配置。"""

    mode: FilterMode = FilterMode.BLACK_LIST
    types: set[DynamicFilterType] = msgspec.field(default_factory=set)


class DynamicFilter(msgspec.Struct, omit_defaults=True):
    """单个订阅的过滤配置。"""

    type_filter: TypeFilter = msgspec.field(default_factory=TypeFilter)
    keyword_blacklist: set[str] = msgspec.field(default_factory=set)


class GroupSubscription(msgspec.Struct, omit_defaults=True):
    """群内单个 UP 主的订阅配置。"""

    uid: int
    dynamic_filter: DynamicFilter = msgspec.field(default_factory=DynamicFilter)
    at_all_types: set[DynamicFilterType] = msgspec.field(default_factory=set)


class GroupConfig(msgspec.Struct, omit_defaults=True):
    """单个群的订阅配置。"""

    push_target: "SerializedTarget | None" = None
    subscriptions: dict[str, GroupSubscription] = msgspec.field(default_factory=dict)


def _dump_strenum_value(value: object) -> str | None:
    """将 StrEnum 持久化为其 value，避免写入 ``Enum.member`` 形式。"""
    if value is None:
        return None
    if isinstance(value, Enum) and isinstance(value.value, str):
        return value.value
    return str(value)


class SerializedTarget(msgspec.Struct, omit_defaults=True):
    """可持久化的 UniSeg Target。"""

    id: str
    parent_id: str = ""
    channel: bool = False
    private: bool = False
    self_id: str | None = None
    extra: dict[str, str] = msgspec.field(default_factory=dict)
    scope: str | None = None
    adapter: str | None = None
    platforms: list[str] | None = None

    @classmethod
    def from_target(cls, target: Target) -> "SerializedTarget":
        """从 UniSeg Target 构建持久化对象。"""
        data = target.dump()
        extra = {str(key): str(value) for key, value in data.get("extra", {}).items()}
        platforms = data.get("platforms")
        return cls(
            id=str(data["id"]),
            parent_id=str(data.get("parent_id") or ""),
            channel=bool(data.get("channel", False)),
            private=bool(data.get("private", False)),
            self_id=str(data["self_id"]) if data.get("self_id") is not None else None,
            extra=extra,
            scope=_dump_strenum_value(data.get("scope")),
            adapter=_dump_strenum_value(data.get("adapter")),
            platforms=[str(item) for item in platforms] if platforms else None,
        )

    def to_target(self) -> Target:
        """恢复为 UniSeg Target。"""
        data: dict[str, str | bool | None | dict[str, str] | list[str]] = {
            "id": self.id,
            "parent_id": self.parent_id,
            "channel": self.channel,
            "private": self.private,
            "self_id": self.self_id,
            "extra": self.extra,
            "scope": self.scope,
            "adapter": self.adapter,
            "platforms": self.platforms,
        }
        return Target.load(data)


class TargetState(msgspec.Struct, omit_defaults=True):
    """订阅目标的共享状态。"""

    uid: int
    name: str
    face: str = ""
    pendant_name: str = ""
    pendant_image: str = ""
    official_desc: str = ""
    vip_label: str = ""
    vip_nickname_color: str = ""
    theme_color: str = ""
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
    theme_color: str = ""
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
        for field in self.__struct_fields__:
            value = getattr(self, field)
            if value in {"", None}:
                continue
            setattr(target, field, value)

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
            theme_color=self.theme_color,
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


class CredentialData(msgspec.Struct, omit_defaults=True):
    """B 站登录凭据。"""

    sessdata: str = ""
    bili_jct: str = ""
    buvid3: str = ""
    buvid4: str = ""
    dedeuserid: str = ""
    ac_time_value: str = ""

    def to_credential(self) -> Credential:
        """转换为 bilibili_api.Credential。

        Returns:
            Credential: bilibili-api 使用的凭据对象。
        """
        return Credential(
            sessdata=self.sessdata or None,
            bili_jct=self.bili_jct or None,
            buvid3=self.buvid3 or None,
            buvid4=self.buvid4 or None,
            dedeuserid=self.dedeuserid or None,
            ac_time_value=self.ac_time_value or None,
        )

    @classmethod
    def from_credential(cls, credential: Credential) -> "CredentialData":
        """从 bilibili-api 凭据创建持久化对象。

        Args:
            credential: bilibili-api 的凭据对象。

        Returns:
            CredentialData: 可持久化的凭据数据。
        """
        return cls(
            sessdata=credential.sessdata or "",
            bili_jct=credential.bili_jct or "",
            buvid3=credential.buvid3 or "",
            buvid4=credential.buvid4 or "",
            dedeuserid=credential.dedeuserid or "",
            ac_time_value=credential.ac_time_value or "",
        )

    def is_configured(self) -> bool:
        """判断是否已有可用登录信息。

        Returns:
            bool: 是否至少存在 SESSDATA。
        """
        return bool(self.sessdata)
