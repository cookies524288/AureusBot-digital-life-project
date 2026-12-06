# Aureus 交接：当前状态与下一步

## 当前基线（2026-12-06）

- 3.162–3.170 已合入本地 `main`。
- 3.172 与 3.173 已完成，维护者确认实机验收通过。3.173 时间线轨道缩进微调后的正式包校验 165 个文件。
- D313（验收口径与嵌套 Escape）已实现；D314（Phase 4 本地受限沙箱与 `Manual / Auto / Bypass` 三级放行）、D315（Phase 5 技能审核与风险编号统一）、D316–D319 已落盘[设计决定](10-decisions.md)。

## 待验收与下一步

- **3.175（D318）**：[控制台深度收口](tasks/3.175-frontend-console-deep-unification.md) 已合入本地 `main`，276 项前端测试、81 项定向 Web 回归分批通过，静态包校验 169 文件。待维护者用 `Aureus.exe` 重启验收。
- **3.176（紧接 3.175，D319）**：[学习工作台功能等价重写并入主控制台](tasks/3.176-learning-workbench-console-rewrite.md) — 将 `maibot-learning` 四大子域（总览/文本学习、表情包、表达方式、黑话）100% 功能等价重写进 `routes/learning/` 原生模块，逻辑与视图解耦，不追求花哨美术（留待后续 UI 设计 AI 精修），下线旧挂载壳。
- **3.174（D317）**：[前后端接口契约单一真相源](tasks/3.174-api-contract-openapi-ts-codegen.md) — `scripts/export_openapi.py` 离线导出 OpenAPI 与生成 TS 类型、4 组核心路由 Pydantic 强类型试点、`typed-api.ts` 与 `scripts/check.py` 漂移门禁。
- 以上收口完成后，再按 D314 进入 Phase 4（「双手」）任务单编写与实施。
- 会话前的 `docs/tasks/3.153-route-skeleton-followup.md` 改动单独保留。提交使用明确文件路径。`10-decisions.md` 保持 CRLF，核心文档更新后运行 `scripts/check_docs_hygiene.py`。
- 3.174 与 3.175 已整合在 `codex/3.174-3.175-console`，合并后 279 项前端测试、25 项浏览器及契约相关回归通过，正式包复验 169 文件。3.174 后端定向 166 项通过，日常套件 5,061 项通过、32 项失败、5 项跳过。实机重启时同时检查登录、总览、配置与材质包、监控和器官。
