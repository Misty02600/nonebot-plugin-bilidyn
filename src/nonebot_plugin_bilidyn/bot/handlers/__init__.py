"""按功能注册 Bili 命令处理器。"""

from . import cleanup as cleanup
from . import dynamics as dynamics
from . import help as help
from . import login as login
from . import subscriptions as subscriptions

__all__ = ("cleanup", "dynamics", "help", "login", "subscriptions")
