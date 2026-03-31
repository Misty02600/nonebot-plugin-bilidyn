"""动态卡片渲染数据模型。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


@dataclass(slots=True)
class CardBadge:
    """渲染用徽章。"""

    text: str = ""
    text_color: str = ""
    bg_color: str = ""


@dataclass(slots=True)
class CardLink:
    """卡片底部链接。"""

    label: str
    url: str


@dataclass(slots=True)
class CardAuthor:
    """动态卡片作者信息。"""

    name: str = ""
    avatar_path: Path | None = None
    pendant_path: Path | None = None
    nameplate_name: str = ""
    nameplate_path: Path | None = None
    icon_badge_path: Path | None = None
    icon_badge_text: str = ""
    vip_label: str = ""
    vip_nickname_color: str = ""
    official_desc: str = ""
    official_type: int = -1
    fans_medal_name: str = ""
    fans_medal_level: int | None = None
    decorate_name: str = ""
    decorate_card_path: Path | None = None
    decorate_type: int | None = None
    decorate_fan_text: str = ""
    decorate_fan_color: str = ""
    decorate_fan_number: int | None = None

    @property
    def avatar_path_uri(self) -> str | None:
        if self.avatar_path and self.avatar_path.exists():
            return self.avatar_path.as_uri()
        return None

    @property
    def pendant_path_uri(self) -> str | None:
        if self.pendant_path and self.pendant_path.exists():
            return self.pendant_path.as_uri()
        return None

    @property
    def nameplate_uri(self) -> str | None:
        if self.nameplate_path and self.nameplate_path.exists():
            return self.nameplate_path.as_uri()
        return None

    @property
    def icon_badge_uri(self) -> str | None:
        if self.icon_badge_path and self.icon_badge_path.exists():
            return self.icon_badge_path.as_uri()
        return None

    @property
    def decorate_card_uri(self) -> str | None:
        if self.decorate_card_path and self.decorate_card_path.exists():
            return self.decorate_card_path.as_uri()
        return None

    @property
    def has_pendant(self) -> bool:
        return self.pendant_path_uri is not None

    @property
    def use_compact_decorate(self) -> bool:
        return self.decorate_type in {1, 2}

    @property
    def decorate_fan_label(self) -> str:
        if self.decorate_fan_text:
            return self.decorate_fan_text
        if self.decorate_fan_number is not None:
            return str(self.decorate_fan_number)
        return ""

    @property
    def show_decorate_fan_overlay(self) -> bool:
        return self.decorate_type == 3 and bool(self.decorate_fan_label)

    @property
    def decorate_fan_color_css(self) -> str:
        return self.decorate_fan_color or "#ffffff"

    @property
    def medal_color(self) -> str:
        """根据粉丝牌等级返回主题色。"""
        if self.fans_medal_level is None:
            return "#9cc250"
        level = self.fans_medal_level
        if level <= 4:
            return "#9cc250"
        if level <= 8:
            return "#5896de"
        if level <= 12:
            return "#a068f1"
        if level <= 16:
            return "#f09235"
        if level <= 20:
            return "#e22b2b"
        return "#a068f1"


@dataclass(slots=True)
class CardImage:
    """卡片图片。"""

    path: Path

    @property
    def path_uri(self) -> str:
        return self.path.as_uri()


@dataclass(slots=True)
class CardRichNode:
    """富文本节点。"""

    kind: str
    text: str = ""
    icon_path: Path | None = None

    @property
    def icon_uri(self) -> str | None:
        if self.icon_path and self.icon_path.exists():
            return self.icon_path.as_uri()
        return None


@dataclass(slots=True)
class CardBlock:
    """动态卡片正文块。"""

    kind: str
    style: str = ""
    label: str = ""
    title: str = ""
    text: str = ""
    subtitle: str = ""
    extra: str = ""
    badge: CardBadge | None = None
    cover_path: Path | None = None
    background_path: Path | None = None
    icon_path: Path | None = None
    images: list[CardImage] = field(default_factory=list)
    nodes: list[CardRichNode] = field(default_factory=list)
    nested_card: DynamicCard | None = None
    duration_text: str = ""
    right_text: str = ""
    status_text: str = ""

    @property
    def cover_path_uri(self) -> str | None:
        if self.cover_path and self.cover_path.exists():
            return self.cover_path.as_uri()
        return None

    @property
    def background_path_uri(self) -> str | None:
        if self.background_path and self.background_path.exists():
            return self.background_path.as_uri()
        return None

    @property
    def icon_path_uri(self) -> str | None:
        if self.icon_path and self.icon_path.exists():
            return self.icon_path.as_uri()
        return None


@dataclass(slots=True)
class DynamicCard:
    """动态卡片渲染数据。"""

    author: CardAuthor | None = None
    content_type: str | None = None
    top_label: str = ""
    top_icon: str = "bilibili"
    top_right_text: str = ""
    ornament_mode: str = "FanCard"
    background_gradient: str = ""
    qr_code_uri: str = ""
    timestamp: int | None = None
    links: list[CardLink] = field(default_factory=list)
    blocks: list[CardBlock] = field(default_factory=list)
    extra_info: str | None = None
    footer_text: str = ""
    footer_align: str = "left"

    @property
    def formartted_datetime(self) -> str | None:
        if self.timestamp:
            return datetime.fromtimestamp(self.timestamp).strftime(
                "%Y年%m月%d日 %H:%M:%S"
            )
        return None


@dataclass(slots=True)
class LiveCard:
    """直播通知卡片渲染数据。"""

    author: CardAuthor | None = None
    top_label: str = "直播"
    top_icon: str = "live"
    top_right_text: str = ""
    ornament_mode: str = "FanCard"
    background_gradient: str = ""
    qr_code_uri: str = ""
    title: str = ""
    started_at: int | None = None
    cover_path: Path | None = None
    area_name: str = ""
    url: str = ""
    footer_text: str = ""
    footer_align: str = "left"

    @property
    def cover_path_uri(self) -> str | None:
        if self.cover_path and self.cover_path.exists():
            return self.cover_path.as_uri()
        return None

    @property
    def formatted_started_datetime(self) -> str | None:
        if self.started_at:
            return datetime.fromtimestamp(self.started_at).strftime(
                "%Y年%m月%d日 %H:%M:%S"
            )
        return None


@dataclass(slots=True)
class HelpToken:
    """帮助卡片中的彩色命令块。"""

    text: str
    tone: str = "command"


@dataclass(slots=True)
class HelpLegendItem:
    """帮助卡片顶部图例项。"""

    title: str
    token: HelpToken
    description: str


@dataclass(slots=True)
class HelpCommand:
    """帮助卡片中的命令说明。"""

    tokens: list[HelpToken] = field(default_factory=list)
    description: str = ""
    permission: str = ""


@dataclass(slots=True)
class HelpSection:
    """帮助卡片中的命令分区。"""

    title: str
    commands: list[HelpCommand] = field(default_factory=list)


@dataclass(slots=True)
class HelpCard:
    """帮助卡片渲染数据。"""

    title: str
    subtitle: str = ""
    feature_tags: list[str] = field(default_factory=list)
    legend_items: list[HelpLegendItem] = field(default_factory=list)
    sections: list[HelpSection] = field(default_factory=list)
    footer_text: str = ""
