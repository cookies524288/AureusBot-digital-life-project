# 3.246 交接：发布收口与剩余验收

[治理任务单](tasks/3.246-governance.md) · [路线图](08-roadmap.md) · [开发手册](handbook/README.md)

## 当前基线

- 已推送 `6ee88071`（含原工作区变更）和 `b6bfdcac`。后者独立克隆到 `E:/Temp/aureus-release-candidate-b6bfdcac`，121 个 Python 包兼容，两套前端已离线安装，独立控制台构建 182 项。完整门禁结果以该候选的 `.release-gate/full.log`、JUnit 和严格报告为准，不外推到其他提交。
- 临时 Vite 服务漏代理 `/ws`，模型编辑器回放中 WebSocket 断开触发 `ECONNRESET`。补代理并持续排空输出后 7 项通过（4 项浏览器、3 项合成），Ruff、格式、定向 Pyright 通过。
- 旧候选 `7a934fe6` 首次全量通过，第二次 6206 passed、1 failed、4 skipped；长标题断言通过但退出超时，不能断定与模型编辑器异常同因。严格门禁另因 `inbox.add` 持有 451.1ms 超过 250ms 而失败。
- 严格门禁默认/无写/串行分别 6387/6078/1200 请求，零非 2xx；临时空库迁移至 `0021_internal_thoughts` 通过。合成 worker 健康回放通过，但未连接正式 host/worker 实例。
- D390 思考槽生命周期和 SQLite/ACK 诊断已合入。旧聊天 ACK 全量偶发失败、375px 首屏长尾、628.6ms SQLite 写超限均未定位根因；新短测/10 分钟测试未复现，不代表问题消失，不调低 250ms 门槛。
- 按 Git 历史中原任务边界的专项复验：3.141 插件后端/状态/市场安装与可移植性 139 passed、1 skipped；3.142 市场服务/API/浏览器 22 passed、4 skipped；3.145 host/worker、启动器、调试重启及服务路由 223 passed。细节与命令见 `docs/tasks/3.246-governance.md`。另有 `.release-gate/offline391-rerun.xml` 54 项、`.release-gate/check-junit-rerun.xml` 40 项通过。以上均是主工作区定向回归，尚未在新固定干净候选做完整 `--all --release`。
- 新增合成库损坏后独立导出恢复演练：`tests/core/test_export_import.py` 43 passed；Ruff、格式、Pyright 通过。测试真实创建合成人物，确认导出后新增记录存在于源库但未恢复进旧快照，源数据库只覆写头部且备份字节不变。尚不证明物理介质故障或正式数据恢复。
- 两窗合成压测报告经 `scripts.check_soak` 核实为 8508 请求（4228+4280）、零非 2xx，`inbox.add` 最长持有 102.14ms；无超 250ms 窗，但这不解释旧长尾，也非耐久结论。

## 下一步

1. 查验固定候选完整 `--all --release` 的终态，确认报告版本、测试与严格门槛。未结束前不重复启动。
2. 已按历史原任务边界复跑 `3.141/3.142/3.145` 的主要离线组件测试；仍需在新固定候选完整门禁中纳入，并完成完整许可证与版权清单审查。
3. 获准的隔离环境内继续做可复现的安装、迁移/恢复和性能检查；长期 24h/72h/7 天耐久、百万级目标预算、净机在线/离线升级与回滚、CI 远端运行以及正式实例重启验收仍未完成。
4. 经代理 `127.0.0.1:7897` 使用 OpenSSL 和 HTTP/1.1 已成功推送并复核。`b6bfdcac` 的 Windows quality 运行 `49431524220` 结论为 skipped，不能算作通过。
5. 用户已授权最终推送 `main`；提交前精确选择路径并复核差异，推送后查询并核对远端 SHA。

## 保护事项

- 不读取密钥、`.env`、真实 `aureus_home/` 或 MaiBot 私人数据；不调用真实模型、不部署。
- 不放宽已有断言和门槛，不把单项重跑或合成 worker 当成根因修复/实机验收。
- 主工作区保持用户改动原样；需要完整发布验证时使用干净隔离候选。
