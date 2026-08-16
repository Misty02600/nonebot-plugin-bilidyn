# ADR-0001：运行时按配置直接推送，失效群由命令显式治理

## 状态

已采纳

## 日期

2026-04-13

## 当时遇到了什么

早期实现会在每轮动态和直播检查开始时读取完整群列表，并在本轮发送前过滤已不在列表中的群。通用 OneBot11 工程配方也曾建议“每轮预取一次，而不是每次发送都查”，以减少重复 action。

项目复查后确认，这个快照不能成为强一致的发送前校验：Uninfo 的批量群场景查询仍取决于适配器能力和底层群列表，OneBot V11 路径不能保证绕过平台缓存；NapCat 虽提供 `no_cache`，但当时无法确认缓存层级和 TTL。与此同时，发送失败还可能来自图片媒体构造、exporter 或其他平台错误，不能仅凭一次 `ActionFailed` 或包装后的 `retcode` 稳定推断 Bot 已退群。

如果把群列表或错误分类继续放在自动推送主链路，会增加平台特化、额外调用和误删有效配置的风险，却不能保证投递时目标真实可达。

## 最后决定

1. 动态和直播定时任务按持久化配置中的群目标直接发送，不在每轮开始时预取完整群列表。
2. 发送遇到 `ActionFailed` 时记录群号、目标、消息类型和 `exc.info`，但不在发送链路判断退群、标记失效或删除配置。
3. 群可达性检查保留给超管显式执行的 `bili clear`。扫描采用 best-effort 语义：能确认失效的群进入预览，当前不可检查的群列为跳过；只有 `bili clear confirm` 才删除已确认失效配置并回收无引用目标状态。

## 为什么这样选

- 实际发送是唯一必要的运行时动作；预取快照不能消除发送时状态变化或缓存陈旧。
- 自动推送不依赖“列出所有群”这一并非所有适配器都稳定提供的能力，主链路更简单，也更接近跨适配器消息发送边界。
- 把失败当作排查线索而非退群证据，避免媒体、网络和平台异常被误判为配置失效。
- 删除配置是有状态且难以自动恢复的操作，放到带预览和确认的人工治理命令更安全。

## 没有采用的方案

- **每次向单群发送前查询可达性：** 调用量和时延随群数、消息数增长，同时仍受平台缓存与适配器能力限制。
- **每轮批量预取一次并复用：** 比逐群查询便宜，但仍把自动推送绑定到完整群枚举能力，也不能提供强一致保证。
- **根据单次 `ActionFailed` 自动标记或删除：** 错误语义不足以可靠区分退群与消息构造、网络或平台故障，误删风险不可接受。

## 带来的影响

- 有利：自动推送少一次前置群列表调用，平台依赖和控制流更简单；错误判断不会自动破坏订阅配置。
- 代价：已经退群的目标仍会发生真实发送失败并产生 warning，管理员需要按需执行 `bili clear`。
- 风险：失效配置不会自动自愈；发送状态在投递前推进，因此失败消息当前也不会自动重试。

## 落实与确认

- 实施情况：已落实。
- 提交：`0e491bcb6252d750dc940297c9ab18de43445504`（2026-04-13）。
- 自动推送实现：[`runtime/scheduler.py`](../../src/nonebot_plugin_bili_dynamic/runtime/scheduler.py) 中的 `check_dynamics`、`check_lives` 和 `_send_to_groups`。
- 人工治理实现：[`runtime/group_runtime.py`](../../src/nonebot_plugin_bili_dynamic/runtime/group_runtime.py) 中的 `scan_stale_group_ids`、`cleanup_stale_groups`，以及 [`handlers/command.py`](../../src/nonebot_plugin_bili_dynamic/handlers/command.py) 中的 `handle_clear`。
- 验证证据：[`tests/units/plugin_test.py`](../../tests/units/plugin_test.py) 中的 `test_check_dynamics_sends_directly_by_config`、`test_send_to_groups_warns_on_action_failed` 和群场景扫描测试。

## 相关文档

- [项目架构总览](../architecture/overview.md)
