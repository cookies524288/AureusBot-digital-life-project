# 会话交接

## 当前基线

- 3.180–3.194 已实机验收通过并推送至 `origin/main`（`62b61772`）。
- 3.195 QQ 会话页、3.196（D336）表达重排序直选、3.197（D337）会话级学习开关与整会话表达/黑话停用已完成本地实现与单测，待用根目录 `Aureus.exe` 重启实机验收：
  - 3.195：左栏目录、群头衔与群名片、居中戳一戳、群头像跨页和调用详情高度。
  - 3.196：表达召回仅出现嵌入与 `reranker`（不再有 `fast_model` 终选），日志可见 `表达重排序直选：...`。
  - 3.197：会话设置弹窗可见「允许学习表达与黑话」（默认关）；学习工作台选中具体会话可见「停用本会话表达与黑话」危险按钮（二次确认后停用原件保留）。

## 下一步实施队列（D338 · 第一、二梯队拟人活跃行为内核升级）

设计决策已写入 `docs/10-decisions.md`（D338），术语与路线图已同步，三份任务文档已就绪，交由实现者按序串行实现、自检并提交复审：

1. **3.198**（[任务单](tasks/3.198-feedback-expectation-gap-and-proactive-unlock.md)）：接通 `make_triggers_from_feedback()` 预期差→激素闭环与 `must_reply`；启动恢复 `_last_user_contact`；升级多目标主动发言（用户/高好感好友/获准活跃群聊）及探索发现、夜间沉淀独立由头触发。
2. **3.199**（[任务单](tasks/3.199-weariness-social-battery-and-circadian.md)）：原会话无聊值（`boredom.py` / `conversation_boredom_*`）更名升级为覆盖群聊与私聊的「会话厌倦值（`weariness`）」（兼容旧 TOML 键）；新增解耦的「社交电量」与「24 小时昼夜活力曲线」；控制台 `/monitor` 与 `/overview` 同步新增 `VitalSignsPanel`。
3. **3.200**（[任务单](tasks/3.200-global-boredom-drive.md)）：建立全新「全局无聊值（`boredom`）」与无聊驱动调度器——闲着就涨、达阈值自主找事干（探索/逛空间/翻收件箱/旧记忆反刍）或找人唠嗑（私聊/群冒泡）、干完活清零；控制台与时间线同步点亮。

## 已知注意事项

- 人设独立开关颜色测试的原有样式与旧断言不一致；导航测试模块有两处既有 Ruff 行长问题。
- 工作区已有的 `docs/tasks/3.148..3.188` 删除与未跟踪根目录 `node_modules/` 保留；提交时精确暂存。
- 3.198–3.200 涉及心跳与配置改动，注意遵守 `scripts/check_backend_guardrails.py` 文件行数/参数棘轮、配置单源 `test_config_metadata.py`、OpenAPI 契约导出 `scripts/export_openapi.py` 与前端 `check:ui` 0 例外。
