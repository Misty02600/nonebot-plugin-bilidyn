"""失效群配置清理命令处理器。"""

from nonebot_plugin_alconna import Query

from ...infra.data_manager import data_manager
from ..group_cleanup import cleanup_stale_groups, scan_stale_group_ids
from ..matcher import bili_clear_cmd


def _is_confirm_text(text: str) -> bool:
    return text.strip().lower() in {"confirm", "yes", "y", "确定"}


def _format_clear_preview(
    stale_group_ids: list[str], skipped_group_ids: list[str]
) -> str:
    lines = ["发现以下失效群配置：", ""]
    for group_id in stale_group_ids:
        group = data_manager.get_group(group_id)
        lines.append(f"- {group_id} ({len(group.subscriptions)} 个订阅)")
    if skipped_group_ids:
        lines.extend(
            [
                "",
                (
                    f"另有 {len(skipped_group_ids)} 个群因未绑定群聊推送目标、"
                    "当前适配器暂不支持非侵入式检查，或对应 Bot 当前未在线，本次未检查。"
                ),
            ]
        )
    lines.extend(["", "如需删除，请执行 `bili clear confirm`"])
    return "\n".join(lines)


@bili_clear_cmd.handle()
async def handle_clear(
    confirm: Query[str] = Query("clear.confirm", ""),
) -> None:
    report = await scan_stale_group_ids(force_refresh=True)
    if report.checkable_group_ids and not report.available_self_ids:
        await bili_clear_cmd.finish("当前没有可用的群场景检查能力，无法确认失效群配置")

    if not report.stale_group_ids:
        if report.skipped_group_ids:
            await bili_clear_cmd.finish(
                "未找到失效的群配置\n"
                f"有 {len(report.skipped_group_ids)} 个群因未绑定群聊推送目标、"
                "当前适配器暂不支持非侵入式检查，或对应 Bot 当前未在线，本次未检查"
            )
        await bili_clear_cmd.finish("未找到失效的群配置")

    if not _is_confirm_text(confirm.result):
        await bili_clear_cmd.finish(
            _format_clear_preview(report.stale_group_ids, report.skipped_group_ids)
        )

    removed_groups, removed_subscriptions = cleanup_stale_groups(report.stale_group_ids)
    lines = [
        f"已清理 {removed_groups} 个失效群配置",
        f"共移除 {removed_subscriptions} 条订阅关系",
    ]
    if report.skipped_group_ids:
        lines.append(f"另有 {len(report.skipped_group_ids)} 个群未检查，原因同预览提示")
    await bili_clear_cmd.finish("\n".join(lines))
