"""NoneBot 启动配置的加载与运行期策略组装。"""

from nonebot import get_driver, get_plugin_config

from .config import Config
from .policies import DynamicRoutePolicy, PushPolicy, SchedulerPolicy

_plugin_config = get_plugin_config(Config)
_global_config = get_driver().config

_dynamic_route_policy = DynamicRoutePolicy(
    dynamic_mode=_plugin_config.bili_check.dynamic_mode,
)
_scheduler_policy = SchedulerPolicy(
    dynamic_mode=_plugin_config.bili_check.dynamic_mode,
    dynamic_interval=_plugin_config.bili_check.dynamic_interval,
    live_interval=_plugin_config.bili_check.live_interval,
    low_speed_start=_plugin_config.bili_check.low_speed_start,
    low_speed_end=_plugin_config.bili_check.low_speed_end,
    low_speed_multiplier=_plugin_config.bili_check.low_speed_multiplier,
)
_push_policy = PushPolicy(interval=_plugin_config.bili_push.push_interval)
_superusers = frozenset(str(user_id) for user_id in _global_config.superusers)


def get_dynamic_route_policy() -> DynamicRoutePolicy:
    return _dynamic_route_policy


def get_scheduler_policy() -> SchedulerPolicy:
    return _scheduler_policy


def get_push_policy() -> PushPolicy:
    return _push_policy


def get_superusers() -> frozenset[str]:
    return _superusers
