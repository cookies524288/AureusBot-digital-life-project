# Aureus 交接：当前状态与下一步

## 当前基线（2026-12-06）

- `3.178`（默认内置材质与 16×16 像素图标视觉打磨）已由维护者实机验收通过并结项，代码在 `main`。
- 3.172–3.178 全部完成实机验收，状态见[路线图](08-roadmap.md)；D314–D322 已记录在[设计决定](10-decisions.md)。
- 本地 `main` 已推送到远程 `origin/main`。

## 下一步

- `3.179`（学习工作台 UI 体验升级与表情包矩阵审批）已立项（D322），任务单见[任务单](tasks/3.179-learning-workbench-ui-polish.md)，待实现。
- 后续按 D314 推进 Phase 4「双手」（本地主机受限沙箱与三级自动放行策略），详情见[路线图](08-roadmap.md)。

## 坑

- 学习工作台前端门禁严格：8 条 `check:ui` 规则 0 例外，样式只能走 `src/ui/tokens.css` 与 `surfaces.css` 的变量，禁止行内 `style`、硬编码颜色/间距/字号/圆角/层级与局部 `@keyframes`，断点只用 `820px` / `640px` / `1100px`。
- 前端文件保持 UTF-8（无 BOM）与 LF 换行；`docs/10-decisions.md` 是 CRLF。
- 改完核心文档后跑 `uv run python scripts/check_docs_hygiene.py`。
