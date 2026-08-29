# PLAN-0008：用配置选择逐 UP 或关注流动态检测

| 状态 | 首次记录 | 最后更新 |
|---|---|---|
| 讨论中 | 2026-08-29 | 2026-08-29 |

## 背景

当前插件只有“逐 UP 拉取”路线：每轮遍历所有 `TargetState`，分别请求该 UP 的动态列表。它不会改变登录账号的关注关系，单个 UP 失败也容易隔离，但稳态请求数和每轮耗时随订阅 UP 数量线性增长。

旧 Mirai 参考插件采用“关注流”路线：群内订阅时让登录账号关注对应 UP，再轮询账号的聚合动态流并按作者 UID 分发。若订阅很多 UP、每个检查间隔内只有少量新动态，通常一页聚合流就能覆盖全部目标，请求量主要取决于新动态页数，而不是订阅 UP 数量。这正是关注流更适合多 UP 的原因；但登录账号还关注大量非插件目标或短时间动态很多时，翻页数会上升，优势会缩小。

本计划不强制二选一。目标是同时支持两条稳态检测路线，并通过 `BILI_CHECK__DYNAMIC_MODE` 选择：

- `per_up`：逐 UP 拉取，不操作关注关系；
- `follow_feed`：同步关注关系并读取聚合动态流。

两种模式必须共用订阅数据、每个 UID 的动态基线、渲染和投递流程。切换模式不能补发停机期间或切换前的历史动态，也不能改变直播轮询、直播类动态过滤和发送失败不重放的现有语义。

实际运行还出现过“单个 UP 偶尔突然把一批历史动态逐条发送”的现象。源码核查已经找到与现象吻合的可达路径：启动基线刷新对该 UID 失败后，调度仍会启动，而旧的正数基线会让后续轮询把其后的首页动态全部当成新内容。由于没有保留事故当时的日志，不能断言每次事故都由这一条路径触发；本计划仍应把它作为两种路线共同的正确性问题处理，并为正常运行中的长时间请求失败增加有界追赶，避免分页能力反而放大消息洪峰。

## 两条路线的取舍

| 维度 | `per_up` | `follow_feed` |
|---|---|---|
| 稳态请求规模 | 至少每个订阅 UID 一次，遇到积压还需按 UID 翻页，即约 `O(U + pages)` | 通常一次首页请求，按聚合流的新内容继续翻页，即约 `O(feed pages)` |
| 多 UP 场景 | UP 越多，每轮请求和固定等待越长 | UP 数量增加但动态较稀疏时仍可能只需一页 |
| 故障隔离 | 单个 UID 请求失败不影响其他 UID | 聚合请求失败会影响本轮全部动态检测 |
| 登录账号副作用 | 无关注/取关副作用 | 需要有效 `SESSDATA` 与 `bili_jct`，会占用关注名额并可能触发平台风控 |
| 外部关注干扰 | 无 | 非插件关注的动态也进入聚合流，必须过滤；非插件关注越多，翻页成本越高 |
| 路由依据 | 请求目标 UID 已知 | 从 `items[].modules.module_author.mid` 识别作者，只向本地订阅该 UID 的场景推送 |

不能给出固定的“超过 N 个 UP 就一定更快”：临界点还取决于检查间隔、动态发布密度、登录账号的其他关注和接口单页容量。配置的意义是让部署者按账号用途和实际负载选择，而不是在运行时自动猜测。

## 当前设计与缺口

### 相关实现与当前行为

- [`config.py::CheckConfig`](../../../src/nonebot_plugin_bilidyn/config.py) 只配置检测间隔和低频时段，没有动态来源模式。
- [`infra/bili_client.py::get_user_dynamics_new`](../../../src/nonebot_plugin_bilidyn/infra/bili_client.py) 是目前唯一的动态列表适配入口；文件尚未封装聚合动态流和用户关系操作。
- [`runtime/scheduler.py::refresh_dynamic_baselines_on_startup`](../../../src/nonebot_plugin_bilidyn/runtime/scheduler.py) 启动时逐 UID 尝试刷新基线；当前调用接口没有向启动流程返回每个 UID 是否真正完成刷新。
- [`runtime/scheduler.py::check_dynamics`](../../../src/nonebot_plugin_bilidyn/runtime/scheduler.py) 每轮逐 UID 请求一次首页，按 `last_dynamic_ts` 过滤、先推进状态，再渲染并投递。
- [`__init__.py::_startup`](../../../src/nonebot_plugin_bilidyn/__init__.py) 在基线刷新协程返回后无条件注册调度任务，不区分全部成功、单个 UID 失败或登录在刷新途中失效。
- [`handlers/command.py::handle_sub`](../../../src/nonebot_plugin_bilidyn/handlers/command.py) 和 `handle_unsub` 只修改本地订阅；批量失效群清理还会从 [`runtime/group_runtime.py`](../../../src/nonebot_plugin_bilidyn/runtime/group_runtime.py) 删除订阅。
- [`infra/data_manager.py::DataManager`](../../../src/nonebot_plugin_bilidyn/infra/data_manager.py) 以全局 UID 目标表达共享状态；`get_group_ids_by_target()` 已能判断一个 UID 是否仍被其他群引用。
- [`tests/units/plugin_test.py`](../../../tests/units/plugin_test.py) 已覆盖逐 UID 动态轮询、启动基线、直播类动态过滤、登录失效和本地订阅引用回收。

### 缺口、证据与影响

1. 当前每轮会为每个 UID 请求并等待，订阅数量增加后，实际完成一轮检查的时间会越来越偏离配置间隔。
2. 当前逐 UP 路线只取首页。如果一个检查间隔内新增动态超过一页，代码会把基线直接推进到首页最新时间，首页之外但仍晚于旧基线的动态可能永久漏掉。
3. 历史连发的启动路径已经由源码确认：`refresh_dynamic_baselines_on_startup()` 在响应为空、`items` 为空或单 UID 请求抛出非登录异常时直接跳过该 UID；`_startup()` 随后仍注册调度。若持久化的 `last_dynamic_ts` 是过期的正数，它会绕过 `check_dynamics()` 仅对 `last_dynamic_ts <= 0` 生效的“只建基线”兜底。轮询会收集首页中所有 `pub_ts > last_dynamic_ts` 的项目，再经 `reversed(push_items)` 从旧到新逐条发送。这条因果链与“偶发、只影响一个 UP、历史动态逐条出现”的报告一致，证据状态为源码确认，事故的唯一归因仍待运行日志佐证。
4. 不重启也存在相邻路径：某个 UID 在正常运行中连续请求失败时，基线保持不变；恢复后的轮询会把故障期间的项目视为待补发内容。当前实现只取首页，所以单周期发送量受接口单页容量限制；本计划加入分页后，如果没有停止边界，可能读取并发送更长的积压，因此把 24 小时 cutoff 记录为后续备选。
5. 聚合路线不仅是更换一个请求函数：它还需要跨场景引用计数、关注所有权、模式切换基线、聚合项按 UID 分组，以及批量清理后的关系收敛。
6. `bilibili-api-python 17.4.2` 提供 `dynamic.get_dynamic_page_info(credential, offset=...)` 和 `User.modify_relation(RelationType.SUBSCRIBE/UNSUBSCRIBE)`。SDK 暴露了 offset 参数，归档接口资料进一步明确：聚合流同一轮的下一页由响应 `offset` 指向，`page` 不是有效游标。
7. 关注操作要求登录凭据同时具有 `SESSDATA` 和 `bili_jct`。平台还会返回关注上限、隐私限制、黑名单或重复关注等错误，因此本地订阅成功不能被误报为远端关注成功。

## 技术路线

### 目标行为与共同不变量

- 在 [`config.py`](../../../src/nonebot_plugin_bilidyn/config.py) 定义受限模式值，并把公开配置落在 `CheckConfig.dynamic_mode`，环境变量为 `BILI_CHECK__DYNAMIC_MODE=per_up|follow_feed`。配置在进程启动时读取，修改后需要重启，不做运行时热切换。
- `TargetState.last_dynamic_ts` 继续作为两个模式共同的逐 UID 持久化基线。动态获取方式改变，但“哪些内容算新动态”和模式切换不依赖另一套不可兼容状态。
- 启动时仍逐 UID 刷新基线，即使选择 `follow_feed` 也不省略这一步；只有当前进程已经为某个 UID 成功建立可靠基线后，该 UID 才能进入投递状态。关注流是稳态请求优化，不以补发停机历史为代价。
- 两种模式都沿 `offset` 翻页到已有基线、`has_more=false` 或无有效下一游标。若以后确认 24 小时回溯边界，则共同收集器只需把它与已有基线取较新者作为停止条件，不另建一套历史状态。直播类动态仍只推进基线，不进入动态推送。
- `last_dynamic_ts` 只能单调前进；分页异常时不能提交会跨过未读取内容的新基线。
- 动态项统一进入同一个“按 UID 过滤 → 更新资料与基线 → 按时间正序渲染 → 投递到订阅场景”管线，避免两套路线产生不同卡片、顺序或失败语义。
- 直播状态继续由 `check_lives()` 按直播间检测；关注流不接管直播通知。

### 历史补发保护（轻量方案）

当前先修与事故现象直接对应的缺口，不建立完整的“消息洪峰框架”：

1. `refresh_dynamic_baselines_on_startup()` 返回或记录未成功取得非空动态页的 UID。调度可以继续服务其他 UID，但这些 UID 后续第一次取得非空成功响应时只更新基线、不发送，之后再恢复正常检测。实现只需要进程内集合，不新增持久化状态。
2. 对启动刷新异常、空结果以及失败 UID 首次恢复记录 warning；日志能看出 UID、旧基线和是否仅建立基线即可，不要求先设计完整的结构化诊断协议。
3. “最多回溯 24 小时”只作为 D-003 的轻量备选：若以后采用，共同收集器计算 `cutoff = max(last_dynamic_ts, cycle_started_ts - 24h)`，项目必须严格晚于 cutoff，分页遇到 cutoff 即停止。首版不增加公开配置。

当前不计划增加每周期条数上限、截断提示、额外持久化 readiness 或可配置的防洪策略。24 小时边界也不能替代第 1 项，因为启动失败不足 24 小时时仍可能补发历史。

### 关注流的分页契约

每次 `check_dynamics()` 调度都是一个独立抓取周期：

1. 周期开始时显式设置 `offset=None`，请求聚合流第一页。
2. 仅在当前周期内，把响应中的 `offset` 原样传给下一次请求；不增加 `page`，也不把 `page` 当作游标。
3. 下一次调度重新从 `offset=None` 开始。因此“翻页回到第一页”不是接口在同一轮自动回跳，而是插件在下一轮主动重置入口。
4. 记录当前周期见过的 offset；空 offset、重复 offset、无进展或内部安全上限 50 页会终止聚合翻页并记录 warning，防止接口异常形成死循环。这个上限先作为内部常量，不增加第二个公开模式配置。
5. 聚合结果只接受作者 UID 位于当前本地目标集合的项目。登录账号自行关注但未被插件订阅的 UP 会消耗页面容量，但不会创建目标、推进目标基线或产生推送。
6. 若在安全上限内还没有越过本轮停止边界，对尚未完整覆盖的 UID 回退到逐 UP 分页；完成回退前不提交可能跨过未读取内容的基线。停止边界默认是本轮旧基线；若 D-003 以后采用 24 小时限制，再取旧基线与 24 小时边界中的较新者。这样异常积压会暂时失去请求量优势，但不会因提前推进基线造成永久漏推。

聚合流的进程内周期基线可在启动时由第一页初始化；真正跨重启、跨模式的正确性仍由各 `TargetState.last_dynamic_ts` 保证，不额外引入与逐 UP 模式互斥的持久化游标。

### 关注关系所有权

新增独立的本地 `managed_follows.json`，只记录“原本未关注、由插件成功关注”的 UID。它不复制全部订阅关系，当前目标引用仍以 `DataManager` 为唯一事实来源。

- `follow_feed` 下首次出现全局 UID 订阅时，先调用 `User.get_relation()`：关系属性为已关注或互粉时沿用现状，不取得取关所有权；未关注时调用 `SUBSCRIBE`，成功后记录为插件管理。
- 同一 UID 被第二个群或场景订阅时只增加本地引用，不重复关注。
- 若插件新建关注成功、但随后本地订阅保存失败，立即补偿取关；补偿也失败时保留为插件管理的孤立 UID，交给后续协调重试，不能静默丢失远端副作用。
- 最后一个本地引用移除后，只有 UID 位于 `managed_follows.json` 时才允许自动 `UNSUBSCRIBE`；账号原有的手工关注不自动删除。
- 单次退订先可靠提交本地结果，再尝试释放插件管理的关注。远端取关失败时保留待清理记录并明确提示，启动协调或批量清理后的协调会重试；不能为了远端取关先成功而让仍存在的本地订阅失去动态来源。
- 启动进入 `follow_feed` 时，以当前全局订阅 UID 集合为期望状态做限速协调：补齐缺失关注，并清理已无本地引用、且确由插件创建的关注。单个 UID 失败不撤销其他 UID 的已确认状态。
- 从 `follow_feed` 切换到 `per_up` 时，两种候选退出策略见 D-002；无论选择哪种，`per_up` 稳态订阅操作都不得创建新的关注副作用。

### 实施步骤

| 顺序 | 改动 | 主要实现位置或符号 | 关键约束 | 预期结果 |
|---:|---|---|---|---|
| 1 | 增加动态模式枚举和配置校验 | [`config.py::CheckConfig`](../../../src/nonebot_plugin_bilidyn/config.py)、[`README.md`](../../../README.md) | 只接受 `per_up`、`follow_feed`；默认值由 D-001 确认 | 部署者用一个配置选择稳态路线 |
| 2 | 封装聚合流、查询关系和关注/取关 SDK 调用 | [`infra/bili_client.py`](../../../src/nonebot_plugin_bilidyn/infra/bili_client.py) | 上层不直接依赖 SDK 枚举和响应细节；聚合翻页只传 offset | SDK 边界可独立 mock 和升级 |
| 3 | 让启动基线刷新返回逐 UID 结果，并增加进程内投递就绪门 | [`runtime/scheduler.py::refresh_dynamic_baselines_on_startup`](../../../src/nonebot_plugin_bilidyn/runtime/scheduler.py)、[`__init__.py::_startup`](../../../src/nonebot_plugin_bilidyn/__init__.py) | 单 UID 失败不阻塞其他 UID；未就绪 UID 首次恢复只建基线；有效空响应与失败分开处理 | 启动刷新局部失败也不会补发停机历史 |
| 4 | 提取两种动态收集器及共同处理管线；若 D-003 后续确认，再加入固定 24 小时停止边界 | [`runtime/scheduler.py`](../../../src/nonebot_plugin_bilidyn/runtime/scheduler.py)，必要时新增 `runtime/dynamic_source.py` | 完整覆盖后才提交；保持直播过滤、正序推送和发送前推进状态 | 模式只改变获取方式，基线与历史保护语义一致 |
| 5 | 持久化插件创建的关注所有权 | [`core/data_models.py`](../../../src/nonebot_plugin_bilidyn/core/data_models.py)、[`infra/data_manager.py`](../../../src/nonebot_plugin_bilidyn/infra/data_manager.py) | 原子写入；不把账号原有关注标记为插件所有 | 自动取关不会误删手工关注 |
| 6 | 接入订阅、退订、批量清理和启动协调 | [`handlers/command.py::handle_sub`](../../../src/nonebot_plugin_bilidyn/handlers/command.py)、`handle_unsub`、[`runtime/group_runtime.py`](../../../src/nonebot_plugin_bilidyn/runtime/group_runtime.py)、[`__init__.py::_startup`](../../../src/nonebot_plugin_bilidyn/__init__.py) | 关注失败不能伪装成订阅成功；跨群引用未归零时不取关；无凭据时保留登录命令可用 | 关注流的本地与远端状态最终收敛 |
| 7 | 增加模式、分页、基线失败、路由和关系所有权测试并同步架构文档 | [`tests/units/plugin_test.py`](../../../tests/units/plugin_test.py)、[`tests/integration/example_test.py`](../../../tests/integration/example_test.py)、[`docs/architecture/overview.md`](../../architecture/overview.md)、[`docs/architecture/commands-and-runtime.md`](../../architecture/commands-and-runtime.md) | 必须验证每个新周期从首页开始、无关关注被过滤和启动局部失败不补历史 | 双路线行为和事故保护可回归验证 |

### 与场景订阅计划的衔接

[PLAN-0007](0007-support-scene-subscriptions.md) 会把群引用升级成场景引用。本计划的获取算法、逐 UID 基线和关注所有权不依赖群 ID；实现关注协调时应只依赖“列出所有目标”和“查询 UID 是否仍有任意订阅引用”这两个数据能力。若本计划先实施，PLAN-0007 必须把 `handle_sub`、`handle_unsub` 和批量清理的协调触发迁移到场景接口；若 PLAN-0007 先实施，则本计划直接接入它确认的场景引用接口，不恢复群专用抽象。

## 待确认事项

### D-002 · P0 必须确认：离开关注流模式时如何处理插件创建的关注

- 影响范围：配置从 `follow_feed` 改为 `per_up` 后，插件此前创建的 B 站关注是否立即被批量删除；这是外部账号状态和不可由本地数据完全恢复的用户选择。
- 建议方案：切到 `per_up` 时不批量取关，保留 `managed_follows.json`；只有在 `follow_feed` 模式下发生最后一个本地退订，或以后重新进入该模式进行协调时，才删除插件拥有且已无引用的关注。这样临时切换不会产生大批远端写操作。
- 备选方案：进入 `per_up` 的启动阶段立即清理全部插件创建的关注；账号更干净，但一次配置切换会产生批量外部修改，切回时还要重新关注。
- 确认结果：待确认。

### D-001 · P1 需要讨论：默认使用哪条动态路线

- 影响范围：未显式配置的部署会不会修改登录账号关注，以及现有逐 UP 行为是否默认保持。
- 建议方案：默认 `per_up`。它保持当前行为且没有外部账号副作用；明确接受关注同步的部署再配置 `follow_feed`。
- 备选方案：默认 `follow_feed`，更贴近旧插件和多 UP 优化目标，但安装后第一次订阅就会改变登录账号关注。
- 确认结果：待确认。

### D-003 · P1 需要讨论：正常运行中断后的积压补发边界

- 影响范围：接口或网络对单个 UID 连续失败后，恢复时是尽量补齐所有遗漏，还是优先避免群内出现消息洪峰；任何硬边界都可能主动放弃部分故障期通知。启动刷新失败不属于这个取舍，无论本项怎样选择，首次恢复都必须只建基线、不补停机历史。
- 当前建议：先只修复启动基线失败的直接路径并补 warning，观察实际运行；把内部固定 24 小时 cutoff 保留为后续可加的一行共同过滤条件，不同步引入数量上限、截断消息或新配置。
- 备选方案：在双路线首次实现时同时启用固定 24 小时边界；或继续完全按旧基线补齐正常运行故障期内容。
- 若以后采用：`pub_ts == cycle_started_ts - 24h` 不补发，只有严格更新的项目进入候选；分页到达该边界即停止。
- 确认结果：暂不定案，实施前再讨论。

## 完成标准与验证

| 验收项 | 覆盖条件或输入 | 预期结果 | 验证方式 |
|---|---|---|---|
| 配置选择 | 分别设置两个合法值，并输入非法值 | 合法值选择对应收集器；非法值在配置加载时报错 | Pydantic 配置单元测试 |
| 逐 UP 多目标 | 两个 UID 均有新动态 | 分别按 UID 请求、路由到各自订阅群；共同管线保持现有输出 | 扩展 `test_check_dynamics_sends_directly_by_config` |
| 逐 UP 跨页 | 第一页全部晚于旧基线，第二页遇到旧基线 | 使用响应 offset 请求第二页，所有新动态按时间正序推送且不漏项 | 收集器单元测试 |
| 关注流多目标 | 多个本地 UID 的动态出现在同一聚合页 | 一次聚合请求完成识别，并分别投递到对应订阅关系 | 新增调度单元测试 |
| 无关账号关注 | 聚合页包含未在本地目标集合中的作者 | 该项目被忽略，不创建本地状态、不更新基线、不发送 | 新增过滤测试 |
| 分页重置 | 连续运行两个调度周期；每周期至少两页 | 每个周期第一次请求 offset 都为空，后续请求严格使用该周期上一页 offset；不依赖 `page` | 记录 mock 调用序列断言 |
| 异常游标 | 空、重复或超过安全上限的 offset | 终止聚合翻页并 warning；必要时按 UID 回退，不能提前跨过未完整读取的基线 | 异常分页测试 |
| 启动局部失败 | 两个 UID 有正数旧基线，其中一个启动刷新抛出异常，之后轮询恢复 | 成功 UID 正常就绪；失败 UID 第一次恢复只推进基线、不发送历史，下一周期才可发送真正的新项目 | 为 `test_refresh_dynamic_baselines_on_startup_skips_downtime_history` 增加失败与调度组合用例 |
| 启动空结果 | 启动时某 UID 返回空结果，之后第一次返回非空动态页 | 该 UID 第一次非空成功只推进基线、不发送，后续周期恢复正常；warning 能说明这次保护 | 启动与调度组合测试 |
| 24 小时候选 | 仅在 D-003 后续采用时，页面含早于、等于和晚于固定边界的项目 | 只接受严格晚于边界的项目，翻页不越过该边界 | 注入固定周期时间的收集器测试 |
| 模式切换 | 同一 `targets.json` 在两种模式间重启 | 启动刷新当前基线，不补发停机或切换期间历史；以后只推送新内容 | 启动与调度组合测试 |
| 关注所有权 | 分别测试原有关注、插件新建关注、多个场景共享和最后引用删除 | 只关注一次；只取关插件拥有且已无引用的 UID；原有关注保留 | SDK mock 与持久化重载测试 |
| 远端失败 | 关注上限、隐私限制、登录失效、取关失败 | 用户收到可区分的失败结果；本地与待协调状态不被伪装成一致 | 命令与协调测试 |
| 既有语义 | 直播类动态、图片失败、发送失败和直播状态轮询 | 行为与当前测试一致 | `uv run pytest -q` |
| 静态质量 | 完成实现和文档同步 | 无 lint 和类型错误 | `uv run ruff check src tests`、`uv run basedpyright` |

## 已确认事项

- 2026-08-29：同一版本同时保留逐 UP 和关注流两条路线，不用自动阈值替部署者选择。
- 2026-08-29：只用一个公开模式配置选择稳态动态来源；两条路线共享订阅、基线、渲染和投递语义。
- 2026-08-29：关注流可以改变登录账号的关注关系；本计划必须显式管理该副作用，不能把它隐藏在普通拉取逻辑里。
- 2026-08-29：实际使用曾出现单 UID 历史动态逐条连发；源码确认启动刷新局部失败后仍启动调度是一条与现象吻合的可达路径，但因缺少事故日志，不把它写成每次事故的唯一归因。
- 2026-08-29：启动基线失败保护必须位于两条抓取路线共用的处理层，不能只修当前逐 UP 分支；正常运行的 24 小时追赶边界另行讨论。
- 2026-08-29：本轮只记录 24 小时 cutoff 作为轻量备选，不引入每周期条数上限、截断提示、新公开配置或额外持久化 readiness。

## 相关资料

- [`bilibili-api-python 17.4.2`](https://pypi.org/project/bilibili-api-python/17.4.2/)：项目锁定的 SDK 文档与源码。
- [`bilibili-api-collect` 聚合动态接口归档](https://github.com/bilibili-plugins/bilibili-api-collect/blob/cfc5fddcc8a94b74d91970bb5b4eaeb349addc47/docs/dynamic/all.md)：记录 `offset`、`has_more`、`update_baseline` 以及 `page` 无效。
- [`bilibili-api-collect` 用户关系接口归档](https://github.com/bilibili-plugins/bilibili-api-collect/blob/cfc5fddcc8a94b74d91970bb5b4eaeb349addc47/docs/user/relation.md)：记录关系属性、关注/取关操作和常见错误码。
- [PLAN-0003：收敛运行配置面](../done/0003-config-surface-consolidation.md)：若以后采用追赶阈值，优先保持为内部安全边界、不继续扩张公开配置面的历史依据。
- [PLAN-0005：启动时刷新动态基线](../done/0005-startup-dynamic-baseline.md)：记录原有“不补发停机历史”目标；本计划补齐局部失败和空响应语义。
- [PLAN-0007：支持基于场景的订阅](0007-support-scene-subscriptions.md)
