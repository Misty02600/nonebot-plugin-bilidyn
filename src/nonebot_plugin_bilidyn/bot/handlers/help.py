"""帮助命令处理器。"""

from ... import USAGE_TEXT
from ..matcher import bili_help_cmd


@bili_help_cmd.handle()
async def handle_help() -> None:
    await bili_help_cmd.finish(USAGE_TEXT)
