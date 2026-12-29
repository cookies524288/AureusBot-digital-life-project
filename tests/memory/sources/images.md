# 图片记忆的上游对照基准

参考版本为 MaiBot 1.4.8（GPL-3.0）及其包含的 A_Memorix 2.0.0（AGPL-3.0）。参考快照没有可用的提交号，文末列出涉及的源码、测试、提示模板和许可文本的原始文件摘要。面向 MaiBot 的附加授权与 A_Memorix 本身的许可分列，具体归属及改写内容见[第三方清单](../../../THIRD_PARTY.md)。

## 移植对照

上游路径均相对 `src/`。同一张图片在多条消息里出现时，Aureus 按消息、位置与来源分别记录。检索时逐个检查引用是否仍然有效。

| 编号 | 上游入口 | Aureus 的实现边界 |
|---|---|---|
| P1 | `A_memorix/core/image/component_paths.py` 的 `build_chat_external_ref`、`build_package_external_ref`、`iter_message_image_components` | `image_positions.py` 与 `image_occurrences.py` 保留嵌套位置、转发者与原始发送者的区别。聊天和导入包采用独立引用，表情单独控制。 |
| P2 | `A_memorix/core/image/asset_store.py` 中 `ImageAssetStore` 的 `content_hash`、`inspect`、`publish`、`read_bytes` 和 `runtime.py` 的 `recover_assets`、`reconcile_assets` | 复用 `InboxMediaFiles` 的字节校验和原子存储。文件缺失、损坏或不可见时，系统拒绝读取，其他来源的权限只对各自的引用有效。 |
| P3 | `A_memorix/core/storage/metadata_schema.py`、`metadata_image.py` 中的 `upsert_image_occurrence`、`add_image_observation`、`list_image_observations`、`upsert_image_memory_link`、`invalidate_image_memory_links`、`remap_image_memory_links` | `image_memory_schema.py`、`image_occurrences.py` 和 `image_links.py` 保留有效行筛选、替代关系、唯一约束及重映射冲突检查。支持证据按版本与来源重新核验。 |
| P4 | `services/memory_flow_service.py` 的 `ImageMemoryWritebackService._explicit_user_text`、`_handle_message`，`A_memorix/core/image/runtime.py` 的 `ingest` 和 `chat/image_system/image_manager.py` | `ImageMemorySource` 与 `authored_text` 区分本人文字、转发和机器描述。没有明确指向时，文本留在消息层。已发送图片需有确认回执。 |
| P5 | `services/image_writeback_journal.py` 的 `enqueue`、`next_job`、`complete`、`fail`，`metadata_image.py` 的 `claim_image_embedding_jobs`、`image_embedding_job_is_publishable`、`publish_image_embedding` 和 `ImageMemoryRuntime.process_jobs_once` | `image_work.py` 使用共享写入队列，按任务键去重。队列分别检查任务能否领取、派发和发布，限制重试次数，拒绝使用过期凭证发布。 |
| P6 | `ImageMemoryRuntime.apply_model_description`、`_apply_model_description_locked`、`claim_image_description_compensations` 和 `ImageMemoryWritebackService._process_description_compensations` | `image_observations.py` 与 `image_compensation.py` 按原消息、位置和版本匹配延迟描述。重新处理须经单独授权，禁止按相同字节扩散到其他对话。 |
| P7 | `A_memorix/core/utils/summary_importer.py` 的 `_image_evidence_catalog`、`_link_summary_image_evidence` 及摘要模板 | `summary_protocol.py` 与 `image_links.py` 校验消息和组件路径的配对，并经已采纳事实或事件建立反向引用。 |
| P8 | `A_memorix/core/image/fingerprints.py` 的 `build_image_embedding_fingerprint`、`fingerprint_hash`，`embedder.py` 的 `HostImageEmbedder` 和 `ImageMemoryRuntime.ensure_embedding_space` | `image_vector_space.py` 记录实际请求的通道标识、维度和预处理签名。复用既有向量前检查兼容性，无需在启动时调用模型探测。 |
| P9 | `ImageMemoryRuntime.search`、`_target_content`、`get` 和 `A_memorix/core/runtime/services/image_service.py` 的检索操作 | `image_search.py` 合并精确与相似候选。过滤本轮输入、无权读取和失效的引用。前台使用已有向量，并限制候选与扩展规模。 |
| P10 | `maisaka/memory/image_injector.py` 的 `ImageMemoryInjector.build_injection_message` 和 `maisaka/reasoning_engine.py` 的上下文准备 | `image_recall.py`、`image_material.py` 和 `packed_recall.py` 覆盖本轮输入，按目标去重并保留每张图的归属，裁剪后再次检查。 |
| P11 | `maisaka/builtin_tool/query_image_memory.py` 的 `get_tool_spec`、`handle_tool` 及 `builtin_tool/__init__.py` | `image_memory_tool.py` 按消息与路径查询，另支持文字和反向查询。`image_tool_handles.py` 验证已签发的引用和请求上限。 |
| P12 | `config/image_memory.py` 和 `config/official_configs.py` 中的 `AMemorixImageMemoryConfig`，`webui/routers/memory.py` 中的 `backfill_image_memories`、状态和维护操作 | `image_history_review.py`、`image_history.py` 与 `image_maintenance.py` 先逐项预览，再在确认范围内执行。只有视觉相似检索依赖图片向量。 |
| P13 | `ImageMemoryRuntime` 的 `export_records`、`import_records`、`export_vectors`、`import_vectors`、`release_installation` 和 `metadata_image.py` 的 `export_image_records` | `bundle_images.py`、`image_imports.py` 和 `bundle_image_vectors.py` 校验归属、重新映射标识并检查向量兼容性。导入记录与实际 QQ 消息分别处理。 |

## 组件对照

在仓库根目录运行 `uv run --no-sync python -m pytest -q tests/memory/test_image_memory_reference.py`。测试使用 `tests/memory/image_reference.py` 中的精简实现，在内存或临时 SQLite 数据库中核对下表各项。输入固定为 3 × 2 像素的合成 PNG、模拟时间和预设分数。实际图像识别准确率、服务费用及实机兼容性需要另行测量。

| 编号 | 对照入口 | 观察值与约束 |
|---|---|---|
| P1 | `iter_message_image_components`、`build_chat_external_ref`、`build_package_external_ref` | 三种树结构按 `1.0.1, 1.1.1, 2, 3` 排列，启用表情时增加 `1.1.0`。不同会话和不同安装来源生成各自独立的键。 |
| P2 | `InboxMediaFiles.read`、`validate_images` | 核对 PNG 的摘要、大小和尺寸。缺失或字节数相同但损坏的原件均不可读取。 |
| P3 | `test_search_excludes_current_occurrence_and_expands_real_memory` | 修订后仅第二版人工说明有效。重映射合并重复目标后，已失效的支持关系仍然失效。 |
| P4 | `authored_text` | 合成消息仅保留发送者自己的文字。测试排除转发内容和自动描述，消息含多张图时还要求明确指定图片。 |
| P5 | `test_unfinished_job_survives_reopen_and_completed_job_is_not_replayed` | 尝试上限为两次时，在第 0、119、120、240 秒分别领取 1、0、1、0 行。重新打开数据库后，已完成任务不会再次执行。 |
| P6 | `compensation_id` | 同一批两个位置的说明交换顺序后，批次摘要仍为 `31cb3d37581d6a6ec32d72c945ba1236accc31f906a0665cd3a9f2f78fe02ebe`。完成后不重复领取。 |
| P7 | `SummaryIdentityContext.render`、`validate_delta` | 正确配对可用，文本位置、错误的消息、重复配对和仅由自动描述提供的事实值均被拒绝。 |
| P8 | `build_image_embedding_fingerprint` | 固定协议 `p1`、维度 3 及预处理设置时，规范编码的指纹为 `sha256:f15708e2cd2fc903295ba4d7494c30cecc2114e93488b1416acc6e4ce0c2e933`。 |
| P9 | `search`、`Match` | 精确命中优先于另一张分数为 1.0 的图片。阈值 0.72 保留等值，拒绝 0.719。排除唯一出现位置后不得精确命中。 |
| P10 | `recent_queries` | 最近图片消息的三个位置均进入查询，包括重复摘要。相同目标的记忆只显示一次，去重时保留归属。 |
| P11 | `Match.tool_line` | 按 `m1 / 1.1.1` 精确选择，分别显示同图、相似图及对应分数。工具只接受有效引用。位置错误时拒绝查询，不回退到首图。 |
| P12 | `backfill_positions` | 预览区分正常、缺失、损坏三种情况，预览不写入。执行时仅处理第 0 个位置。 |
| P13 | `canonical_image_semantics`、`validate_images` | 上游导出三条引用（含一条重复）得到两份资源、两条出现记录、两条当前观察和一条关联。Aureus 额外校验孤立记录、所有权和未确认状态。 |

## 文件摘要

共 29 个文件。路径以 MaiBot 1.4.8 源码根目录为基准，SHA-256 按原始字节计算，含换行符。比对方法见[记忆基准](memory.md#核对方法)。

| 上游相对路径 | SHA-256 |
|---|---|
| `LICENSE` | `3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986` |
| `src/A_memorix/LICENSE` | `7f8f48e4266aa8fd3033dfaa4bb7f6e83a60c6e099f82d4959b81de90e67cd8f` |
| `src/A_memorix/LICENSE-MAIBOT-GPL.md` | `c28218567027b036e04e3c4066f87dd2dd5d605d3876911f7d6d695ababa8885` |
| `src/A_memorix/core/image/asset_store.py` | `4a030a4352714dc6c3eac11d3e8a9fa75ce2ae11a5ed63ffbab2e8a31eb2a96b` |
| `src/A_memorix/core/image/component_paths.py` | `88f23e89e4fa1bfb804c6ae366fbcb1063aed882efa82387da5818c3ba67e7c3` |
| `src/A_memorix/core/image/embedder.py` | `ab59b3f50a82f2185060d8c920f83ae1fa0ae58e0af92ccb688b6e095daebf46` |
| `src/A_memorix/core/image/fingerprints.py` | `0b7f4434805e0293dd7a832f591663804f592de7c1edd7fd41bc9d75f4f9c250` |
| `src/A_memorix/core/image/runtime.py` | `3821cb0b790ea2bbfa857a72ba20ffb3e6481d7aa1c60e28d2ebb9ee4e208479` |
| `src/A_memorix/core/storage/metadata_image.py` | `ee7d331661bb9376bb022f6094adfc408782d45d1a097b4dcc5fbd943d64d94a` |
| `src/A_memorix/core/storage/metadata_schema.py` | `dc754a74c0d97cb1d57dd8c74251584d5c261ddaac1cf86e77467cb5de7ce08c` |
| `src/A_memorix/core/runtime/services/image_service.py` | `d7db2c7a7369dbe8dd4a32c43dad2a5c6228ca7e523973ba67d24e2161c62203` |
| `src/A_memorix/core/utils/summary_importer.py` | `b1759050c8b4ea0841bb48fc67ee404e2260333d2a8d30469059bd8fbc0fe6e5` |
| `src/config/image_memory.py` | `800636122a0e2e273c704f9876e62f192e05b7ebda82b0cd518b04e871a598f4` |
| `src/config/official_configs.py` | `94723a8e91634edfea6e916344eb9be2dae0d4e62055d32268c4e4580e41201d` |
| `src/services/image_writeback_journal.py` | `9cb99109e9605e8f094a66d1695ea4383bcb709930b0b7d6598e653268c2e111` |
| `src/services/memory_flow_service.py` | `3985fb3497888c6ce399cd1a1d0386fd6e8ac400425d203f1372b582c800a760` |
| `src/chat/image_system/image_manager.py` | `538cc515f3f3e62da778afb1bc215ec4a4fb9d685461333373bba3bc150706e5` |
| `src/maisaka/builtin_tool/__init__.py` | `e15b40e287e7bd91493a56720b93c3bc8e6de9e5388f3aad7ba6d82bf648c9c1` |
| `src/maisaka/builtin_tool/query_image_memory.py` | `049c279b63916ace9f13b1f0fc3671ae2428adcb4e8508a64f75b17786fc694b` |
| `src/maisaka/memory/image_injector.py` | `6304535e4daabd1f23c4e2b4ac54edb0d1144935b529b98805862e7dde78ddd0` |
| `src/maisaka/reasoning_engine.py` | `c2f52a77a7092d4589957059434f86d4d8676be968c152b38a759f35f5454a0b` |
| `src/webui/routers/memory.py` | `b3be4c464881ebda3439f3bcb246f435f97a38d5578d02f0c010ac7c32b5ce8a` |
| `prompts/zh-CN/main/memory/a_memorix_chat_summary.prompt` | `09fcdcea7733a53fb0d6987ae70b4dd6246dc42c2173a2659d851e8e52814429` |
| `pytests/A_memorix_test/test_image_memory_runtime.py` | `2740e3a747336f658265265d314f6b98a9e7674024c9fbd8974c34423372ec8f` |
| `pytests/A_memorix_test/test_image_memory_startup.py` | `92ac3ed32f15504d964ddb6ae9520e5352b683cff7a83ae0565a95b545d92b92` |
| `pytests/A_memorix_test/test_image_writeback_journal.py` | `56d7c5541d02e603c2f17cc1832bbc19bfcc317e58b0b8b3fa045b63a95e0fe1` |
| `pytests/A_memorix_test/test_summary_importer_model_config.py` | `7deb63ca42caa133d31fe3d95cf5d2ca9fce1cb8d687a38b9440c822453ebed5` |
| `pytests/maisaka/test_context_preparation_status.py` | `23a68f55e8858dda9ac04f45991e71ea6d0f8bbd58b24efe25b53106a25bd7df` |
| `pytests/webui/test_memory_image_backfill.py` | `efa43ae1a0873992fa636f91ed51611a54ad08613d82a1c1c4d675ee5ba6343f` |
