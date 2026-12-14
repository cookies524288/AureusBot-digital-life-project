# 3.246 交接：收敛整合验收阻断

[治理任务单](tasks/3.246-governance.md) · [开发手册](handbook/README.md) · [候选环境](11-dev-guide.md)

## 当前基线

- 本地 `main`=`3d6a6ef8`，比远端 `main`=`a0731002` 领先 12 个提交，未推送；origin 握手在代理 `127.0.0.1:7897` 上仍失败，推送时复核 SHA。主工作区仍含用户修改，禁止恢复/暂存/提交 `AGENTS.md`、`aureus/heartbeat/reply_records.py`、`docs/handbook/behavior.md`、聊天活动前端测试、`tests/heartbeat/test_main_loop.py` 及 3.189–3.245 历史任务文档删除。
- 当前正式候选 `E:\Temp\aureus-release-candidate-7a934fe6`，SHA `7a934fe6ff7393ba52e9947a65a6c521632e4edc`，Git 干净。`scripts/check.py --all --release` exit 0：6207 passed/4 skipped，Ruff、Pyright、格式、11 项 import-linter、OpenAPI、手册、结构等通过；前端 363 项通过。最终唯一控制台构建后 182 项资源/gzip/清单与发布包逐项一致。wheel 717 文件 SHA-256 `48e42984ec8ab6367265a888f2f4acd00a85e174101ef43f6d54cde4785a46d2`；源码归档 1119 文件 SHA-256 `afd9ea83df4b349998f90230b0bb493c2232a270b87a5eb2d45e07d42d169a94`；91 包 pip check 与已安装发行包下源码/通知 GET/HEAD 字节比对通过。
- 严格报告默认/无写/串行分别 6387/6078/1200 请求零非 2xx，浏览器基线及临时空库迁移到 0021 通过；门禁未含 health URL，另以合成子进程验证 host `/api/health`→发布门禁健康评估 ready/schema/scheduler/restarts=0，不能替代正式实例实测。门禁明确未覆盖 3.141/3.142/3.145 专项，且后端浏览器基线使用了既有静态包；后者已由独立最终控制台构建和资产核对补证。完整报告 `.release-gate/full-7a934fe6.log`、`.release-gate/release-gate.json`、JUnit `.release-gate/pytest-8yykxfmu/junit.xml`。
- 最新插件快照浏览器四项再次通过（`tests/web/test_console_plugin_snapshot_browser.py`: 4 passed），独立插件资产包与候选构建匹配。全量后无生产变更，仅补专项及交接文档。
- 旧首屏长尾节点在最新候选 375/1280 重跑 2 passed；聊天延迟回执旧失败窄屏单项 1 passed。两项低频失败均未复现，但根因仍未知，不因单项通过降低门槛或声称已修复。
- 干净候选源码/通知/构建/静态附件专项 `119 passed`，CLI 启动器、浏览器端口与主题专项 `41 passed`；主工作树同一源码专项曾被严格脏树预检拒绝，说明测试门禁按设计保护用户改动。合成 worker 健康回放已通过，真实部署仍未启动或验收。
- 同一干净候选另用独立库串行跑两次默认压测，各 60 秒、6557/6474 请求、零非 2xx。`inbox.add` 写入 361/359 次，最长 78.0/88.6ms，未复现旧 628.6ms。旧样本的连接/主体/关闭远小于 593.98ms 退出耗时，而新最长样本退出 5.5/20.9ms；这仅说明长尾偶发，根因未知、不关闭门槛。
- 双屏障合成回放 1 次、原窄屏自然时序 5 次及聊天测试文件 7 项均通过：history 返回已落库的同 key 用户消息，响应释放前无气泡、pending 保持；释放后由真实历史项显示，matching accepted 单独释放后仍唯一。旧全量失败来源未复现/未定位；这不是生产修复，不能覆盖原失败。
- 聊天回执旧全量失败及 375px 首屏旧长尾仍未解释（曾达 1368.5ms）；本候选通过不能证明低概率问题不存在。旧 628.6ms inbox 写超限在额外两组 60s 与 10min 默认负载均未复现，最长 98.2ms，但不代表根因消失或放宽门槛。
- 本轮提交：`3844f344` 离线 LiteLLM/tiktoken 初始化，`cac8c181` 发布 JUnit 路径与浏览器探针，`4d0664d7` 交接更新；此前已有 `dbcd8f90` 设计任务提交。另有被忽略的本地 `CODEX_PROGRESS.md` 增量不进入 Git。

## 下一步与坑

1. 完成剩余发布范围专项：3.141/3.142/3.145 回归、重新评审完整许可清单；worker 合成健康检查已复验，但真实 host/worker 运行与重启恢复仍须在获授权的部署实例完成。
2. 设计并实施 F：百万级以上目标机器性能预算，24h/72h/7天窗口耐久，备份恢复/损坏/中断/滚动升级故障演练；不以 10 分钟测试替代耐久承诺。
3. 设计并实施 G：独立净机 Windows 在线与离线安装、升级、中断恢复及回滚；CI workflow 仅本地静态验证过，远端真实执行仍待；实机启动观察及维护者验收仍待进行。
4. 推送暂缓至所有必要发布范围专项与工作树改动边界最终审查完成。用户已授权推送，届时走 `git -c http.proxy=http://127.0.0.1:7897 push origin main`，用 `ls-remote` 核 SHA；当前远端仍为 `a0731002`，本地领先 8 个治理提交。不要携带用户改动。
