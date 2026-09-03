# ADR-0004：保留暂时不可达的订阅归属

## 状态

已采纳

## 日期

2026-09-03

## 关系

本决定替代 [ADR-0001](0001-direct-send-and-manual-stale-group-cleanup.md) 中由 `bili clear` 人工判断并删除失效群配置的部分；运行时直接发送、失败时只记录日志的决定保持不变。

## 遇到了什么

原有 `bili clear [confirm]` 会枚举 Bot 当前可见场景，再把缺失项视为待清理配置。这种结果只表示一次查询中没有枚举到目标，不能统一证明跨平台场景已经永久失效。Bot 暂时离线、权限变化、缓存、接口能力差异或会话暂时不可见，都可能得到相同结果。

删除订阅归属会同时影响持久化关系和无引用目标状态。现有跨平台抽象没有提供足以支撑这种破坏性判断的统一生命周期语义，因此插件不应自行补充分平台推断。

## 决定

1. 移除 `bili clear [confirm]` 命令、场景扫描逻辑和对应处理器。
2. 插件不根据场景枚举结果或发送失败自动删除订阅归属。
3. 主动推送无法完成时保留配置并记录日志；场景恢复可达后继续使用原订阅。
4. 用户仍可在可访问的原会话执行 `bili unsub`。其他清理需求由管理员直接管理本地数据，或等待跨平台抽象提供明确、统一的失效语义后再重新设计。

## 带来的影响

- 有利：避免把暂时不可见或平台能力不足误判为永久失效，业务层不再维护分平台清理分支。
- 有利：删除命令不会修改已有 JSON 结构和内容，不需要数据迁移。
- 代价：已经永久不可达的订阅归属可能继续保留，并在轮询发送时产生 warning。
- 代价：无法进入原会话时，插件命令不再提供批量清理入口。

## 落实与确认

- 命令树位于 [`bot/matcher.py`](../../src/nonebot_plugin_bilidyn/bot/matcher.py)，不再声明 `clear` 子命令。
- 处理器注册位于 [`bot/handlers/__init__.py`](../../src/nonebot_plugin_bilidyn/bot/handlers/__init__.py)，不再加载清理处理器。
- 持久化层位于 [`infra/data_manager.py`](../../src/nonebot_plugin_bilidyn/infra/data_manager.py)，只保留正常订阅和退订所需的归属操作。
- [`tests/units/plugin_test.py`](../../tests/units/plugin_test.py) 继续覆盖发送失败只记录日志、不删除配置的行为。

## 相关文档

- [项目架构总览](../architecture/overview.md)
- [命令与运行语义](../architecture/commands-and-runtime.md)
