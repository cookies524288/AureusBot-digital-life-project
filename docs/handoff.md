# 会话交接

## 当前基线

- 3.180–3.194 已实机验收；3.195–3.197 已合入待实机验收。
- 3.198/3.200 返工（`2a4bf001`）、3.199、3.201（`a68d9ff0`）、3.202 返工（`9853bb44`）均已主会话复审通过。
- 3.203（`8e563154` / `fd468f56`）与 3.204（`4ade691a` / `a4a3a55e`）已完成实现与前端验证，主会话复审发现 4 处边界缺陷（3.203 三项 + 3.204 一项），已写入各自任务单 `## 验收意见` 待返工。

## 下一步队列（按顺序）

1. **3.203 返工**：
   - `InboxStore.list_conversations()` 增 `include_preview: bool = False`，修复 `PlatformDirectory._read_inbox()` 中 `last_message_preview` 永远为 `None`；
   - 修复 `heartbeat_outcomes.py`（`ENTERED_TASK` 及各早退路径）与 `heartbeat_navigation.py:395` 漏调 `self._navigation.rest()` 导致无聊驱力永久卡死；
   - 修复实机「连续回复两次」的 3 处 BUG（`wait_conversation` 定时回看语义与禁再排 `wait`、QQ `followup_seconds` 与 `wait` 二选一防双回看、`maybe_start_subagent_callback` 等待 `ReplyOutbox` 清空再启动）并收紧 `_ASYNC_SUBAGENT_GUIDANCE` 搭话提示；
   - 补齐 `PlatformDirectory`、`planner_max_lobby_hops`、同号多私聊歧义、无聊驱力抢占复位及连发 BUG 回归的离线单测。
2. **3.204 返工**：
   - 修复 `planner_tools.py:319-328` 中 `QQNativeRequest` 分支跳过 `record_monologue`、缺后置 `still_authorized()` 中断及 `record_tool_status` 清空失败 `reason` 的问题并补单测。
3. **移除冗余「社交电量（`social_battery`）」+ 拟人行为第三/第四梯队**：
   - 维护者决定移除与既有疲劳值重叠的「社交电量」状态；待 3.203/3.204 返工收口后（或用户确认提前立项时）同步设计任务单与决策。

## 注意事项与既留状态

- `docs/08-roadmap.md` 当前 419/420 行（D311 上限 420 行），新增任务行前需先压缩早期已完成条目。
- 既留未解决项：扩大 QQ 回归 7 项失败（`fd468f56` 复现）、混合会话批次旧测试（`9853bb44` 复现）、全库既有 Ruff/结构门禁历史问题。
- 工作区原有历史任务文档删除（`docs/tasks/3.148..3.188`）和根目录 `node_modules/` 为既留状态，提交时只精准 `git add` 本次改动文件。
