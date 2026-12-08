# 会话交接

## 当前基线

- 3.173–3.194 已实机验收，3.195–3.207 已通过主会话离线复审并合入 `main`（待实机验收）。
- 已记录新架构决策 **D345**（[docs/10-decisions.md](10-decisions.md)），并拆分为两份待实现任务文档：
  - **3.208**：[伪 CLI 分页视野、`focus` 器官精选工作记忆、Prompt 缓存分层排序与唤醒收口大厅](tasks/3.208-pseudo-cli-viewport-focus-memory-and-wakeup.md)（后端全套）
  - **3.209**：[前端观察页「伪 CLI 窗口」实时快照与 `focus` 器官联动](tasks/3.209-monitor-pseudo-cli-window-and-focus-ui.md)（前端观察页与实时推送）

## 下一步

1. 交由实现者（GPT）先按 `docs/tasks/3.208-pseudo-cli-viewport-focus-memory-and-wakeup.md` 实现后端全套并完成自检，主会话复审通过后合入 `main`。
2. 再按 `docs/tasks/3.209-monitor-pseudo-cli-window-and-focus-ui.md` 实现观察页「伪 CLI 窗口」实时推送与 `focus` 器官前端联动，复审合入后由维护者通过根目录 `Aureus.exe` 实机验收。

## 既留状态

- 缺少搜索配置时的告警断言可在 `56143da9` 复现；后端结构门禁仍有既有超限。
- 工作区已有历史任务文档删除和根目录 `node_modules/`，提交时只 `git add` 本次任务相关文件。
