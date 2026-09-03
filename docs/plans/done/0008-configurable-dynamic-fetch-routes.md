# PLAN-0008：用配置选择逐 UP 或关注流动态检测

- 状态：已完成
- 时间：2026-08-29

## 结果

插件通过 `BILI_CHECK__DYNAMIC_MODE` 同时支持两条动态检测路线：

- `per_up` 是默认值，逐个请求本地订阅 UP 的动态，不改变登录账号关注关系。
- `follow_feed` 使用登录账号的聚合动态流，按作者 UID 过滤本地目标，适合订阅 UP 较多的部署。

两条路线共用 `TargetState.last_dynamic_ts`、分页收集、6 小时追赶窗口、直播类动态过滤、渲染和投递管线。切换模式不迁移数据，但修改配置后需要重启插件。

此前“单个 UP 偶尔集中发送历史动态”的已确认启动路径已经切断：启动钩子会在第一次网络等待前，把所有已有目标的动态水位单调推进到插件启动时间。接口返回空列表或暂时失败都不会重新暴露旧水位；运行中断恢复时，固定 6 小时窗口限制最远追赶范围。

## 最终行为与边界

### 分页与水位

- 逐 UP 路线沿用户动态响应的 `offset` 翻页；关注流每轮从 `offset=None` 开始，并只在本轮使用响应游标。
- 到达有效水位、列表末尾或 50 页安全上限时停止。重复或无效游标、无进展和页数上限不会提交不完整水位；关注流会整轮回退逐 UP。
- 候选动态必须严格晚于 `max(last_dynamic_ts, cycle_started_ts - 6h)`；等值和更早的项目不推送。
- 空 `items` 继续按正常列表结束处理，不额外防御 `items=[]` 与 `has_more=true` 同时出现的矛盾响应。这是为保持实现轻量而接受的接口信任边界。
- 新目标初始化没有取得有效动态时间时，以订阅时刻建立基线，因此只检测订阅后的动态，不再吞掉首批后续项目。

### 关注关系

- `follow_feed` 下，首次进入全局订阅的 UID 会先确认登录账号已关注；关注失败时不保存新订阅。
- 插件启动时限速检查已有目标并补齐关注。单个 UID 同步失败只记录日志，不改为逐 UP，也不周期性重试。
- 二维码换号时先用新凭据同步已有目标关注，再保存凭据和本次私聊 UserRef；无有效凭据时关注流跳过本轮检测。
- 目标 UID 等于登录账号自身时跳过关注操作，仍可正常保存本地订阅。
- 退订、最后一个本地引用删除、批量清理和切换到 `per_up` 都不会自动取关。远端残留关注由使用者人工整理。

## 主要实现

- [`config.py::CheckConfig`](../../../src/nonebot_plugin_bilidyn/config.py)：公开模式配置和值域。
- [`application/dynamic_collection.py`](../../../src/nonebot_plugin_bilidyn/application/dynamic_collection.py)：两种分页收集器、共同水位和追赶窗口。
- [`application/follow_sync.py`](../../../src/nonebot_plugin_bilidyn/application/follow_sync.py)：登录账号自身判定、已有目标关注同步，以及新凭据持久化前同步。
- [`bot/polling.py`](../../../src/nonebot_plugin_bilidyn/bot/polling.py)：模式分流、关注流回退、共同处理与主动投递。
- [`infra/bili_client.py`](../../../src/nonebot_plugin_bilidyn/infra/bili_client.py)：聚合流、关系查询和关注 SDK 适配。
- [`bot/handlers/subscriptions.py`](../../../src/nonebot_plugin_bilidyn/bot/handlers/subscriptions.py)：首次全局订阅的关注确认和订阅时间基线。
- [`bot/handlers/login.py`](../../../src/nonebot_plugin_bilidyn/bot/handlers/login.py)：新登录凭据的同步后启用。
- [`infra/data_manager.py::DataManager.advance_dynamic_watermarks`](../../../src/nonebot_plugin_bilidyn/infra/data_manager.py)：启动水位批量单调推进。

## 验证

代表性回归覆盖配置与分流、逐 UP 跨页和 6 小时边界、关注流过滤与游标重置、聚合异常回退、启动水位、空初始化基线、换号同步顺序、无凭据跳过和关注生命周期。SDK 边界均使用 mock，不执行真实关注或取关。

当前 Windows / Python 3.14 环境中，`nonebot-plugin-htmlrender` 的 Playwright 驱动可能在全部断言结束后停在会话关闭阶段；这属于测试进程退出问题，不是动态调度逻辑失败。

## 相关资料

- [`bilibili-api-python 17.4.2`](https://pypi.org/project/bilibili-api-python/17.4.2/)
- [`bilibili-api-collect` 聚合动态接口归档](https://github.com/bilibili-plugins/bilibili-api-collect/blob/cfc5fddcc8a94b74d91970bb5b4eaeb349addc47/docs/dynamic/all.md)
- [`bilibili-api-collect` 用户关系接口归档](https://github.com/bilibili-plugins/bilibili-api-collect/blob/cfc5fddcc8a94b74d91970bb5b4eaeb349addc47/docs/user/relation.md)
- [`bilibili-dynamic-mirai-plugin::DynamicService`](https://github.com/Colter23/bilibili-dynamic-mirai-plugin/blob/e07db1c9131b59fbd550fe9042556e20b4d877e2/src/main/kotlin/top/colter/mirai/plugin/bilibili/service/DynamicService.kt)
- [PLAN-0005：启动时刷新动态基线](0005-startup-dynamic-baseline.md)
- [PLAN-0007：统一私聊、群聊与文本频道订阅](0007-support-scene-subscriptions.md)
