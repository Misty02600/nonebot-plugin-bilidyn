# 项目架构

相关入口：[命令与运行语义](commands-and-runtime.md) · [架构决定](../adr/README.md) · [未完成计划](../plans/todo/README.md)

## 先建立一个印象

`nonebot-plugin-bili-dynamic` 是运行在 NoneBot2 内的 B 站订阅插件。群管理员维护“群聊 → UP 主”订阅关系，插件定时读取动态和直播状态，生成图片卡片或文本，并通过当前保存的 UniSeg `Target` 向群聊推送。

系统边界包括：

- 当前正式支持 OneBot V11；UniSeg 和 Uninfo 用于隔离部分消息发送、会话和群场景差异，但不构成已经支持其他适配器的承诺。
- B 站数据和登录流程由 `bilibili-api-python` 提供，插件不实现 B 站协议。
- NoneBot2 负责插件生命周期和权限，APScheduler 负责定时轮询，localstore 负责确定数据与缓存位置。
- 插件只保存本地 JSON 状态，不提供远程管理服务、数据库或跨实例状态同步。

## 核心能力与公开接口

| 核心能力或公开入口 | 对外含义与适用场景 | 关键差异、状态或副作用 | 主要实现位置 |
|---|---|---|---|
| NoneBot 插件加载 | 注册插件元数据、命令和启动流程 | 启动时依次校验凭据、补齐直播间、刷新动态基线，最后注册定时任务 | [`__init__.py`](../../src/nonebot_plugin_bili_dynamic/__init__.py) |
| `bili sub` / `bili unsub` / `bili list` | 在当前群维护和查看 UP 主订阅 | `sub`、`unsub` 需要群管理、群主或超管；`list` 需要群聊；执行群命令时会更新该群的推送目标 | [`handlers/command.py`](../../src/nonebot_plugin_bili_dynamic/handlers/command.py) |
| `bili new` | 在任意会话主动查看最近 1–5 条动态 | 数字 UID 可直接查询；名称只在当前群的已有订阅中解析；渲染失败时回退为文本 | [`handlers/command.py`](../../src/nonebot_plugin_bili_dynamic/handlers/command.py) |
| `bili login` | 由超管发起二维码登录 | 二维码 3 分钟有效；成功凭据写入 localstore，重启后复用 | [`handlers/command.py`](../../src/nonebot_plugin_bili_dynamic/handlers/command.py)、[`infra/qr_login.py`](../../src/nonebot_plugin_bili_dynamic/infra/qr_login.py) |
| `bili clear [confirm]` | 由超管扫描并清理已失效群配置 | 先预览、再确认删除；不能可靠检查的群只列为跳过，不会推断为失效 | [`handlers/command.py`](../../src/nonebot_plugin_bili_dynamic/handlers/command.py)、[`runtime/group_runtime.py`](../../src/nonebot_plugin_bili_dynamic/runtime/group_runtime.py) |
| `BILI_CHECK__*` / `BILI_PUSH__*` | 调整轮询频率、低频时段和连续发送间隔 | 动态与直播默认每 30 秒检查；低频时段默认 01:00–09:00，间隔乘 10；配置由 Pydantic 校验 | [`config.py`](../../src/nonebot_plugin_bili_dynamic/config.py) |

这些入口共同依赖两个概念：

- **群订阅配置**拥有群的可序列化推送目标和 UID 集合；它回答“向哪里发送、这个群订阅谁”。
- **目标共享状态**按 B 站 UID 全局保存资料、动态基线和直播状态；多个群订阅同一 UID 时共用一份轮询状态。

## 逻辑组件与实现映射

| 逻辑组件 | 职责与边界 | 依赖方向或主要协作 | 拥有的数据或状态 | 主要实现位置 |
|---|---|---|---|---|
| 命令与权限编排 | 定义公开命令、权限、会话范围和面向用户的结果；不直接封装 B 站 SDK | 调用登录、数据管理、群治理、渲染和 SDK 适配组件 | 二维码等待过程的局部控制流 | [`handlers/command.py`](../../src/nonebot_plugin_bili_dynamic/handlers/command.py) |
| 定时检测与投递 | 轮询动态/直播、推进基线与直播状态、构建消息并发送 | 读取目标状态和 B 站接口；调用渲染与 UniMessage | APScheduler 作业；目标的 `last_dynamic_ts`、`is_living`、`live_start_ts` | [`runtime/scheduler.py`](../../src/nonebot_plugin_bili_dynamic/runtime/scheduler.py) |
| 群配置治理 | best-effort 检查群场景，区分失效、已检查和暂不可检查项；执行显式清理 | 通过 Uninfo 查询在线 Bot 的群场景，删除交给数据管理组件 | 单进程内的失效警告时间缓存 | [`runtime/group_runtime.py`](../../src/nonebot_plugin_bili_dynamic/runtime/group_runtime.py) |
| 领域模型与资料归一化 | 定义持久化模型，将 B 站返回值收敛成内部状态和展示资料 | 不拥有 I/O；被命令、调度、渲染和持久化共同使用 | 模型结构与字段合并规则 | [`core/data_models.py`](../../src/nonebot_plugin_bili_dynamic/core/data_models.py)、[`core/profile.py`](../../src/nonebot_plugin_bili_dynamic/core/profile.py) |
| 本地持久化 | 原子读写群配置、共享目标状态和登录凭据，回收无订阅目标 | 使用 localstore 决定目录、msgspec 编解码、`atomic_save` 替换文件 | 群配置缓存、`groups/*.json`、`targets.json`、`credential.json` | [`infra/data_manager.py`](../../src/nonebot_plugin_bili_dynamic/infra/data_manager.py) |
| B 站访问与登录 | 隔离 `bilibili-api-python` 类型和调用；校验、刷新凭据并控制失效提醒 | SDK 适配层被命令和调度调用；失效提醒当前通过 OneBot V11 私聊首个超管 | 二维码会话、登录失效通知标记与锁、持久化凭据 | [`infra/bili_client.py`](../../src/nonebot_plugin_bili_dynamic/infra/bili_client.py)、[`infra/auth.py`](../../src/nonebot_plugin_bili_dynamic/infra/auth.py)、[`infra/qr_login.py`](../../src/nonebot_plugin_bili_dynamic/infra/qr_login.py) |
| 卡片渲染 | 将 B 站动态/直播数据转换为内部卡片模型和 PNG；下载外部图片并提供文本回退上游 | 使用 htmlrender/Jinja 模板和 localstore 缓存目录 | 图片缓存与渲染期卡片模型 | [`render/__init__.py`](../../src/nonebot_plugin_bili_dynamic/render/__init__.py)、[`render/models.py`](../../src/nonebot_plugin_bili_dynamic/render/models.py)、[`render/templates/`](../../src/nonebot_plugin_bili_dynamic/render/templates/) |

整体依赖从 NoneBot 入口和运行编排指向领域模型及 `infra` 适配层。`core` 不直接持有文件、NoneBot 生命周期或 B 站 SDK 客户端；当前 `Target` 的序列化是领域模型中为跨适配器发送保留的例外依赖。

## 最重要的质量目标和约束

- **不补发停机期间的历史动态。** 启动时先把每个目标的动态时间戳刷新到当前最新值；运行中首次遇到缺失基线也只建立基线，不发送旧内容。
- **失败时保持保守。** 运行时按配置直接发送，`ActionFailed` 只记录排查信息，不据此推断退群或自动删除；失效群由 `bili clear` 显式治理。详见 [ADR-0001](../adr/0001-direct-send-and-manual-stale-group-cleanup.md)。
- **状态写入可恢复。** JSON 文件通过临时文件原子替换，减少进程中断留下半写文件的风险；当前没有跨进程锁或多实例一致性协议。
- **渲染不是投递前提。** 图片下载、解析或 HTML 渲染失败时，动态与直播通知回退到文本。
- **控制请求节奏。** 动态和直播任务独立轮询；目标之间固定等待，群之间可配置发送间隔，低频时段降低检查频率。

## 平时怎么运行和部署

插件随 NoneBot 进程导入。启动钩子的稳定顺序是：

1. 从 localstore 读取二维码登录凭据，校验并在可能时刷新。
2. 为历史订阅补齐缺失的直播间 ID。
3. 刷新动态基线，跳过停机期间产生的动态。
4. 注册动态轮询、直播轮询和整点重算间隔三个作业。

动态轮询只处理比 `last_dynamic_ts` 新的内容，并按时间正序推送；直播轮询只在直播状态转换时发送开播或结束消息。状态在调用发送前写入，因此单次发送失败不会由下一轮自动重放。

项目要求 Python 3.11+，通过 `uv_build` 构建。主要验证入口是：

- `uv run pytest -q`
- `uv run ruff check src tests`
- `uv run basedpyright`

## 数据和状态放在哪里

localstore 的插件数据目录保存：

| 位置 | 所有者 | 内容与生命周期 |
|---|---|---|
| `groups/<group_id>.json` | 群订阅配置 | 推送目标与 UID 订阅关系；`bili clear confirm` 或最后一次显式删除时移除 |
| `targets.json` | 目标共享状态 | UP 主资料、动态基线和直播状态；最后一个引用该 UID 的群订阅移除后回收 |
| `credential.json` | 登录组件 | 二维码登录凭据和刷新结果；不从 `.env` 注入凭据 |

localstore 的插件缓存目录保存渲染阶段下载的图片。二维码登录会话、通知去重和群配置对象缓存只存在于当前 Python 进程内，重启后不保留。

## 关键决定

- [ADR-0001：运行时按配置直接推送，失效群由命令显式治理](../adr/0001-direct-send-and-manual-stale-group-cleanup.md)

## 已知风险或还不确定的地方

- README 和包元数据只承诺 OneBot V11；部分内部能力使用跨适配器抽象，但登录失效私聊提醒仍是 OneBot V11 专用路径。
- 动态基线和直播状态先于群消息投递更新，网络或平台发送失败不会自动重试，当前只留下日志。
- `bili clear` 的群场景结果受当前在线 Bot、适配器能力和底层缓存影响，因此“跳过”与“确认失效”必须保持不同语义。
- 本地 JSON 状态没有跨实例同步；同一数据目录不应由多个插件进程同时写入。
