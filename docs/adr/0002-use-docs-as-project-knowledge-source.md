# ADR-0002：以 docs 作为唯一项目知识源

## 状态

已采纳

## 日期

2026-08-16

## 当时遇到了什么

仓库同时存在 `memory-bank/` 和 `docs/`。前者混合保存产品说明、当前上下文、进度、稳定运行语义、架构模式和任务记录；后者已经开始维护架构总览与正式决定。相同事实需要在多个文件同步，完成任务和当前事实也容易混在一起，无法明确哪个入口是权威来源。

## 最后决定

1. `docs/` 是仓库内唯一长期项目知识源，不再维护或恢复 `memory-bank/`。
2. 当前稳定事实、公开能力和运行语义进入 `docs/architecture/`。
3. 长期架构决定进入 `docs/adr/`。
4. 已经明确进入规划或实施的工作进入 `docs/plans/todo/`，完成后保存在 `docs/plans/done/`。
5. 临时调查仅在确有需要时进入 `docs/scratch/`，不会建立滚动式 active context 或 progress 镜像。

## 带来的影响

- 项目知识只有一个阅读入口，任务状态和当前架构不再双写。
- 迁移时允许合并重复信息，不机械保留旧文件形状；历史决定、结果和仍未完成的工作必须保留。
- `docs/` 作为项目内容进入版本管理，不依赖个人本地 Memory Bank 才能理解仓库。

## 落实与确认

- 旧 `memory-bank/` 已删除。
- 稳定能力与运行语义已迁入 [`architecture/`](../architecture/overview.md)。
- TASK001–006 已迁入 [`plans/done/`](../plans/done/)，TASK007 已迁入 [`plans/todo/`](../plans/todo/README.md)。
- 文档总入口为 [`docs/README.md`](../README.md)。
