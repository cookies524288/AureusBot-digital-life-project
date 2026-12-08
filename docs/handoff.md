# 会话交接

## 当前基线

- Phase 3 的 3.173–3.207 已完成主会话离线复审。3.208/3.209 本轮返工已通过主会话离线复审，提交 `9ba046ce`（观察页源码）、`1e40d871`（正式静态包）和后续后端/测试提交待补记。
- 已授权推送 main。源码和静态包须保持独立提交，随后推送并核对 `origin/main`。
- 用户数据位于 ignored `aureus_home/`，提交不得包含根 `node_modules/`。

## 已验证

- 两任务涉及的测试、迁移、Focus 生命周期与 Focus 存储组合：387 项通过；QQ runtime 集成测试 5 项通过。
- 前端 `npm run check`：75 个测试文件、349 项通过。正式控制台构建已生成并校验 190 个文件。
- 全库 Ruff、全库 Pyright、import-linter 11 项、OpenAPI、文档卫生通过。
- 后端结构门禁仅报告历史超限 `inbox_store.py` 与 `learning_workbench_api.py`。其余修改文件均在限制内。
- 改动使用假器官、假时钟、临时数据库与回环 OneBot，没有连接真实模型或平台。

## 待办

1. 审查并提交尚未提交的 3.208 后端、测试与任务记录，中文提交信息。
2. 复核静态包提交仍只包含 `aureus/web/static/console/`，然后推送本地 main。
3. 确认远端 main 与本地 HEAD 一致。
4. 提醒维护者重启根目录 `Aureus.exe` 实机验收，检查伪 CLI 页码/来信刷新、FOCUS 器官名、Planner 与 Replyer 屏幕一致及观察页实时更新。

## 注意

- `tests/channels/test_qq_test_group.py` 目标用例通过。其余 5 个主动联系参数场景依赖测试自建的不完整手工时间线数据库，在本次返工前后均未调用 `run_chat`，不是本次改动路径。
- 工作区最初带有用户的 AGENTS.md 改动和根 `node_modules/`。保留 AGENTS.md 修改，不暂存依赖目录。
