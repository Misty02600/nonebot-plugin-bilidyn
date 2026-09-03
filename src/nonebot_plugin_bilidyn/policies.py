"""插件内部使用的只读运行策略。"""

from dataclasses import dataclass

from .config import DynamicMode


@dataclass(frozen=True, slots=True)
class DynamicRoutePolicy:
    dynamic_mode: DynamicMode


@dataclass(frozen=True, slots=True)
class SchedulerPolicy:
    dynamic_mode: DynamicMode
    dynamic_interval: int
    live_interval: int
    low_speed_start: int
    low_speed_end: int
    low_speed_multiplier: int


@dataclass(frozen=True, slots=True)
class RenderPolicy:
    theme_color: str
