# 后端 · 心跳、行为与活动标签

[手册目录](README.md) · [来信与投递](#来信与投递) · [行为调节](#行为调节) · [有效活动](#有效活动) · [规划工具](#规划工具)

## 来信与投递

| 开发场景 | 机制与可复用入口 |
|---|---|
| 接入心跳 `heartbeat` | 心跳每拍处理优先来信、已到期投递、已完成的思考、身体读数，再决定下一项任务。用 `Heartbeat.from_deps(deps)` 装配，`beat()` 推进一步，测试用注入的时钟；耗时任务在后台准备，后续拍收结果。[主循环](../../aureus/heartbeat/main_loop.py) · [任务优先次序](../../aureus/heartbeat/heartbeat_rounds.py) |
| 收到消息 | `Perception(channel, sender_id, content, visibility, trust, ...)` 携带来源、可见范围和可信度。通道使用 `Heartbeat.attach_channel(name, sink, ..., confirms_delivery=...)`；直接送入的感知走 `submit(perception)`，平台箱已持久化的消息走 `on_inbox_message(message)`。[消息格式](../../aureus/heartbeat/perception.py) · [接入与通知](../../aureus/heartbeat/heartbeat_channels.py) |
| 区分会话与原件 | `ConversationKey(platform, account_id, kind, recipient_id, temporary_group_id)` 区分平台、登录账号、群、私聊和临时私聊。用 `from_perception` 取会话，用 `InboxStore.add` / `add_delivered` 写入站原件或己方投递；`inbox_message_to_record` 与 `record_source_kind` 区分收件箱和时间线编号。[会话键](../../aureus/heartbeat/inbox_queries.py) · [收件箱](../../aureus/heartbeat/inbox_store.py) · [原件投影](../../aureus/heartbeat/inbox_projection.py) |
| 读取未读、选择驻留 | 收件箱保存聊天原件和已读状态。`list_unread` 查询，`InboxAttention.enter_navigation` 获准后取得本次未读并驻留，`apply_plan` 处理规划建议，`leave()` 结束驻留。复用 `[heartbeat] inbox_attention_enabled`、`inbox_read_limit`、`inbox_residence_seconds`、`inbox_stale_message_seconds`。[驻留与读取](../../aureus/heartbeat/inbox_attention.py) · [导航进房](../../aureus/heartbeat/navigation_enter.py) |
| 高优先级与合批 | `Priority.USER`、`MENTION`（与 `SPECIAL` 同级）、`CONTACT` 决定处理次序。`InboxAttention.is_priority` 识别绑定用户、点名、特别关心和经核验的定向引用。启用 `[heartbeat] priority_handoff_enabled` 时，跨会话优先来信等当前回复送毕，再处理一批并恢复仍有效的原会话。绑定用户排最前，同样等待当前回复结束。设置页「高优先级消息跨会话插队」保存后重启生效。`MessageDebouncer.observe` 根据 `message_debounce_mode` 合批。[注意力队列](../../aureus/attention/inbox.py) · [收取与分批](../../aureus/heartbeat/heartbeat_inbox.py) · [任务优先次序](../../aureus/heartbeat/heartbeat_rounds.py) |
| 准备上下文 | 平台视口保存分页位置、新消息计数及本轮交给规划器的快照。`FocusMemory.select_page` 选择需要记住的原件，`compact` 压缩，`context` 生成提示；`[heartbeat] focus_working_memory_enabled` 控制这条路径。[视口](../../aureus/heartbeat/pseudo_cli.py) · [精选工作记忆](../../aureus/attention/focus_memory.py) · [接入时机](../../aureus/heartbeat/focus_runtime.py) |
| QQ 通知与撤回 | `viewport_messages` 只补入当轮已核验的贴表情和戳一戳，不把通知混入聊天分页。`sync_viewport_page` 按来源和编号匹配。`qq_recall` 成功后原上下文失效，保留完成记录、同批后续工具记为 `not_run`，不再继续本轮规划。[消息格式](../../aureus/heartbeat/dialogue_format.py) · [工具调度](../../aureus/heartbeat/planner_tools.py) |
| 对话反馈 | QQ 收到答复只以收件箱中超过送达水位的同会话、同发言人、可信入站消息为准，依实际接收时间结算；本地通道继续使用时间线。已撤回、外发及通知不算互动。[反馈结算](../../aureus/heartbeat/dialogue_feedback.py) · [批量原件查询](../../aureus/heartbeat/inbox_queries.py) |
| 想起长期记忆 | 自然召回或 `query_memory` 的结果实际进入主规划器请求时，按来源登记本轮想起的记忆，同一来源本轮只计一次。小豆选择保持沉默也会强化这次想起的记忆。[规划器输入](../../aureus/heartbeat/conversation_planning.py) · [记忆排序](../../aureus/memory/index.py) |
| 从建议到发送 | `choose_strategy` 根据精力和压力确定有效档位，`Plan.should_reply` 等字段携带规划建议。回复出箱按预定节奏投递，通过回执记 `reply_delivered` 或 `reply_delivery_failed`。需用成功事实的学习、心流和有效活动都从确认点取证。[回复策略](../../aureus/heartbeat/reply_strategy.py) · [规划结果](../../aureus/heartbeat/planning.py) · [投递及回执](../../aureus/heartbeat/heartbeat_delivery.py) |

## 行为调节

| 机制 | 读数如何改变行为 | 配置与入口 |
|---|---|---|
| 精力与睡眠 | 身体按真实用量和额度计算精力档，影响模型选择和可选调用。睡眠按配置的本地时段判断，影响夜间节拍和自发活动。 | `[body] energy_enabled`、`user_reserve_fraction`、`sleep_enabled`；`Body.read_energy()`、`refusal_reason(purpose)`、`read_sleep()`。[身体](../../aureus/body/body.py) · [参数](../../aureus/common/config_body.py) |
| 疲劳 | 每轮成功送达的聊天回复记 3 点，分段不重复，模型请求不计。默认观察 30 分钟，半衰期 8 分钟，前 4 点免费，超过后每 12 点增加一个满量；集中 4 轮可跨过 0.65 高位。高位退出普通群的自主接话与无来信回看，保留定向消息。普通批次遵守疲劳合并窗口，跨会话优先交接在当前回复送毕后进行。 | `[body] fatigue_enabled`、`fatigue_window_minutes`、`fatigue_decay_half_life_minutes`、`fatigue_free_calls`、`fatigue_full_calls`、`fatigue_high_at`、`fatigue_batch_seconds`（默认 20 秒）、`fatigue_batch_user_override`。[计算](../../aureus/body/signals.py) · [回合门禁](../../aureus/heartbeat/heartbeat_rounds.py) · [行为回放](../../tests/heartbeat/test_body_behaviors.py) |
| 压力与谨慎 | 近期调用失败率达到高位触发自检，可降低回复档位。独立的 `CortisolTiming` 结合本地时刻及失约反馈，达到门槛时推迟可选联系。 | `[body] stress_enabled`、`stress_window_calls`、`stress_high_at`、`stress_lowers_tier`；`[cortisol] enabled`、`defer_at`；`Body.read_stress()`、`CortisolTiming.should_defer(moment)`。[身体](../../aureus/body/body.py) · [可选联系时机](../../aureus/heartbeat/cortisol.py) |
| 会话心流与表达 | 同一会话往来与当下情绪调节心流。`ConversationFlowState.observe` 区分来信和出站，`ExpressionReading` 将信号用于节奏、表情门槛、冷却和分段数。 | `[body] flow_enabled`、`flow_half_life_minutes`、`flow_high_at`、`emotion_expression_coupling_enabled`。[会话读数](../../aureus/heartbeat/flow.py) · [实际互动入口](../../aureus/heartbeat/heartbeat_flow.py) |
| 反馈与自信 `feedback` | `FeedbackStore.record_expectation(category, expected, source_id)` 返回记录号，`record_outcome(record_id, outcome)` 结算，`confidence(category)` 读同类成功率。类别有 `commitment_kept`、`proactive_contact`、`proactive_thread_followup`、`self_talk_continuation`、`sticker_followup` 及实验前缀 `sim_task:`；结果为 `unknown`、`success`、`failure`。 | `[feedback] enabled`、`window_size`、`min_samples`、`dialogue_feedback_enabled`、`dialogue_feedback_window_seconds`。`DialogueFeedback.delivered` 在真实送达后开启对话观察窗口，`settle` 根据目标和路由结算。[账本](../../aureus/feedback/store.py) · [对话反馈](../../aureus/heartbeat/dialogue_feedback.py) |
| 短期激素与心情 `hormones` / `mood` | `make_triggers_from_judgment`、`make_triggers_from_empathy`、`make_triggers_from_feedback` 把判断、共情或预期差转成 `HormoneTrigger`；`anger`、`joy`、`hurt`、`surprise` 各自衰减。`Mood.read` 结合触发、反馈、当前压力得出长期心情，谨慎状态影响可选行动。 | `[judge] enabled`、`[empathy] enabled`、`[hormones] anger_enabled` 等各类开关、`[mood] enabled`。复用 `Hormones.add`、`Mood.add_triggers`、`FeedbackHormones.record_async`。[激素](../../aureus/hormones/hormones.py) · [反馈接入](../../aureus/heartbeat/feedback_hormones.py) · [心情](../../aureus/mood/state.py) |
| 全局无聊与自然巡检 | `Body.read_boredom(last_stimulation_at)` 从最近有效活动起算；无历史时用本次启动时间。默认时间常数 0.35 小时、阈值 0.50，约 14.6 分钟达到行动线。统一大厅路径会在允许的时机提示浏览，进群、访空间或等待取决于权限、内容和规划。 | `[body] boredom_enabled`、`boredom_time_constant_hours`、`boredom_high_at`、`boredom_action_cooldown_minutes`（15）、`boredom_retry_cooldown_minutes`（3）、`boredom_allow_at_night`。`[heartbeat] unified_lobby_wakeup_enabled` 与 `lobby_idle_wakeup_minutes` 控制大厅路径，巡检间隔为 0 时仅新未读唤醒。[自然唤醒](../../aureus/heartbeat/navigation_refresh.py) · [驱动与冷却](../../aureus/heartbeat/boredom_drive.py) |
| 空闲冲动与未完事项 | 关闭统一大厅后，`start_idle_impulse` 进入另一条调度路径。开启 `impulse_arbiter_enabled` 时在合资格候选中择一，记录 `ImpulseKind`；关闭后按顺序尝试主动联系、解闷、探索和空间。 | `[heartbeat] impulse_min_score`、`impulse_repeat_penalty`、`impulse_jitter`、`open_loops_enabled`。冲动名为 `open_loop`、`social_outreach`、`boredom_lobby`、`explore_interest`、`visit_qzone`、`reminisce`；事项 `kind` 为 `follow_up`、`curiosity`、`share`、`personal`。[仲裁](../../aureus/heartbeat/impulse_arbiter.py) · [调度与结算](../../aureus/heartbeat/impulse_runtime.py) · [事项操作](../../aureus/heartbeat/open_loop_runtime.py) |

社交需求、昼夜活力、当前会话厌倦已在 3.234 移除。历史采样与旧配置的兼容由读入层处理。参见[身体信号](../04-body-signals.md)和[决策 D368、D380](../10-decisions.md)。

## 规划工具

规划器的工具按会话许可、接入通道、当前页面和已启用配置生成。`planner_tools(options, slimming=...)` 负责组装单一目录；`Heartbeat.planner_tool_definitions(mode=...)` 返回当前模式可声明的工具，`mode` 为 `lobby`、`in_conversation`、`qq_group`、`qq_private` 或 `subagent`，目录与参数模型同源。大厅只选择已注册平台和已展示目录入口，会话页提供 `scroll_page` / `leave_conversation` 与该平台适用的动作。子代理裁掉不适用工具，原生 QQ 操作仅在对应会话提供。[工具定义与执行](../../aureus/heartbeat/planner_tool_catalog.py) · [会话模式](../../aureus/heartbeat/heartbeat_channels.py) · [延迟工具发现](../../aureus/heartbeat/planner_slimming.py)

| 工具种类 | 主要工具名 | 行为边界与入口 |
|---|---|---|
| 回复与收束 | `reply`、`stop`、`wait` | `reply` 提议回复内容和目标；`stop` 收束本轮，`wait(seconds)` 在 1–300 秒后回看。会话选项可能添加 `followup_seconds`。工具本身是模型请求，不代表已投递。 |
| 会话导航 | `qq_list_conversations`、`web_list_conversations`、`enter_conversation`、`leave_conversation`、`scroll_page` | `EnterConversation` 的 `platform`、`kind`、`recipient_id` 定位目录项，`read_count` 范围 1–30。翻页方向为 `older`、`newer`、`latest`。会话访问始终二次检查平台、会话开关和权限。[导航参数](../../aureus/heartbeat/planner_navigation.py) |
| 记忆与历史 | `query_memory`、`read_platform_history`、`propose_platform_history_cleanup` | 记忆检索用 `keywords`、`limit`；搜索“聊天记录”找到 `read_platform_history`。当前 QQ 会话可按 `keyword`、`limit`、最近 `days` 天查询已读原文；省略天数或传 0 表示不限时间，`before={source,id}` 可继续翻页；清理工具用 `before_date` 预览。[工具参数](../../aureus/heartbeat/planner_tool_catalog.py) |
| QQ 原生动作 | `qq_poke`、`qq_react`、`qq_recall`、`qq_send_face`、`qq_send_asset`、`qq_resend_image`、`qq_send_like`、`qq_open_private_chat` | 来自 `QQ_NATIVE_TOOLS`；成员或消息目标用本会话记录编号，或明确平台帐号。由 `QQNativePlatform` 执行，并复核权限和对象范围。[声明](../../aureus/heartbeat/qq_native_tools.py) · [平台操作](../../aureus/heartbeat/qq_native_actions.py) |
| 空间 | `qzone_browse_feeds`、`qzone_like`、`qzone_post`、`qzone_comment`、`qzone_delete_post` | 从已授权的 `PlannerToolOptions` 生成；浏览数 1–30，发布需本轮真实经历，写操作按空间能力与独立授权检查。[参数和目录](../../aureus/heartbeat/planner_qzone_tools.py) |
| 后台派发与扩展 | `subagent`、`subagent_status`、`subagent_cancel`、`tool_search`、`read_tool_result`、`manage_open_loops`、`start_exploration`、`visit_qzone` | 只在当前配置和页面提供。工具循环对单轮、总调用、重复调用和错误重试均有限制；子代理结果回到原会话。[工具循环](../../aureus/heartbeat/planner_tools.py) · [参数](../../aureus/heartbeat/planner_tool_catalog.py) |
| 会话资料与标记 | `chat_lookup`、`robot_mark`、`manage_session_notes` | 按已开放的 `operation` 查询会话资料；机器人判断明确提供 `is_robot` 与 `reason`；便笺用 `action`、`reason`、`evidence_ref` 指向本轮来信。`note_evidence_ref` 统一编号，`PlannerSessionNotes` 冻结本轮用户和联系人来信，前台和异步委托执行时各自检查权限。仅由 `SessionSettingsStore.bot_change` 处理工具写入。[本轮证据](../../aureus/heartbeat/planner_session_notes.py) · [参数模型](../../aureus/heartbeat/planner_tool_catalog.py) |
| 子代理只读工具 | `web_search`、`web_read`、`finish_subagent` | 分别接收 `query` / `limit`、`url`、`summary`，由当前任务实际授予的工具范围决定可用性。[子代理工具清单](../../aureus/heartbeat/subagent.py) |

新增工具时在 `PlannerTool` 上声明 `name`、`description`、`arguments` 和 `handle`，在 `planner_tools` 按能力选择；采用现有 `dispatch_planner_tools` 的执行回调及 `PlannerToolLoopConfig` 边界。`PlannerAction.status` 的 `requested`、`rejected`、`not_run`、`failed`、`completed` 描述工具步骤，活动是否成功需用下一节的完成凭据。[声明](../../aureus/heartbeat/planner_tool_catalog.py) · [分派](../../aureus/heartbeat/planner_tools.py)

## 有效活动

空闲心跳按 `heartbeat.associative_thought_interval_minutes` 检查联想机会，开关为 `heartbeat.associative_thoughts_enabled`。规划器可自由写独白或沉默，也可随同独白建议一条想说或想问的事项。独白进入私有时间线，受限素材生成的独白和事项沿用会话范围。观察页按重要度展示待办，翻群时结合话题与打扰成本选择是否使用；对应发言确认送达后结算。[联想生成](../../aureus/heartbeat/associative_thoughts.py) · [待办与回执](../../aureus/heartbeat/open_loop_runtime.py)

来源会话不明的迁入记忆和黑话也可作为联想素材。观察页显示由它们产生的待办，属于仅供自己回想的事项。相关独白和事项不进入大厅或聊天提示。[取材与来源范围](../../aureus/heartbeat/association_material.py)

`EffectiveActivity` 是持久化到时间线的完成标签。工具请求、冲动候选、`boredom_triggered` 只说明有意尝试；重置无聊时刻所需证据如下。[标签与原件映射](../../aureus/heartbeat/boredom_stimulation.py) · [事件常量](../../aureus/heartbeat/events.py)

| 枚举成员 | 稳定值 | 何时成立 |
|---|---|---|
| `REPLY_DELIVERED` | `reply_delivered` | 出现普通 `EVENT_REPLY_DELIVERED`。已排队、生成完文字、投递失败都缺少送达凭据。 |
| `CHAT_OUTREACH` | `chat_outreach` | 出现带 `initiative` 的送达事件；主动解闷进房的回复由驱动按本次 `reply_id` 匹配送达回执。带 `boredom_navigation` 的回执跳过通用事件映射。 |
| `READ_INBOX` | `read_inbox` | 主动进房拿到非空未读，仍有权限且驻留成功。读取后可以保持沉默；只看会话目录或再次打开同批已读消息不会再次结算。[进房确认](../../aureus/heartbeat/navigation_enter.py) |
| `QZONE` | `qzone` | `EVENT_QZONE_FEED_READ` 表示入库的新动态；非浏览互动需 `EVENT_QZONE_ACTION` 的 `outcome == "success"`。单纯的 `browse` 操作日志不重复计数。[空间原件及回执](../../aureus/heartbeat/qzone_platform.py) |
| `EXPLORE` | `explore` | `EVENT_EXPLORATION_RESULT` 的 `outcome` 为 `found` 或 `boring`，两者都表示已完成探索。驱动发起时还匹配该次 `started_id`。[探索执行](../../aureus/heartbeat/exploration_runner.py) |
| `DIARY` | `diary` | `EVENT_DIARY_WRITTEN`。当天尝试失败记 `EVENT_DIARY_FAILED`，不构成成功。[日记](../../aureus/heartbeat/diary_runner.py) |
| `REFLECTION` | `reflection` | `EVENT_NIGHTLY_REFLECTION` 表示夜间沉淀已形成正文。[夜间沉淀](../../aureus/heartbeat/nightly_reflection.py) |
| `MEMORY_REMINISCE` | `memory_reminisce` | 解闷任务从旧记忆或日记选出真实材料，回想任务成功返回非空感悟。[回想与结算](../../aureus/heartbeat/boredom_drive.py) |
| `OPEN_LOOP` | `open_loop` | 事项按编号成功关闭为完成，例如带该事项的发言确认送达、分享对应发现或在获准范围内显式完成。登记、查询或放弃不算完成。[事项完成](../../aureus/heartbeat/open_loop_runtime.py) |

**接入一项活动。** 以另一个读取同一平台未读的入口为例，复用 `EffectiveActivity.READ_INBOX`。取得新的可见消息并完成读取后，用已装配的 `BoredomStimulation` 实例执行 `await stimulation.relieve(EffectiveActivity.READ_INBOX, previous_level, summary)`；`previous_level` 取动作前全局无聊读数，`summary` 写可展示的简短结果。正常来信入箱时没有主动阅读凭据。

若功能本身已经追加了成功事件，可以让 `STIMULATION_EVENTS` 包含该事件，在 `stimulus_action(record)` 根据结果返回枚举。`refresh(previous_level, ignored_action=...)` 消费新事件，`restore()` 在重启时从已知标签或可映射的原件恢复；同一完成点只选一种登记途径。新增一种语义时同步补 `EffectiveActivity`、显示名、成功映射或直接结算调用，以及本表。可回放成功、同批再读、失败、关闭开关和恢复旧记录。[无聊值与恢复测试](../../tests/body/test_global_boredom.py) · [活动回放](../../tests/heartbeat/test_boredom_drive.py)
