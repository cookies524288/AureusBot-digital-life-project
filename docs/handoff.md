# 会话交接

## 当前基线

- 3.173–3.194 已实机验收；3.195–3.197 已合入待实机验收。
- 3.198–3.202 均已主会话复审通过。
- 3.203 返工（`0f1df822`）与 3.204 返工（`baf61802`）已由主会话完成复审：
  - `3.204` 完全通过；
  - `3.203` 4 项必修（含连续回复两次的 3 处 BUG 与提示词收紧）均已达标，仅发现 1 处单行边界（无聊进入有未读 QQ 会话后 Planner `wait` 走 `chat.recheck` 漏调 `rest_navigation()`），已直接并入 `3.205` 顺手修复。

## 下一步队列（按顺序交给实现者）

1. **`3.205`（D341）**：[移除冗余社交电量、补充戳一戳提示词与无聊等待漏网修复](tasks/3.205-cleanup-social-battery-poke-hint-and-boredom-fix.md)
   - 彻底移除与 `fatigue` 重叠的 `social_battery`（保留旧迁移与 `drop_legacy_keys` 兼容）；
   - 入站戳一戳在 `_dialogue_line` 渲染给模型时行尾追加「（这是一种友好的弱提醒方式，你通常喜欢戳回去，啥也不说）」并同步呼应 `qq_poke` 工具描述（不污染收件箱/时间线原文）；
   - 修复 `heartbeat_outcomes.py:356-363` 无聊进有未读 QQ 会话走 `chat.recheck` 漏调 `rest_navigation()` 并补单测。
2. **`3.206`（D342，第三梯队）**：[会话热情/心流与情绪动态表达耦合](tasks/3.206-flow-and-emotion-expression-coupling.md)
   - 新增纯计算会话心流 `aureus/heartbeat/flow.py`（独立开关），与情绪/激素共同动态耦合防抖、打字延迟、表情追发灵敏度/冷却及分段气泡上限，同步前端生命节律面板（心流卡片填补社交电量位置）。
3. **`3.207`（D343，第四梯队）**：[自主未完之事（Open Loops）与空闲冲动竞争仲裁器](tasks/3.207-open-loops-and-impulse-arbiter.md)
   - `agenda` 新增轻量 `open_loops` 表（上限 + 时钟衰减，子代理 `manage_open_loops` + 探索/反思沉淀）；
   - `aureus/heartbeat/impulse_arbiter.py` 统一竞争仲裁 6 类空闲冲动取代硬编码串行优先级，同步前端总览卡片。

## 实机验收观察点与既留状态

- 当前 `3.203`/`3.204` 返工代码已在本地 `main`（`baf61802`），可随时用根目录 `Aureus.exe` 重启验收：连续回复两次是否已根除、大厅目录消息预览、QQ 原生动作独白与失败记录。
- 工作区原有历史任务文档删除（`docs/tasks/3.148..3.188`）和根目录 `node_modules/` 为既留状态，提交时只精准 `git add` 本次改动文件。
