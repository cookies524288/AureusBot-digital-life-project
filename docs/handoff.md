# Aureus 交接：当前状态与下一步

> 按 [D311](10-decisions.md) 与 `AGENTS.md` 约定：本文件每次重写而非追加，总行数保持在 **120 行以内**；历史记录留在 Git 历史。

## 1. 当前主线基线（2026-12-05）

- **核心升级 3.154–3.161**：已全部合入本地 `main` 并经维护者确认实机验收通过（见 [路线图](08-roadmap.md)）。
- **待实机复验的三项微调**（已合入 `main`，控制台静态发布包已重建，维护者从根目录 `Aureus.exe` 重启后核对）：
  1. **D307 模型测速通知**：右上角悬浮通知卡片、淡入淡出与消失进度条（成功 5 秒 / 失败 8 秒）。
  2. **D308 切页入场**：切页先露出原有背景，首屏数据就绪并渲染稳定后自上而下模糊淡入。
  3. **D309 内心独白回复交接**：发送一条需要具体回应的消息，在「调用详情」核对本轮独白与最终回复表达方向是否一致。
- **文档治理已就位（D311）**：`10-decisions.md` 已按卷归档 `D1–D200` 至 [decisions-archive-d1-d200.md](decisions-archive-d1-d200.md)；`08-roadmap.md` 已清理过程流水账；新增 `scripts/check_docs_hygiene.py` 防膨胀门禁。

## 2. 待实施队列（按序交 Codex 逐项实现、复审并串行合入）

### 第一批：前端架构重组与用户材质包（D310）
1. **[3.162](tasks/3.162-frontend-ui-and-motion-kit.md)**：建立 `src/ui/` 通用功能部件库（6 大类）、表面材质槽位 `--mat-*`、图标注册表、10 槽位结构化动效库与 `DesignGallery` 预览画廊。
2. **[3.163](tasks/3.163-frontend-route-migration.md)**：分 5 批将全站 25 个路由及外壳迁至 `src/ui/`，清除重复下拉箭头与散落 `@keyframes`，三大专属画布接入材质槽位。
3. **[3.164](tasks/3.164-frontend-architecture-guardrails.md)**：新增零依赖 `check-ui-guardrails.mjs` 防退化门禁并更新 `docs/11-dev-guide.md`。
4. **[3.165](tasks/3.165-user-theme-packs.md)**：落地 `<数据根目录>/themes/` 声明式材质包（`.zip` 导入、模板导出、全局持久化 `[web] theme_pack`、`/auth` 首屏生效、单模式回退、host `/themes/` 代理与设置页外观面板）。

### 第二批：后端结构化治理与防膨胀门禁（D312，紧接第一批之后）
5. **[3.166](tasks/3.166-web-app-context-and-frontend-build-workflow.md)**：`create_app` 64 参数收口为 `WebAppContext` + `scripts/build_console.py` 构建分离规范。
6. **[3.167](tasks/3.167-heartbeat-and-conversation-decomp.md)**：`Heartbeat` 与 `ConversationFlow` 职责拆解与依赖分组。
7. **[3.168](tasks/3.168-sqlite-store-base-and-large-stores-split.md)**：`SqliteStoreBase` 统一存储基类 + 拆解 `llm_adapter`、`language`、`emoji`、`index`。
8. **[3.169](tasks/3.169-config-metadata-single-source.md)**：`ConfigFieldMeta` 配置元数据单一来源 → 前端设置页自动渲染。
9. **[3.170](tasks/3.170-backend-architecture-guardrails.md)**：`aureus.tools` 纳入 `import-linter` + 带棘轮基线的后端结构防膨胀门禁接入 `scripts/check.py`。

## 3. 当前已知坑与协作提醒

- 工作区存在会话前既有的未提交改动（含 `aureus/web/static/console/`、`model-editor.tsx` 等），执行小步提交时**严禁 `git add -A`**，只 `git add` 本步骤指定文件。
- `docs/10-decisions.md` 与 `docs/decisions-archive-d1-d200.md` 必须保持纯 CRLF；修改核心文档后运行 `uv run python scripts/check_docs_hygiene.py`。
- 禁止未授权推送远端、真实调用收费模型、读取 `secrets.*` / `.env` / `identity.toml` 或本机 MaiBot 私人数据。
