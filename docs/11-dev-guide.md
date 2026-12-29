# 11 · 开发指南

开发前先读[协作约定](../AGENTS.md)，再从[手册索引](handbook/README.md)查找要修改的模块。开发文档、任务、评审和交接使用中文，保留代码标识符和上游许可原文。

## 建立开发环境

项目用 uv 管理 Python 环境。每次检出源码后，在项目根目录运行以下命令。请在新目录重新创建环境，直接复制 `.venv` 可能让可编辑安装仍指向旧源码。

```powershell
uv sync --locked --all-extras
uv run --no-sync python -m pytest -q tests/test_guardrails.py
uv run --no-sync python scripts/check_docs_hygiene.py
```

Windows 桌面还需要 .NET Framework 和 WebView2。使用仓库自带的控制台即可试运行，无需安装前端工具链。

修改前端时，在 `frontend/aureus-console/` 运行 `npm ci` 和 `npm run check`。运行学习工作台及相关浏览器用例前，还要在 `frontend/maibot-learning/` 执行 `npm ci`。离线安装前请备齐依赖缓存。

## 修改一个功能的顺序

1. 对照[路线图](08-roadmap.md)，用[任务模板](task-template.md)写明预期行为、改动范围和验收条件。找到负责这份数据的模块，沿公开接口检查调用方、失败分支和已有的回归用例。
2. 优先复用标准库、成熟依赖和共享资源。直接移植代码时，逐个文件注明来源、版本、对应许可和本地修改，更新[第三方清单](../THIRD_PARTY.md)。不同上游版本的许可信息要分别核对。
3. 通过负责该数据的模块写入状态。在事务外完成耗时的准备工作，写入前在事务内复核条件。出错时保留原始异常和必要上下文，禁止记录用户原文、模型凭据或未经处理的请求地址。
4. 用假时钟固定时间，模拟外部服务。测试应覆盖成功、拒绝、取消、并发竞争和恢复。以发送消息为例，除了检查是否调用发送函数，还要核对接收方、实际内容和投递结果。
5. 更新手册、索引和使用说明，在本地完成自检及独立评审。提交前逐项查看变更与新增文件。提交消息、问题和评审均用中文。

## 公共接口与生成文件

端点、接口约定或运行参数变化时，先修改源码中的声明，再从项目根目录按需生成 OpenAPI 和手册。重新生成会覆盖直接在生成页上做的修改。

```powershell
uv run --no-sync python scripts/export_openapi.py
uv run --no-sync python scripts/export_handbook.py
uv run --no-sync python scripts/export_openapi.py --check
uv run --no-sync python scripts/export_handbook.py --check
uv run --no-sync python scripts/check_docs_hygiene.py
```

控制台页面共用模板、组件、图标和主题变量。插件提交界面描述，由宿主渲染。提交源码时一并提交生成文件、资源清单和压缩资源。运行 `uv run --no-sync python scripts/build_console.py --check` 重新构建并比较结果。只核对现有文件时，改用 `--verify-only`。完整步骤见[前端手册](handbook/frontend.md)与[界面验收](handbook/console-audit.md)。

## 分层检查

| 目的 | 命令与解释 |
| --- | --- |
| 针对性回归 | `uv run --no-sync python -m pytest -q 路径`，优先运行与改动直接关联的用例 |
| 常规检查 | `uv run --no-sync python scripts/check.py --daily`，涵盖静态检查与确定性用例 |
| QQ 投递及路由 | `uv run --no-sync python -m pytest -q -m qq_integration`，使用模拟 OneBot 服务 |
| 完整检查 | `uv run --no-sync python scripts/check.py --all`，包括依赖浏览器、子进程和本机服务的用例 |
| 发布验收 | `uv run --no-sync python scripts/check.py --all --release`，还要满足独立环境和资产要求 |

运行 QQ 媒体回放或完整测试前，把 FFmpeg 和 Poppler 的 `pdftotext` 加入 `PATH`。浏览器用例需要 Chrome、Chromium 或 Edge。缺少这些工具时，部分用例会失败或跳过。可按 [Windows 质量工作流](../.github/workflows/quality.yml)核对解码器版本，并用合成的 WAV、PDF 样本试解码。

发布前，确认工作树干净、Git 能解析 HEAD，两个前端目录都已安装依赖。用当前提交在独立目录构建控制台，将 `AUREUS_PLUGIN_TEST_CONSOLE` 设为该目录的绝对路径，禁止指向包内已有的控制台。核对资源和清单后，还要在浏览器里验证页面和操作。日常检查、跳过的用例和短时基准不计入完整发布验收。

## 版本管理与发布

### 轻量版 Git Flow

从 `v0.0.1alpha` 起采用两条长期分支。`master` 记录发布版本，`develop` 用于日常集成。首版的 `master` 从公开快照独立起步。开始下一轮开发时，从首版 `master` 创建 `develop`。后续版本保留公开提交历史。

| 场景 | 分支和合并方向 |
| --- | --- |
| 日常开发 | 从 `develop` 创建 `feature/<主题>` 或 `fix/<主题>`。通过评审和相关测试后，逐项合回 `develop`。小型文档修订可直接在 `develop` 提交 |
| 常规发布 | 从 `develop` 选定候选提交。验收通过后将 `master` 快进到该提交。若还要并行开发，从候选提交分出 `release/<版本>`，只收发布修正，验收后合入 `master` 并同步回 `develop` |
| 紧急修复 | 从 `master` 创建 `hotfix/<主题>`，验收后合回 `master`，同步到 `develop` 及仍在维护的候选分支 |

用最终的 `master` 提交构建和验收发行包。若合并产生新提交，重新构建并核验。确认发布时在该提交上创建同名版本标签，例如 `v0.0.1alpha`。推送前分别核对目标分支、标签与提交范围，并获得维护者授权。首次公开只推送已审查的公开引用，避免带入旧分支和本地标签。

### 发布清单

- 用户资料、本机工具状态、任务正文、交接和归档只在本地保留。首次引入新文件时用 `git check-ignore -v 路径` 检查规则，用 `git ls-files -ci --exclude-standard` 核查仍在跟踪的忽略项。已经提交的文件仍保留在 Git 历史里。如有凭据公开，立即撤销并更换。
- 公开仓库应包含配置模板、迁移、依赖锁、前端源码与发行资源、测试、开源声明、检查和构建脚本。若新增需随包提供的公开文档，更新 [PUBLIC_DOCUMENTS](../scripts/release_source.py) 与配套源码包的测试。
- 运行 `uv run --no-sync python scripts/release_source.py`，演练生成并核验候选提交的配套源码。候选提交变更后，按[独立包指南](windows-distribution.md)重新构建 Windows 发行包，禁止沿用旧 ZIP。发布前核对作者元数据、文件清单、包内源码和第三方声明。
- 评审性能时，分别记录调用等待、排队和事务占用的时间，注明样本规模和测试时长。短测通过后也要保留原始失败记录。待复核项目见[质量评审](19-code-review.md)。
