# 3.246 交接：发布收口与剩余验收

[治理任务单](tasks/3.246-governance.md) · [路线图](08-roadmap.md) · [开发手册](handbook/README.md)

## 当前基线

- 本地和远端 `main` 均为 `ee2359aab732ab87515405f1cbb2879cff05bdd3`，差异 0/0。工作区有既存用户修改：`AGENTS.md`、`aureus/heartbeat/reply_records.py`、`docs/handbook/behavior.md`、`frontend/aureus-console/src/routes/inbox/inbox-activity-refresh.test.ts`、`tests/heartbeat/test_main_loop.py`，以及 `docs/maibot-chat-parity-plan.md`、`docs/tasks/3.189`–`3.245` 删除；不得恢复、暂存或提交这些改动，也不得使用 `git add -A`。
- 最新干净发布候选仍为 `7a934fe6ff7393ba52e9947a65a6c521632e4edc`，`scripts/check.py --all --release` 通过：6207 passed、4 skipped；Ruff、Pyright、格式、11 条 import-linter、OpenAPI、手册、结构和控制台 363 项测试通过。wheel、源码 ZIP、控制台资源及第三方通知逐字节核验通过。详见 `docs/tasks/3.246-governance.md` 和 `.release-gate/full-7a934fe6.log`。
- 严格门禁默认/无写/串行分别 6387/6078/1200 请求，零非 2xx；临时空库迁移至 `0021_internal_thoughts` 通过。合成 worker 健康回放通过，但未连接正式 host/worker 实例。
- D390 思考槽生命周期和 SQLite/ACK 诊断已合入。旧聊天 ACK 全量偶发失败、375px 首屏长尾、628.6ms SQLite 写超限均未定位根因；新短测/10 分钟测试未复现，不代表问题消失，不调低 250ms 门槛。
- 最近本地专项报告 `.release-gate/offline391-rerun.xml`：54 项通过；`.release-gate/check-junit-rerun.xml`：40 项通过。检查是否已纳入干净候选前，不能据此替代完整发布门禁。

## 下一步

1. 先审阅当前用户工作区修改边界；修正文档中的旧基线与过时状态，仅提交本轮明确新增的 3.246 治理文件。
2. 对固定干净候选补做发布范围专项与最终许可清单复核；目前尚无证据证明 `3.141/3.142/3.145` 专项已完成。
3. 获准的隔离环境内继续做可复现的安装、迁移/恢复和性能检查；长期 24h/72h/7 天耐久、百万级目标预算、净机在线/离线升级与回滚、CI 远端运行以及正式实例重启验收仍未完成。
4. 只有生产代码变更或修复导致候选内容变化时，才在新固定干净候选运行完整 `--all --release`。未经证据不得宣告 3.246 或商业交付验收完成。
5. 用户已授权最终推送 `main`；提交前精确选择路径并复核差异，推送后用代理 `127.0.0.1:7897` 查询远端 SHA。当前没有待推送提交。

## 保护事项

- 不读取密钥、`.env`、真实 `aureus_home/` 或 MaiBot 私人数据；不调用真实模型、不部署。
- 不放宽已有断言和门槛，不把单项重跑或合成 worker 当成根因修复/实机验收。
- 主工作区保持用户改动原样；需要完整发布验证时使用干净隔离候选。
