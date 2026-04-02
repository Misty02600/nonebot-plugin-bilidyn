<div align="center">
    <a href="https://v2.nonebot.dev/store">
    <img src="https://github.com/Misty02600/nonebot-plugin-template/releases/download/assets/NoneBotPlugin.png" width="310" alt="logo"></a>

## ✨ nonebot-plugin-bili-dynamic ✨
[![LICENSE](https://img.shields.io/github/license/Misty02600/nonebot-plugin-bili-dynamic.svg)](./LICENSE)
[![python](https://img.shields.io/badge/python-3.11+-blue.svg?logo=python&logoColor=white)](https://www.python.org)
[![Adapters](https://img.shields.io/badge/Adapters-OneBot%20v11-blue)](#supported-adapters)
<br/>

[![uv](https://img.shields.io/badge/package%20manager-uv-black?logo=uv)](https://github.com/astral-sh/uv)
[![ruff](https://img.shields.io/badge/code%20style-ruff-black?logo=ruff)](https://github.com/astral-sh/ruff)

</div>

## 📖 介绍

`nonebot-plugin-bili-dynamic` 是一个 NoneBot2 B 站动态订阅推送插件，支持订阅 UP 主动态、直播开播通知、帮助图渲染，以及按动态类型和关键字进行过滤。

插件当前基于 [bilibili-api-python](https://github.com/Nemo2011/bilibili-api) 异步拉取数据，并使用 [nonebot-plugin-localstore](https://github.com/nonebot/plugin-localstore) 管理缓存和持久化数据。

## 🔌 支持的适配器

- OneBot V11

## 💿 安装

<details open>
<summary>使用 nb-cli 安装</summary>
在 nonebot2 项目的根目录下打开命令行, 输入以下指令即可安装

    nb plugin install nonebot-plugin-bili-dynamic --upgrade
使用 **pypi** 源安装

    nb plugin install nonebot-plugin-bili-dynamic --upgrade -i "https://pypi.org/simple"
使用**清华源**安装

    nb plugin install nonebot-plugin-bili-dynamic --upgrade -i "https://pypi.tuna.tsinghua.edu.cn/simple"


</details>

<details>
<summary>使用包管理器安装</summary>
在 nonebot2 项目的插件目录下, 打开命令行, 根据你使用的包管理器, 输入相应的安装命令

<details open>
<summary>uv</summary>

    uv add nonebot-plugin-bili-dynamic
安装仓库 main 分支

    uv add git+https://github.com/Misty02600/nonebot-plugin-bili-dynamic@main
</details>

<details>
<summary>pdm</summary>

    pdm add nonebot-plugin-bili-dynamic
安装仓库 main 分支

    pdm add git+https://github.com/Misty02600/nonebot-plugin-bili-dynamic@main
</details>
<details>
<summary>poetry</summary>

    poetry add nonebot-plugin-bili-dynamic
安装仓库 main 分支

    poetry add git+https://github.com/Misty02600/nonebot-plugin-bili-dynamic@main
</details>

打开 nonebot2 项目根目录下的 `pyproject.toml` 文件, 在 `[tool.nonebot]` 部分追加写入

    plugins = ["nonebot_plugin_bili_dynamic"]

</details>

<details>
<summary>使用 nbr 安装(使用 uv 管理依赖可用)</summary>

[nbr](https://github.com/fllesser/nbr) 是一个基于 uv 的 nb-cli，可以方便地管理 nonebot2

    nbr plugin install nonebot-plugin-bili-dynamic
使用 **pypi** 源安装

    nbr plugin install nonebot-plugin-bili-dynamic -i "https://pypi.org/simple"
使用**清华源**安装

    nbr plugin install nonebot-plugin-bili-dynamic -i "https://pypi.tuna.tsinghua.edu.cn/simple"

</details>


## ⚙️ 配置

插件使用 [nonebot_plugin_localstore](https://github.com/nonebot/plugin-localstore) 储存数据和缓存。

推荐使用 `bili login` 进行二维码登录。插件会把登录结果持久化到本地，后续重启会自动复用。

如需调整轮询或推送节奏，可在 NoneBot2 项目的 `.env` 文件中添加下列配置：

| 配置项 | 必填 | 默认值 | 说明 |
| :-- | :--: | :--: | :-- |
| `BILI_CHECK__DYNAMIC_INTERVAL` | 否 | `30` | 动态检测间隔，单位秒 |
| `BILI_CHECK__LIVE_INTERVAL` | 否 | `30` | 直播检测间隔，单位秒 |
| `BILI_CHECK__LOW_SPEED_START` | 否 | `0` | 低频时段起始小时 |
| `BILI_CHECK__LOW_SPEED_END` | 否 | `8` | 低频时段结束小时 |
| `BILI_CHECK__LOW_SPEED_MULTIPLIER` | 否 | `2` | 低频时段检测倍率 |
| `BILI_PUSH__PUSH_INTERVAL` | 否 | `0.5` | 连续推送间隔，单位秒 |

登录失效时，bot会尝试向`SUPERUSERS`的第一个账号发送重新登录提醒

## 🎉 使用

### 指令表

| 指令 | 权限 | 需要@ | 范围 | 说明 |
| :-- | :--: | :--: | :--: | :-- |
| `bili` / `bili help` | 群聊可用 | 否 | 群聊 / 私聊 | 查看帮助图，渲染失败时回退纯文本 |
| `bili sub <UID>` | 群管理 / 群主 / 超管 | 否 | 群聊 | 为当前群订阅指定 UP 主 |
| `bili unsub <UID / 名称>` | 群管理 / 群主 / 超管 | 否 | 群聊 | 取消当前群对指定 UP 主的订阅 |
| `bili list` | 群聊可用 | 否 | 群聊 | 查看当前群订阅列表 |
| `bili clear [confirm]` | 超管 | 否 | 私聊 / 群聊 | 扫描失效 OneBot11 群配置，并在确认后批量清理 |
| `bili filter show <UID / 名称>` | 群聊可用 | 否 | 群聊 | 查看当前群中某个订阅的过滤配置 |
| `bili filter mode <UID / 名称> <黑名单|白名单>` | 群管理 / 群主 / 超管 | 否 | 群聊 | 设置类型过滤模式 |
| `bili filter type <UID / 名称> <add|remove> <动态类型>` | 群管理 / 群主 / 超管 | 否 | 群聊 | 增删动态类型过滤 |
| `bili filter keyword <UID / 名称> <add|remove> <关键字>` | 群管理 / 群主 / 超管 | 否 | 群聊 | 增删关键字黑名单 |
| `bili atall <UID / 名称> <add|remove> <动态类型>` | 群管理 / 群主 / 超管 | 否 | 群聊 | 管理哪些动态类型会 @全体成员 |
| `bili login` | 超管 | 否 | 私聊 / 群聊 | 发起二维码登录，并自动轮询扫码结果 |
| `bili new <UID / 名称> [count]` | 任意会话 | 否 | 群聊 / 私聊 | 主动查看某位 UP 主最近动态，默认 1 条，最多 5 条 |

补充说明：

- 子命令兼容原插件常用别名，例如 `h` / `menu`、`add`、`del`、`aa` / `at全体`，中文别名也保留可用
- `bili clear` 会强制刷新 OneBot11 群列表，先列出失效群，再由 `bili clear confirm` 执行删除
- 名称模糊匹配只在当前群内进行，不会回退到全局已知用户；私聊里若不提供纯数字 UID，则不会触发名称匹配
- 插件启动时会先刷新一次各订阅目标的动态基线，重启后不会补发停机期间错过的历史动态
- 动态卡片、直播卡片和帮助图样式都已迁入当前仓库的 `render/templates` 模板

### 🎨 效果图

- 动态卡片
- 直播卡片
- 帮助图
