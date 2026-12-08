# 会话交接

## 当前基线

- 3.173–3.194 已实机验收；3.195–3.197 已合入待实机验收；3.198–3.204 均已主会话复审通过。
- **3.205（`24b7d865`）与 3.206（`a5cfe8de`）已主会话独立复审通过**：社交电量彻底移除且兼容旧配置与旧表、戳一戳模型行尾附注不污染原文、QQ 无聊等待修复、会话心流与 4 大动态表达耦合及前端生命节律面板均达标。
- **3.207（`6ecf04dd`）主会话复审暂不通过**：发现 2 项实机空转/不可闭环必修缺陷，且维护者已拍板探索关联待设计问题采用 **D344 方案 A**，已写入 [3.207 任务单](tasks/3.207-open-loops-and-impulse-arbiter.md) `## 验收意见` 待返工。

## 下一步（3.207 返工 + D344 方案 A）

1. 修复 `aureus/heartbeat/impulse_runtime.py:46-79`：`OPEN_LOOP`（及其他 `started=True` 冲动）未产出完成回执时，`settle()` 必须调用 `self.arbiter.defer_retry(...)` 进入冷却，阻断每拍死循环打开大厅调 LLM。
2. 修复 `aureus/heartbeat/open_loop_runtime.py:55-58, 159-166`：在 `scoped(..., lobby=False)` 放行无 `target_scope` 的探索发现 `share`/`curiosity` 条目，并在 `label(..., cross_scope=True)` 对探索来源保留真实标题，确保大厅/会话/`reply.open_loop_id`/子代理 `manage_open_loops` 均可正常可见并闭环。
3. 落地 **D344 方案 A**：无 `target_scope` 的 `kind="curiosity"` Open Loop 胜出时直派带 `open_loop_id` 的 `ExplorationTracker` 后台探索，完成后凭 `open_loop_id` 自动结算并解闷（查到新发现照常生成 `share` 念头）；普通 `EXPLORE_INTEREST` 保持 `open_loop_id=None` 不误结算。
4. 顺手修 2 项 Minor（`started=False` 不覆盖 `arbiter.last`、`OpenLoopStore.add()` 去重取 `max(passion)`）并补齐对应离线回归测试。

## 实机验收观察点与既留状态

- 当前 `3.205` 与 `3.206` 代码已在 `main`（`3.207` 建议等本次返工修掉空转 BUG 后再实机开跑空闲冲动）。
- 工作区原有历史任务文档删除（`docs/tasks/3.148..3.188`）和根目录 `node_modules/` 为既留状态，提交时只精准 `git add` 本次改动文件。
