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

## 阅读范围与任务记录

维护环境开始会话先读本地交接。普通咨询只查相关材料。开发前从[手册索引](handbook/README.md)找到前端或后端入口，写代码前核对[路线图](08-roadmap.md)的阶段和验收标准。按下表扩大阅读范围。发现依赖、规则冲突或证据缺口时继续追查，不以固定篇数结束。

| 任务 | 需要核对的材料 |
| --- | --- |
| 局部修复、执行已有任务 | 现有任务、相关手册、实现、调用方、测试与历史反例。性能问题同时看已有测量和调用路径 |
| 新功能或跨模块变更 | 相关子系统设计、决策、数据归属、接口与控制台入口。沿依赖检查配置、导出、模拟实现和失败分支 |
| 核心架构变更 | 从项目首页、架构、子系统和决策索引全局核对依赖与约束，读全受影响的现行设计。报告进展、冲突与待决问题 |

范围清晰的小改动在变更说明中写清目标、范围和验证依据即可。涉及设计决策、复杂功能、跨系统调整或重大缺陷时，按[中文任务模板](task-template.md)在本地建立任务，写明不在范围的事项。先记录决策并更新冲突文档，再实现。新增功能同时设计控制台入口和用户操作。

## 修改一个功能的顺序

1. 确定预期行为与风险，选定能证明行为的检查。按影响界定范围，避免顺手重构。
2. 优先复用标准库、成熟依赖和共享资源。直接移植代码时，逐个文件注明来源、版本、对应许可和本地修改，更新[第三方清单](../THIRD_PARTY.md)。不同上游版本的许可信息要分别核对。
3. 通过负责该数据的模块写入状态。在事务外完成耗时的准备工作，写入前在事务内复核条件。出错时保留原始异常和必要上下文，禁止记录用户原文、模型凭据或未经处理的请求地址。
4. 需要测试时，用假时钟固定时间，模拟外部服务。按风险覆盖成功、拒绝、取消、并发竞争和恢复。以发送消息为例，除了检查是否调用发送函数，还要核对接收方、实际内容和投递结果。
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

按实际行为和影响选择验证范围（D77、D583）。多类改动同时出现时覆盖各自风险，保留适用的专项要求。等级用于选择证据，无需逐级执行命令。

| 等级 | 适用范围 | 最少要核对什么 |
| --- | --- | --- |
| L0 无行为变化 | 文档、注释、纯格式 | 审阅差异和链接，执行适用的文档、格式或生成文件检查。通常免跑运行时测试 |
| L1 局部改动 | 独立逻辑、局部缺陷、单个组件 | 用直接相关的用例、复现步骤或界面观察验证变更和边界。缺陷需证明触发条件得到处理 |
| L2 系统性改动 | 共享接口、跨模块行为、迁移、权限、心跳、消息投递 | 验证受影响的调用路径和失败场景，执行对应模块回归与专项检查。影响广或定向检查不足时运行日常套件，排障按需扩大范围 |
| L3 发布验收 | 常规发布、紧急修复的发行候选 | 在独立环境对最终候选执行完整发布检查、构建与[发布前复核](19-code-review.md#发布前复核)，按下文核对最终提交 |

实现者自检后说明变更、验证对象、环境、结果及未覆盖风险。主会话独立审阅最终差异，核对需求、范围、架构、可靠性、重复实现与测试是否真正覆盖行为。存在问题时交回修正并补验。在正式任务的“验收评审”中记录意见、修订与结论。

同一相关代码和测试、相同依赖、配置、环境与检查条件下，可直接采信可核实的已有结果，包括子代理自检。合并前确认最终差异仍受覆盖。冲突解决、相关代码或环境变化、结果不稳定或证据不足时，补验受影响部分。记录失败、跳过、未执行项和原因，不能将其计为通过。发布仍以最终候选为准。

### 检查命令

`scripts/check.py` 不带参数等同于 `--daily`，包含 Ruff、Pyright、import-linter 和确定性 pytest 等检查（D103）。日常改动按需选用，避免合并时重复执行。

| 目的 | 命令与解释 |
| --- | --- |
| 针对性回归 | `uv run --no-sync python -m pytest -q 路径`，优先运行与改动直接关联的用例 |
| 常规检查 | `uv run --no-sync python scripts/check.py --daily`，涵盖静态检查与确定性用例 |
| QQ 投递及路由 | `uv run --no-sync python -m pytest -q -m qq_integration`，使用模拟 OneBot 服务 |
| 完整检查 | `uv run --no-sync python scripts/check.py --all`，包括依赖浏览器、子进程和本机服务的用例 |
| 发布验收 | `uv run --no-sync python scripts/check.py --all --release`，还要满足独立环境和资产要求 |

运行 QQ 媒体回放或完整测试前，把 FFmpeg 和 Poppler 的 `pdftotext` 加入 `PATH`。浏览器用例需要 Chrome、Chromium 或 Edge。缺少这些工具时，部分用例会失败或跳过。可按 [Windows 质量工作流](../.github/workflows/quality.yml)核对解码器版本，并用合成的 WAV、PDF 样本试解码。

发布前，确认工作树干净、Git 能解析 HEAD，两个前端目录都已安装依赖。用当前提交在独立目录构建控制台，将 `AUREUS_PLUGIN_TEST_CONSOLE` 设为该目录的绝对路径，禁止指向包内已有的控制台。核对资源和清单后，还要在浏览器里验证页面和操作。日常检查、跳过的用例和短时基准不计入完整发布验收。

### QQ 回归检查

涉及下表行为时，按对应反例核验。维护环境同时对照本地 `docs/archive/tasks/qq-regression-audit.md`，仅用作回归依据。公开检出按下表和仓库测试即可复核。可定向执行相关确定性用例，`scripts/check.py --daily` 覆盖这些用例。涉及 QQ 投递或路由时，还要运行 `uv run --no-sync python -m pytest -q -m qq_integration`，加入合成 OneBot 回放。该命令从完整的 Windows 测试集中选择 QQ 集成用例，包括命令行与部署场景。

| 必须保持的行为 | 核验依据 |
|---|---|
| 转发预览解析完成后，保留发送者自己的图片及配文。源消息被编辑或撤回后，拒绝使用原目标。 | `same_image_source` 和 `matches_attachment_snapshot` · `tests/heartbeat/test_vision_selection.py` |
| 保留模型顺序。对每条输入路径分别核对原始字节数阈值、实际图片尺寸和描述开关。 | `prepare_vision_image` 和 `VisionConfig` · `test_vision_image.py`、`test_vision_flow.py`、`test_background_image_runtime.py`、`test_image_reindex.py`、`test_vision_messages.py` |
| 即使已收到编号更大的通知，仍要提交后到的新图片。 | `ImageDescriptionWorker` 的提交顺序 · `test_image_description_worker.py` |
| 可见的表情场景独立于标签保留，手动登记保持不变。只复用符合条件的原图。 | `EmojiRecognition`、`EmojiRecognitionStore` 和 `InboxImageIndex.recall_exact_caption` · `test_background_image_runtime.py`、`test_maibot_emoji.py`、`test_vision_flow.py` |
| 规划器（Planner）和回复器（Replyer）首次视觉调用时就能看到未识别的表情。保留文本交接和规划期间完成的图片描述，无需等待识别。 | `select_vision_images`、`visible_images` 和 `reply_scene` · `test_native_chat_actions.py` 中的 `test_unknown_qq_sticker_reaches_first_plan_without_vlm`、`test_vision_flow.py`、`test_vision_selection.py` 和 `test_reply_image_handoff.py` |
| 两种消息封装格式都要保留转发凭证。GIF 发送后仍应能看到动画。 | `test_qq_components.py`、`test_gif_normalize.py` 和 `test_native_chat_actions.py` 中解码后的 OneBot 载荷 |
| 私聊和群聊的引用决策都要保持一致，直至首段文字投递。 | 会话必传参数 `should_quote` · `test_quote_distance_realtime.py` 和 `test_qq_private_quotes.py` |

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
