# 心跳、行为与行动回执

[开发手册](README.md) · [后端数据归属](backend.md) · [运行参数](config.md) · [事件表](events.md)

一轮对话可能调用多次模型，一条回复也可能分段发送。排查时，从收件原件找到每次模型请求，再对照规划器选定的动作和渠道逐段返回的回执。

## 一轮对话从哪里开始

| 步骤 | 入口 | 可观察的结果 |
|---|---|---|
| 组装 | [Heartbeat.from_deps](../../aureus/heartbeat/main_loop.py) · [依赖装配](../../aureus/heartbeat/heartbeat_assembly.py) | 接入同一时钟、已启用的服务和通道。心跳根据当前状态和队列安排任务，把耗时操作交给异步任务或工作线程。 |
| 接收 | [Perception](../../aureus/heartbeat/perception.py) · [通道](../../aureus/heartbeat/heartbeat_channels.py) · [入站处理](../../aureus/heartbeat/heartbeat_inbox.py) | 感知对象带有来源、可信级别、可见范围、路由和组成片段。先保留原件，再决定是否打断当前活动。 |
| 选择 | [InboxAttention](../../aureus/heartbeat/inbox_attention.py) · [注意力查询](../../aureus/heartbeat/inbox_attention_queries.py) | 从获准读取的未读记录中选择会话与消息。分别记录消息到达、已读、进入上下文和收到回应的事件。 |
| 开始思考 | [轮次调度](../../aureus/heartbeat/heartbeat_rounds.py) · [思考任务](../../aureus/heartbeat/thought_slot.py) | 处理优先消息、待投递片段和已完成结果。`start_round_tasks` 结合当前停留页、等待合并时间与已有任务判断能否开始新一轮。 |
| 规划与表达 | [ConversationFlow](../../aureus/heartbeat/conversation.py) · [Planner](../../aureus/heartbeat/conversation_planning.py) · [Replyer](../../aureus/heartbeat/conversation_delivery.py) | 规划器决定查看哪些内容、是否回应以及使用哪些工具。回复器按已采纳的意图起草回复。程序复核工具权限、预算和原件有效性。 |
| 采用和发送 | [草稿核验](../../aureus/heartbeat/reply_adoption.py) · [投递队列](../../aureus/heartbeat/reply_outbox.py) · [渠道交接](../../aureus/heartbeat/heartbeat_delivery.py) | 对话窗口已切换、原件已撤回或引用失效时，系统可能放弃草稿。分别记录入队结果和送达回执。 |
| 结算 | [片段回执](../../aureus/heartbeat/reply_receipts.py) · [对话反馈](../../aureus/heartbeat/dialogue_feedback.py) | 按已确认片段记录送达，从确认时刻开始观察反馈。等待、恢复规划与补图分别检查触发条件。 |

### 路由与注意力

[ConversationKey](../../aureus/heartbeat/inbox_queries.py) 由 `platform`、`account_id`、`kind`、`recipient_id` 和可选 `temporary_group_id` 组成。同一群号在不同账号下对应不同路由。私聊和临时会话也要分开处理。收件 ID、时间线 ID 和平台消息 ID 用途不同，应经[投影](../../aureus/heartbeat/inbox_projection.py)转换。`reply_handle` 还会区分普通收件和戳一戳、回应等通知。

- 按 [Priority](../../aureus/attention/inbox.py) 先处理绑定用户的输入，再结合提及、特殊联系人和普通联系人轮转。容量不足时，游标必须停在尚未选中的高优先级原件之前。排查漏读时分别检查已读范围、实际感知和当前窗口。
- [PlatformDirectory](../../aureus/heartbeat/platform_directory.py) 和 [ProactiveCoordinator](../../aureus/heartbeat/proactive_coordinator.py) 可按 `conversation_affinity` 排序。每条路由取最近最多 64 条可见记录，双方在半小时内交替发言一次加 5 分，最高 100 分。关闭 `heartbeat.conversation_affinity_enabled` 后，界面仍可显示分数，排序时不再使用。该分数衡量会话往来，人物亲近度另算。
- [说话者格式](../../aureus/common/qq_names.py)保留昵称，群名片与昵称不同时一并显示。界面使用 `sender_name`，bot 看到的标注使用 `bot_sender_name`。系统另行核验账号。[人物上下文](../../aureus/heartbeat/people_context.py)和[说话者识别](../../aureus/heartbeat/conversation_identity.py)负责将当前发言者映射到经过验证的人物资料。
- [对话轮次](../../aureus/heartbeat/conversation_round.py)在读取前记录 `history_stamp`，[上下文](../../aureus/heartbeat/conversation_context.py)记录 `working_revision`。页面切换、主动清理、引用原件被编辑或撤回时，需复核当前材料。采用子任务返回的结论前，同样要核实原会话和证据。

## 上下文与预算

规划器、回复器和[提示预览](../../aureus/heartbeat/prompt_preview.py)通过[共享组装函数](../../aureus/heartbeat/interaction_context.py)准备输入。函数先按需加入工作记忆、长期记忆、梗词典、当前状态及活动，再列出当前页面、本轮触发原因和任务。省略空区块的标题。工具调用和返回结果按原始角色顺序排列，切换页面后只保留当前页。

| 内容 | 实现 | 组装规则 |
|---|---|---|
| 当前屏幕 | [ViewedPage](../../aureus/heartbeat/interaction_page.py) · [规划输入](../../aureus/heartbeat/planning_request.py) · [页面导航](../../aureus/heartbeat/heartbeat_navigation.py) | 给出位置、有来源的条目、媒体、分页状态和支持的操作。切换页时同步更新路径和屏幕。 |
| 短期内容 | [FocusMemory](../../aureus/attention/focus_memory.py) · [渲染](../../aureus/attention/focus_render.py) · [规划器裁剪](../../aureus/heartbeat/planner_focus.py) | 优先保留滚动摘要和最近 `working_memory_retain` 个合格分组。裁剪分组时同步调整成员和来源范围。 |
| 自然召回 | [ConversationRecall](../../aureus/heartbeat/conversation_recall.py) · [格式化](../../aureus/heartbeat/packed_recall.py) · [状态](../../aureus/heartbeat/conversation_recall_status.py) | 将检索候选、选中的材料和实际发给模型的材料分别统计。只强化本轮实际使用、仍然有效的证据。 |
| 角色与历史 | [上下文模板](../../aureus/heartbeat/context_templates.py) · [请求构造](../../aureus/heartbeat/context.py) · [对话格式](../../aureus/heartbeat/dialogue_format.py) | `build_plan_prompt` 和 `build_reply_request` 共用模板覆盖键。没有可见窗口时也要把 `preceding_messages` 计入请求长度。 |
| 完整请求 | [PlannerBudget](../../aureus/heartbeat/planner_budget.py) · [限制](../../aureus/heartbeat/planner_limits.py) · [来源](../../aureus/heartbeat/prompt_sources.py) | `fit` 结合模板、工具定义、工具结果、文本和实际送图尺寸计算预算。裁剪后同步调整编号、描述和来源。参见[组装回归](../../tests/heartbeat/test_interaction_context.py)。 |

各会话共享记忆。系统会校验原件的读取权限，模型仍可能在其他会话中转述私密信息。测试和公开示例请使用合成数据。

## 规划器工具

[planner_tools](../../aureus/heartbeat/planner_tool_catalog.py) 声明工具名称、说明、参数模型和处理入口。[planning_permissions](../../aureus/heartbeat/planning_permissions.py) 根据通道、会话、页面、开关和授权筛选工具。用 `Heartbeat.planner_tool_definitions` 查看 `lobby`、`in_conversation`、`qq_group`、`qq_private`、`subagent` 各模式下的候选。每次调用还要检查当前权限，再由[参数校验](../../aureus/heartbeat/planner_tool_arguments.py)和[执行循环](../../aureus/heartbeat/planner_tools.py)处理输入和调度。

| 任务 | 常用操作 | 约束与入口 |
|---|---|---|
| 结束或继续一轮 | `reply`、`stop`、`wait` | [回复意图](../../aureus/heartbeat/planner_reply.py)中 `reply_mode` 决定内容形式。正文送达后[重新判断](#送达与反馈)，无事时另行调用 `stop`。需要定时等待时再选 `wait`。 |
| 情绪判断 | `reply`、`stop`、`wait`、`robot_mark` | 可附 `judgment`，其中 `others` 和 `toward_me` 均须通过[校验](../../aureus/heartbeat/judging.py)。两表均空可表示中性。判断缺失或无效时，仍可执行本身合法的操作。 |
| 浏览会话 | `qq_list_conversations`、`web_list_conversations`、`enter_conversation`、`leave_conversation`、`scroll_page` | [PlannerNavigation](../../aureus/heartbeat/heartbeat_navigation.py) 只允许当前平台支持的动作。进入会话可以只读，离开后回到允许的导航位置。 |
| 检索历史 | `query_memory`、`query_image_memory`、`read_platform_history`、`propose_platform_history_cleanup` | [记忆查询](../../aureus/heartbeat/memory_query.py)、[图片查询](../../aureus/heartbeat/image_memory_tool.py)和[平台历史](../../aureus/heartbeat/platform_history.py)使用不同证据。清理提案需要另行确认。 |
| 读取合并转发 | `read_merged_forward` | 按 `inbox_id`、`card`、`offset`、`path` 逐层读取获准的原件。只展开所选层，保留作者与媒体位置。 |
| 管理会话信息 | `chat_lookup`、`robot_mark`、`manage_session_notes` | [会话备注](../../aureus/heartbeat/planner_session_notes.py)从本轮发言生成 `evidence_ref`，仅由 `SessionSettingsStore.bot_change` 按权限写入。机器人标记有单独的理由和身份校验。 |
| 查梗 | `query_meme` | [直接查询](../../aureus/heartbeat/meme_lookup.py)需要当前 QQ 消息原件和 `meme` 能力。单行关键词去除首尾空白后为 1–200 字符，保留开头的零。多目标时指定 `target_record_id`。分别处理命中、未命中和读取失败。 |
| 委派和分页 | `subagent`、`subagent_status`、`subagent_cancel`、`tool_search`、`read_tool_result` | [子任务](../../aureus/heartbeat/subagent.py)使用单独预算和工具范围。[结果存储](../../aureus/heartbeat/tool_result_store.py)保留本轮引用和分页信息，父任务仍受原有权限限制。 |
| 外部只读资料 | `web_search`、`web_read`、`finish_subagent` | 仅对获准的子任务开放。外部文本按不可信资料处理。在[后续决策](../../aureus/heartbeat/planner_continuation.py)中使用子任务结论前，须再次核对来源。 |

同一任务内，如果原件和关键词都相同，已获准的查询可复用结果，每次查询仍计入预算。`ReplyReferences.memes` 最多保存两个不同词条，总长不超过 1,200 字符，预算不足先移除较早的一条。子任务的 `chat_lookup`、规划器的 `query_meme` 和用户指令 `/梗` 是独立入口。见[交接用例](../../tests/heartbeat/test_meme_handoff.py)。

增加工具时应同时核对[工具筛选](../../aureus/heartbeat/planner_tool_selection.py)、[精简目录](../../aureus/heartbeat/planner_slimming.py)、[活动记录](../../aureus/heartbeat/planner_tool_activity.py)与[时限回归](../../tests/heartbeat/test_thought_deadline.py)。执行前复核许可，执行后分别记录成功、失败、取消或结果未知。

## 送达与反馈

每次前台对话通过回复器发出正文后，规划器都要复查一次（D594）。在观察台核对 `reply`、各片段回执和下一次规划请求。下一次请求应能看到当前会话和送达结果。先检查新来信、是否需要撤回己方消息以及其他待办。需要行动时继续使用获准的工具，无事时单独调用 `stop`，避免重复发送。再次发言后遵循同样的顺序。

旧的 `after_reply` 选项不再控制正文复查。同一批里的 `stop` 或 `wait` 不能预先结束这次回复。启用稍后回看时，`followup_seconds` 仍可安排定时任务。复查共享原来的操作额度，耗尽时仅留一次显式结束判断。新来信优先进入正常处理。临时切换去处理优先来信时，如果没有新的输入，先复查刚发出的消息，再恢复仍然有效的原会话驻留。投递失败、窗口被抢占、权限或来源失效时不沿用旧现场，异常中止不计作主动结束。

[回复策略](../../aureus/heartbeat/reply_strategy.py)依据精力、压力等选择可用档位。[样式检查](../../aureus/heartbeat/style_guard.py)中的 `style_guard.intercept_model_errors` 可独立拦截模型错误文本。清理草稿后，[ReplyDraft.segments](../../aureus/heartbeat/reply_segments.py) 只把 `///` 识别为分段标记，普通换行保留在原气泡内。分段开关、短句阈值、最大段数与疲劳限制共同决定最终发送形式，超过段数的内容合并到最后一段。

1. [ReplyOutbox.enqueue](../../aureus/heartbeat/reply_outbox.py) 记录目标、片段与 `ReplyReceipts`。交接前保存 `until_clear`，以便清理后取消未完成的发送。后续片段发送失败时，保留此前已确认片段的送达状态。
2. [WebChannel.show](../../aureus/channels/web.py) 为订阅端提供逐段回执，[聊天套接字](../../aureus/web/chat_socket.py)在投递前再次核验。QQ 将平台确认时刻和收件游标存入 [DeliveryStamp](../../aureus/heartbeat/reply_records.py)。执行[错字修正](../../aureus/heartbeat/heartbeat_typo_delivery.py)时，在归档前记录确认点。撤回成功后，先重新验证原件再重发。
3. 收到第一段的确认后，按需启动[人物事实处理](../../aureus/heartbeat/person_fact_writeback.py)。`ReplyProgress` 跟踪剩余片段。所有必需片段完成后，才允许继续规划或进入延迟等待。恢复前再对照 `window_generation`，以免旧的等待任务切换当前会话。
4. [DialogueFeedback](../../aureus/heartbeat/dialogue_feedback.py) 通过 `confirmed_at` 和 `inbox_water` 检查确认之后同路由、同对象的可信来信，过滤撤回、发出消息和通知。普通反馈可以计入恰好在截止时刻到达的消息，主动联系只计截止时刻之前的回应。

### 用户指令

[独立聊天指令](../../aureus/heartbeat/maintainer_commands.py)必须单独发送纯文本，不接受附件、引用或其他片段。发送者身份须经本地会话或 QQ 账号绑定核验。QQ 只接受已准入的普通私聊和已准入的群聊。群消息到达时，bot 必须正在查看该群，否则跳过这条指令，之后也不补执行。指令权限仅限本次操作。

| 指令 | 影响 |
|---|---|
| `/help` | 列出可用指令。 |
| `/梗 词语` | 在 QQ 通过已启用的词典和查询能力读取词条。 |
| `/clear_soft` | 清除共享短期记忆中选入的对话、空间浏览与行动结果，跳过当前会话近期聊天上下文，保留滚动摘要。 |
| `/clear_hard` | 在上述基础上再清除中期滚动摘要。两种清理均保留近期活动与长期记忆。 |

清理影响[工作记忆](../../aureus/heartbeat/memory_clear.py)和仍在交接的任务。已经发送的平台消息会保留。要修改长期记忆，请另行维护对应来源。

## QQ 消息与原生动作

[OneBot 传输](../../aureus/channels/onebot_transport.py)负责连接与账号核验，[QQ 通道](../../aureus/channels/qq.py)处理协议事件和发送动作。`QQHeartbeatCallbacks` 集中传入来信通知、称呼和平台请求处理函数。[入站解析](../../aureus/channels/qq_inbound.py)与[富媒体](../../aureus/channels/qq_rich.py)保留消息顺序、引用和合并转发的原始凭据。更换桥接程序或版本后要逐项验证所需动作，见[可选 SnowLuma](backend.md#snowluma)。

- 选择引用目标和发送第一段文字时，调用 [should_quote](../../aureus/heartbeat/quote_distance.py) 都要传入 `conversation`。先检查通道能力，再按 `always`、`never` 或 `auto` 决策。自动模式下目标不在窗口内，或后续同会话普通消息达到 `quote_distance_threshold`（默认 8）时引用。群聊还要检查 `quote_max_age_seconds`（默认 120 秒，零关闭时间条件）。私聊不按时间自动引用。`QuoteReceipts` 在发送前预留引用机会，发送失败后释放，确认送达后登记。
- 解析合并转发时，原生片段优先使用 `id`，QQ JSON 卡片优先使用 `resid`，另兼容 `res_id`、`forward_id` 和相应 XML 中的 `m_resid`。原样保留票据和层级，禁止把票据用作文件名。[MediaContext](../../aureus/heartbeat/media_context.py) 根据请求层级渲染。预览展开后用 [same_image_source](../../aureus/heartbeat/perception.py) 与 [matches_attachment_snapshot](../../aureus/heartbeat/inbox_queries.py) 确认原图和说明是否仍对应。原件已编辑或撤回时，旧证据失效。
- [QQ_NATIVE_TOOLS](../../aureus/heartbeat/qq_native_tools.py) 与[操作实现](../../aureus/heartbeat/qq_native_actions.py)包括 `qq_poke`、`qq_react`、`qq_recall`、`qq_send_face`、`qq_send_asset`、`qq_resend_image`、`qq_send_like`、`qq_open_private_chat` 和 `qq_plus_one`。用会话记录或指定账号定位目标，执行时复核当前权限。复读文字、选择图片与原生操作各有开关。
- `qq_group_ban` 的 `duration_seconds` 为 0–2,592,000，零表示解禁。`qq_group_kick` 的 `reject_add_request` 需更高权限。[群级配置](../../aureus/common/qq_moderation.py)按 `off`、`mute`、`kick`、`kick_reject` 区分能力，执行时还要核验当前 QQ 账号的实际群权限。
- `qq.friend_request_mode` 与 `qq.group_invitation_mode` 默认关闭，手工模式只记录，自主模式会调用模型。好友申请另支持 `accept_all`。群邀请只处理邀请当前账号入群的请求。[决策模块](../../aureus/heartbeat/qq_requests.py)只接收不含动作凭据的材料，限制建议和审计理由。通道保存原始请求标记，核验原连接后再调用平台接口。要确认是否已加入群组，查看平台上的实际成员状态。

### 图片与表情

[QQAttachments](../../aureus/channels/qq_attachments.py) 核对授权消息和缓存标识。[实时选图](backend.md#实时聊天图片)允许视觉模型在识别说明未就绪时先看原图。`ImageDescriptionWorker` 按提交顺序管理 [RecognitionTicket](../../aureus/heartbeat/image_description_worker.py)，即使先前的消息编号更大，也保留稍后提交的图片。相同推理只有在字节、媒体类别与处理条件一致时才能复用。切换会话后是否继续识别由 `vision.continue_recognition_on_switch` 控制。

纯文本模型的规划和回复共用一次 `MediaWaitBudget`，只等待当前轮已在进行的任务。`vision.text_image_wait_seconds` 默认 2 秒，取值 0–5 秒。设为零或串行调用时不等待，发送前仍读取新到的说明。[对话图片组装](../../aureus/heartbeat/conversation_vision.py)负责在规划和回复之间保留相关视觉事实，参见[交接测试](../../tests/heartbeat/test_reply_image_handoff.py)。

[识别](../../aureus/heartbeat/emoji_recognition.py)保留画面中的场景、内容标签和情绪标签。[识别存储](../../aureus/memory/emoji_recognition_store.py)和发送库登记分开处理。先核对原始字节，只有字节相同的图片才算同一原件。相似度只用于提示。[GIF 发送](../../aureus/channels/gif_normalize.py)保留合规动画，重采样后要解码并检查画面是否仍有变化。

### 正文后的表情

| 路径 | 条件 | 处理 |
|---|---|---|
| 规划器指定 | `select_emoji` | 选图可与回复器并行，结果按计划使用。明确选图失败时结束该次尝试。 |
| 自动补图 | `heartbeat.qq_emoji_followup_enabled` 开启且本轮未安排表情 | 用 `allow_sticker_followup=false` 可以跳过本次补图。若重新规划，以最终决定为准。关闭自动补图后，规划器仍可主动选图。 |

[自动匹配](../../aureus/heartbeat/emoji_selection.py)把目标原件和清理后的完整回复拼在一起，最多保留 500 个字符。语气提示只取自回复。每张图的内容相关度至少 0.35。有情绪信息时要求同一向量空间内的情绪分值，按内容 60%、情绪 40% 合并。还须达到 `qq_emoji_followup_threshold`，配置默认 0.42，疲劳或负面状态可能提高要求。在合格候选中，保留与最高分相差不超过 0.10 的图片，最多 30 张。有其他选择时，避开最近五次用过的图片。

[StickerFollowups](../../aureus/heartbeat/emoji_followups.py) 收到正文全部片段的送达确认后，默认等待 4 秒。期间保持静默才尝试自动选图。补发和本轮对话各有截止时间，以较早者为准。发送前检查新来信、当前路由、来源、最近发送记录和冷却状态。没有合适素材时只保留文字。只有已确认发送才更新使用历史。

## 行为调节

下表列出程序默认值。复现实验时，先核对本机生效的[身体参数](config.md#body)与[心跳参数](config.md#heartbeat)。

| 信号 | 来源 | 对行为的影响 |
|---|---|---|
| 精力与睡眠 | [Body](../../aureus/body/body.py) 读取真实用量、预算和时间 | 调整模型档位、可选活动和休息判断。`heartbeat.roleplay_mode` 会关闭部分调节与主动行为。 |
| 疲劳 | [信号计算](../../aureus/body/signals.py)按已送达聊天回复每轮加 3 点。默认回看 30 分钟，半衰期 8 分钟，扣除 4 点后每 12 点为满值 | 达到默认 0.65 时可延长合并等待、减少分段和可选表情，限制普通群主动插话。一轮内分段发送或多次调用模型都只计一次。 |
| 压力与谨慎 | 近期调用失败、[应激调节](../../aureus/heartbeat/cortisol.py)和[心境](../../aureus/mood/state.py) | 触发检查、调整可用档位和主动行为。取消和失败分开记录。 |
| 会话投入 | [ConversationFlowState](../../aureus/heartbeat/flow.py) · [流转](../../aureus/heartbeat/heartbeat_flow.py) | 阅读新内容带来的增量有上限，及时收到确认的回应可另计一次。达到被动阅读上限后，保留先前累积的投入。 |
| 反馈与置信度 | [FeedbackStore](../../aureus/feedback/store.py) 通过 `record_expectation` 记录预测，再对照可验证结果 | 分类统计预期偏差。停用后，后续计算置信度与心境时不再使用反馈。 |
| 短期调节与共情 | [触发器](../../aureus/heartbeat/feedback_hormones.py) · [状态](../../aureus/hormones/state.py) · [共情](../../aureus/heartbeat/empathy.py) | 程序根据已验证的判断、共情和反馈调整状态。用记录类别和编号共同定位来源，区分不同类别下的同号记录。 |
| 全局无聊值 | `Body.read_boredom` 读取最近一次有效活动时刻，无历史时从本次启动计算 | 默认时间常数 0.35 小时、阈值 0.50，空闲约 14.6 分钟后可能开始评估。行动仍受权限、时段和[冷却](../../aureus/heartbeat/boredom_drive.py)限制。 |

## 主动联系与 QQ 空间

决定是否[主动联系](../../aureus/heartbeat/initiative.py)时，系统先检查精力、夜间状态、急停、前台活动、谨慎程度和通道权限。大厅允许浏览时，即使关闭 `initiative.enabled`，bot 仍可能进入页面。主动发言还要检查目标关系、联系人策略、群静默、全局间隔、每日限额和目标冷却。只有从大厅进入群聊才能主动发言。浏览过的旧页面、发言后的继续决策和子任务结果都按原来源处理，不计作新来信。

[InitiativeTracker](../../aureus/heartbeat/initiative_runner.py) 在第一次确认送达时开始计时，保存本次 `initiative_answer_window_hours`。私聊用 `initiative.answer_window_hours`，群聊用 `initiative.group_answer_window_hours`，均默认 6 小时。恰好到期按超时处理。重启后[恢复联系记录](../../aureus/heartbeat/initiative_history.py)仍采用发出时的设置。[主动动机](../../aureus/heartbeat/lobby_motives.py)和[回执](../../aureus/heartbeat/initiative_receipts.py)绑定来源、目标及权限，未成功发送不得登记完成。

[空间操作](../../aureus/heartbeat/qzone_operations.py)与[预算](../../aureus/heartbeat/qzone_budget.py)共用当前连接状态、额度和间隔。使用 `visit_qzone` 前，要启用相应能力并确认桥接程序支持该动作。[qzone_browse_feeds](../../aureus/heartbeat/planner_qzone_tools.py) 调用[空间平台](../../aureus/heartbeat/qzone_platform.py)，默认请求第一页 10 条，`limit` 为 1–30，可用 `include_read=true` 重看。[评论上下文](../../aureus/heartbeat/qzone_threads.py)区分原动态与指定评论。`qzone_like`、`qzone_post`、`qzone_comment`、`qzone_reply`、`qzone_delete_post` 均需各自授权。筛选好友不会限制帖子的读者范围。平台确认后若本地记录失败，先核实[原回执](../../aureus/heartbeat/qzone_receipts.py)，避免重复操作。

## 有效活动与反思

系统在活动完成后将 [EffectiveActivity](../../aureus/heartbeat/boredom_stimulation.py) 的值写入时间线。恢复时，用最近一次完成的活动计算无聊值。选出候选、发出请求或加入队列时都不重置无聊值。

| 持久化值 | 成立条件 |
|---|---|
| `reply_delivered` | 一般回复已经送达。 |
| `chat_outreach` | 主动联系收到送达确认。如果联系由解闷导航发起，只由调度器结算一次。 |
| `read_inbox` | [进入会话](../../aureus/heartbeat/navigation_enter.py)并读到获准的新消息。 |
| `qzone` | 新动态入库或非浏览操作被确认成功。 |
| `explore` | [探索结果](../../aureus/heartbeat/exploration_runner.py)为 `found` 或 `boring`，两者都表示已完成探索。 |
| `diary` | [日记](../../aureus/heartbeat/diary_runner.py)写入成功。失败事件单独记录。 |
| `reflection` | [自主反思](../../aureus/heartbeat/nightly_reflection.py)产生结果。 |
| `memory_reminisce` | 选中并回看旧记忆或日记。 |
| `thought` | [短期想法](../../aureus/heartbeat/thought_runtime.py)按 ID 完成。 |

增加活动时优先复用已有成功事件，在 `STIMULATION_EVENTS` 和 `stimulus_action` 中统一映射。若没有普通成功事件，在完成点调用 `relieve`。同一活动只结算一次。测试覆盖[恢复](../../tests/body/test_global_boredom.py)和[行动调度](../../tests/heartbeat/test_boredom_drive.py)。

[ReflectionTracker](../../aureus/heartbeat/reflection_runtime.py) 在高优先级任务结束后检查当前是否空闲。`nightly_reflection_enabled` 控制自主反思，名称沿用历史事件。默认每预算日最多 3 次、间隔 4 小时、回看 24 小时。启动后先观察一分钟，不补做此前错过的反思。普通扫描与被拒绝的请求不计次，实际调用即使失败或中断也占用额度。`reflection_attempt` 记录时间和所用引用。

[材料选择](../../aureus/heartbeat/reflection_material.py)、[日记与夜间材料](../../aureus/heartbeat/nightly_material.py)、[人格成长](../../aureus/heartbeat/persona_growth.py)有独立开关和生效时机。[兴趣修订](../../aureus/heartbeat/interest_changes.py)同时保留来源类别与记录编号。现有测试检查规则、权限与回执是否一致。各机制对行为质量的独立影响仍待[对照和消融实验](../08-roadmap.md)评估。
