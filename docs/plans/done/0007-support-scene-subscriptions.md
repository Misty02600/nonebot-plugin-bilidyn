# PLAN-0007：统一私聊、群聊与文本频道订阅

| 状态 | 完成时间 |
|---|---|
| 已完成 | 2026-08-31 |

## 问题与最终结果

原实现以裸群号和序列化 Target 保存群订阅，私聊则处于独立的 UserRef 过渡路径；不同平台相同 ID 可能串数据，两个发送器和两套持久化 API 也会持续分化。

现在私聊使用 UserRef，群聊和文本频道使用 SceneRef，统一按编码后的 Ref 保存到 `destinations.json`。场景是否可订阅由 UniRef 能否从当前事件建立稳定引用并用当前 Bot 重建发送目标决定，不维护平台特判。主动推送不保存具体 Bot 路由，而是从 Ref 重建 Target，由 UniRef 按 namespace 和必要的 App authority 选择兼容 Bot。

## 关键改动

| 模块或路径 | 最终改动 |
|---|---|
| `core/data_models.py` | 新增 `SubscriptionRef` 和统一 `DestinationConfig`，移除群专用模型及 Target 序列化。 |
| `infra/data_manager.py` | 所有订阅归属统一存入 `destinations.json`；查询不再创建空配置，轮询只读取被真实订阅引用的目标。新增时先保存目标、再保存归属，失败后可以重试。 |
| `bot/scene.py` | 集中解析 UserRef/SceneRef，并验证当前事件能够形成稳定且可发送的引用。 |
| `bot/handlers/`、`bot/target_resolution.py` | 订阅、列表、退订和名称解析共用当前 Ref；数字 UID 的 `bili new` 不依赖当前场景支持订阅。 |
| `bot/polling.py` | 删除群专用发送器，只从 Ref 重建 Target 后统一投递，由 UniRef 选择兼容 Bot。 |
| `bot/group_cleanup.py` | `bili clear` 只治理群 SceneRef；任一兼容 Bot 可访问或无法可靠检查时都不会误删。 |

## 验证结果

| 成功标准 | 证据或结果 |
|---|---|
| Ref 身份隔离与持久化 | UserRef、SceneRef、相同裸 ID 的不同 namespace、保存后重载均有单元测试。 |
| 能力驱动的场景接入 | 文本频道通过统一的 Ref 生成与 `ref_to_target(ref, bot=bot)` 验证；暂不可路由场景走统一提示。 |
| UniRef 选择 Bot | 测试覆盖主动推送仅传入 Ref，以及同一 namespace 内任一兼容 Bot 可访问时群配置不会被误判为失效。 |
| 写入失败可恢复 | 测试覆盖归属保存失败后的内存回滚、无引用目标不参与轮询，以及重复订阅补齐目标并刷新路由。 |
| 群清理不回归 | 测试覆盖批量场景查询、单群回退、Bot 离线跳过和共享目标回收。 |
| 全量质量检查 | Ruff、Ruff 格式检查、Basedpyright 和 69 项 Pytest 全部通过。 |

## 已知缺口与后续事项

- 不同适配器的事件级行为仍需在真实部署中逐步验证；新增平台能力由 UniRef 提供后，本插件无需增加平台专用分支。
- 本地 JSON 状态仍不支持多个插件进程并发写入同一数据目录。

## 相关文档

- [项目架构](../../architecture/overview.md)
- [命令与运行语义](../../architecture/commands-and-runtime.md)
- [ADR-0001：运行时按配置直接推送，失效群由命令显式治理](../../adr/0001-direct-send-and-manual-stale-group-cleanup.md)
