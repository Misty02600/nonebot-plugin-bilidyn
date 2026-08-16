# PLAN-0006：采用直接发送与人工失效治理

- 状态：已完成
- 时间：2026-04-10 至 2026-04-13

## 结果

动态和直播任务不再每轮预取完整群列表，而是按持久化 `Target` 直接发送。`ActionFailed` 只记录包含目标、消息类型和 `exc.info` 的 warning，不在发送路径推断退群或自动删除配置；`bili clear` 保留为带预览和确认的人工治理入口。

该策略的原因、备选方案、风险和落实证据由 [ADR-0001](../../adr/0001-direct-send-and-manual-stale-group-cleanup.md) 长期维护。
