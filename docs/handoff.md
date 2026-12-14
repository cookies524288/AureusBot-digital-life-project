# 3.246 交接：收敛整合验收阻断

[治理任务单](tasks/3.246-governance.md) · [开发手册](handbook/README.md) · [候选环境](11-dev-guide.md)

## 当前基线

- 本地 `main`=`4d0664d7`，比远端 `main`=`a0731002` 领先 4 个提交，未推送。本地工作区仍含用户修改，禁止恢复/暂存/提交 `AGENTS.md`、`aureus/heartbeat/reply_records.py`、`docs/handbook/behavior.md`、聊天活动前端测试及历史任务文档删除。
- 固定干净候选 `E:\Temp\aureus-release-candidate-4d0664d7`、SHA `4d0664d71c41689274e600dfe3c47b022e8b8966`。依赖隔离安装、`uv pip check`、两端 npm ci、独立控制台 363 测试/182 资源构建一致、文档/接口/结构/格式/Ruff/Pyright/import-linter、源码 ZIP/wheel 检查均通过。全仓 Pyright 耗时约 30 分钟、约 2.8GB。
- 完整 pytest：6204 passed、1 failed、4 skipped（6209 项，4888.53 秒）。唯一失败 `tests/web/test_console_chat.py::test_console_chat_history_drafts_receipts_and_layout[390-844-True]`：延迟回执期间出现“收到回执前伪造气泡”。堆栈 `.release-gate/full-4d0664d7.log`，JUnit `.release-gate/pytest-k_rx2g4n/junit.xml`。
- 严格门禁失败：默认并发 `inbox.add` 最长持有 628.6ms，事务退出 593.98ms，超出 250ms；6473 个并发请求和 6720 个无写请求均零非 2xx，串行 1200 请求零非 2xx、P95 最大 69.3ms。严格报告 `.release-gate/release-gate.json`。浏览器基线与空库迁移至 0021 通过，但使用了工作树静态包，未核验最终包；worker 健康未验证。
- 同一干净候选另用独立库串行跑两次默认压测，各 60 秒、6557/6474 请求、零非 2xx。`inbox.add` 写入 361/359 次，最长 78.0/88.6ms，未复现旧 628.6ms。旧样本的连接/主体/关闭远小于 593.98ms 退出耗时，而新最长样本退出 5.5/20.9ms；这仅说明长尾偶发，根因未知、不关闭门槛。
- 深色窄屏聊天回执浏览器失败节点单独复跑 `1 passed`，仍不能覆盖全量 6204 passed/1 failed 结果。`chatRows()` 的选择器是 `[data-chat-entry]`，不会选到草稿输入框，所以目前不是输入框误匹配解释；服务端在 accepted 前就把合成消息追加时间线，history/live 刷新与 delayed ACK 的先后是待证伪竞态假设，尚未取到失败 DOM 来源。代码未因这次复跑而修改。
- 新写的 [E/F 失败诊断任务](tasks/3.246-governance.md#ef-最新候选失败基线与复现计划-d77-d104-d311-d387-d388) 先只诊断，不动生产聊天/SQLite。聊天需确认测试命中的真实 DOM 节点而非控件草稿；SQLite 需同次样本和并行时段指标，不能仅凭未复现说根因消失。两者尚待复审。
- 首屏长尾仍未解释：本轮 D387 诊断 375px 五次首屏最高 616.9ms，但旧全量出现过 1368.5ms。不能用专项通过覆盖旧失败。完整验收未通过。
- 本轮提交：`3844f344` 离线 LiteLLM/tiktoken 初始化，`cac8c181` 发布 JUnit 路径与浏览器探针，`4d0664d7` 交接更新；此前已有 `dbcd8f90` 设计任务提交。另有被忽略的本地 `CODEX_PROGRESS.md` 增量不进入 Git。

## 下一步与坑

1. 诊断设计已复审。执行聊天历史与回执双屏障回放、独立合成库 60 秒默认/关闭后台写分窗对照。旧慢写同次等待仅 0.0022ms，不能套用独立峰值。原候选验收后有任务文档变动，仅用于诊断；正式验收另建干净副本。
2. 同一固定候选对应新增提交后跑最小回归；资源允许时再跑整套 `--all --release`。pytest 的运行成本约 81 分钟，全仓 Pyright约 30 分钟；不拼接跨提交结果。
3. 完整通过后仍须补：最终控制台构建、worker 健康、百万级规模、24h/72h/7 天耐久与故障演练、净机 Windows 升级恢复、完整许可与源码可获取性审查、CI 与实机验证。工作树其他用户改动继续排除。
4. 远端代理握手先前成功。全部受控提交复核后再核对远端 SHA，推送仅使用用户已经授权的目标并核实远端 `main`。
