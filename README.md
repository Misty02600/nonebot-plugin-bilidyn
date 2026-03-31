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

在 NoneBot2 项目的 `.env` 文件中添加下列配置：

| 配置项 | 必填 | 默认值 | 说明 |
| :-- | :--: | :--: | :-- |
| `BILI_CREDENTIAL__SESSDATA` | 否 | 空 | B 站登录凭据 `SESSDATA` |
| `BILI_CREDENTIAL__BILI_JCT` | 否 | 空 | B 站登录凭据 `bili_jct` |
| `BILI_CREDENTIAL__BUVID3` | 否 | 空 | B 站登录凭据 `buvid3` |
| `BILI_CREDENTIAL__DEDEUSERID` | 否 | 空 | B 站登录凭据 `DedeUserID` |
| `BILI_CREDENTIAL__AC_TIME_VALUE` | 否 | 空 | B 站登录凭据 `ac_time_value` |
| `BILI_CHECK__DYNAMIC_INTERVAL` | 否 | `30` | 动态检测间隔，单位秒 |
| `BILI_CHECK__LIVE_INTERVAL` | 否 | `30` | 直播检测间隔，单位秒 |
| `BILI_CHECK__LOW_SPEED_START` | 否 | `0` | 低频时段起始小时 |
| `BILI_CHECK__LOW_SPEED_END` | 否 | `8` | 低频时段结束小时 |
| `BILI_CHECK__LOW_SPEED_MULTIPLIER` | 否 | `2` | 低频时段检测倍率 |
| `BILI_PUSH__PUSH_INTERVAL` | 否 | `0.5` | 连续推送间隔，单位秒 |
| `BILI_RENDER__DEFAULT_COLOR` | 否 | `#d3edfa` | 图片默认主题色，支持分号分隔多色渐变 |
| `BILI_RENDER__CARD_ORNAMENT` | 否 | `FanCard` | 卡片装饰模式：`FanCard` / `QrCode` / `None` |
| `BILI_RENDER__BADGE__LEFT` | 否 | `true` | 是否显示左上角标签 |
| `BILI_RENDER__BADGE__RIGHT` | 否 | `false` | 是否显示右上角编号标签 |
| `BILI_RENDER__DYNAMIC_FOOTER` | 否 | 空 | 动态图片页脚模板 |
| `BILI_RENDER__LIVE_FOOTER` | 否 | 空 | 直播图片页脚模板 |
| `BILI_RENDER__FOOTER_ALIGN` | 否 | `left` | 页脚对齐方式：`left` / `center` / `right` |

当前凭据加载优先级为：二维码登录持久化结果 > `.env` 配置。插件启动时会自动校验凭据，并在 bilibili-api 支持的情况下尝试刷新。

## 🎉 使用

### 指令表

| 指令 | 权限 | 需要@ | 范围 | 说明 |
| :-- | :--: | :--: | :--: | :-- |
| `bili` / `bili help` | 群聊可用 | 否 | 群聊 / 私聊 | 查看帮助图，渲染失败时回退纯文本 |
| `bili sub <UID>` | 群管理 / 群主 / 超管 | 否 | 群聊 | 为当前群订阅指定 UP 主 |
| `bili unsub <UID>` | 群管理 / 群主 / 超管 | 否 | 群聊 | 取消当前群对指定 UP 主的订阅 |
| `bili list` | 群聊可用 | 否 | 群聊 | 查看当前群订阅列表 |
| `bili clear [confirm]` | 超管 | 否 | 私聊 / 群聊 | 扫描失效 OneBot11 群配置，并在确认后批量清理 |
| `bili filter show <UID>` | 群聊可用 | 否 | 群聊 | 查看当前群中某个订阅的过滤配置 |
| `bili filter mode <UID> <黑名单|白名单>` | 群管理 / 群主 / 超管 | 否 | 群聊 | 设置类型过滤模式 |
| `bili filter type <UID> <add|remove> <动态类型>` | 群管理 / 群主 / 超管 | 否 | 群聊 | 增删动态类型过滤 |
| `bili filter keyword <UID> <add|remove> <关键字>` | 群管理 / 群主 / 超管 | 否 | 群聊 | 增删关键字黑名单 |
| `bili atall <UID> <add|remove> <动态类型>` | 群管理 / 群主 / 超管 | 否 | 群聊 | 管理哪些动态类型会 @全体成员 |
| `bili login` | 超管 | 否 | 私聊 / 群聊 | 发起二维码登录，并自动轮询扫码结果 |
| `bili new <UID> [count]` | 任意会话 | 否 | 群聊 / 私聊 | 主动查看某位 UP 主最近动态，默认 1 条，最多 5 条 |
| `bili search <关键字>` | 任意会话 | 否 | 群聊 / 私聊 | 搜索 B 站用户 |

补充说明：

- 子命令支持中文别名，例如 `订阅` / `添加`、`取消订阅` / `删除`、`搜索`
- `bili clear` 会强制刷新 OneBot11 群列表，先列出失效群，再由 `bili clear confirm` 执行删除
- 动态卡片、直播卡片和帮助图样式都已迁入当前仓库的 `render/templates` 模板

### 🎨 效果图

- 动态卡片
- 直播卡片
- 帮助图
