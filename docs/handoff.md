# 3.246 交接：架构治理与开源交付

[任务单](tasks/3.246-governance.md) · [开发手册](handbook/README.md) · [验证环境](11-dev-guide.md)。A–D 通过，E–G 未闭环，不作发布放行。

## 当前基线

- `54ccc3bc` 隔离完整检查结束，退出 1。`.release-gate/full-54ccc3bc.log`：pytest 6101 过、1 失败、4 跳过。390px 深色人际页首屏 1432.2ms 超 1000ms，概览请求在 1166.9ms 才开始。前端 363 项、构建、两种 wheel 与源码核对通过。
- 正式 `.release-gate/candidate-54ccc3bc/.release-gate/release-gate.json`：`session.touch` 持有 252.3ms 超 250ms，其中事务退出 211ms。旧候选各阶段也有秒级长尾。保留原报告，分别诊断，不改变计时或阈值。
- 新的独立合成库对照：同候选/默认规模种子，默认与 `no_writers` 各 60 秒、7216/7697 请求、0 非 2xx。`session.touch` 各仅 2 样本、最大 15.7/12.3ms 与 48.2/40.9ms；默认库有 375 次收件箱写和最高 103.8ms 持有。未复现 252.3ms，样本不足以认定长尾已消除或归因检查点。人际页新增分阶段采样，四组合回归 4 项通过；保留 1000ms 阈值。
- `c36b9f33` 只变更第三方清单。独立环境按锁装依赖后安装发行包，91 包兼容；下载源码与通知并比对通过。该包不是全套所测的同一提交，不能拼接结果放行。

## 下一步与边界

1. 本地 `HEAD=5066bf8c`，比远端 `c43324c1` 多两个治理提交，待经代理核验远端后推送。D390 定向基线覆盖 main-loop 3、round-trace 2、initiative 2、navigation 6、语言 runtime 2、diary shutdown 2 项；槽位生产迁移尚未开始。`beat()` 有 `_beat_lock`，导航 await 的槽身份冲突尚待回放确认，不作为已证实缺陷。
2. 用户原有 `aureus/heartbeat/reply_records.py`、收件箱前端刷新测试及 58 份历史文档删除不纳入治理提交。
3. F、G 仍需 24h/72h/7 天耐久及故障演练、净机 Windows 安装升级恢复、完整许可核对、远端 CI 与外部部署证据。不得触碰私有数据或真实模型，不代启动实例。
4. 用户重启根目录 `Aureus.exe` 验收时关注收件箱方向、撤回后精选摘要、索引暂停恢复、分段末次回执。
