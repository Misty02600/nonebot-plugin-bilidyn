# PLAN-0007：支持基于场景的订阅

- 状态：进行中
- 首次记录：2026-04-14
- 最后更新：2026-08-16

## 背景

当前订阅归属、持久化接口、命令文案和清理逻辑都以群聊为中心。UniSeg `Target` 已能表达跨适配器发送目标，因此频道支持的主要难点不是发送，而是把“当前群”升级为稳定的“当前场景”。

目标是在不回归现有群聊行为的前提下，让 `list`、`sub`、`unsub`、`new` 和自动推送共享私聊、群聊与文本子频道主流程。私聊订阅只属于当前用户；频道只支持当前子频道，不做 guild 聚合。

## 当前设计与缺口

- [`core/data_models.py`](../../../src/nonebot_plugin_bili_dynamic/core/data_models.py) 使用 `GroupConfig` 表达订阅归属。
- [`infra/data_manager.py`](../../../src/nonebot_plugin_bili_dynamic/infra/data_manager.py) 按 `groups/<group_id>.json` 保存配置。
- [`handlers/command.py`](../../../src/nonebot_plugin_bili_dynamic/handlers/command.py) 的权限、名称解析和提示文案假设当前会话是群聊。
- [`runtime/scheduler.py`](../../../src/nonebot_plugin_bili_dynamic/runtime/scheduler.py) 已按保存的 `Target` 直接发送，可延续到场景模型。

只放开框架的 `GUILD` 权限会同时接纳 guild 根节点和真正可发消息的 channel，却不会解决存储主键、订阅所有权和清理语义，因此不是完整方案。

## 已确认事项

- 第一阶段支持当前用户私聊、当前群和当前文本子频道。
- 不支持 guild 级聚合订阅，也不添加频道专属 UI 或细粒度频道治理。
- 插件尚未发布，不兼容或迁移旧 `groups/` 数据，直接切换新布局。
- 数据按 `scope` 分文件，保存为 `scopes/<scope-key>.json`；文件内使用 `session.scene_path` 作为键。
- 内存结构为 `dict[str, dict[str, SceneData]]`，即 `scope_key -> scene_path -> SceneData`。
- `SceneData` 使用最小字段：`id`、`parent_id`、`is_private`、`is_channel`、`push_target`、`subscriptions`；`scope` 和 `scene_path` 不在值内重复保存。
- 私聊用户可管理自己的订阅；群聊和文本子频道继续要求管理员、所有者或超级用户。
- 旧的 `get_group*` / `list_group*` 不保留兼容包装层。

## 技术路线

1. 在 `core/data_models.py` 用 `SceneData` 替换 `GroupConfig`，明确 scope 文件编码结构。
2. 在 `infra/data_manager.py` 增加场景级读取、保存、绑定目标、增删订阅和遍历接口，存储切换到 `scopes/`。
3. 在命令层建立统一当前场景引用，返回 `scope_key`、`scene_path`、`Target` 和场景语义；名称匹配限制在当前场景。
4. 建立“可订阅场景”权限，只接纳私聊、群聊和文本子频道，避免把 guild 根节点当作发送目标。
5. 调度按 `scope_key + scene_path` 遍历订阅并复用已有直接发送策略；`bili clear` 改为 best-effort 场景治理。
6. 同步架构和命令语义文档。

## 待确认事项

### D-001 · P1：scope 文件名规范

需要确认是否直接使用 `SupportScope.value` 的 kebab-case 值作为 `scope_key`，例如 `qq-client`、`qq-api`。它会成为持久化文件名和长期数据标识，实施前需要结合当前 `nonebot-plugin-uninfo` 版本核对稳定性。

## 完成标准与验证

- 群聊现有订阅、退订、列表、名称匹配和推送测试不回归。
- 私聊订阅只影响当前用户场景，能创建、列出、取消并收到推送。
- 文本子频道订阅以当前 channel 为归属，不扩散到同 guild 的其他 channel。
- guild 根节点和不可发送场景被明确拒绝。
- 相同裸 ID 在不同 scope 或 scene path 下不会串数据。
- 清理逻辑不会把暂不可查询的私聊、群聊或子频道误删。
- 数据写入继续保持原子替换；共享目标只在没有任何场景引用后回收。
