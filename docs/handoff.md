# Aureus 交接：当前状态与下一步

## 当前基线（2026-12-06）

- `3.178` 默认内置材质与像素图标打磨、`3.179` 学习工作台 UI 升级与表情包矩阵审批、`3.188`（`D331`）表情选择多样性强去重与 QQ 动图发送前并行规范化：均已完成实机验收并合入本地与远程 `origin/main`。
- 路线图与决定状态见[路线图](08-roadmap.md)和[设计决定](10-decisions.md)。

## 下一步

- 按路线图依次推进 `3.180`–`3.187` UI 与前后端体验升级任务。
- 后续按 D314 推进 Phase 4「双手」（本地主机受限沙箱与三级自动放行策略），详情见[路线图](08-roadmap.md)。

## 坑

- 学习工作台前端门禁严格：8 条 `check:ui` 规则 0 例外，样式只能走 `src/ui/tokens.css` 与 `surfaces.css` 的变量，禁止行内 `style`、硬编码颜色/间距/字号/圆角/层级与局部 `@keyframes`，断点只用 `820px` / `640px` / `1100px`。
- 前端文件保持 UTF-8（无 BOM）与 LF 换行；`docs/10-decisions.md` 是 CRLF。
- 改完核心文档后跑 `uv run python scripts/check_docs_hygiene.py`。
