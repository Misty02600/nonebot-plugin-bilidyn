from nonebot import get_driver, get_plugin_config
from pydantic import BaseModel, Field


class CredentialConfig(BaseModel):
    """B站凭据配置"""

    sessdata: str = ""
    bili_jct: str = ""
    buvid3: str = ""
    dedeuserid: str = ""
    ac_time_value: str = ""


class CheckConfig(BaseModel):
    """检测配置"""

    dynamic_interval: int = Field(default=30, ge=10, description="动态检测间隔(秒)")
    live_interval: int = Field(default=30, ge=10, description="直播检测间隔(秒)")
    low_speed_start: int = Field(default=0, ge=0, le=23, description="低频时段起始小时")
    low_speed_end: int = Field(default=8, ge=0, le=23, description="低频时段结束小时")
    low_speed_multiplier: int = Field(
        default=2, ge=1, le=10, description="低频时段间隔倍率"
    )


class PushConfig(BaseModel):
    """推送配置"""

    push_interval: float = Field(default=0.5, ge=0, description="连续推送间隔(秒)")


class RenderBadgeConfig(BaseModel):
    """图片顶部标签开关。"""

    left: bool = Field(default=True, description="是否显示左侧标签")
    right: bool = Field(default=False, description="是否显示右侧编号标签")


class RenderColorGeneratorConfig(BaseModel):
    """渐变色生成器配置。"""

    hue_step: int = Field(default=30, description="单色渐变时的色相步进")
    lock_sb: bool = Field(default=True, description="是否锁定饱和度和亮度")
    saturation: float = Field(default=0.25, ge=0.0, le=1.0, description="锁定饱和度")
    brightness: float = Field(default=1.0, ge=0.0, le=1.0, description="锁定亮度")


class RenderConfig(BaseModel):
    """图片渲染行为配置。"""

    default_color: str = Field(
        default="#d3edfa",
        description="默认主题色，支持用分号分隔多个颜色形成渐变",
    )
    card_ornament: str = Field(
        default="FanCard",
        description="卡片装饰模式: FanCard / QrCode / None",
    )
    color_generator: RenderColorGeneratorConfig = RenderColorGeneratorConfig()
    badge: RenderBadgeConfig = RenderBadgeConfig()
    dynamic_footer: str = Field(
        default="",
        description="动态图片页脚模板，支持 {name} {uid} {id} {time} {type}",
    )
    live_footer: str = Field(
        default="",
        description="直播图片页脚模板，支持 {name} {uid} {id} {time} {type}",
    )
    footer_align: str = Field(
        default="left",
        description="图片页脚对齐方式: left / center / right",
    )


class Config(BaseModel):
    """B站动态订阅插件配置"""

    bili_credential: CredentialConfig = CredentialConfig()
    bili_check: CheckConfig = CheckConfig()
    bili_push: PushConfig = PushConfig()
    bili_render: RenderConfig = RenderConfig()


plugin_config: Config = get_plugin_config(Config)
global_config = get_driver().config

NICKNAME: str = next(iter(global_config.nickname), "")
SUPERUSERS: set[str] = global_config.superusers
