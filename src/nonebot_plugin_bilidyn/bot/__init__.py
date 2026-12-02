"""加载命令处理器和启动钩子。"""

from . import handlers as handlers

# NoneBot 按注册顺序执行启动钩子，先完成启动准备，再挂载轮询作业。
from . import startup as startup
from . import tasks as tasks
