# 项目架构

相关入口：[命令与运行语义](commands-and-runtime.md) · [架构决定](../adr/README.md) · [未完成计划](../plans/todo/README.md)

## 先建立一个印象

`nonebot-plugin-bilidyn` 是运行在 NoneBot2 内的 B 站订阅插件。用户可在私聊维护自己的订阅，管理员可维护群聊或文本频道订阅；插件定时读取动态和直播状态，生成图片卡片或文本并投递到对应会话。

系统边界包括：

- 命令与发送基于 Alconna、Uninfo 和 UniRef 的跨适配器抽象；私聊使用 UserRef，群聊和文本频道使用 SceneRef。只有 UniRef 能为当前事件建立稳定引用并重建发送目标的场景才能保存订阅。
- B 站数据和登录流程由 `bilibili-api-python` 提供，插件不实现 B 站协议。
- NoneBot2 负责插件生命周期和权限，APScheduler 负责定时轮询，localstore 负责确定数据与缓存位置。
- 插件只保存本地 JSON 状态，不提供远程管理服务、数据库或跨实例状态同步。

## 核心能力与公开接口

| 核心能力或公开入口 | 对外含义与适用场景 | 关键差异、状态或副作用 | 主要实现位置 |
|---|---|---|---|
| NoneBot 插件加载 | 注册插件元数据、命令和启动流程 | 根包只声明依赖与元数据并加载 Bot 接入层；启动时在首个网络等待前推进已有目标水位，再校验凭据、补齐直播间、同步关注并注册定时任务 | [`__init__.py`](../../src/nonebot_plugin_bilidyn/__init__.py)、[`bot/lifecycle.py`](../../src/nonebot_plugin_bilidyn/bot/lifecycle.py) |
| `bili sub` / `bili unsub` / `bili list` | 在当前私聊、群聊或文本频道维护和查看 UP 主订阅 | 订阅以 UserRef 或 SceneRef 隔离；`follow_feed` 下首次全局订阅会先确认远端关注，插件只自动关注、不自动取关 | [`bot/matcher.py`](../../src/nonebot_plugin_bilidyn/bot/matcher.py)、[`bot/handlers/subscriptions.py`](../../src/nonebot_plugin_bilidyn/bot/handlers/subscriptions.py)、[`bot/scene.py`](../../src/nonebot_plugin_bilidyn/bot/scene.py) |
| `bili new` | 在任意会话主动查看最近 1–5 条动态 | 数字 UID 可直接查询；名称只在当前 Ref 的已有订阅中解析；渲染失败时回退为文本 | [`bot/matcher.py`](../../src/nonebot_plugin_bilidyn/bot/matcher.py)、[`bot/handlers/dynamics.py`](../../src/nonebot_plugin_bilidyn/bot/handlers/dynamics.py)、[`bot/target_resolution.py`](../../src/nonebot_plugin_bilidyn/bot/target_resolution.py) |
| `bili login` | 由超管在私聊发起二维码登录 | 二维码 3 分钟有效，全局同时只允许一个登录流程；`follow_feed` 下先用新账号补齐已有目标关注，再保存凭据和当前 UserRef | [`bot/matcher.py`](../../src/nonebot_plugin_bilidyn/bot/matcher.py)、[`bot/handlers/login.py`](../../src/nonebot_plugin_bilidyn/bot/handlers/login.py)、[`infra/qr_login.py`](../../src/nonebot_plugin_bilidyn/infra/qr_login.py) |
| `BILI_*` 配置 | 选择动态来源、调整轮询与低频时段并配置卡片主题和可选字体 | `dynamic_mode` 只接受 `per_up`、`follow_feed`，默认前者；动态与直播默认每 30 秒检查；根配置使用扁平字段，依赖组装时用主题色和解析后的字体构建共享 CardRenderer，字体不可用时回退默认字体 | [`config.py`](../../src/nonebot_plugin_bilidyn/config.py)、[`bot/dependencies.py`](../../src/nonebot_plugin_bilidyn/bot/dependencies.py) |

这些入口共同依赖两个概念：

- **订阅归属**以编码后的 UserRef 或 SceneRef 为键保存 UID 集合；发送时只从 Ref 重建运行时 Target，由 UniRef 按 namespace 和必要的 App authority 选择兼容 Bot。
- **目标共享状态**按 B 站 UID 全局保存资料、动态基线和直播状态；多个订阅归属订阅同一 UID 时共用一份轮询状态。

## 逻辑组件与实现映射

| 逻辑组件 | 职责与边界 | 依赖方向或主要协作 | 拥有的数据或状态 | 主要实现位置 |
|---|---|---|---|---|
| 依赖组装 | 一次加载启动配置，并创建进程内共享的 DataManager、BiliClient、认证、二维码登录、CardRenderer 和应用服务 | provider 只在 Bot 组装入口和 NoneBot `Depends` 中解析；主题色和字体在此绑定到渲染器，普通业务函数只接收显式依赖 | 共享服务实例的进程级生命周期 | [`bot/dependencies.py`](../../src/nonebot_plugin_bilidyn/bot/dependencies.py)、[`bot/__init__.py`](../../src/nonebot_plugin_bilidyn/bot/__init__.py) |
| Bot 接入 | matcher 集中声明完整命令树、权限和参数结构，handlers 按订阅、动态、登录和帮助分工；共享的场景识别与目标解析不归属单一命令 | handler 通过 `Depends` 注入；Bot 组装入口为启动流程和 APScheduler 作业绑定同一组依赖；matcher 不反向依赖 handlers | 二维码等待过程、APScheduler 作业和主动投递控制流 | [`bot/__init__.py`](../../src/nonebot_plugin_bilidyn/bot/__init__.py)、[`bot/matcher.py`](../../src/nonebot_plugin_bilidyn/bot/matcher.py)、[`bot/handlers/`](../../src/nonebot_plugin_bilidyn/bot/handlers/)、[`bot/scene.py`](../../src/nonebot_plugin_bilidyn/bot/scene.py)、[`bot/target_resolution.py`](../../src/nonebot_plugin_bilidyn/bot/target_resolution.py)、[`bot/lifecycle.py`](../../src/nonebot_plugin_bilidyn/bot/lifecycle.py)、[`bot/scheduler.py`](../../src/nonebot_plugin_bilidyn/bot/scheduler.py) |
| 定时检测与投递 | 按配置轮询逐 UP 或聚合关注流，共同推进逐 UID 基线、构建消息并发送；直播仍独立轮询 | 应用层收集器负责动态分页与 6 小时追赶边界，Bot 轮询入口处理登录、聚合异常兜底、资料和投递 | 目标的 `last_dynamic_ts` 和直播状态 | [`bot/polling.py`](../../src/nonebot_plugin_bilidyn/bot/polling.py)、[`application/dynamic_collection.py`](../../src/nonebot_plugin_bilidyn/application/dynamic_collection.py)、[`render/messages.py`](../../src/nonebot_plugin_bilidyn/render/messages.py) |
| 领域模型与资料归一化 | 定义持久化模型，将 B 站返回值收敛成内部状态和展示资料 | 不拥有 I/O；被命令、调度、渲染和持久化共同使用 | 模型结构与字段合并规则 | [`core/data_models.py`](../../src/nonebot_plugin_bilidyn/core/data_models.py)、[`core/profile.py`](../../src/nonebot_plugin_bilidyn/core/profile.py) |
| 本地持久化 | 原子读写 Ref 归属、共享目标状态和登录状态，回收无订阅目标 | 使用 localstore 决定目录、msgspec 编解码、`atomic_save` 替换文件；轮询只读取被真实订阅引用的目标 | `destinations.json`、`targets.json`、`credential.json` | [`infra/data_manager.py`](../../src/nonebot_plugin_bilidyn/infra/data_manager.py) |
| B 站访问与登录 | `BiliClient` 隔离 `bilibili-api-python` 的逐 UP、聚合流、关系查询和关注调用；认证与二维码服务分别管理凭据和登录会话 | 具体服务由 composition root 创建后注入 Bot 或 application；只封装关注，不提供自动取关工作流 | 全局二维码会话、登录失效通知标记与锁、持久化登录状态 | [`infra/bili_client.py`](../../src/nonebot_plugin_bilidyn/infra/bili_client.py)、[`infra/auth.py`](../../src/nonebot_plugin_bilidyn/infra/auth.py)、[`infra/qr_login.py`](../../src/nonebot_plugin_bilidyn/infra/qr_login.py)、[`bot/dependencies.py`](../../src/nonebot_plugin_bilidyn/bot/dependencies.py) |
| 卡片渲染 | 将 B 站动态/直播数据转换为内部卡片模型和 PNG；共享 CardRenderer 封装主题、字体与文本回退 | 使用 htmlrender/Jinja 模板和 localstore 缓存目录；调用方不读取渲染配置 | 图片缓存与渲染期卡片模型 | [`render/__init__.py`](../../src/nonebot_plugin_bilidyn/render/__init__.py)、[`render/messages.py`](../../src/nonebot_plugin_bilidyn/render/messages.py)、[`render/models.py`](../../src/nonebot_plugin_bilidyn/render/models.py)、[`render/templates/`](../../src/nonebot_plugin_bilidyn/render/templates/) |

项目采用实用 Application 模式：composition root 组装具体 infra 与 application 服务，`bot` 入口取得这些依赖后执行业务流程，application 可以直接依赖唯一且稳定的具体 `DataManager` 与 `BiliClient`。当前没有第二种 B 站或存储实现，因此不额外建立 port。`core` 不直接持有文件、NoneBot 生命周期或 B 站 SDK 客户端；运行时 Target 和具体 Bot 路由均不持久化，只保存 Ref。

## 最重要的质量目标和约束

- **不补发停机期间的历史动态。** 启动钩子在任何网络等待前，把已有目标水位单调推进到插件启动秒；运行中首次遇到缺失基线也只建立基线。两种来源都只追赶严格晚于逐 UID 水位且位于最近 6 小时内的内容。
- **失败时保持保守。** 运行时按配置直接发送，`ActionFailed` 只记录排查信息，不据此推断场景失效或删除配置；不可达配置继续保留。详见 [ADR-0001](../adr/0001-direct-send-and-manual-stale-group-cleanup.md) 和 [ADR-0004](../adr/0004-retain-unreachable-destinations.md)。
- **状态写入可恢复。** JSON 文件通过临时文件原子替换，减少进程中断留下半写文件的风险；当前没有跨进程锁或多实例一致性协议。
- **渲染不是投递前提。** 图片下载、解析或 HTML 渲染失败时，动态与直播通知回退到文本。
- **控制请求节奏。** 动态和直播任务独立轮询；目标之间固定等待，订阅归属之间固定等待 0.5 秒，低频时段降低检查频率。

## 平时怎么运行和部署

插件随 NoneBot 进程导入。启动钩子的稳定顺序是：

1. 固定秒级启动时间，把所有已有目标的动态水位单调推进到该时间并一次持久化。
2. 从 localstore 读取二维码登录凭据，校验并在可能时刷新。
3. 为历史订阅补齐缺失的直播间 ID。
4. `follow_feed` 下尝试补齐已有目标的关注；单个 UID 失败时记录日志并继续检查其他目标，不切换检测路线。
5. 注册动态轮询、直播轮询和整点重算间隔三个作业。

动态轮询在 `per_up` 下按 UID 从空游标翻页，在 `follow_feed` 下每个周期从聚合流空 offset 开始、按响应 offset 续页并过滤非本地 UID。关注流缺少有效凭据时跳过本轮，不临时切换路线；重复/空游标、无进展或 50 页上限不会提交不完整水位，聚合流异常则会回退逐 UP。两条路线都只处理严格晚于 `max(last_dynamic_ts, cycle_started_ts - 6h)` 的内容，并按时间正序推送；B 站自动生成的 `DYNAMIC_TYPE_LIVE` 和 `DYNAMIC_TYPE_LIVE_RCMD` 会推进基线但不推送。状态在调用发送前写入，因此单次发送失败不会由下一轮自动重放。

项目要求 Python 3.11+，通过 `uv_build` 构建。主要验证入口是：

- `uv run pytest -q`
- `uv run ruff check src tests`
- `uv run basedpyright`

## 数据和状态放在哪里

localstore 的插件数据目录保存：

| 位置 | 所有者 | 内容与生命周期 |
|---|---|---|
| `destinations.json` | UniRef 订阅归属 | 保存 UserRef 或 SceneRef 与 UID 订阅关系；最后一条关系移除后删除该归属 |
| `targets.json` | 目标共享状态 | UP 主资料、动态基线和直播状态；最后一个引用该 UID 的订阅归属移除后回收；无引用条目不会被轮询 |
| `credential.json` | 登录组件 | 二维码登录凭据、刷新结果和最后一次成功登录的 UserRef；不从 `.env` 注入凭据 |

localstore 的插件缓存目录保存渲染阶段下载的图片。二维码登录会话和通知去重只存在于当前 Python 进程内，重启后不保留；失效提醒目标随登录状态持久化。

localstore 的插件配置目录下可由部署者放置 `fonts/` 字体文件；插件只读取配置指定的文件，不复制、下载或管理字体。

## 关键决定

- [ADR-0001：运行时按配置直接推送，失效群由命令显式治理](../adr/0001-direct-send-and-manual-stale-group-cleanup.md)
- [ADR-0004：保留暂时不可达的订阅归属](../adr/0004-retain-unreachable-destinations.md)

## 已知风险或还不确定的地方

- 不同适配器的事件级行为尚未全部回归；无法由 UniRef 建立稳定引用和发送目标的场景会被明确拒绝，依赖升级补齐能力后无需增加平台特判。
- 动态基线和直播状态先于消息投递更新，网络或平台发送失败不会自动重试，当前只留下日志。
- `follow_feed` 会改变登录账号的关注列表；退订和切换模式均不会自动取关，也没有插件关注所有权记录。
- 暂时不可达的订阅归属不会自动删除，可能持续产生发送失败日志；恢复可达后仍可继续使用原配置。
- 本地 JSON 状态没有跨实例同步；同一数据目录不应由多个插件进程同时写入。
