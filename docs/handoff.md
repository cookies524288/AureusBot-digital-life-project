# 会话交接

## 当前基线

- 3.180–3.194 已实机验收；3.195–3.197 已合入待实机验收。
- 3.198–3.200 已完成实现且维护者确认前端与全量检查通过；主会话代码复审结果：**3.199 通过**，**3.198 与 3.200 查出 3 处逻辑/崩溃缺陷**（已写入各自任务单「验收意见」）。
- 已落盘 D339 与两份新任务单：`3.201`（子代理任务派发）、`3.202`（高级后台子代理与单轮并发派发），插在第三、四梯队之前实现。

## 下一步队列（交给实现者串行执行）

1. **修复 3.198 / 3.200 复审意见**（见两份任务单「验收意见」）：
   - `3.200`：`aureus/heartbeat/heartbeat_lifecycle.py` `_record_abandoned()` 豁免 `"aureus-boredom-reminisce"`，避免被取消/急停/抢占时 `replying_to[-1]` 抛 `IndexError`。
   - `3.198`：`decided == "failed"` 补记短冷却防每拍循环重试；`heartbeat_idle_tasks.py` `read_mood` 按 `candidate.target_kind == "user"` 传 `viewer_is_user` 防跨会话情绪原由泄露；顺手补前端 `proactive_shared` 中文事件名。
2. **实现 `3.201`（子代理任务派发）**：主 Planner 瘦身 + 独立上下文 `SubagentRunner` + 开放既有 `web_search`/`web_read` 给子代理 + 设置页开关与可选器官配置。
3. **实现 `3.202`（高级子代理）**：`ConfigFieldMeta.depends_on` 通用依赖开关 + 单轮并发 `subagent + reply + wait` 调度 + `SubagentManager` 后台非阻塞执行与唤醒 + `subagent_status`/`subagent_cancel` + 控制台状态展示。

## 坑与注意

- 修改 `aureus/common/config_meta.py` / `aureus/web/api_contracts.py` 后必须运行 `uv run python scripts/export_openapi.py` 同步契约。
- 工作区原有历史任务文档删除（`docs/tasks/3.148..3.188`）与根目录 `node_modules/` 保持不动，提交时显式 `git add` 本次涉及文件。
- 待 3.198/3.200 返工与 3.201–3.202 完成后，再进入拟人行为第三、四梯队设计。
