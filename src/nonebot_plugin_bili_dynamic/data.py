"""数据层兼容导出。"""

from .core.data_models import (
    CredentialData,
    GroupConfig,
    GroupSubscription,
    TargetState,
)
from .infra.data_manager import DataManager, data_manager

__all__ = [
    "CredentialData",
    "DataManager",
    "GroupConfig",
    "GroupSubscription",
    "TargetState",
    "data_manager",
]
