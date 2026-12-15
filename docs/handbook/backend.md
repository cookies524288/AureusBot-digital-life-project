# 后端开发手册

[总目录](README.md) · [运行与扩展](#运行与扩展) · [状态与原件](#状态与原件) · [网页与观测](#网页与观测) · [行为与活动](behavior.md) · [运行参数](config.md) · [HTTP 接口](http.md)

## 运行与扩展

| 机制 | 怎么用 | 声明与实现 |
|---|---|---|
| 核心装配 `core` | `open_core(paths, *, fake_organs=…, clock=…)` 管理核心资源的共同生命周期，返回 `Core`。从它取得 `heartbeat`、`gateway`、`timeline`、`people` 等已装配实例；可选服务由对应开关决定。 | [核心与依赖](../../aureus/core/runtime.py) |
| 数据位置与时钟 `common` | `resolve_home(explicit, environ)` 确定数据根，`AureusPaths` 派生各文件路径。时间依赖传 `Clock`，测试用 `ManualClock.advance` 推进；预算归日使用 `BudgetCalendar`。 | [路径](../../aureus/common/paths.py) · [时钟](../../aureus/common/clock.py) · [预算日历](../../aureus/common/budget_calendar.py) |
| 运行配置 | `validate_runtime_config(raw, source)` 校验原始映射并返回运行配置；`load_settings(paths)` 汇合路径和运行配置。新字段在所属配置模型声明，`meta_field` 提供中文标题、提示、分组、依赖和生效方式。 | [配置入口](../../aureus/common/config.py) · [字段元数据](../../aureus/common/config_meta.py) · [完整字段表](config.md) |
| 数据库与升级 | 库的所有者用 `SqliteStoreBase.read_connection`、`write_tx`、`run_queued_write` 管理读写；共用写队列按 `WritePriority` 调度。结构升级走 `prepare_database(paths, clock, …)` 和迁移文件。 | [数据库基类](../../aureus/common/sqlite_store.py) · [写队列](../../aureus/common/write_queue.py) · [迁移入口](../../aureus/core/migrations.py) · [版本目录](../../migrations/) |
| 后台任务 `background` | `JobQueue.enqueue` 创建带 `kind`、优先级和载荷的持久任务。处理器用 `BackgroundScheduler.register_handler(kind, handler)` 注册，耗时操作通过 `CancellationToken` 响应取消。 | [队列与状态](../../aureus/background/jobs.py) · [调度器](../../aureus/background/scheduler.py) |
| 心跳自动索引 | 不是持久队列任务。`IndexLifecycle` 负责单轮在途任务、冷却、取消与错误交接；配置和通道只通知生命周期对象。`IndexSupervisor` 只重试同轮可重建的批次。 | [生命周期与重试](../../aureus/heartbeat/background_tasks.py) · [构建策略](../../aureus/heartbeat/heartbeat_indexing.py) |
| 心跳思考槽 | `Heartbeat.is_thinking` 包括已完成、尚未收集的任务。业务先检查资格，再把未启动的协程交给 `thought_slot.start`；冲突会关闭新协程并报错。默认完成回调只唤醒心跳；语言学习用 `on_done` 替代默认回调，先结算样本再唤醒一次。索引、语言维护、独立判断不占这个槽。 | [思考槽](../../aureus/heartbeat/thought_slot.py) · [语言学习](../../aureus/heartbeat/heartbeat_learning.py) |
| 任务更新、取消与收集 | 槽按任务对象而非名称或快照身份核对。`set_lobby_continuation` 和 `mark_inbox_discarded` 在最新快照上更新，首个丢弃原因生效。`thought_slot.cancel` 只请求取消当前槽内的任务；`thought_slot.take_finished` 取出已完成的匹配任务，先释放槽再交原处理器分派。 | [思考槽](../../aureus/heartbeat/thought_slot.py) · [结果处理](../../aureus/heartbeat/heartbeat_outcomes.py) |
| 维护移交与关机 | `transfer_to_maintenance` 接管任务后，驻留回复仍按原丢弃原因记录一次中断。`cancel_maintenance_task` 不重复取消；`take_maintenance_task` 只回收已完成的同一任务。关机宽限和取消清理各最多等待一次，中途移交不重置时限，迟完成由回调收回。 | [心跳控制与维护](../../aureus/heartbeat/heartbeat_controls.py) · [生命周期](../../aureus/heartbeat/heartbeat_lifecycle.py) |
| 人物概览 | `PeopleDirectory.overview` 管理读快照，在同一连接上批量读取账号关联、历史、画像和好感；常规分页不截断额外指定人物与机器人。 | [目录](../../aureus/people/directory.py) · [概览查询](../../aureus/people/overview_queries.py) · [人物类型](../../aureus/people/person.py) |
| 读模型 | 读模型将昂贵查询的结果缓存成快照。实现 `ReadModel.source_revision` 与 `build`，通过 `ReadModelRegistry.register`、`mark_dirty`、`get_snapshot` 接入现有刷新链。 | [接口与注册表](../../aureus/background/read_models.py) · [在用的模型](../../aureus/background/models/) |
| 模型器官 `organs` | 用 `OrganRequest` 提供 `organ_id`、`prompt`、`purpose` 等，`OrganResponse` 返回建议、调用记录、工具调用或向量。新适配器实现 `Organ.process` 并注册到 `OrganBus`，业务入口经 `SafetyGateway.call`，重排序经 `rerank`。LiteLLM 延迟初始化时从随包资源校验并预加载 tiktoken 词表，词表缓存只在私有临时目录中可见；提示 token 计数仍通过 `count_prompt_tokens`。 | [请求响应、工具与用途类型](../../aureus/organs/interface.py) · [器官总线](../../aureus/organs/organ_bus.py) · [离线词表加载](../../aureus/organs/_offline_encoding.py) · [传输与计数](../../aureus/organs/http_transport.py) · [安全网关](../../aureus/safety/gateway.py) |
| 模型路由与提示 | `ModelsConfig.routes_for` 将器官映射到模型与服务商；`LLMOrgan` 按 `max_retry` 追加重试，`ModelCircuitBreaker.attempt` 按整组结果计数，冷却后只探测一次。`PromptStore.snapshot/write` 读写模板；`organ_tasks` 提供器官分工。 | [模型配置](../../aureus/organs/model_config.py) · [重试与熔断](../15-model-management.md) · [熔断](../../aureus/organs/model_breaker.py) · [提示库](../../aureus/organs/prompts.py) · [器官拓扑](../../aureus/organs/topology.py) |
| 预算、权限与急停 `safety` | `PermissionChecker.check` 决定操作是否获准，`Ledger` 归集调用量和花费，`EmergencyStop.status/engage/release` 管理急停。耗用模型的功能从上面的网关取得结果及失败信息。 | [权限](../../aureus/safety/permissions.py) · [账本](../../aureus/safety/ledger.py) · [急停](../../aureus/safety/emergency_stop.py) |
| 通道 `channels` 与外部来源 `actions` | 终端、网页、QQ 各自适配到心跳。QQ 合并转发按节点顺序解析原作者和文字，只有资源号时通过 `get_forward_msg` 展开；节点图片沿用会话附件和视觉读取。QQ 协议编解码在 `onebot`，调平台动作走 `OneBotTransport`，访问空间走 `QzoneChannel.call(action, params)`。网页探索沿用 `SearchProvider.search` 和 `WebReader.read(url)`，由心跳核实结果。 | [终端](../../aureus/channels/terminal.py) · [网页](../../aureus/channels/web.py) · [QQ 与权限](../../aureus/channels/qq.py) · [协议](../../aureus/channels/onebot.py) · [空间](../../aureus/channels/qzone.py) · [搜索](../../aureus/actions/search.py) · [网页读取](../../aureus/actions/web.py) |
| 后端插件 `plugins`、`builtin_plugins` | `PluginManifest` 声明 `id`、`api_version`、前后端入口和权限。插件经 `PluginContext` 使用 `storage`、`schedule`、`http`、`model` 等能力；权限列表由 `PluginPermissions.parse` 解释，启停交给 `PluginBackendHost`。 | [清单](../../aureus/common/plugin_manifest.py) · [权限](../../aureus/common/plugin_scope.py) · [插件 SDK](../../aureus/plugins/sdk.py) · [宿主](../../aureus/plugins/host.py) · [内置样例](../../aureus/builtin_plugins/) · [前端扩展](frontend.md) |
| 本地技能 `skills` | `read_catalog(paths)` 扫描技能说明书，返回 `SkillCatalog.entries` 和逐条 `diagnostics`。条目从 `SKILL.md` 读取 `name`、`description`，与可运行插件分别登记。 | [目录契约](../../aureus/skills/__init__.py) · [后续技能规划](../08-roadmap.md) |
| 命令行、宿主与维护工具 | `cli` 注册用户可调用的命令，`host` 对外提供网页并托管 worker。导出导入用 `export_data/import_data`；迁移工具和资源转换器在 `tools`。开发时用 `uv run aureus --help` 查命令。 | [CLI](../../aureus/cli/main.py) · [宿主应用](../../aureus/host/app.py) · [监督器](../../aureus/host/supervisor.py) · [可移植数据接口](../../aureus/core/portability.py) · [迁移工具](../../aureus/tools/migrate/) |

## 状态与原件

焦点窗口由 `WorkingMemory` 调用 `ChatHistory.project_many`。它在核心循环筛选会话权限，经时间线读线程调用 `InboxQueries.find_platform_messages`，按完整会话键和消息号批读原件，返回后复核权限并按输入顺序投影。[投影](../../aureus/heartbeat/chat_history.py) · [收件箱查询](../../aureus/heartbeat/inbox_queries.py)

| 机制 | 谁负责读写，如何复用 | 源码 |
|---|---|---|
| 身份与人设 `identity` | `IdentityService.load_identity` 获取 `Identity.facts/user/persona`。通过 `IdentityEditor.apply(IdentityEdit)` 更新，`IdentityHistory` 保留版本；身份事实与不变人格只由用户修改。 | [模型与分层](../../aureus/identity/models.py) · [编辑入口](../../aureus/identity/editor.py) · [历史](../../aureus/identity/history.py) |
| 时间线 `timeline` | `TimelineDatabase.async_append(event_type, content, actor_type, …)` 追加经历，`async_query(TimelineQuery(…))` 按游标、时间和事件筛选。`ActorType` 为 `me/user/person/system`，`VisibilityScope` 为 `private/user_only/group/public`。 | [写入和查询](../../aureus/timeline/database.py) · [枚举和筛选字段](../../aureus/timeline/models.py) · [事件表](events.md) |
| 精选记忆原件复验 | `await timeline.async_read(timeline.get_many, ids)` 批量读取时间线记录，`ChatHistory.project_many` 复验送达原件。`FocusMemory` 通过 `InboxFocusSource.global_history_revision()` 核对滚动摘要：原件撤回或清理后，跨会话旧摘要不再显示或进入下一轮；缺版本的旧摘要仅在无原件库或无排除记录时可用。压缩返回时版本变化则不归档。历史记录、活动和夜间沉淀保留。 | [批量读](../../aureus/timeline/database.py) · [原件复验](../../aureus/heartbeat/chat_history.py) · [精选记忆](../../aureus/attention/focus_memory.py) |
| 平台聊天原件 | `InboxStore.add` 接收消息，`add_delivered` 保存已送达消息。`ConversationKey` 使用平台、自身账号、会话种类、目标和临时群范围标识对话；列表、分页和上下文沿用收件箱查询。 | [写入、撤回与去重](../../aureus/heartbeat/inbox_store.py) · [会话键与查询](../../aureus/heartbeat/inbox_queries.py) · [D360](../10-decisions.md) |
| 记忆检索 `memory` | `MemoryIndex.search(keywords, exclude_ids, limit, *, person_key=…, since=…, …)` 返回 `MemoryHit`。段落、情景记忆和事实按同一曲线衰减，低权重仅在召回时后置。规划器实际收到记忆时由 `reinforce_recall` 登记来源，再次想起会重置衰减起点并延长半衰期。 | [检索入口](../../aureus/memory/index.py) · [半衰期公式](../../aureus/memory/consolidation.py) · [摘要与检索边界](../../aureus/memory/index_summary.py) |
| 长期整理、图谱和维护 | 长期记忆以段落、情景记忆和事实供查询，主动联系回执留在时间线。`save_summary` 关联窗口与证据；`read_graph` 根据 `GraphAccess` 生成图。对现有记忆的维护经生命周期预览、应用与历史入口，记忆包可先 `preview_bundle` 再 `install_bundle`。 | [摘要](../../aureus/memory/summary_store.py) · [图谱](../../aureus/memory/graph.py) · [生命周期](../../aureus/memory/lifecycle.py) · [记忆包](../../aureus/memory/bundles.py) |
| 表达、黑话与表情 | `LanguageStore.observe_learning_samples` 接入有来源的学习样本；`ExpressionVectorIndex` 管理表达向量。表情目录的可发送状态由 `allows_send/read_sendable` 核验；梗词读取有独立目录。 | [语言库](../../aureus/memory/language.py) · [表达索引](../../aureus/memory/expression_index.py) · [表情](../../aureus/memory/emoji_store.py) · [梗词](../../aureus/memory/meme_catalog.py) |
| 人际 `people` | `PeopleDirectory` 将平台账号映射到人物；`AccountLink.issue/receive/confirm` 核实跨账号关联。`AffinityBook.current/record_judgment` 读取或更新 0–100 的好感，事件强度、把握度使用 0–1。 | [联系人](../../aureus/people/directory.py) · [账号关联](../../aureus/people/account_link.py) · [好感及原因标签](../../aureus/people/affinity.py) · [画像版本](../../aureus/people/profile_refresh.py) |
| 日程、兴趣与日记 | `agenda` 分管日程、兴趣、未完之事和发现。完成的活动可以产生有效活动凭据；每日文件由 `DiaryBook.write` 创建，写入时机与时间线事件由调用方决定。 | [日程](../../aureus/agenda/store.py) · [未完之事](../../aureus/agenda/open_loops.py) · [兴趣](../../aureus/agenda/interests.py) · [日记](../../aureus/memory/diary.py) · [活动的完成判据](behavior.md) |
| 心跳、注意力与情绪 | `heartbeat` 调度，`attention` 分配上下文；`body` 计算身体读数，`feedback` 记录预期与结果，`hormones` 和 `mood` 分别调节短期情绪与较慢的心情。各自的开关、工具和接话路径查行为分册。 | [行为与活动](behavior.md) · [身体信号](../04-body-signals.md) |

## 网页与观测

- **分窗调度定位**：[压测脚本](../../scripts/bench_web_load.py) 原始 JSONL 中，`peak_requests[端点]` 的 `start_ms`、`end_ms` 是该窗完成的最慢请求起止，跨窗不截断。`loop_delay` 记录每 100ms 安排的回调实际采样次数 `count`、最大迟到 `max_ms` 及对应的预计与实际触发时间 `due_ms`、`observed_ms`。均相对本次负载开始，未采到时次数为零、时间为 `null`。回调迟到后不补采，不能用次数推算停顿时长。

- **分窗报告复核**：[check_soak](../../scripts/check_soak.py) 逐行检查已有 JSONL，命令见[开发守则](../11-dev-guide.md)。`sampling_complete` 只表示采样完整；`endpoints` 分别给出各接口最差窗口的 P95、P99 和单次最长耗时 `max_ms`。`max_window` 是首次出现该最大值的窗号，不一定是分位数最高的窗口。顶层 `over_limit_windows` 同窗去重，`writes` 中按操作分别计窗。旧报告无最长持有样本时 `max_held_sample` 为 `null`，不从其他窗口补齐。

- **写事务耗时（D387）**：[写入观察器](../../aureus/common/sqlite.py) 的 `WriteTiming` 用 `queued` 标识是否经过专用队列，即使等候为零。`WritePhases` 按连接、BEGIN、事务体、事务退出（提交或回滚）、关闭分段。[压测报告](../../scripts/bench_web_load.py) 的 `writes[操作名].max_held_sample` 只描述该窗最长持有的一次写入；`phases_ms` 缺失阶段为 `null`，不等于耗时为零。普通写入的持有覆盖全部阶段，队列写入只计成功 BEGIN 后到事务退出。`queue_wait_ms` 和 `gate_wait_ms` 是该次排队和门闩等待，均不计入持有。`max_wait_ms` 是全窗最长门闩等待，可能来自另一次写入，不能与最长持有直接相加。

总览慢请求中，`planner_ms` 包含 `planner_unread_ms`。后者覆盖未读目录查询与数量汇总，含调度等待。跨线程调用超时时，仍在执行的阶段计至网页请求结束。[请求计时](../../aureus/web/request_timing.py) · [规划器快照](../../aureus/heartbeat/heartbeat_navigation.py)

- **HTTP**：`create_app_from_context(WebAppContext)` 装配路由；`WebCoreDeps`、`WebStoreDeps`、`WebServiceDeps` 和 `WebFeatureFlags` 明确区分核心对象、数据、服务和开关。跨事件循环执行核心操作走 `CoreBridge.call/run`。离线导出接口时使用 `build_schema_app`。[装配](../../aureus/web/server.py) · [上下文](../../aureus/web/app_context.py) · [跨线程桥](../../aureus/web/core_bridge.py) · [HTTP 目录](http.md)
- **实时通知**：心跳用 `LiveEventHub.publish(LiveEvent(...))` 推送最小标识。主题有 `inbox`、`chat`、`timeline`、`round`、`viewport`、`resources`、`console`、`resync`、`ping`。网页从同源 `/ws` 接收 `type: event`、`topic`、`data`；断线补拉和权限检查仍走原读接口。网页发言携带 `text`，可用 `request_id` 对应入队确认。[主题与发布](../../aureus/heartbeat/live.py) · [连接与消息帧](../../aureus/web/chat_socket.py) · [前端订阅](../../frontend/aureus-console/src/lib/console-live.ts)
- **观察台 `monitor`**：主控制台 `/monitor` 消费观察 API；`MonitorReader` 另外提供只读的采样、时间线、用量和身份版本查询。扩展读数时核实无采样和关闭机制两种状态。[观察 API](../../aureus/web/monitor_api.py) · [只读查询](../../aureus/monitor/reader.py) · [控制台页面](frontend.md)
- **实验台 `lab`**：`EXPERIMENTS` 是 CLI 可运行实验的登记表；`run_experiment` 输出指标与图表。用假器官与项目时钟验证机制，不依赖真实模型或私人聊天记录。[实验注册](../../aureus/lab/registry.py) · [执行与结果](../../aureus/lab/runner.py) · [假器官](../../aureus/organs/fake.py)
