from typing import Literal

try:
    from pydantic import BaseModel, Field, field_validator
except ImportError:  # pragma: no cover - 兼容 NoneBot 仍支持的 Pydantic v1
    from pydantic import BaseModel, Field
    from pydantic import validator as field_validator

DynamicMode = Literal["per_up", "follow_feed"]


class CheckConfig(BaseModel):
    """检测配置"""

    dynamic_mode: DynamicMode = Field(
        default="per_up",
        description="动态获取模式：逐 UP 拉取或聚合关注流",
    )
    dynamic_interval: int = Field(default=30, ge=10, description="动态检测间隔(秒)")
    live_interval: int = Field(default=30, ge=10, description="直播检测间隔(秒)")
    low_speed_start: int = Field(default=1, ge=0, le=23, description="低频时段起始小时")
    low_speed_end: int = Field(default=9, ge=0, le=23, description="低频时段结束小时")
    low_speed_multiplier: int = Field(
        default=10, ge=1, le=10, description="低频时段间隔倍率"
    )


class RenderConfig(BaseModel):
    """卡片渲染配置。"""

    theme_color: str = Field(
        default="#D3EDFA",
        description="卡片主题色，支持用分号分隔多个十六进制颜色",
    )
    font_file: str | None = Field(
        default=None,
        description="自定义卡片字体文件名或路径",
    )

    @field_validator("theme_color")
    @classmethod
    def validate_theme_color(cls, value: str) -> str:
        colors = [color.strip() for color in value.replace("；", ";").split(";")]
        if not colors or any(
            len(color) != 7
            or not color.startswith("#")
            or any(char not in "0123456789abcdefABCDEF" for char in color[1:])
            for color in colors
        ):
            raise ValueError("主题色必须是 #RRGGBB，多个颜色之间使用分号分隔")
        return ";".join(colors)


class Config(BaseModel):
    """B站动态订阅插件配置"""

    bili_check: CheckConfig = CheckConfig()
    bili_render: RenderConfig = RenderConfig()
