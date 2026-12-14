# 3.246 交接：发布收口与剩余验收

[治理任务单](tasks/3.246-governance.md) · [路线图](08-roadmap.md) · [开发手册](handbook/README.md)

## 当前基线

- 本地和远端 `main` 均为 `0ece71447326c4ff2bbb42d7c4ebc191dc0a5b51`，差异 0/0。工作区有既存用户修改：`AGENTS.md`、`aureus/heartbeat/reply_records.py`、`docs/handbook/behavior.md`、`frontend/aureus-console/src/routes/inbox/inbox-activity-refresh.test.ts`、`tests/heartbeat/test_main_loop.py`，以及 `docs/maibot-chat-parity-plan.md`、`docs/tasks/3.189`–`3.245` 删除；不得恢复、暂存或提交这些改动，也不得使用 `git add -A`。
- 通过全量门禁的干净候选为 `7a934fe6`，不能称为最新 main。针对该 SHA 的第二次全量 `--all --release` 失败：pytest 收集 6211 项，6206 passed、1 failed、4 skipped；唯一失败为长标题布局断言完成后 Vite/Node 临时源码服务器关闭超时。严格门禁另因 `inbox.add` 持有 451.1ms 超 250ms 而失败。首次 6207 passed/4 skipped、wheel/源码 ZIP/控制台资产逐字节核验的成功报告仍是旧候选证据。
- 严格门禁默认/无写/串行分别 6387/6078/1200 请求，零非 2xx；临时空库迁移至 `0021_internal_thoughts` 通过。合成 worker 健康回放通过，但未连接正式 host/worker 实例。
- D390 思考槽生命周期和 SQLite/ACK 诊断已合入。旧聊天 ACK 全量偶发失败、375px 首屏长尾、628.6ms SQLite 写超限均未定位根因；新短测/10 分钟测试未复现，不代表问题消失，不调低 250ms 门槛。
- 按 Git 历史中原任务边界的专项复验：3.141 插件后端/状态/市场安装与可移植性 139 passed、1 skipped；3.142 市场服务/API/浏览器 22 passed、4 skipped；3.145 host/worker、启动器、调试重启及服务路由 223 passed。细节与命令见 `docs/tasks/3.246-governance.md`。另有 `.release-gate/offline391-rerun.xml` 54 项、`.release-gate/check-junit-rerun.xml` 40 项通过。以上均是主工作区定向回归，尚未在新固定干净候选做完整 `--all --release`。
- 新增合成库损坏后独立导出恢复演练：`tests/core/test_export_import.py` 43 passed；Ruff、格式、Pyright 通过。测试真实创建合成人物，确认导出后新增记录存在于源库但未恢复进旧快照，源数据库只覆写头部且备份字节不变。尚不证明物理介质故障或正式数据恢复。
- 两窗合成压测报告经 `scripts.check_soak` 核实为 8508 请求（4228+4280）、零非 2xx，`inbox.add` 最长持有 102.14ms；无超 250ms 窗，但这不解释旧长尾，也非耐久结论。

## 下一步

1. 先审阅当前用户工作区修改边界；修正文档中的旧基线与过时状态，仅提交本轮明确新增的 3.246 治理文件。
2. 已按历史原任务边界复跑 `3.141/3.142/3.145` 的主要离线组件测试；仍需在新固定候选完整门禁中纳入，并完成完整许可证与版权清单审查。
3. 获准的隔离环境内继续做可复现的安装、迁移/恢复和性能检查；长期 24h/72h/7 天耐久、百万级目标预算、净机在线/离线升级与回滚、CI 远端运行以及正式实例重启验收仍未完成。
4. 固定候选 `7a934fe6` 的完整 `--all --release` 已终态失败：pytest 6206 passed、1 failed、4 skipped，唯一失败在长标题测试的 Vite/Node 清理阶段超时；严格门禁另报 `inbox.add` 持有 451.1ms 超过 250ms。报告见候选 `.release-gate/pytest-jvc9d22p/junit.xml`、`.release-gate/release-gate.json`。候选早于当前 main，不能作为最新提交的完整发布证据；根因复核及最新干净候选验收仍待完成。
5. 用户已授权最终推送 `main`；提交前精确选择路径并复核差异，推送后用代理 `127.0.0.1:7897` 查询远端 SHA。当前没有待推送提交。

## 保护事项

- 不读取密钥、`.env`、真实 `aureus_home/` 或 MaiBot 私人数据；不调用真实模型、不部署。
- 不放宽已有断言和门槛，不把单项重跑或合成 worker 当成根因修复/实机验收。
- 主工作区保持用户改动原样；需要完整发布验证时使用干净隔离候选。
