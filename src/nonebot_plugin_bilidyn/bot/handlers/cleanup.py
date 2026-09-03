"""失效群配置清理命令处理器。"""

from nonebot_plugin_alconna import Query
from nonebot_plugin_uniref import SceneRef

from ...infra.data_manager import data_manager
from ..group_cleanup import cleanup_stale_groups, scan_stale_group_refs
from ..matcher import bili_clear_cmd


def _is_confirm_text(text: str) -> bool:
    return text.strip().lower() in {"confirm", "yes", "y", "确定"}


def _format_clear_preview(
    stale_refs: list[SceneRef], skipped_refs: list[SceneRef]
) -> str:
    lines = ["发现以下失效群配置：", ""]
    for ref in stale_refs:
        destination = data_manager.get_destination(ref)
        subscription_count = len(destination.subscriptions) if destination else 0
        lines.append(f"- {ref.namespace}/{ref.id} ({subscription_count} 个订阅)")
    if skipped_refs:
        lines.extend(
            [
                "",
                (
                    f"另有 {len(skipped_refs)} 个群因当前没有兼容 Bot，"
                    "或兼容 Bot 暂不支持可靠检查，本次未检查。"
                ),
            ]
        )
    lines.extend(["", "如需删除，请执行 `bili clear confirm`"])
    return "\n".join(lines)


@bili_clear_cmd.handle()
async def handle_clear(
    confirm: Query[str] = Query("clear.confirm", ""),
) -> None:
    report = await scan_stale_group_refs(force_refresh=True)
    if not report.stale_refs:
        if report.skipped_refs:
            await bili_clear_cmd.finish(
                "未找到失效的群配置\n"
                f"有 {len(report.skipped_refs)} 个群因当前没有兼容 Bot，"
                "或兼容 Bot 暂不支持可靠检查，本次未检查"
            )
        await bili_clear_cmd.finish("未找到失效的群配置")

    if not _is_confirm_text(confirm.result):
        await bili_clear_cmd.finish(
            _format_clear_preview(report.stale_refs, report.skipped_refs)
        )

    removed_groups, removed_subscriptions = cleanup_stale_groups(report.stale_refs)
    lines = [
        f"已清理 {removed_groups} 个失效群配置",
        f"共移除 {removed_subscriptions} 条订阅关系",
    ]
    if report.skipped_refs:
        lines.append(f"另有 {len(report.skipped_refs)} 个群未检查，原因同预览提示")
    await bili_clear_cmd.finish("\n".join(lines))
