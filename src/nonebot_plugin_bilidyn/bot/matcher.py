"""Bili Alconna 命令与 matcher 声明。"""

from typing import Annotated

from arclet.alconna import Alconna, Args, Subcommand
from nonebot.adapters import Bot, Event
from nonebot.params import Depends
from nonebot.permission import SUPERUSER, Permission
from nonebot_plugin_alconna import on_alconna
from nonebot_plugin_uninfo import ADMIN, GROUP, Session, UniSession

from ..dependencies import get_dynamic_route_policy
from ..policies import DynamicRoutePolicy

bili_cmd = on_alconna(
    Alconna(
        "bili",
        Subcommand(
            "sub",
            Args["uid", int],
            alias=["add"],
            help_text="订阅当前群的 UP 主",
        ),
        Subcommand(
            "unsub",
            Args["uid", str],
            alias=["del"],
            help_text="取消当前群订阅",
        ),
        Subcommand("list", help_text="查看当前群订阅列表"),
        Subcommand(
            "clear",
            Args["confirm?", str],
            help_text="清理当前已失效的群推送配置",
        ),
        Subcommand("login", help_text="发起二维码登录"),
        Subcommand(
            "new",
            Args["uid", str]["count?", int],
            help_text="主动查看某位 UP 的最新动态",
        ),
        Subcommand("help", help_text="查看帮助文本"),
    ),
    block=False,
    auto_send_output=True,
)

DynamicRoutePolicyDep = Annotated[
    DynamicRoutePolicy,
    Depends(get_dynamic_route_policy),
]


async def _group_admin_or_superuser(
    bot: Bot,
    event: Event,
    session: Session | None = UniSession(),
) -> bool:
    if not await GROUP(bot, event) or session is None:
        return False
    return await SUPERUSER(bot, event) or await ADMIN()(bot, event)


GROUP_ADMIN_OR_SUPERUSER = Permission(_group_admin_or_superuser)

bili_help_cmd = bili_cmd.dispatch("help", or_not=True, block=True)
bili_new_cmd = bili_cmd.dispatch("new", block=True)
bili_list_cmd = bili_cmd.dispatch("list", permission=GROUP, block=True)
bili_login_cmd = bili_cmd.dispatch("login", permission=SUPERUSER, block=True)
bili_clear_cmd = bili_cmd.dispatch("clear", permission=SUPERUSER, block=True)
bili_sub_cmd = bili_cmd.dispatch(
    "sub",
    permission=GROUP_ADMIN_OR_SUPERUSER,
    block=True,
)
bili_unsub_cmd = bili_cmd.dispatch(
    "unsub",
    permission=GROUP_ADMIN_OR_SUPERUSER,
    block=True,
)
