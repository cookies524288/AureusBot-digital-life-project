# 后端开发手册

[手册首页](README.md) · [心跳与行为](behavior.md) · [控制台](frontend.md) · [运行参数](config.md) · [HTTP 接口](http.md) · [时间线事件](events.md)

排查回复问题时，从收件原件查到规划器输入，再对照渠道回执。若配置已保存却未生效，依次核对配置文件、当前进程和现有连接使用的值。

## 启动与进程边界

[open_core](../../aureus/core/runtime.py) 接收 `AureusPaths`，返回上下文管理器。进入上下文时，Core 锁定数据目录，执行已确认的导入任务，加载配置并迁移数据库。随后按开关启动 SnowLuma，确定本次使用的 QQ 配置，再初始化密钥解析、身份服务、共享写队列、读连接池和业务服务。退出时执行已注册的清理操作，释放资源。调用可选服务前要检查它是否已启用。

| 问题 | 检查入口 | 关键条件 |
|---|---|---|
| 运行数据在哪里 | [resolve_home 与 AureusPaths](../../aureus/common/paths.py) · [数据目录](../14-user-data.md) | 先查命令行指定的目录，再查环境变量，最后使用默认位置。桌面启动器也可传入用户选定的目录。其他路径从数据根目录推算，禁止在代码里写死开发机路径。 |
| 如何复现实验 | [Clock](../../aureus/common/clock.py) · [BudgetCalendar](../../aureus/common/budget_calendar.py) | 注入 `ManualClock` 并用 `advance` 推进时间。预算日按配置的日界线计算。离线测试显式设置 `fake_organs=True` 并禁用外部通道。 |
| 页面已打开，核心仍未就绪 | [宿主](../../aureus/host/app.py) · [监督器](../../aureus/host/supervisor.py) · [工作进程](../../aureus/cli/worker.py) · [心跳生命周期](../../aureus/heartbeat/heartbeat_lifecycle.py) | `GET /api/health` 在恢复完成前返回 503。心跳恢复停机信息后，在第一轮开始前发出就绪通知。此时接口返回 200，调度器状态为 `ready` 或显式关闭后的 `disabled`。若已启用调度器却看到 `missing`、`stopped` 或读取失败，检查监督器和工作进程。 |
| 宿主为何没随窗口关闭 | [WindowsLauncher](../../scripts/WindowsLauncher.cs) · [LauncherWindow](../../scripts/LauncherWindow.cs) · [DesktopRuntime](../../scripts/DesktopRuntime.cs) · [DesktopWindow](../../scripts/DesktopWindow.cs) | 关闭窗口时应用隐藏到托盘，再次激活可恢复同一窗口。从托盘退出时，启动器只终止自己持有的宿主。原生窗口负责系统工作区、缩放和浏览器快捷键限制。 |
| 如何只读排查旧库 | [命令入口](../../aureus/cli/main.py) · [只读命令](../../aureus/cli/inspect_commands.py) · [测试](../../tests/cli/test_inspection_safety.py) | 先调用 `current_version(paths)` 查版本。支持 `open(initialize=False)` 的存储可只读打开，避免建表或改变日志模式。 |

[Web 装配](../../aureus/web/assemble.py)通过 `WebCoreDeps`、`WebStoreDeps`、`WebServiceDeps`、`WebFeatureFlags` 注入依赖。[旧版 create_app](../../aureus/web/app_compat.py) 将可选的 `snowluma` 管理器转交给 `WebServiceDeps`。省略该参数或传入 `None` 时，服务不接管 SnowLuma。[create_app_from_context](../../aureus/web/server.py) 注册登录、来源检查、异常处理和通知。跨事件循环调用由 [CoreBridge](../../aureus/web/core_bridge.py) 转交。`CoreNotRunning` 表示核心未运行，`CoreBusy` 表示繁忙，`CoreTimeout` 表示等待超时。如果操作已经开始，先核对执行结果再决定是否重试。

## 数据归属与事务

| 数据 | 写入入口或责任模块 | 读写规则 |
|---|---|---|
| 事件与经历 | [TimelineDatabase](../../aureus/timeline/database.py) · [事件模型](../../aureus/timeline/models.py) | `async_append` 追加事件，保留来源、参与者、时间与可见范围。更正时另加一条证据，保留旧事件。批量读取可用 `get_many`。 |
| 收件原件与游标 | [InboxStore](../../aureus/heartbeat/inbox_store.py) · [投影](../../aureus/heartbeat/inbox_queries.py) | `add` 保存来信，`add_delivered` 只保存确认送达的内容。分别记录消息到达、bot 感知、进入可见窗口和已读的时点。 |
| 图片原件 | [InboxMediaArchive](../../aureus/heartbeat/inbox_media_archive.py) · [InboxMediaFiles](../../aureus/common/inbox_media_files.py) | 用消息 ID、附件位置和原始字节摘要定位图片。文件 ID 不变时，图片内容仍可能变化。 |
| 身份与人格层 | [身份模型](../../aureus/identity/models.py) · [编辑](../../aureus/identity/editor.py) · [历史](../../aureus/identity/history.py) | 身份事实和不变人格只由用户编辑。身份模块维护其他三层的生效版本，记录每次修改与回退。 |
| 人物与账号 | [PeopleDirectory](../../aureus/people/directory.py) · [账号归属](../../aureus/people/account_ownership.py) | 以平台和账号组成身份键。昵称、群名片、画像与授权分别处理。 |
| 记忆索引与游标 | [MemoryIndex](../../aureus/memory/index.py) · [索引存储](../../aureus/memory/index_store.py) | 从索引选出候选后，按来源键复核原件是否仍有效。 |
| 日程、想法和备忘 | [AgendaStore](../../aureus/agenda/store.py) · [ThoughtStore](../../aureus/agenda/thoughts.py) · [MemoStore](../../aureus/agenda/memos.py) | 日程有到期条件。短期想法存入 `open_loops`，长期备忘放入 `memos`，修改与删除核对版本。 |
| 预期、结果与成本 | [反馈](../../aureus/feedback/store.py) · [Ledger](../../aureus/safety/ledger.py) | 按实际结果结算反馈。模型调用取消后，仍要结清已产生的用量。 |

各模块通过 [SqliteStoreBase](../../aureus/common/sqlite_store.py) 的 `read_connection`、`write_tx` 或 `run_queued_write` 访问自己的表。共享写队列 [DatabaseWriteQueue](../../aureus/common/write_queue.py) 按 `WritePriority` 调度。禁止在同库事务或队列自己的工作线程中再次排队。跨表校验要共用同一个事务连接。大文件操作、网络请求和模型推理放在事务之外。关闭时先停生产者，再等待已提交的写入结束。

升级前，[prepare_database](../../aureus/core/migrations.py) 检查数据库并创建快照。结构变化通过新增 [Alembic 迁移](../../migrations/versions/)实现，保留已发布的迁移和[基线](../../aureus/core/baseline_schema.py)中的 SQL 与建表顺序。[结构校验](../../aureus/core/migration_schema.py)用 `CANONICAL_OBJECTS`、`create_schema`、`validate_schema` 核对各历史版本的表结构和全文检索依赖。

## 配置与模型路由

1. 在[运行配置](../../aureus/common/config.py)的对应模型中声明字段。`validate_runtime_config` 负责校验，`meta_field` 补充[中文元数据](../../aureus/common/config_meta.py)，包括名称、说明、分组、依赖和生效方式。默认值及限制见[运行参数表](config.md)。
2. 通过 [ConfigService](../../aureus/web/config_files.py) 与[配置路由](../../aureus/web/config_api.py)保存或恢复。`HIDDEN_CONFIG`、`READONLY_CONFIG`、`NO_DEFAULT_CONFIG` 分别约束表单可见性、可编辑性和默认值。外观设置负责 `web.theme_pack`。恢复配置也要执行密码和跨字段校验。
3. `GET /api/config` 返回已保存的配置。`pending_runtime` 只列出运行值与保存值不同的可编辑字段，显示当前进程使用的值。查看写入回执中的 `restart_required` 和 `qq_reconnect_required`，判断是否需要重启或重连 QQ。时区选项来自 `GET /api/config/timezones`。
4. 下调备忘上限时，[容量预览](../../aureus/web/config_capacity.py)须包含保存值、生效值、目标值、记录数量以及待移除项的有序 ID 和版本。确认时先取得设置锁，再取得存储锁，重新核对预览内容。若返回 `memo_cleanup_incomplete`，新上限可能已生效，记录仍保留，需要重新预览。参见[边界测试](../../tests/web/test_config_capacity.py)。

### 运行设置何时生效

控制台保存、恢复单项或批量恢复时，配置服务从本次变更中选出标有 `effect="live"` 的可编辑字段。先分别校验落盘配置和当前进程要使用的组合，再写入文件。写入成功后通过核心桥更新运行组件持有的配置。备忘录上限仍由备忘录存储负责确认和应用。直接编辑文件不会触发这条流程，读取设置页也不会顺带应用文件里的其他差异。

即时生效的设置从组件下一次读取时起使用新值。已经开始的等待、已生成的发送计划不会因此重新执行。新增字段默认需要重启。标记即时生效前，查清所有使用方是否按需读取配置，特别留意启动时复制的数值、固定大小的队列、已打开的存储和模型路由约束。用同一个运行实例验证保存、恢复和同批待重启项。

运行组件持有的配置分区会原地更新。异步任务如果需要在等待结束后复核授权，开始时应使用 `model_copy()` 保留当时的配置，再与最新值比较。参见[空闲任务](../../aureus/heartbeat/heartbeat_idle_tasks.py)。

### 模型路由

[ModelsConfig.routes_for](../../aureus/organs/model_config.py) 解析器官、提供商和模型之间的绑定。[ModelRuntime](../../aureus/core/model_runtime.py) 校验首块超时、总超时、心跳截止时间和命名子器官。若设置了非零截止时间，该值必须大于启用路由的有效首块超时。热更新还必须兼容运行中的心跳。

在 `GET /api/models` 的响应中，`eligible_models` 列出协议、模型类别、启用状态和视觉能力符合本地要求的模型，`applied_organs` 列出当前生效的绑定。凭据和外部服务是否可用还需单独验证。

- 模型级温度优先于器官配置，零也是有效值。`send_temperature=false` 可不发送该字段，`force_stream=true` 要求流式聊天。原生搜索走 Responses 协议。参见[提供商与模型管理](../15-model-management.md)。
- [KeyResolver](../../aureus/organs/api_keys.py) 读取进程环境、密钥库和兼容来源。密钥库存在却无法打开时应明确报错。QQ 在每次握手时解析所需凭据，修改凭据后，现有连接会保持到下次断开。日志和返回值只显示可公开的状态。
- [SafetyGateway](../../aureus/safety/gateway.py) 执行[权限检查](../../aureus/safety/permissions.py)，核对预算和[急停状态](../../aureus/safety/emergency_stop.py)。[OrganBus](../../aureus/organs/organ_bus.py) 调度模型并返回建议。路由切换见[熔断器](../../aureus/organs/model_breaker.py)，调用次数和估算用量见[计量](../../aureus/organs/llm_usage.py)。取消调用不增加普通失败带来的压力，已产生的用量照常记账。
- [EmbeddingProgress](../../aureus/core/embedding_progress.py) 按当前可用的向量空间和来源指纹计算覆盖率。切换模型后，旧版本的读取结果失效。排查召回问题时，另查候选数和其中可用于发送的数量。

## 后台任务与停止

[start_background](../../aureus/core/background_runtime.py) 装配后台调度器和读模型。退出时先停止调度器，再关闭它使用的只读连接池。

| 执行方式 | 负责模块 | 任务与结果处理 |
|---|---|---|
| 持久任务 | [JobQueue](../../aureus/background/jobs.py) · [BackgroundScheduler](../../aureus/background/scheduler.py) | `enqueue` 指定类别、优先级和载荷。用 `register_handler` 注册处理器，处理器须响应 `CancellationToken`。完成、失败、取消和续期均携带当前领取的 `Job`，租约已过期或提交的是旧尝试时，操作失败。`cancel(id)` 仅供管理端取消任务。 |
| 自动索引 | [IndexLifecycle 与 IndexSupervisor](../../aureus/heartbeat/background_tasks.py) · [索引批次](../../aureus/heartbeat/heartbeat_indexing.py) | 索引模块单独管理在途任务、冷却和取消，并向调用方传递错误。只允许重建同轮可重现的批次。更新外部梗词典前先核实 `ACTION_READ_WEB`。 |
| 前台思考 | [Heartbeat](../../aureus/heartbeat/main_loop.py) · [thought_slot.py](../../aureus/heartbeat/thought_slot.py) | `is_thinking` 包括已完成但尚未提取结果的任务。先判断能否开始，再传入未启动的协程。默认回调只唤醒心跳，提取结果时核对任务身份。进入维护状态后，接管方负责取消任务和处理结果。 |
| 只读快照 | [读模型](../../aureus/background/read_models.py) · [生产者](../../aureus/background/models/) | 读取接口返回 202 表示快照尚未就绪，200 表示已有结果。请求失败时单独报告错误。 |

维护和停机流程见[控制入口](../../aureus/heartbeat/heartbeat_controls.py)、[结果收取](../../aureus/heartbeat/heartbeat_outcomes.py)和[生命周期](../../aureus/heartbeat/heartbeat_lifecycle.py)。模型延迟返回时，先核对授权和对话窗口，丢弃已过期的草稿。

## 工作记忆与长期记忆

bot 在各会话间共享记忆和自身行为时间线。系统分别检查会话准入、原件读取、学习、展示和发送权限，并在提示词中要求模型保密。会话之间没有严格的记忆隔离，模型仍可能在其他会话中转述私密信息。详见[安全设计](../06-safety.md)。

### 从原件到工作区

- [ChatHistory](../../aureus/heartbeat/chat_history.py) 用 `project_many` 把收件原件和时间线记录投影到当前窗口。[FocusMemory](../../aureus/attention/focus_memory.py) 保存选入的材料，[WorkingMemory](../../aureus/attention/working_memory.py) 组织上下文与滚动摘要。重新使用前调用 `focus_original_current` 比对原件状态。
- [焦点归档](../../aureus/timeline/focus_archive.py)记录被压缩的分组。`working_memory_revision` 和 [FocusMemoryStore](../../aureus/timeline/focus_memory.py) 的归档键用于判定旧摘要能否恢复。[清理入口](../../aureus/heartbeat/memory_clear.py)区分选入原件、行动结果、跳过的近期历史和滚动摘要。
- [ActionReceipt](../../aureus/attention/action_memory.py) 记录可复用的行动结果。私有审计事件 `tool_called` 记录调用过程。要确认动作是否成功，检查[工具结果](../../aureus/heartbeat/tool_result_store.py)和相应回执。参见[历史投影回归](../../tests/heartbeat/test_tool_history_projection.py)。
- [MemoryTracker](../../aureus/heartbeat/recall.py) 增量更新检索索引。索引、摘要、原件和已完成的经历各有游标。追查某条信息为何被采用时，沿来源键找到原件，以原始观察时间为准。索引可能稍后才更新。

### 摘要与事实版本

| 阶段 | 源码与接口 | 一致性约束 |
|---|---|---|
| 选择窗口 | [PlatformSummarySource](../../aureus/heartbeat/memory_summary_source.py) · [InboxSummaryQueries](../../aureus/heartbeat/inbox_summary_queries.py) | 按来源和会话读取原件，补充相邻语境及可解析的引用。相邻内容只用于解释指代，事实依据仍须来自当前证据。`authored_text` 分离发送者的话与转发内容。 |
| 预留与恢复 | [summary_work](../../aureus/memory/summary_work.py) | `reserve_window` 比对扫描位置、冻结有序引用，`record_dispatch` 在发送时计次。检查点绑定输入版本。`settle_partial` 只提交通过验证的部分，`settle_work` 结算窗口。证据冲突持续存在时保留待处理范围。 |
| 提取与校验 | [SummaryIdentityContext](../../aureus/memory/summary_proposal.py) · [协议](../../aureus/memory/summary_protocol.py) · [候选](../../aureus/memory/summary_candidates.py) | `messages`、`previous_facts` 以表格形式发送。先检查整体输出，再解析局部编号。段落和关系必须有明确的事实支持。 |
| 合并和更正 | [去重](../../aureus/heartbeat/fact_deduplication.py) · [版本](../../aureus/memory/fact_versions.py) · [依赖](../../aureus/memory/fact_dependencies.py) | 核对独立证据、疑似重复项和争议项。按原始观察时间与同一来源内的顺序发布，防止后导入的旧记录覆盖较新的事实。更正后复查引用该事实的段落、关系和画像。 |
| 人物事实 | [个人工作](../../aureus/memory/person_work.py) · [发布](../../aureus/memory/fact_publication.py) · [支持记录](../../aureus/memory/fact_supports.py) | 采纳回复时绑定原件与版本。重放同一来源不增加独立支持。核查平台、发送者、事实归属和处理授权。 |
| 对话事件 | [分组规则](../../aureus/memory/conversation_episodes.py) · [事件工作](../../aureus/heartbeat/conversation_episodes.py) · [索引](../../aureus/memory/episode_search.py) | 每组只取同一会话内已核实的来源，最多 20 条、6,000 个字符。参与者不连续或间隔超过 24 小时就另起一组。事件、段落和关系命中先映射回可核实的事件再合并。 |

[记忆整理](../../aureus/heartbeat/memory_consolidation.py)和[摘要作业](../../aureus/heartbeat/summary_jobs.py)在空闲时运行。补处理历史数据需要单独确认。系统根据来源切换点和授权范围选择[历史窗口](../../aureus/heartbeat/history_windows.py)。调用 `/api/resources/memory/backfill/preview` 查看范围。[预览缓存](../../aureus/memory/history_plans.py)最多保留 32 项，每项有效期十分钟。

启动任务前重新核对选择和版本，运行时检查剩余额度、前台活动和权限。[工作列表](../../aureus/web/memory_work_api.py)先按权限筛选，再计数和分页。调用 `POST /api/resources/memory/work/{key}/resume` 时要提交当前版本。恢复任务不会重新授权已失效的原件。

### 召回与撤回

1. [RecallTopics](../../aureus/heartbeat/recall_topics.py) 提取当前发言、近期语境与参与者线索。[稀疏检索](../../aureus/memory/sparse.py)结合分词、人名、混合短语与有限的双字组合。[FTS5 位置索引](../../aureus/memory/token_index.py)对有效文本执行 Unicode 规范化和大小写折叠。用户查询按字面量处理。
2. [RecallConstraints](../../aureus/memory/recall_constraints.py) 按每条证据的时间与可验证主体筛选。人物检索要核对归属。检索器合并[关系图](../../aureus/memory/graph_recall.py)和[知识向量](../../aureus/memory/knowledge_vectors.py)等来源的候选，再计算[排名](../../aureus/memory/recall_ranking.py)。排查排名变化时分别检查衰减、强化和可选重排。
3. [ConversationMemorySearch](../../aureus/heartbeat/conversation_memory_search.py) 和 [ConversationRecall](../../aureus/heartbeat/conversation_recall.py) 跟踪本轮选中的记录。`MemoryHit.from_knowledge`、`requires_resource_recheck`、`recheck_resource_hits` 用于识别并复查依赖可变来源的内容。
4. [资源变化监听](../../aureus/memory/resource_changes.py)在草稿采用前核对选中版本。`MemoryIndex.watch_resource_hits` 与 `ResourceWatch.claim` 防止待发送内容在校验后失效。[资源维护](../../aureus/web/memory_removal_api.py)分别处理撤回、停用和永久移除，参见[草稿变更测试](../../tests/heartbeat/test_draft_resource_changes.py)。

[记忆流](../../aureus/memory/flow.py)合并导入事件和本地人物事件。`key_only` 选择建立画像、手工修订、合并、关系冻结、删除与恢复等关键事件。先按会话、时间和类型的组合条件筛选，再计数和分页。本地人物事件可能没有会话。浏览事件不会触发后台工作。

## 人物与学习

[AccountLink](../../aureus/people/account_link.py) 通过 `issue`、`receive`、`confirm` 核验账号关联。`PeopleDirectory.sync_user` 在身份编辑事务中同步用户账号。[设置接口](../../aureus/web/settings_api.py)的 `owner_grants` 列出授权来源，包括手工配置、已验证的账号、内部绑定和未生效的历史记录。编辑时用 `expected_accounts` 检测列表是否已变化，用 `revoke_accounts` 指明要撤销的账号。内部绑定受保护，旧资料中的同名记录没有授权效力。参见[账号测试](../../tests/web/test_owner_grants.py)。

`accounts_of(person_id, connection=…)` 可与事实读取共用快照。[ProfileRefresh](../../aureus/heartbeat/profile_refresh.py) 比对人物、事实 ID 与文本版本，发布前再检查一次。已有手写画像时，系统先生成草稿，用户可忽略或回退。[检索](../../aureus/people/profile_recall.py)识别同名歧义，[社交记录](../../aureus/people/social_ledger.py)使用核实过的发言身份。[AffinityBook](../../aureus/people/affinity.py) 的亲近度取值为 0–100，事件强度和置信度为 0–1。

[SessionSettings](../../aureus/web/session_settings_api.py) 保存各会话的学习开关。实际学习还需通过上层准入检查。`expected` 或 `expected_content` 用于检测并发修改。[学习调度](../../aureus/heartbeat/heartbeat_learning.py)和[抽取](../../aureus/heartbeat/language_runner.py)按来源区分原件键，即使数字 ID 相同，收件记录和时间线记录也要分开处理。只有合格样本才计入阈值，抽取和保存时还会复核。

| 资源 | 入口 | 复用前的核查 |
|---|---|---|
| 表达 | [匹配](../../aureus/memory/language_matching.py) · [排序](../../aureus/memory/expression_ranking.py) · [引用](../../aureus/heartbeat/expression_recall.py) | 对规范化语境分组，保留实际选中项和来源版本。 |
| 黑话 | [在线证据](../../aureus/memory/language_online.py) · [工作台](../../aureus/memory/jargon_workbench.py) | `jargon_inference_current` 检查推断前后的有效支持。`support_count` 与历史累计数分开。列表筛选和导出使用相同的生效条件。 |
| 表情 | [目录](../../aureus/memory/emoji_store.py) · [图片缓存](../../aureus/heartbeat/emoji_image_cache.py) · [缩略图](../../aureus/memory/emoji_thumbnails.py) | 工作台通过 `EmojiCatalogStore.workbench_entry` 在同一只读快照里核对编号和移除状态。识别表情含义后，还要单独登记才能加入发送库。清理缩略图会保留原图。 |
| 梗词典 | [本地目录](../../aureus/memory/meme_catalog.py) · [聊天工具](../../aureus/heartbeat/chat_plugins.py) · [单轮查询](../../aureus/heartbeat/meme_lookup.py) | 先检查插件是否可用，再查本轮有无查询记录、是否命中词条。参见[行为手册](behavior.md)。 |

## 实时聊天图片

[VisionConfig](../../aureus/common/config_vision.py) 定义图片输入与后台识别选项。参见[参数表](config.md#vision)。

每次回复任务使用一份 [VisionInventory](../../aureus/heartbeat/vision_selection.py)。`collect_vision_inventory` 为同一会话、账号和可见范围内的来信及部分历史创建快照。纯文字消息也可能带有结构化图片引用，选图时要保留这些行。系统按平台消息 ID 解析一层引用，忽略用户在正文中手写的附件标签。

1. `rank_vision_slots` 依次考虑指定附件、整条引用、已验证的回复目标和近期图片。`prepare_vision_selection` 先检查可见性，按原始摘要精确去重，再分配清晰度，最终还原对话顺序和原附件下标。规划器提交位置为空集合时，本次没有送图。值为 `None` 时，图片选择不受这项限制。
2. [prepare_vision_variant](../../aureus/heartbeat/vision_image.py) 对普通高清图片核对原始字节阈值，表情最长边上限 256 像素，缩略图上限 128 像素。动图取样多帧。图像变换在心跳循环外执行，任务结束后释放临时数据。
3. [PromptRuns](../../aureus/common/prompt_text.py) 和 [render_dialogue_media](../../aureus/heartbeat/dialogue_format.py) 按图片在消息中的完整位置范围建立绑定。`MediaSlotSpan` 标定附件，`MediaSpan` 记录描述证据，裁剪后只保留完整范围。
4. [bind_vision](../../aureus/heartbeat/inline_vision.py) 同步 `vision_images` 与 `vision_layout`。[PlannerBudget](../../aureus/heartbeat/planner_budget.py) 按实际像素和文本估算请求用量。超限时先降低低优先级图片的清晰度，必要时移除图片，再更新别名、序号与描述。
5. [MediaAttempt](../../aureus/heartbeat/media_attempt.py) 负责发送前的最后一次校验。[模型适配器](../../aureus/organs/llm_organ.py)完成编码和准入检查后，在发出请求前执行 `MediaUpdate.verify_dispatch`，复查每个保留的副本。若原件已撤回、内容有变或授权已失效，立即中止。纯文本请求应同时清空布局和图片。

修改选图逻辑后，运行[图片选择](../../tests/heartbeat/test_vision_selection.py)、[变体与阈值](../../tests/heartbeat/test_vision_image.py)和[最终模型输入](../../tests/organs/test_vision_messages.py)测试。

## 图片记忆

[ImageMemorySource](../../aureus/heartbeat/image_memory_source.py) 将收件附件、转发层或已确认发送的片段绑定到原件版本。[image_positions](../../aureus/heartbeat/image_positions.py) 保留每一层的归属。同一张图每次出现都有独立的来源、讲述者、时间和权限。原件缓存过期后，出现记录仍可能有效，原文件则无法读取。

| 环节 | 实现 | 核验要求 |
|---|---|---|
| 记录与授权 | [出现记录](../../aureus/memory/image_occurrences.py) · [装配](../../aureus/core/image_memory.py) | `record_occurrence` 使用完整路由、记录和位置。迁移 0041 记录切换点，历史记录需另行处理。`revoke_grant` 和 `activate_policy` 分别更新授权版本。重新启用后，旧任务仍然失效。 |
| 领取任务 | [image_work](../../aureus/memory/image_work.py) · [心跳处理](../../aureus/heartbeat/image_memory_work.py) | `peek` 只读，`claim` 一次最多四个位置，租约 120 秒。每次调度由 `charge` 计次，写入时重验租约、授权和原件。原先限定本地的任务不可自动转成付费调用。 |
| 说明与证据 | [图片说明](../../aureus/heartbeat/inbox_captions.py) · [观察](../../aureus/memory/image_observations.py) · [人工证据](../../aureus/memory/summary_protocol.py) | `observe_caption` 绑定说明来源和版本。`verified_image_positions` 核查作者、原始顺序、引用与位置。模型描述只用于定位，人物事实须另有证据支持。 |
| 关联和更正 | [image_links](../../aureus/memory/image_links.py) · [关联变化](../../aureus/memory/image_link_changes.py) | `publish_links`、`reconcile_links` 支持先收到证词或先记录图片。更正后，旧版本和依赖它的关联失效，独立证词继续保留。 |
| 向量匹配 | [InboxImageIndex](../../aureus/heartbeat/inbox_images.py) · [迁移 0042](../../migrations/versions/0042_image_vector_meta.py) | `inbox_image_vector_meta` 校验原始摘要、位置、真实路由、协议、预处理、模态、归一化与维度。只用元数据完整的向量建立新关联。 |
| 自动回忆 | [ImageRecall](../../aureus/heartbeat/image_recall.py) · [search_images](../../aureus/memory/image_search.py) | 排除本轮全部输入后，读线程按相同摘要、视觉相似度和文本关联查找历史图片。`current_hit` 复核保留的证据、权限和向量。取回或发送原件还要单独检查权限和文件可用性。 |
| 主动查询 | [ImageHandles](../../aureus/heartbeat/image_tool_handles.py) · [ImageMemoryTool](../../aureus/heartbeat/image_memory_tool.py) | `query_image_memory` 支持 `by_message`、`by_text`、`by_memory`。`m` 指向本轮，`h` 指向已展示历史，`t` 要求同一查询预算里的可见结果。附件、片段和转发路径要与句柄匹配。 |
| 传入模型 | [图片材料](../../aureus/heartbeat/image_material.py) · [实际提交](../../aureus/heartbeat/recall_dispatch.py) | 保留完整标签和对应来源，只统计提交给模型的内容。回复器沿用主规划器最后一次提交中仍然有效的材料。 |

[管理接口](../../aureus/web/image_memory_api.py)共用前缀 `/api/resources/image-memory`。[ImageSession](../../aureus/web/image_memory_access.py) 将句柄绑定到操作人和用途，[ImageCatalog](../../aureus/web/image_memory_catalog.py) 先按权限筛选，再分组、计数和分页。

- 用 `items` 和 `items/{ref}` 查列表及详情。`observations` 记录新增或更正。修改选中内容时先调用 `changes/preview`，再向 `changes/apply` 提交原选择、版本和预览数量。永久移除还需明确确认。[ImageMaintenance](../../aureus/memory/image_maintenance.py) 在写事务里检查关联两端。
- 用 `work` 查看进度，用 `work/{key}/resume` 恢复任务。通过 `history/preview`、`history/start`、`history/{key}/{action}` 预览、启动和管理[历史处理](../../aureus/heartbeat/image_history.py)任务。第一级只做本地重建，第二级可补齐兼容向量，第三级还允许识图并更新受影响的摘要。确认前核对未能估算的费用、各阶段上限和模型指纹。图片任务与文字任务必须分别确认。
- 复核权限失败时隐藏相应记录，404 可代表无权访问。409 表示预览失效或版本冲突，422 表示请求不合法，503 表示依赖服务不可用。参见[契约](../../aureus/web/image_memory_contracts.py)和[权限回归](../../tests/web/test_image_memory_api.py)。
- [导入](../../aureus/memory/image_imports.py)按安装来源区分归属，先映射旧编号、报告者和版本，再发布可核实的关联。[向量复用](../../aureus/memory/bundle_image_vectors.py)只接受完整兼容的路由和绑定。卸载时撤销该次安装的有效引用。重新安装后，原有的更正、停用和排除决定继续生效。

## 插件运行与授权

[后端宿主](../../aureus/plugins/host.py)根据[清单](../../aureus/common/plugin_manifest.py)区分来源、版本和能力，`PluginBackendHost.state_change()` 串行处理确认、开关和激活。包升级后重新检查摘要。处理延迟回调、失败和重启时，要核对原调用者，防止旧任务把结果交给同 ID 的新实例。

- [PluginPermissions](../../aureus/common/plugin_scope.py) 解析 `storage`、`schedule`、`model`、`meme-catalog` 与指定主机的 HTTP 权限。插件经 [SDK](../../aureus/plugins/sdk.py) 请求能力，宿主在调用时再核验。运行方式见[本地与子进程适配器](../../aureus/plugins/runtime.py)。只安装来源可信、后端程序经过核查的插件。
- [描述文件](../../aureus/common/plugin_description.py)、[激活服务](../../aureus/web/plugin_ui.py)与[前端渲染](frontend.md#插件与宿主)分别核验字段、当前包和可展示内容。`compatible` 表示程序版本是否兼容，`ui_compatible` 和 `ui_error` 分别报告界面兼容性和错误。开发示例见[插件界面指南](plugin-ui.md)。
- `GET /api/plugins` 返回[插件说明](plugin-ui.md#插件说明)、`readme`、`readme_error` 和 `backend_state`。后端状态只采信同一插件 ID、来源和整包摘要对应的宿主记录。`none` 表示包没有后端，`unknown` 表示无法核实当前后端状态。界面能否打开、用户是否启用和后端是否运行分别判断。
- `GET /api/plugins/{plugin_id}/readme-image` 要求控制台登录。使用清单中的来源和包摘要读取单张图片，取自计算摘要时的同一份数据。包变更时重新读取清单。此接口不转发外部请求，也不启动插件。
- [技能目录](../../aureus/skills/__init__.py)的 `read_catalog` 扫描 `SKILL.md`，返回 `entries` 与逐项 `diagnostics`。技能说明与可执行插件的权限和注册过程相互独立。

### SnowLuma

Core 管理 [SnowLuma](../../aureus/core/snowluma.py) 进程。控制台把适配器列在「插件 → 已安装」，开关和本机控制台链接仍由宿主提供。[会话路由](../../aureus/web/session_api.py)处理 `GET /api/snowluma` 与 `PUT /api/snowluma`，开关保存在数据目录下的 `snowluma.enabled`。`SnowLumaStatus` 返回启用状态、运行状态、链接、提示及是否需要重启，响应中不含连接凭据。

1. Aureus 发行包不附带 SnowLuma。请单独安装来源可信的 SnowLuma 2.1.1 Windows x64 版本，放到程序旁的 `SnowLuma/` 目录，或用 `AUREUS_SNOWLUMA_DIR` 指定绝对路径。扫码和登录在 SnowLuma 控制台完成。
2. [read_binding](../../aureus/core/snowluma_config.py) 保留手工 QQ 配置。自动连接要求账号唯一，且本机最多有一条符合条件的正向 WebSocket 连接，角色为 `Universal`，消息格式为数组。首次登录生成账号配置后，按提示重启。有多个账号或多条匹配连接时需手动选择。
3. 托管启动时，只有在 SnowLuma 已停止且缺少本机连接的情况下，Aureus 才会备份配置文件的原始字节，添加一条回环连接。保存前会再次核对停机状态、原文件和备份。备份可能含凭据，禁止上传。普通读取和重连不会改写文件。
4. [Windows 监听检查](../../aureus/core/snowluma_windows.py)核对端口归属。每次托管握手都会复核子进程与连接绑定，再由 [OneBotTransport](../../aureus/channels/onebot_transport.py) 验证登录账号。退出时，Aureus 只停止本次托管的进程。真实账号登录、重连和消息收发仍需实机验收。

## Web 接口与数据迁移

| 入口 | 调用注意事项 |
|---|---|
| [会话](../../aureus/web/session_api.py) · [聊天](../../aureus/web/chat_api.py) | 登录、登出、状态、账号绑定和控制命令共用会话边界。`history_message_key` 统一历史与实时消息标识。 |
| [收件箱](../../aureus/web/inbox_api.py) · [媒体](../../aureus/web/media_resource_api.py) | `InboxHistorySources`、`InboxLiveCallbacks`、`InboxMediaServices` 分离历史、实时状态与附件读取。媒体接口需区分目录、原件、缩略图和可用状态。 |
| [人物](../../aureus/web/people_api.py) · [资源](../../aureus/web/resource_api.py) | 资料概要可能涉及多个平台。平台名为空时保留空值，禁止默认填入 QQ。分别复核资料和来源的访问权限。 |
| [学习工作台](../../aureus/web/learning_workbench_api.py) · [图谱契约](../../aureus/web/memory_graph_contracts.py) | 记录列表按有效权限筛选。读图谱授权、分页和详情时核对 `X-Aureus-Graph-Revision`，版本变化后放弃旧快照。 |
| [时间线](../../aureus/web/timeline_api.py) · [总览](../../aureus/web/overview_api.py) · [实时轮次](../../aureus/web/live_round_api.py) | 使用完整会话键过滤。`LiveRoundResponse.active` 与可空的 `round` 分别表达运行状态与可见详情。 |
| [规划器检查](../../aureus/web/pseudo_cli_api.py) · [请求记录](../../aureus/heartbeat/pseudo_cli_context.py) | `GET /api/monitor/pseudo-cli?include_memory=false` 省略额外工作记忆。只保留最后一次主规划器尝试的输入。`request_images` 中的引用仅限获授权后在有效期内读取，禁止缓存。 |

在[数据管理](../../aureus/web/data_management_api.py)中，通过 `/api/data-management/exports` 创建和列出 ZIP，按导出 ID 下载。每次下载续期 24 小时。勾选插件时，导出包只写入排序后的 `installed_plugins` ID 列表。恢复插件文件需使用包含这些文件的历史包或命令行备份。

导入时，先向 `/api/data-management/inspect` 提交 ZIP，再向 `/api/data-management/import` 提交返回的 ID、选中的分组、确认信息和密码。[queue_import](../../aureus/core/data_management.py) 记录待导入任务，Core 在下次启动并取得锁后执行。

[可移植数据模块](../../aureus/core/portability.py)分别核验暂存库、目标库和备份版本。导出时按数据库副本中的摘要清单核对媒体。恢复数据库后清除导入会话。若回滚失败，请保留恢复标记与移出的文件，参照[恢复用例](../../tests/core/test_import_recovery.py)排查原因后再决定是否重试。

[记忆传输](../../aureus/web/memory_transfer_api.py)另有 JSONL 和资料包 ZIP 接口。导出前要预览所选内容，旧的 GET 导出接口返回 409。导入单项记忆资料时请使用专用接口，整机备份格式与它不同。

## 性能与实验

- `LiveEventHub.publish` 通过 `/ws?events=1` 发送简短通知，提醒客户端刷新相应查询。`timeline`、`inbox`、`chat`、`round`、`viewport`、`resources`、`console` 与 `resync` 的处理见[控制台实时通知](frontend.md#实时通知)。客户端收到通知后读取数据仍需授权。
- [负载脚本](../../scripts/bench_web_load.py)默认独立装配。`--wiring runtime` 使用更接近 Core 的写队列和读连接池。用 `DatabaseWriteQueue.pending_snapshot` 查看积压数与最长等待时间。`WriteTiming.queued` 表示使用队列，即便实际等待为零。
- [写入竞争](../../scripts/bench_write_contention.py)和[采样](../../scripts/bench_write_trace.py)区分等待、获取连接、事务开始、事务内容、提交或回滚与关闭。`gate_held_seconds` 是持锁区间，`caller_seconds` 包括结果就绪前的等待，`writer_cpu_ms` 是对应写线程的 CPU 时间。若 CPU 用时很少但请求仍慢，逐段比对排队、锁等待和事务时长。
- 做[长跑复核](../../scripts/check_soak.py)时，用 `sampling_complete` 确认采样是否结束，再看 `write_performance_passed` 和失败窗口。严格模式使用 `--strict`。持续运行中可能出现短时回放未覆盖的写入峰值。[发布检查](../../scripts/release_gate.py)另验进程就绪、数据库版本和重启次数。
- [实验登记表](../../aureus/lab/registry.py)目前包含能量和校准两类实验，使用可控时钟、模拟器官和合成样本。单元测试、接口回放和界面截图用于检查程序实现。[E1–E7](../08-roadmap.md) 的对照、消融和效果评估尚未完成。
