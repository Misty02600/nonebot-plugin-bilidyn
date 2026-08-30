from typing import Literal

from nonebot import get_driver, get_plugin_config
from pydantic import BaseModel, Field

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


class PushConfig(BaseModel):
    """推送配置"""

    push_interval: float = Field(default=0.5, ge=0, description="连续推送间隔(秒)")


class Config(BaseModel):
    """B站动态订阅插件配置"""

    bili_check: CheckConfig = CheckConfig()
    bili_push: PushConfig = PushConfig()


plugin_config: Config = get_plugin_config(Config)
global_config = get_driver().config

NICKNAME: str = next(iter(global_config.nickname), "")
SUPERUSERS: set[str] = global_config.superusers
