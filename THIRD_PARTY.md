# 第三方代码清单

移植（复制过来再改）的代码登记在下表。Python 依赖见 `pyproject.toml` 和 `uv.lock`；控制台依赖与通知见文末。规则见 docs/11-dev-guide.md 第 1.3 节：移植的文件开头也要注明来源、原许可证和改动。

| 本项目的文件 | 来源 | 原许可证 | 我们改了什么 |
|---|---|---|---|
| `aureus/heartbeat/typo_generator.py` | cateyemizuki 的 [Better Post Processing](https://github.com/cateyemizuki/cateye_better_post-processing)，`post_processing.py` 中 `ChineseTypoGenerator` 和纠错权重池，派生自 MaiBot | GPL-3.0 | 移植同音字、词频筛选、整词组合上限与权重选择；适配 Aureus 分段、注入随机数和本地数据目录；字频按词典聚合归一化并缓存。 |
| `aureus/memory/emoji_thumbnails.py` | MaiBot 1.3.15 [缩略图服务](https://github.com/Mai-with-u/MaiBot/blob/062d45c/src/webui/routers/emoji/support.py) | GPL-3.0 | 沿用首帧、色彩模式转换、Lanczos 和 WebP 参数；改用同库内容地址、原子写入、数据目录与大小上限。 |
| `aureus/heartbeat/speech.py` | MaiBot `src/chat/utils/utils.py` 里的 `_split_into_sentence_segments`、`_merge_processed_segments_to_max_count`、`protect_kaomoji`、`recover_kaomoji`，https://github.com/Mai-with-u/MaiBot/blob/main/src/chat/utils/utils.py | GPL-3.0 | 去掉按概率合并的随机步骤，改成确定性的；只在句号、感叹号、问号、分号和换行处拆；条数超限时均匀合并而不是返回默认回复；去掉对配置、平台、日志和 LLM 断句的依赖，改成纯函数 |
| `aureus/heartbeat/debounce.py` | MaiBot 1.3.15 的 [src/chat/debounce/controller.py](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/src/chat/debounce/controller.py) | GPL-3.0 | 移植 `DebounceMode`、`WaitTimes`、`WAIT_PROFILES`、30 秒安静阈值、裸图 4 秒、整批 8 秒、提及 1 秒和 `MessageDebouncer`；去掉 asyncio 唤醒事件与全局配置，时间改由 Aureus 时钟和 `InboxMessage.received_at` 传入，按会话保存状态。 |
| `aureus/heartbeat/recall.py` 的 `format_recall` | MaiBot `src/maisaka/builtin_tool/query_memory.py` 里的 `_build_replyer_memory_reference`，https://github.com/Mai-with-u/MaiBot/blob/edf42446f123149c57fc79765dd5a8b004b8524c/src/maisaka/builtin_tool/query_memory.py | GPL-3.0 | 保留查询、命中数、编号行和空白归一；改用本项目的 MemoryHit、当地时间和人物称呼；补无命中说明和 900 字整条裁剪；不接入它的工具框架和记忆后端 |
| `aureus/memory/language_matching.py` 的黑话匹配 | MaiBot 安装包 1.3.15，`src/maisaka/jargon_context_matcher.py` 的 `_normalize_match_text`、`_contains_mechanical_match`、`_calculate_match_score`、`match_jargons_for_context`，https://github.com/Mai-with-u/MaiBot | GPL-3.0 | 沿用小写和空白归一、子串、频率和上下文位置计分、十条上限。以词与释义为去重键，保留各义的证据。 |
| `aureus/tools/migrate/maibot_language.py` 的表达清洗 | MaiBot 安装包 1.3.15，`src/learners/expression_style_utils.py` 的 `strip_expression_style_usage_prefix`、`is_prompt_example_expression_style`，https://github.com/Mai-with-u/MaiBot | GPL-3.0 | 召回索引移除「使用」前缀并排除提示示例，原值和排除原因仍保存在语言库。 |
| `aureus/memory/history.py` 的 `search_history` | 安装版 A_Memorix 2.0.0 的 `core/storage/metadata_fact.py::list_current_person_fact_claims` | AGPL-3.0 | 复用有效状态与左闭右开的时段条件，读取 Aureus 时钟，为记忆原件增加内容与人物过滤 |
| `aureus/memory/sparse.py` 的 `ranked_matches` | 安装版 A_Memorix 2.0.0 的 `core/storage/metadata_fts.py::fts_search_bm25` | AGPL-3.0 | 移植 SQLite FTS5 MATCH 和 BM25 的稀疏排位，接到 Aureus 原件及时间线索引。使用标准库 SQLite，脱离 MaiBot 运行 |
| `aureus/memory/consolidation.py` 的 `read_candidates` | 安装版 A_Memorix 2.0.0 的 `core/utils/memory_lifecycle_policy.py::retention_at` | AGPL-3.0 | 沿用指数半衰期公式，保留源证据，以 Aureus 时钟和可配置半衰期计算派生候选权重 |
| `aureus/memory/bundle_format.py` | 固定提交 `062d45cf8bd4272ac57d7ec03fcf405e5a458211` 内置 A_Memorix 2.0.0 的 [bundle_admin_service.py](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/src/A_memorix/core/runtime/services/bundle_admin_service.py)、`core/utils/hash.py` | AGPL-3.0 | 移植规范 JSON、成员流式校验、安装编号和段落规范化；改用上传流和 Aureus 原件及可逆安装归属，暂拒绝不支持的成员。 |
| `aureus/memory/graph_recall.py` | MaiBot 1.3.15 内置 A_Memorix 2.0.0 的 [graph_relation_recall.py](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/src/A_memorix/core/retrieval/graph_relation_recall.py) | AGPL-3.0 | 适配实体的一跳入边和出边、双实体直连优先与有限两跳；沿用本地结构化原件、状态和证据，不移植上游模型与存储。 |
| `aureus/tools/migrate/maibot_memory.py` 的 `_message_person` | 安装版 MaiBot 1.3.15 的 `src/person_info/person_info.py::get_person_id` | GPL-3.0 | 保持平台字段规范化和哈希规则，附逻辑实例名，匹配同源 A_Memorix 人物键 |
| `aureus/web/static/ark-pixel.woff2` | TakWolf/ark-pixel-font，2026-11-10 版，12 像素比例简体中文 WOFF2，https://github.com/TakWolf/ark-pixel-font | SIL OFL 1.1 | 原样随网页分发，许可证见同目录 `ark-pixel-OFL.txt` |
| `aureus/heartbeat/context.py` 的 `plan_task`、`reply_instruction`、`build_reply_request` | MaiBot 1.3.15 的 [maisaka_chat.prompt](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/prompts/zh-CN/maisaka_chat.prompt)、[maisaka_replyer.prompt](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/prompts/zh-CN/maisaka_replyer.prompt) 和 [maisaka_generator_base.py](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/src/chat/replyer/maisaka_generator_base.py) | GPL-3.0 | 原样取规划判断句、口语化指令行和现代 `_build_reply_instruction` 的正文指令；沿用现代回复请求的角色历史、参考和最终要求次序。保留本项目身份和参考格式、任务字段、上下文权限、工具隔离、分段与再审协议和覆盖键；未复制上游工具、可见回复出口或其系统模板整体。 |
| `aureus/heartbeat/context.py` 的 `attention_drift` 规则表 | MaiBot 1.3.15 固定提交的 [`attention_drift.py`](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/src/maisaka/attention_drift.py) | GPL-3.0 | 仅改写其中文语义为本项目固定提示词块；没有移植配置、随机选择、语言切换或调度行为，只在回复器系统提示词中注入。 |
| `aureus/heartbeat/context.py` 的 `plan_format` | MaiBot 1.3.15 固定版 [maisaka_chat.prompt 的 Using your tools](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/prompts/zh-CN/maisaka_chat.prompt) | GPL-3.0 | 沿用工具段结构、显式 `reply`、回复信息参考和 `stop` 的语义；按本地目录声明可用能力，去除未实现工具和输出分析的要求，不引入上游调度或代理。 |
| `aureus/heartbeat/inbox_media.py` 的 `_IMAGE_DESCRIPTION`（由 `build_image_description_request` 供收件识别和网页预览共用） | MaiBot 1.3.15 的 [image_description.prompt](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/prompts/zh-CN/image_description.prompt) | GPL-3.0 | 普通图片的简体中文正文原样保留；网页只显示具名图片占位。 |
| `aureus/heartbeat/emoji_recognition.py` | MaiBot 1.3.15 的 [emoji_content_analysis.prompt](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/prompts/zh-CN/emoji_content_analysis.prompt)、[emoji_manager.py](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/src/emoji_system/emoji_manager.py) 和 [utils_image.py](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/src/common/utils/utils_image.py) | GPL-3.0 | 原样使用简体中文指令，沿用差异帧水平拼接与标签分隔规则；补解码/画布上限，使用无溢出的 Pillow 差值统计，在本项目授权、登记和目录边界内使用。 |
| `aureus/heartbeat/emoji_visual_selection.py` 的选择指令 | MaiBot 1.3.15 的 [emoji_selection.prompt](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/prompts/zh-CN/emoji_selection.prompt) 与 [send_emoji.py](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/src/maisaka/builtin_tool/send_emoji.py) | GPL-3.0 | 改编简体中文指令，参照上游的行列布局及一基编号重新绘制 PNG；按真实候选调整数量和说明，允许 0 并拒绝无效结果，不回退首项。 |
| `aureus/common/language_prompts.py` 的在线语言模板、`aureus/memory/language_online.py` 的释义档位 | MaiBot 1.3.15 固定提交的 [简体中文提示词目录](https://github.com/Mai-with-u/MaiBot/tree/062d45cf8bd4272ac57d7ec03fcf405e5a458211/prompts/zh-CN)（`learn_style`、`learn_jargon`、`jargon_inference_with_context`、`jargon_inference_content_only`、`jargon_compare_inference`），以及 [jargon_miner.py](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/src/learners/jargon_miner.py) | GPL-3.0 | 根据上游协议和 4 / 8 / 25 / 100 档位重写本地模板、请求编排和存储。保留本项目网关、同会话证据和跨会话内部召回规则；未复制上游实现。 |
| `aureus/common/language_prompts.py` 的 `learn_style` 输出要求 | MaiBot 1.3.15 的 [learn_style.prompt](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/prompts/zh-CN/learn_style.prompt) | GPL-3.0 | 原样取输出要求首行，明确不要输出重复内容；保留本地示例、证据编号规则和空结果协议，不复制群聊假设或上游固定示例。 |
| 表达向量索引与回复选择 | MaiBot 1.3.15 的 [expression_vector_index.py](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/src/chat/replyer/expression_vector_index.py) 和 [maisaka_expression_selector.py](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/src/chat/replyer/maisaka_expression_selector.py) | GPL-3.0 | 移植材料标签、查询组成、索引指纹与门槛、近簇和 MMR 选择、编号 JSON 协议。以 SQLite、本地稳定键/范围、标准库向量运算及现有安全网关替代上游模型全局配置、NumPy/NPZ 和插件环境。 |
| `aureus/heartbeat/language_runner.py` 的在线表达过滤 | MaiBot 1.3.15 的 [expression_learner.py](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/src/learners/expression_learner.py#L639) 和 [expression_style_utils.py](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/src/learners/expression_style_utils.py) | GPL-3.0 | 移植「使用」前缀清洗、风格与机器人名字或昵称完全相等及完整来源含 `SELF` 的过滤；保留本地「使用：」、编号映射、证据、去重和召回边界。未接入模型自评、插件、日志或上游存储。 |
| `aureus/heartbeat/pending_learning_buffer.py` | MaiBot 1.3.15 `src/learners/pending_learning_buffer.py` | GPL-3.0 | 保留按消息键去重、100 条上限、最旧淘汰和批次消费；改用 Aureus 类型注解和宿主心跳接线，不引入上游全局配置。 |
| `aureus/people/profile_aliases.py` 的 `normalize_aliases` | MaiBot 1.3.15 内置 A_Memorix 2.0.0 的 [metadata_profile.py](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/src/A_memorix/core/storage/metadata_profile.py) | AGPL-3.0 | 保留清洗、去重和校验；将阈值具名，不移植上游数据写入或刷新编排。 |
| `aureus/heartbeat/memory_consolidation.py` 的总结提示词 | MaiBot 1.3.15 固定提交 [a_memorix_chat_summary.prompt](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/prompts/zh-CN/a_memorix_chat_summary.prompt)，与维护者提供的总结稿对照 | GPL-3.0 | 保留叙事增量、污染过滤、更正、四空、三字段关系及图片定位；新增有界证据片段、稳定发言者与旧事实号校验。只打包本地模板，不打包维护者原稿或迁移上游存储。 |
| `frontend/maibot-learning`（3.176 起保留为迁移对照源码） | MaiBot dashboard 1.9.9，固定提交 `062d45cf8bd4272ac57d7ec03fcf405e5a458211`；`upstream-files.json` 逐文件记录来源和原始摘要 | AGPL-3.0（目录内 `LICENSE`；`package.json` 标 `AGPL-3.0-only`） | 保留原学习页、表达/黑话/表情页及其 hooks；宿主适配登录、主题、中文、浏览器历史和导航；移除外部统计与远程 CDN，批量定性改走 JSON 请求体，图标只用本地登记。 |
| `aureus/organs/model_probe.py` 的模型测速提示词、测试工具与测试图片 | MaiBot 1.3.15 的 [src/webui/routers/model.py](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/src/webui/routers/model.py) 里的 `MODEL_TEST_IMAGE_BASE64`、`MODEL_TEST_TOOL_NAME`、`_build_model_test_prompt`、`_build_model_test_tools` 和 `_build_model_test_response` | GPL-3.0 | 原样使用 32×32 测试图片、提示词、工具名和参数结构；按 Aureus 的逐项能力探测拆分调用，沿用「有测试工具调用即通过」的判定；请求与记账接入本地安全网关。 |

## 表情周期维护行为参考

`aureus/heartbeat/emoji_maintenance.py` 与 `aureus/memory/emoji.py` 参考 MaiBot 1.3.15 的 [`periodic_emoji_maintenance` 和 `check_emoji_file_integrity`](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/src/emoji_system/emoji_manager.py#L1106)（GPL-3.0）。沿用等待 10 分钟后重查发送候选的机制；本地重新实现，不删除条目或原件，不扫描并登记陌生文件。

`aureus/heartbeat/chat_play.py` 的关键词集合与匹配行为参照 [MaiBot message-react 的公开 `_looks_reactable`](https://github.com/davidblackcn/maibot-message-react-plugin/blob/999c17e2bcc854649615c62df8a3f2a0404defeb/plugin.py)（MIT）。不复制其模型、配置、网络或投递实现；D171 的概率和名单由维护者单独批准。

## 许可证核对记录

- MaiBot：2026-11-18 读了仓库根目录的 `LICENSE`，是 GNU GPL 第 3 版。GPL-3.0 第 13 条允许把它覆盖的作品和 AGPL-3.0 的作品合并成一个整体，本项目整体采用 AGPL-3.0（D12），所以可以移植。
- Phase 3.4 核对部署包 `maibot-1.3.15.dist-info/METADATA` 和 `licenses/LICENSE`，版本 1.3.15，随包许可证为 GPL 第 3 版。
- 2026-12-13 核对 [MaiBot 固定版本的 LICENSE](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/LICENSE) 与 [EULA V1.3](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/EULA.md)：第 2.1、2.2 条将主程序 GPLv3 源码与另有许可的子项目、第三方组件分开；附录 2.1 说明 GPLv3 争议以许可证官方解释为准。第 3.6 条涉及对交流参与者的告知，第 3.7 条不鼓励商业使用并要求商业使用时标明 [MaiBot 项目地址](https://github.com/Mai-with-u/MaiBot)。这些是上游对使用其项目的说明，不据此改写任何组件许可证。
- 同一提交的 [隐私条款 V1.2](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/PRIVACY.md) 说明 MaiBot 对输入输出、第三方 API、遥测和插件的数据处理，不是 Aureus 的隐私声明或源码授权依据。上述核对仅针对该提交，不覆盖其他版本、独立插件和实际部署方式。
- A_Memorix 2.0.0：安装源码随附的 `LICENSE` 与 [固定版本许可](https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/src/A_memorix/LICENSE) 均为 AGPL-3.0。`LICENSE-MAIBOT-GPL.md` 对 MaiBot 单独授予 GPL-3.0 权利，本项目沿用默认 AGPL-3.0。
- 学习工作台：2026-11-25 核对 `frontend/maibot-learning/LICENSE` 为 GNU AGPL 第 3 版，`package.json` 的 `license` 为 `AGPL-3.0-only`；`README.md` 记录固定上游提交和逐文件来源。`frontend/maibot-learning/package.json` 锁定 `katex` 0.16.44（MIT）。3.176 起正式控制台独立构建，已退役旧版静态包及其中的 KaTeX 和旧版字体。

## Python 运行依赖的分发边界

发行 wheel 声明 Python 依赖，由安装工具另行安装，不包含整个虚拟环境。2026-12-13 在 Windows、Python 3.13 按 `54ccc3bc` 的锁文件核对：`uv export --locked --no-dev --no-emit-project --no-hashes` 按本机环境标记筛选后有 90 个运行依赖，追加 `--all-extras` 后共 106 个，安装版本均匹配。按安装记录核对非空的 `.dist-info` 许可、版权或通知文件时，以下三项需另查上游：

| 依赖 | 范围 | 对应版本上游许可 |
|---|---|---|
| `jieba==0.42.1` | 默认 | [MIT，Copyright (c) 2013 Sun Junyi](https://github.com/fxsjy/jieba/blob/1e20c89b66f56c9301b0feed211733ffaa1bd72a/LICENSE)；[版本声明](https://github.com/fxsjy/jieba/blob/1e20c89b66f56c9301b0feed211733ffaa1bd72a/setup.py) |
| `tokenizers==0.23.3` | 默认，间接依赖 | [Apache-2.0](https://github.com/huggingface/tokenizers/blob/301277072263fb3830eb66eec7e47adadf76f1dc/LICENSE) |
| `streamlit==1.67.0` | 可选 `monitor` | [Apache-2.0](https://github.com/streamlit/streamlit/blob/89f84a3a8abf0ca28226ad902c945c854e4a763a/LICENSE)；[内嵌组件声明 NOTICES](https://github.com/streamlit/streamlit/blob/89f84a3a8abf0ca28226ad902c945c854e4a763a/NOTICES) |

2026-12-15 复核：按 jieba 的 `setup.py` 版本和另外两项的发布标签定位以上提交，核对根目录许可。Streamlit 的 `NOTICES` 列出可能随产品分发的组件，不等于实际安装包的组件清单。本次未完成上游源码与锁定发行包的逐项比对。

按上表固定提交下载原始文件，保留原换行。准备离线交付时可用 `Get-FileHash -Algorithm SHA256` 核对副本；这些摘要不适用于 wheel 或源码压缩包。

| 上游文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| jieba `LICENSE` | 1075 | `18BA0984839F85853B29FADAF992F7DBA8FD0CA0FBEAE34DE2B8735222DC7A37` |
| tokenizers `LICENSE` | 11357 | `C71D239DF91726FC519C6EB72D318EC65820627232B2F796219E87DCF35D0AB4` |
| streamlit `LICENSE` | 11358 | `C95BAE1D1CE0235ECCCD3560B772EC1EFB97F348A79F0FBE0A634F0C2CCEFE2C` |
| streamlit `NOTICES` | 819841 | `91B92F3F3EF6A69EFC35F2975A5E9EF08BDCDB3D7CE5F1C11553AFCE02AEEC73` |

这是特定环境的文件清点，不是对全部条款、内嵌组件或其他平台的审查。若另行分发依赖包、离线安装目录或整套环境，须按实际交付物重新核对并附上所需的许可正文、版权声明、通知与对应源码，不能用上游链接代替。

### 离线复核

在已按锁文件安装全部扩展的开发环境运行 `uv run --no-sync python scripts/python_notices.py --json`。脚本根据当前解释器的环境标记区分默认与扩展依赖，核对安装版本，列出许可声明、安装记录中本包 `.dist-info` 下的通知路径和文件 SHA-256。`upstream_evidence_required` 为真表示需另查上表，不能据此认定已随包交付。

2026-12-15 复核 `c1ee2441` 的 Windows Python 3.13 环境：默认 90 包、扩展另加 16 包；103 包共 155 份通知，另行对照安装记录 `RECORD` 的摘要全部一致。此对照不证明安装记录本身的来源，也不包含下列包目录文件。

### 包目录中的附加通知

2026-12-15 在 Windows Python 3.13 对照 `c1ee2441` 全扩展安装记录，另在 `.dist-info` **之外**找到以下七份文件。路径相对安装目录；发行整套环境时应保留原文，不能只附顶层包的许可证或下表摘要。

| 包与安装范围 | 随包证据 | 内容 |
|---|---|---|
| `litellm==1.109.1` 默认 | `litellm/litellm_core_utils/tokenizers/deepseek_tokenizer_LICENSE` | DeepSeek 2023，MIT，保留版权与许可声明 |
| `openai==3.51.0` 默认 | `openai/_vendor/httpx_aiohttp/LICENSE` | Karen Petrosyan 2025，BSD 三条款；二进制再分发也须附版权、条件及免责条款 |
| `matplotlib==3.11.2` 扩展 | `matplotlib/mpl-data/fonts/ttf/LICENSE_DEJAVU`、`LICENSE_STIX`（同目录） | DejaVu 中的 Bitstream Vera 和 Arev 字形各有声明；STIX 文件另含字体修改说明和字体许可 |
| `numpy==2.5.5` 扩展 | `numpy/_core/include/numpy/random/LICENSE.txt`、`numpy/ma/LICENSE`、`numpy/random/LICENSE.md` | 分别为 zlib、佐治亚大学等的再分发条款、NCSA 与 BSD 三条款双许可 |

此表来自安装记录中的许可文件名和正文核对，不能排除其他文件或二进制内嵌组件另有条款。

## 协议参考

SnowLuma 2.1.1 对接以本机安装的 snowluma-adapter 1.1.8 为基线，`_manifest.json` 标记 GPL-v3.0-or-later。Aureus 按下列接口行为独立编写通道，不随项目复制或打包适配器代码。

| Aureus 文件 | snowluma-adapter 1.1.8 对照路径与函数 |
|---|---|
| `aureus/channels/onebot_transport.py` | `transport.py` 的 `QQTransportClient._build_connect_url`、`_build_headers`、`call_action`、`_receive_loop`，以及 `runtime/router.py` 的 `bootstrap_adapter_runtime_state`、`_extract_self_id_from_login_response` |
| `aureus/channels/onebot.py` | `runtime/router.py` 的 `handle_transport_payload`、`handle_inbound_message`，`codecs/inbound/message_codec.py` 的 `build_message_dict`、`_require_message_segments`、`convert_segments_with_metadata` |
| `aureus/channels/onebot.py` | `profile.py` 的 `SNOWLUMA_PROFILE`，`codecs/outbound/message_codec.py` 的 `_build_send_action`，以及 `codecs/outbound/segment_encoder.py` 的 `_build_at_segments`、`_build_reply_segments` |

## Phase 3.4 行为参考

| MaiBot 1.3.15 源码 | 对照结果 |
|---|---|
| `src/maisaka/jargon_context_matcher.py` 的 `_load_scoped_jargon_candidates`、`_load_high_frequency_terms` | 上游要求正向黑话标记和非空释义，匹配时无需等最终推断完成。统一库的本地候选仍要达到首次推断的证据门槛，已标为黑话且有词和释义的导入候选可在没有可定位源消息时参与匹配（D92）。词频按规范化词合计次数、取最小正排名。 |
| `src/chat/replyer/maisaka_expression_selector.py::select_for_reply`、`_build_expression_query_text` 和 `src/maisaka/builtin_tool/reply.py` | 保留 Planner 的六个意图字段和在 Replyer 组装材料时注入参考的顺序。统一库按当前话题与意图重合度排序，用说话人和观察次数决胜。有情景和正文的表达可在原库缺例句时参与选择（D92）。选择是确定性的，无需额外的向量或选择器官调用。 |
| `src/learners/expression_learner.py::_filter_expressions`、`_upsert_expression_to_db` | 只从人类的本次入站材料学习，按消息编号核验证据，过滤自身和媒体标记，按相同情景和表达保存，原样重现追加证据。Aureus 的建议只接收在原始消息中实际出现的短语。 |
| `src/learners/jargon_learner.py::_extract_learning_sources_from_context`、`src/learners/jargon_miner.py::_should_infer_meaning` | 保留来自真实用户样本、排除参考文本和首次四条证据的规则。Aureus 按词和释义分别累积有编号的证据，可同时保留多义。后续推断阈值和上游会话暂存不在独立运行链中。 |

## 梗百科

查询规则与词库格式参考 [MaiBot-MemeWiki](https://github.com/beichen24a1/MaiBot-MemeWiki)，原始插件为 [astrbot_plugin_memewiki](https://github.com/in1t1a1/astrbot_plugin_memewiki)。软件包按 MIT 许可发布。词条按需下载，软件仓库不附带上游数据库。

```text
MIT License

Copyright (c) 2026 in1t1a1 (original AstrBot plugin: astrbot_plugin_memewiki)
Copyright (c) 2026 beichen24a1 (MaiBot port)

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## 新控制台 npm 运行依赖

控制台直接及传递运行依赖的包名、版本、许可证标识和完整通知正文见随包文件 [console-NOTICES.txt](aureus/web/static/console-NOTICES.txt)。范围是 `frontend/aureus-console/package-lock.json` 中的非开发依赖，不代表每个包的全部代码都进入了浏览器产物。图标和字体通知另见 [Lucide](aureus/web/static/lucide-LICENSE.txt) 和 [Ark Pixel](aureus/web/static/ark-pixel-OFL.txt)。

在已按锁文件安装前端依赖的源码目录运行 `uv run --no-sync python scripts/console_notices.py`，离线核对各包的 `package.json` 和 `LICENSE`；相同正文合并列出。依赖变动并核实许可后追加 `--write` 更新通知。`scripts/build_console.py --check` 在重建前执行同一检查。此通知不能替代对应源码交付。
