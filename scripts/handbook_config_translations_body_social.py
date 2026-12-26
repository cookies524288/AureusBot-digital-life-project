"""English translations for runtime configuration metadata in selected sections."""

TRANSLATIONS: dict[str, str] = {
    "身体信号的可调参数（aureus.toml 的 [body]，设计见 04 号文档、D53）。": (
        "Tunable bodily-signal parameters (`[body]` in `aureus.toml`; design in "
        "document 04 and D53)."
    ),
    "每个信号都有自己的开关（D5）。": "Each signal has its own switch (D5).",
    "心跳的配置（aureus.toml 的 [heartbeat]，设计见 docs/10-decisions.md 的 D41）。": (
        "Heartbeat configuration (`[heartbeat]` in `aureus.toml`; see D41 in "
        "`docs/10-decisions.md`)."
    ),
    "增量记忆索引和按关键词召回的开关与上限（D80）。": (
        "Switches and limits for incremental memory indexing and keyword-based retrieval (D80)."
    ),
    "精力调节": "Energy regulation",
    "是否根据剩余额度调节活动。": "Whether to regulate activity according to the remaining budget.",
    "用户预留比例": "User-reserved fraction",
    "留出多大比例的额度供用户对话使用。": (
        "Fraction of the allowance reserved for conversations with the user."
    ),
    "身体状态提示": "Bodily-state context",
    "回复前是否把当下的身体状态告诉模型。": (
        "Whether to provide the model with current bodily state before replying."
    ),
    "节省档门槛": "Conserve-tier threshold",
    "剩余精力低于这个比例时进入节省档。": (
        "Enter conserve tier when remaining energy falls below this fraction."
    ),
    "低电量门槛": "Low-energy threshold",
    "剩余精力低于这个比例时进入低电量档。": (
        "Enter low-energy tier when remaining energy falls below this fraction."
    ),
    "透支保护门槛": "Overdraw-protection threshold",
    "剩余精力低于这个比例时启动透支保护。": (
        "Enable overdraw protection when remaining energy falls below this fraction."
    ),
    "疲劳调节": "Fatigue regulation",
    "按近期成功送达的聊天回复计算疲劳，每轮计 3 点。": (
        "Calculate fatigue from recently delivered chat replies; each round adds 3 points."
    ),
    "疲劳统计时段（分钟）": "Fatigue lookback window (minutes)",
    "计算疲劳时回看最近多少分钟的聊天回复。": (
        "How many recent minutes of chat replies to consider when calculating fatigue."
    ),
    "满疲劳点数": "Points for maximum fatigue",
    "扣除免计点数后，剩余负荷达到这么多点时疲劳为 100%。": (
        "Fatigue reaches 100% when remaining load after free points reaches this value."
    ),
    "疲劳免计点数": "Fatigue-free points",
    "从衰减后的负荷中扣除这么多点。范围 0–1000，默认 4。": (
        "Subtract this many points from decayed load. Range 0–1000; default 4."
    ),
    "疲劳恢复半衰期（分钟）": "Fatigue recovery half-life (minutes)",
    "每轮聊天产生的负荷每过这么久减半。范围大于 0 到 1440 分钟，默认 8。": (
        "Chat load halves after this interval. Range greater than 0 to 1440 minutes; default 8."
    ),
    "高疲劳门槛": "High-fatigue threshold",
    "疲劳值达到多少算偏高。": "Fatigue level considered high.",
    "用户来信跳过疲劳合并": "Bound-user messages bypass fatigue batching",
    "绑定用户来信可立即开始回复。": (
        "Incoming messages from the bound user may start a reply immediately."
    ),
    "疲劳合并等待（秒）": "Fatigue batching wait (seconds)",
    "疲劳时等多少秒，把收到的消息合在一起回。": (
        "How many seconds to wait during fatigue before replying to received messages as a batch."
    ),
    "压力调节": "Stress regulation",
    "是否根据调用失败情况计算压力。": "Whether to calculate stress from call failures.",
    "压力统计次数": "Stress lookback calls",
    "计算压力时参考最近多少次调用。": "How many recent calls to consider when calculating stress.",
    "高压力门槛": "High-stress threshold",
    "压力值达到多少算偏高。": "Stress level considered high.",
    "高压力降档": "Lower tier under high stress",
    "压力偏高时是否降低回复档位。": "Whether to lower the reply tier when stress is high.",
    "全局无聊值": "Global boredom",
    "独处过久时主动找事或找人聊天。": (
        "Proactively find something to do or someone to talk to after being idle for too long."
    ),
    "无聊上涨时间常数": "Boredom growth time constant",
    "小时数越小，闲下来时无聊值涨得越快。": "Fewer hours means boredom rises faster while idle.",
    "无聊行动阈值": "Boredom action threshold",
    "达到此比例时评估可以做的事。": "Evaluate possible actions when this fraction is reached.",
    "解闷行动冷却": "Boredom-action cooldown",
    "同类成功行动之间至少等待的分钟数。": (
        "Minimum minutes between successful actions of the same kind."
    ),
    "解闷行动复评间隔": "Boredom-action retry interval",
    "行动未完成后重新评估该动作需等待的分钟数。": (
        "Minutes to wait before reevaluating an action that did not complete."
    ),
    "夜间允许解闷行动": "Allow boredom-driven action at night",
    "在夜间低谷也允许无聊驱动发起行动。": (
        "Allow boredom to initiate actions during the nighttime low point."
    ),
    "会话心流": "Session flow",
    "从近期连续互动计算该会话的兴致。": (
        "Calculate session enthusiasm from recent continuous interaction."
    ),
    "心流半衰期（分钟）": "Flow half-life (minutes)",
    "停止互动后，兴致降到一半所需的时间。": "Time for enthusiasm to halve after interaction stops.",
    "高心流门槛": "High-flow threshold",
    "兴致达到该比例时视为偏高。": "Enthusiasm is considered high at this fraction.",
    "情绪影响表达": "Emotion affects expression",
    "用心情、激素与会话心流调节回复快慢、表情和分段。": (
        "Use mood, hormones, and session flow to regulate reply speed, emoji, and segmentation."
    ),
    "睡眠节律": "Sleep rhythm",
    "夜间放慢检查节奏，不影响预算换日。跨午夜时将开始时间设在结束时间之后。": (
        "Slow night checks independently of budget resets. Start after the end hour to "
        "span midnight."
    ),
    "夜间开始时间": "Night period start",
    "每天几点开始夜间作息。": "Hour at which nighttime schedule begins each day.",
    "夜间结束时间": "Night period end",
    "每天几点结束夜间作息。": "Hour at which nighttime schedule ends each day.",
    "夜间心跳间隔（秒）": "Nighttime heartbeat interval (seconds)",
    "夜间采用此值和普通心跳间隔中较长的一个。新消息仍可唤醒。": (
        "Use the longer of this and the normal interval at night. New messages can still "
        "wake Aureus."
    ),
    "身体采样": "Body sampling",
    "是否定期记录身体状态。": "Whether to record bodily state periodically.",
    "采样间隔（秒）": "Sampling interval (seconds)",
    "两次身体状态采样之间相隔多少秒。": "Seconds between bodily-state samples.",
    "样本保留期（天）": "Sample retention (days)",
    "身体状态的历史读数保存多少天。": "How many days to retain historical bodily-state readings.",
    "念头": "Thoughts",
    "允许自动记录并继续推进短期念头（来自探索收获、夜间反思与空闲联想）。": (
        "Allow automatically recording and pursuing short-term thoughts from exploration "
        "findings, nightly reflection, and idle associations."
    ),
    "同时保留念头上限": "Maximum active thoughts",
    "超限时放下热情最低、最久未碰的旧念头。": (
        "When over the limit, drop the least enthusiastic thought untouched for the longest time."
    ),
    "念头热情半衰期（小时）": "Thought enthusiasm half-life (hours)",
    "经过这么久未推进，念头热情减半；跌破门槛后自动放下。": (
        "Enthusiasm halves after this long without progress; "
        "thoughts below the threshold are dropped."
    ),
    "备忘录": "Memos",
    "允许长期记录并手动维护正在推进的事项，不会按时间过期。": (
        "Allow long-term manual notes for ongoing tasks; memos never expire by age."
    ),
    "备忘录条数上限": "Maximum memo items",
    (
        "所有会话共用此上限。满额时新增会替换最久未更新的一条。"
        "降低上限前先核对清单，确认后永久删除列出的备忘录。"
        "已有条数超出上限时保留全部备忘录，暂停新增，仍可编辑和删除。"
    ): (
        "All sessions share this limit. At capacity, adding a memo replaces the least recently "
        "updated entry. Review the list before lowering the limit. Confirmation permanently "
        "deletes the listed memos. Above capacity, keep all entries and pause additions. "
        "Edits and deletions remain available."
    ),
    "空闲冲动竞争": "Idle-impulse arbitration",
    "按当下状态选择空闲行为，关闭时恢复原有顺序。": (
        "Choose idle behavior based on current state; when off, restore the original order."
    ),
    "空闲行动最低分": "Minimum idle-action score",
    "没有候选达到此分时保持安静。": "Remain quiet if no candidate reaches this score.",
    "重复行动扣分": "Repeated-action penalty",
    "近期完成过的同类行动分数暂时降低。": (
        "Temporarily lower scores for actions of the same kind completed recently."
    ),
    "冲动分数浮动": "Impulse score jitter",
    "为接近的候选分数添加轻微随机浮动。": "Add slight random jitter to close candidate scores.",
    "旧消息过期间隔（秒）": "Stale-message interval (seconds)",
    (
        "超过此时长的未读优先来信和被抢占退回的旧批次不再作为新消息自动触发回复；设为 0 "
        "表示不按时长过期。"
    ): (
        "Unread priority messages and preempted batches older than this are no longer treated as "
        "new messages that automatically trigger replies; set to 0 to disable age-based expiry."
    ),
    "心跳间隔（秒）": "Heartbeat interval (seconds)",
    "程序每隔多少秒检查一次待处理的事。": (
        "How often, in seconds, the program checks for pending work."
    ),
    "状态变化记录": "Record state changes",
    "是否把认知状态的变化记进时间线。": (
        "Whether changes in cognitive state are recorded in the timeline."
    ),
    "关机等待上限（秒）": "Shutdown grace limit (seconds)",
    "关机时最多给正在执行的任务多少秒收尾。": (
        "Maximum seconds allowed for running tasks to finish during shutdown."
    ),
    "单轮思考时限（秒）": "Per-round thinking deadline (seconds)",
    "从开始思考计时，超时只结束生成，不发送假回复。填 0 关闭；保存后重启生效。": (
        "Start timing when thinking begins; on timeout, stop generation without sending a fake "
        "reply. Set to 0 to disable. Takes effect after restart."
    ),
    "常规对话条数": "Regular conversation history length",
    "平时回复时可以参考最近多少条对话。": (
        "Number of recent conversation messages available as context for regular replies."
    ),
    "表情等待宽限（秒）": "Emoji-selection grace period (seconds)",
    "正文就绪后最多等多久让表情一起发。超过时先发文字；启用补发后，仍可在本轮稍后发表情。": (
        "Maximum wait after text is ready to send an emoji with it. After this, send text first; "
        "if follow-up is enabled, the emoji may still be sent later in the round."
    ),
    "表情取消等待（秒）": "Emoji-cancellation wait (seconds)",
    "取消表情选择后最多再等多久；超时只发文字。": (
        "Maximum wait after cancelling emoji selection; on timeout, send text only."
    ),
    "自主翻阅和特别关心调整": "Autonomous inbox browsing and special-interest adjustment",
    "允许自主翻阅收件箱，并由规划器调整特别关心；关闭后仍会因重要来信唤醒。": (
        "Allow autonomous inbox browsing and let Planner adjust special interests; important "
        "incoming messages can still wake it when disabled."
    ),
    "自主翻阅条数上限": "Autonomous browsing message limit",
    (
        "每轮每会话最多读这么多条最新未读，回复针对这批；更早没读到的自动标已读，不堆积。"
        "优先来信单独处理。保存后重启生效。"
    ): (
        "Maximum latest unread messages to read per session per round; reply to this batch. Older "
        "unread messages not read are automatically marked read, so they do not accumulate. "
        "Priority messages are handled separately. Takes effect after restart."
    ),
    "会话驻留时长（秒）": "Session residence duration (seconds)",
    "回复后留在当前会话继续接收消息的时间；设为零关闭，其他值为三十到三千六百秒。": (
        "How long to remain in the current session after replying to receive more messages; set "
        "to zero to disable, otherwise use 30–3600 seconds."
    ),
    "优先读取点名消息": "Prioritize mentions",
    "优先读取提及自己或特别关心联系人的消息；不会授予抢占当前思考的权限。": (
        "Prioritize messages mentioning the Bot or special-interest contacts; this does not grant "
        "permission to preempt current thinking."
    ),
    "高优先级消息跨会话插队": "Cross-session handoff for high-priority messages",
    "发完当前回复后，优先处理其他会话的高优先级消息，再返回原会话。关闭后按正常会话顺序排队。": (
        "After the current reply is sent, handle high-priority messages in other sessions first, "
        "then return to the original session. When disabled, queue in normal session order."
    ),
    "消息防抖档位": "Message-debounce mode",
    (
        "合并同一会话短时间内连续来信的等待档位：关闭不等待；快速安静 1 秒、活跃 3 秒、同人 1 秒、"
        "换人 0.5 秒；自然 2/5/2/0.5 秒；沉稳 4/7/4/2 秒。三档共用规则：裸图开批至少 4 秒，"
        "批次内纯表情包不延长，整批最多 8 秒，@或提及最多 1 秒。群聊和私聊共用一个档位。"
        "保存后重启生效。"
    ): (
        "Wait profile for batching consecutive messages received close together in the same "
        "session: off means no wait; fast uses 1s quiet, 3s active, 1s same sender, 0.5s sender "
        "change; natural uses 2/5/2/0.5s; steady uses 4/7/4/2s. Shared rules for all three "
        "profiles: image-only batches start after at least 4s, emoji-only messages within a batch "
        "do not extend it, the whole batch is limited to 8s, and @mentions to 1s. Group and "
        "private chats share one profile. Takes effect after restart."
    ),
    "快速": "Fast",
    "自然": "Natural",
    "关闭": "Off",
    "沉稳": "Steady",
    "快速反应模式": "Fast-response mode",
    (
        "开启时规划器使用流式请求，思考期间的新消息可以打断并带上新消息重来；"
        "关闭后规划器不被打断，只按防抖等待。保存后重启生效。"
    ): (
        "When enabled, Planner uses streaming requests; new messages during thinking can "
        "interrupt and restart with the new message. When disabled, Planner is not interrupted "
        "and only waits according to debounce. Takes effect after restart."
    ),
    "打断重来上限": "Maximum interrupt-and-restart count",
    (
        "一轮规划最多因新消息打断重来几次，范围 0–20；0 表示从不打断。用尽后本轮不再打断，"
        "保证最终回复。保存后重启生效。"
    ): (
        "Maximum interrupt-and-restart attempts due to new messages per planning round; range "
        "0–20. 0 means never interrupt. Once exhausted, do not interrupt again in this round, "
        "ensuring a final reply. Takes effect after restart."
    ),
    "空闲联想": "Idle association",
    "空闲时从记忆和黑话中联想念头。": (
        "During idle periods, form thoughts from memories and jargon."
    ),
    "联想间隔": "Association interval",
    "两次空闲联想取材之间至少相隔的分钟数。": (
        "Minimum minutes between material gathering for idle associations."
    ),
    "子代理任务派发": "Subagent task dispatch",
    (
        "给 Planner 提供 subagent 工具：把自包含的查询或整理任务交给子代理，"
        "子代理在独立上下文里多轮调用被授权的工具，只把结论交还给 Planner。"
    ): (
        "Provide Planner with the `subagent` tool to delegate self-contained research or "
        "organization tasks. The subagent makes multiple calls to authorized tools in an "
        "independent context and returns only conclusions to Planner."
    ),
    "子代理使用器官": "Subagent organ",
    (
        "可选：指定子代理执行多轮工具调用时使用的器官名；留空时默认复用 planner 器官。"
        "保存后重启生效。"
    ): (
        "Optional organ for subagent multi-turn tool calls; leave blank to reuse the `planner` "
        "organ. Takes effect after restart."
    ),
    "高级子代理": "Advanced subagents",
    (
        "子代理改为在后台运行：派发后立刻返回任务id，Bot可以继续聊天，"
        "子代理结束时结论作为一条新消息送回并唤醒Planner；同时提供查看和终止后台任务的工具。"
        "需要先开启“子代理任务派发”。"
    ): (
        "Run subagents in the background: dispatch returns a task ID immediately so the Bot can "
        "continue chatting. On completion, return the conclusion as a new message and wake "
        "Planner. Also provide tools to inspect and cancel background tasks. Requires “Subagent "
        "task dispatch” to be enabled first."
    ),
    "规划上下文目标（Token）": "Planner context target (tokens)",
    (
        "0 按可用模型的窗口自动计算，未知时按 12000 估算。正整数可手动指定目标。"
        "为保留近期原文和摘要，实际输入可超过目标，但不会突破已知输入上限。"
        "上下文越长，模型用量可能越高。"
    ): (
        "Zero uses the available models' windows, estimating 12,000 tokens for unknown routes. "
        "A positive integer sets the target manually. Recent originals and the summary can "
        "exceed this target within known input limits. Longer contexts can increase model usage."
    ),
    "规划工具轮数上限": "Maximum planner-tool rounds",
    "一轮思考中最多执行多少轮工具查询，达到上限后停止继续查询。": (
        "Maximum tool-query rounds in one thinking round; stop querying when the limit is reached."
    ),
    "规划工具执行预算（秒）": "Planner-tool execution budget (seconds)",
    "限制规划工具执行时间的累计值，不含规划模型调用；设为零关闭此预算。": (
        "Limit cumulative planner-tool execution time, excluding planner-model calls; set to zero "
        "to disable this budget."
    ),
    "每轮规划工具上限": "Planner-tool limit per round",
    "一次规划响应最多允许执行多少个工具调用。": (
        "Maximum tool calls allowed in one planning response."
    ),
    "本次规划工具总上限": "Total planner-tool limit per run",
    "一次思考的所有规划轮次合计最多执行多少个工具调用。": (
        "Maximum total tool calls across all planning rounds in one thinking run."
    ),
    "重复规划工具上限": "Planner duplicate-call limit",
    "同一工具与同一参数最多允许重复调用多少次，避免无限查询。": (
        "Maximum repetitions of the same tool with the same arguments, preventing "
        "unbounded queries."
    ),
    "伪 CLI 每页消息数": "Pseudo-CLI messages per page",
    "Planner 与 Replyer 当前屏幕显示的会话消息数。": (
        "Number of conversation messages currently displayed on Planner and Replyer's screen."
    ),
    "大厅自然巡检间隔（分钟）": "Natural lobby-check interval (minutes)",
    "空闲后查看大厅。设为 0 时，仅新的未读消息触发常规巡检，不重复查看同一批未读。": (
        "Check the lobby after idle time. At zero, only fresh unread messages trigger a routine "
        "check. The same unread messages do not trigger another check."
    ),
    "大厅统一唤醒": "Unified lobby wake-up",
    "常规巡检和主动联系由大厅统一判断。收获、反思或临期话题可提前唤醒，但不打断等待。": (
        "The lobby decides on routine browsing and outreach together. New findings, reflections "
        "or urgent topics may wake it early while respecting explicit waits."
    ),
    "会话亲和度偏好": "Conversation affinity preference",
    "主动聊天时优先选择亲和度较高的 QQ 会话。关闭后仍显示亲和度。": (
        "Prefer QQ conversations with higher affinity when initiating a chat. "
        "The score stays visible when this preference is off."
    ),
    "短期记忆容量": "Short-term memory capacity in groups",
    (
        "每条对话或行动结果占一组。同次浏览同帖的新增内容每五条一组。"
        "达到容量或超过规划目标的一半时，空闲时整理较早经历，保留原件。默认 50 组。保存后重启生效。"
    ): (
        "Each chat or action result uses one group. Every five new items viewed on a Qzone post "
        "share a group per visit. Idle work summarizes older experiences at capacity or half the "
        "Planner target, keeping originals. Default 50 groups. Takes effect after restart."
    ),
    "保留近期经历组数": "Recent experience groups to protect",
    (
        "整理后完整保留最近这些组中的原件。规划时优先保留它们和中期滚动摘要。"
        "须小于短期记忆容量。默认 20 组。保存后重启生效。"
    ): (
        "Protect every original in the newest groups. Planner gives them priority alongside "
        "the rolling summary. Must be below short-term capacity. "
        "Default 20. Takes effect after restart."
    ),
    "记住行动结果": "Remember action outcomes",
    (
        "将空间操作、日程变化、探索结果和主动联系的回应情况记入短期记忆。"
        "可能增加后台整理次数。关闭后保留已有记录和近期活动。保存后重启生效。"
    ): (
        "Keep Qzone actions, agenda changes, exploration outcomes and responses to proactive "
        "contact in short-term memory. This can increase background compaction. Turning it off "
        "preserves existing records and recent activity. Takes effect after restart."
    ),
    "中期滚动摘要字数上限": "Mid-term rolling summary character limit",
    "将较早经历整理成一条中期摘要，目标字数为上限的八分之五。默认 1600。保存后重启生效。": (
        "Roll older experiences into one mid-term summary with a target length of "
        "five eighths of this limit. Default 1600. Takes effect after restart."
    ),
    "反馈统计": "Feedback statistics",
    "是否根据过去的结果统计反馈。": "Whether to track feedback based on past outcomes.",
    "反馈统计窗口": "Feedback window",
    "统计时最多参考最近多少次结果。": "Maximum number of recent outcomes to consider.",
    "样本下限": "Minimum sample count",
    "至少积累多少次结果，系统才认为样本足够。": (
        "Minimum number of outcomes before the system considers the sample sufficient."
    ),
    "回复参考人物资料": "Use person records in replies",
    "是否在正常回复时带上与当前对话有关的迁入人物资料；关闭后仍可查看来源。": (
        "Whether to include migrated person records relevant to the current conversation in "
        "regular replies; source remains viewable when disabled."
    ),
    "回复里的人物历史条数": "Person-history items in replies",
    "回复上下文里最多带几条这个人的迁移资料，范围 1–20。": (
        "Maximum migrated records for this person in reply context; range 1–20."
    ),
    "回复使用本地人物别名": "Use locally maintained person aliases in replies",
    "回复检索人物资料时，是否也用本地维护的别名匹配人物。": (
        "Whether to match people using locally maintained aliases when retrieving person "
        "records for replies."
    ),
    "回复使用本地画像修订": "Use local profile edits in replies",
    "关闭只影响回复使用本地画像正文或证据覆盖；网页仍保留维护记录。": (
        "Disabling affects only use of locally edited profile text or evidence overrides in "
        "replies; the web UI still retains maintenance history."
    ),
    "好感调节": "Affinity regulation",
    "是否根据互动经历调整好感。": "Whether to adjust affinity based on interactions.",
    "用户初始好感": "Initial user affinity",
    "首次建立用户资料时采用的好感值。": (
        "Affinity value used when the user's profile is first created."
    ),
    "陌生人初始好感": "Initial stranger affinity",
    "初次遇到陌生人时采用的好感值。": "Affinity value used when first encountering a stranger.",
    "夸奖增量": "Praise increase",
    "受到夸奖后好感增加多少。": "How much affinity increases after praise.",
    "冒犯减量": "Offense decrease",
    "受到冒犯后好感减少多少。": "How much affinity decreases after an offense.",
    "拒绝减量": "Rejection decrease",
    "被拒绝后好感减少多少。": "How much affinity decreases after rejection.",
    "日常互动增量": "Daily interaction increase",
    "当天有过交流时好感增加多少。": "How much affinity increases after interaction during the day.",
    "每日增幅上限": "Daily increase cap",
    "一天内好感最多可以增加多少。": "Maximum amount affinity can increase in one day.",
    "每日降幅上限": "Daily decrease cap",
    "一天内好感最多可以减少多少。": "Maximum amount affinity can decrease in one day.",
    "共情基础量": "Base empathy amount",
    "计算一次共情反应时采用的起始强度。": (
        "Starting intensity used to calculate one empathy response."
    ),
    "好感系数下限": "Minimum affinity factor",
    "好感很低时，计算共情至少使用这个系数。": (
        "Minimum factor used when calculating empathy at very low affinity."
    ),
    "心情半衰期（秒）": "Mood half-life (seconds)",
    "心情偏离平常水平的幅度减半需要多少秒。": (
        "Seconds required for mood deviation from its usual level to halve."
    ),
    "激素影响权重": "Hormone influence weight",
    "激素变化对心情有多大影响。": "How strongly hormone changes affect mood.",
    "成功增量": "Success increase",
    "一次成功让心情提高多少。": "How much one success raises mood.",
    "失败减量": "Failure decrease",
    "一次失败让心情降低多少。": "How much one failure lowers mood.",
    "单次变化上限": "Maximum single change",
    "一件事最多能让心情改变多少。": "Maximum mood change caused by one event.",
    "压力影响权重": "Stress influence weight",
    "压力对心情的下拉作用有多强。": "How strongly stress lowers mood.",
    "谨慎门槛": "Caution threshold",
    "心情低于多少时进入谨慎状态。": "Mood level below which cautious state begins.",
    "恢复门槛": "Recovery threshold",
    "心情回升到多少时退出谨慎状态。": "Mood level at which cautious state ends.",
    "每人待办上限": "Open-item limit per person",
    "同一个人的未完成事项达到上限时，新的承诺不会记入日程。": (
        "Stop recording new commitments once this person has this many open items."
    ),
    "最远到期日（天）": "Farthest due date (days)",
    "更远的承诺仍会记录，但不保存截止时间。": "Store later commitments with no due date.",
    "逾期宽限期（天）": "Overdue grace period (days)",
    "到期后再等多少天才标为过期。": (
        "Number of days after the due date before an item is marked expired."
    ),
    "回复待办条数": "Open items included in reply",
    "回复时最多带上多少条相关待办。": (
        "Maximum number of relevant open items to include in a reply."
    ),
    "兴趣管理": "Interest management",
    "可以只记录和调整兴趣。开启自主探索前须先开启此项，关闭前请先停止探索。": (
        "Enable interest management before exploration. Stop exploration before disabling this."
    ),
    "活跃兴趣上限": "Maximum active interests",
    "同时可以保留多少个活跃兴趣。": "Number of active interests that may be retained at once.",
    "每日兴趣变更上限": "Daily interest-change limit",
    "一天最多自行调整兴趣多少次。": (
        "Maximum number of times interests may be adjusted autonomously per day."
    ),
    "自主探索": "Autonomous exploration",
    "空闲时可向搜索服务发送兴趣关键词、读取外部网页，并调用总结模型，可能产生费用。": (
        "Idle searches may send interest keywords, read external pages and incur summarizer costs."
    ),
    "搜索服务": "Search provider",
    "探索时使用哪个搜索服务。": "Search service used during exploration.",
    "不使用搜索服务": "No search service",
    "SearXNG 搜索": "SearXNG search",
    "搜索服务地址": "Search service URL",
    "填写 SearXNG 的完整搜索地址，例如 https://search.example.com/search。": (
        "Enter the full SearXNG search URL, for example https://search.example.com/search."
    ),
    "每日探索上限": "Daily exploration limit",
    "一天最多发起多少次探索。": "Maximum explorations initiated per day.",
    "探索间隔下限（小时）": "Minimum exploration interval (hours)",
    "两次探索至少相隔多少小时。": "Minimum number of hours between explorations.",
    "搜索结果上限": "Search-result limit",
    "一次探索最多查看多少条搜索结果。": (
        "Maximum number of search results to inspect in one exploration."
    ),
    "网页读取超时（秒）": "Webpage-read timeout (seconds)",
    "读取一个网页最多等待多少秒。": "Maximum seconds to wait for one webpage read.",
    "网页体积上限（字节）": "Webpage size limit (bytes)",
    "读取一个网页时最多接收多少字节。": "Maximum bytes to receive when reading a webpage.",
    "网页字数上限": "Webpage character limit",
    "每个网页最多提取多少字符作为资料。": (
        "Maximum number of characters extracted from each webpage as source material."
    ),
    "发现分享期限（天）": "Finding-sharing window (days)",
    "多少天以内的探索发现可以在对话中分享。": (
        "How recent an exploration finding must be to share in conversation, in days."
    ),
    "节省档对话条数": "Conversation history in conserve tier",
    "节省精力时可以参考最近多少条对话。": (
        "Number of recent messages available as context when conserving energy."
    ),
    "低电量对话条数": "Conversation history in low-energy tier",
    "低电量时可以参考最近多少条对话。": (
        "Number of recent messages available as context at low energy."
    ),
    "分条回复": "Segment replies",
    "允许把一次回复拆成多条消息发出。": "Allow one reply to be delivered as multiple messages.",
    "不分段的最长短回复": "Maximum short reply sent as one segment",
    "清理格式标记后不超过此字数时整条发送。填 0 关闭；保存后重启生效。": (
        "Send as one message when no longer than this after formatting markers are removed. Set "
        "to 0 to disable. Takes effect after restart."
    ),
    "聊天提醒": "Chat reminders",
    "允许建立、查看和取消自己的提醒。到期后重新判断是否开口，不保证一定发消息。": (
        "Allow the Bot to create, view, and cancel its reminders. Reassess whether to speak when "
        "due; sending a message is not guaranteed."
    ),
    "主人的限时叮嘱": "Owner's timed nudge",
    "验证过的主人可在私聊里给获准会话留叮嘱。该会话实际发言成功后，这条叮嘱就用掉。": (
        "A verified owner may leave a nudge in a DM for an authorized session. The nudge is "
        "consumed after the Bot successfully speaks in that session."
    ),
    "稍后回看与续话": "Review later and continue conversation",
    "允许等一会儿再看本会话，也可以在正文送达后再看一次。新来信会取消原来的等待。": (
        "Allow checking this session again after a delay, including another check after the body "
        "is delivered. New incoming messages cancel the existing wait."
    ),
    "查询 QQ 群": "Look up QQ groups",
    "主人私聊可问账号所在的群；群友只能按完整群名或群号确认当前群，不能列群。": (
        "The owner can ask in a DM which groups an account belongs to; group members can identify "
        "only the current group by its full name or ID, not list groups."
    ),
    "查询通用梗": "Look up general memes",
    "只查内置和本机补充的公开释义；未收录时不猜，也不联网。": (
        "Search only built-in and locally added public definitions; do not guess or access the "
        "network when no entry is found."
    ),
    "自定义梗词典": "Custom meme glossary",
    "这里只显示本机补充的条数。要添加或更改释义，请编辑数据目录的 config/aureus.toml。": (
        "Shows only the number of locally added entries. To add or edit definitions, modify "
        "`config/aureus.toml` in the data directory."
    ),
    "此项只能在本机配置文件修改。": (
        "This setting can only be changed in the local configuration file."
    ),
    "受托发送素材": "Send authorized assets",
    "只发送维护者给当前 QQ 会话放行的普通图片或文件。开启不代表能访问任意本机文件。": (
        "Send only ordinary images or files that the maintainer authorized for the current QQ "
        "session. Enabling this does not grant access to arbitrary local files."
    ),
    "回复条数上限": "Maximum reply segments",
    "一次回复最多拆成多少条。": "Maximum number of messages into which one reply may be split.",
    "旧草稿核对宽限（分钟）": "Grace period for checking old drafts (minutes)",
    "启动后核对超过宽限的未结清草稿，只检查已记录内容与回执，不自动补发。": (
        "After startup, check unsettled drafts older than the grace period; verify recorded "
        "content and receipts only, without automatically resending."
    ),
    "分段失败停止后续": "Stop remaining segments after failure",
    "文字段投递失败时停止本轮尚未发送的后续段，不自动重试。": (
        "If text-segment delivery fails, stop unsent later segments in this round; do not "
        "automatically retry."
    ),
    "高优先级来信抢占后台思考": "High-priority messages preempt background thinking",
    "提及或特别关心来信可取消后台思考。": (
        "Mentions and special-interest messages may cancel background thinking."
    ),
    "新来信催促未发完的分段": "New messages hurry remaining segments",
    "同一会话来信时缩短剩余分段的等待。": (
        "Shorten the wait for remaining segments when a new message arrives in the same session."
    ),
    "催促后的单段最大延迟（秒）": "Maximum per-segment delay after a nudge (seconds)",
    "新来信后每段最多等待多久。": "Maximum wait per segment after a new incoming message.",
    "分段打字延迟": "Typing delay for segmented replies",
    "模拟输入后续分段所需的用时。保存后重启生效。": (
        "Simulate the time needed to type subsequent segments. Takes effect after restart."
    ),
    "同一原件只引用一次": "Quote each original only once",
    "以 QQ 投递回执记录已成功引用的原件。": (
        "Use QQ delivery receipts to track originals that were quoted successfully."
    ),
    "再审升级次数": "Review-escalation threshold",
    "达到此次数后增加收敛提示。": "Add a convergence prompt after this many reviews.",
    "再审上限": "Maximum reviews",
    "达到上限后关闭本轮的再审标记。": (
        "Disable the review marker for this round after reaching the limit."
    ),
    "再审窗口": "Review window",
    "单位秒。": "Unit: seconds.",
    "群聊空闲翻阅等待（秒）": "Group-chat idle wait before browsing (seconds)",
    "收件箱巡检前需要连续空闲多久。设为 0 表示无需空闲等待，统一唤醒仍遵守大厅的等待期限。": (
        "Required idle time before inbox patrol. Zero removes the idle delay. Unified wake-up "
        "still honors an explicit lobby wait."
    ),
    "私聊事实边界": "Private-chat fact boundary",
    "在私聊中提醒区分已确认事实与猜测。": (
        "In private chats, remind the model to distinguish confirmed facts from guesses."
    ),
    "自主反思": "Autonomous reflection",
    "有新经历且自然空闲时可反思，白天和夜间均可进行。": (
        "Reflect on new experience during natural idle time, day or night."
    ),
    "每日反思上限": "Daily reflection limit",
    "每个预算日最多调用几次反思模型，默认凌晨四点换日。": (
        "Limit reflection calls per budget day. The day starts at 04:00 by default."
    ),
    "反思间隔（小时）": "Reflection cooldown (hours)",
    "两次反思调用之间至少经过的时间，重启和换日不重置。": (
        "Minimum elapsed time between calls, including restarts and budget day changes."
    ),
    "反思回顾时长（小时）": "Reflection lookback (hours)",
    "只考虑最近这段时间内未用于反思的真实经历。": (
        "Only consider unused experience from this recent interval."
    ),
    "自动引用较远的回复目标": "Automatically quote a more distant reply target",
    "只影响 auto；规划器显式 always/never 优先。不支持引用的通道和非文字动作不会引用。": (
        "Affects `auto` only; explicit Planner `always`/`never` takes precedence. Channels "
        "without quote support and non-text actions do not quote."
    ),
    "自动引用消息距离": "Automatic-quote message distance",
    "目标之后同会话普通消息达到此数量时引用，范围 1–100；默认 8。": (
        "Quote when this number of ordinary messages in the same session have followed the "
        "target; range 1–100, default 8."
    ),
    "自动引用时间阈值（秒）": "Automatic-quote age threshold (seconds)",
    "QQ 群聊中，目标消息发出这么多秒后自动引用。范围 0–86400，默认 120。"
    "设为 0 仅关闭时间判断。QQ 私聊不按时间自动引用。": (
        "In QQ groups, quote a message after this many seconds. Range 0–86400, default 120. "
        "Set to 0 to disable only the time condition. Private QQ chats ignore message age."
    ),
    "分段打字速度倍率": "Segment typing-speed multiplier",
    "仅在分段打字延迟启用时生效。1 保持原速，2 表示用时减半。保存后重启生效。": (
        "Applies only when segmented typing delay is enabled. 1 keeps normal speed; 2 halves the "
        "duration. Takes effect after restart."
    ),
    "每个汉字用时（秒）": "Typing time per Chinese character (seconds)",
    "计算后续分段的打字时间时，每个汉字累加的秒数。保存后重启生效。": (
        "Seconds added for each Chinese character when calculating typing time for later "
        "segments. Takes effect after restart."
    ),
    "每个其他字符用时（秒）": "Typing time per other character (seconds)",
    "计算后续分段的打字时间时，每个非汉字字符累加的秒数。保存后重启生效。": (
        "Seconds added for each non-Chinese character when calculating typing time for later "
        "segments. Takes effect after restart."
    ),
    "随机延迟下限（秒）": "Random-delay minimum (seconds)",
    "每个后续分段额外等待的最少秒数。保存后重启生效。": (
        "Minimum extra wait for each subsequent segment. Takes effect after restart."
    ),
    "随机延迟上限（秒）": "Random-delay maximum (seconds)",
    "每个后续分段额外等待的最多秒数。保存后重启生效。": (
        "Maximum extra wait for each subsequent segment. Takes effect after restart."
    ),
    "设定变更提示": "Persona-change prompt",
    "回复时提醒模型你修改过哪些人设层。": (
        "When replying, remind the model which persona layers you changed."
    ),
    "此项需编辑本机配置文件。": "Edit the local configuration file to change this setting.",
    "此参数只能编辑本机配置文件。": (
        "This parameter can only be changed in the local configuration file."
    ),
    "调整此项需编辑本机配置文件。": "Edit the local configuration file to adjust this setting.",
    "记忆索引": "Memory index",
    "是否为记忆建立可搜索的索引。": "Whether to build a searchable index for memories.",
    "记录长期亲历事件": "Record lived episodes in long-term memory",
    (
        "记录新收到的定向空间评论、已确认的互动、完成的约定和探索收获，供日后按主题或日期查找。"
        "关闭后保留已有记录，常规探索收获仍会进入索引。重启后生效。"
    ): (
        "Record new directed Qzone comments, confirmed interactions, completed commitments and "
        "exploration findings for later retrieval by topic or date. Turning it off preserves "
        "existing records and ordinary finding indexing. Takes effect after restart."
    ),
    "回复记忆检索": "Memory retrieval for replies",
    "回复时是否允许查找长期记忆，包括规划工具查询。": (
        "Allow reply-time long-term retrieval, including Planner tool requests."
    ),
    "规划前自动召回": "Automatic retrieval before planning",
    "开启自然联想和发送者简略画像。关闭后仍可响应明确的回忆提示或工具请求。": (
        "Enable natural association and brief sender profiles. Explicit cues and tools "
        "still work when off."
    ),
    "关系图谱检索": "Relationship-graph retrieval",
    "允许检索关系图中的人物和关联证据作为回复参考。": (
        "Allow people and relationship evidence from the graph to be retrieved as reply context."
    ),
    "人工召回评价": "Manual recall feedback",
    "评价已投递回复的记忆依据。标为有用可提高后续排序，标为无用可降低排序。": (
        "Rate the memory basis for a delivered reply. Marking it useful raises its future "
        "ranking; marking it not useful lowers the ranking."
    ),
    "允许可逆移除记忆资料": "Allow reversible removal of memory material",
    "是否开放对记忆资料的移除与撤销操作；不是删除原始记录。": (
        "Whether to allow removal and restoration of memory material; this does not delete "
        "original records."
    ),
    "记忆检索上限": "Memory retrieval limit",
    "一次最多找回多少条相关记忆。": "Maximum number of relevant memories to retrieve at once.",
    "自然召回条数": "Heuristic retrieval count",
    "每轮规划前自动召回的记忆和事实合计最多多少条，范围 1–20。简略画像单独计数。": (
        "Maximum combined number of memories and facts recalled automatically before each "
        "planning round (1–20). Brief profiles count separately."
    ),
    "简略画像条数": "Brief profile count",
    "每轮规划前最多提供几位已认识发送者的画像，范围 0–5，0 关闭。": (
        "Maximum number of known senders' profiles to provide before each planning round; range "
        "0–5, with 0 disabling it."
    ),
    "简略画像字数": "Brief-profile character limit",
    "每位发送者的简略画像字数上限，范围 40–300。": (
        "Maximum characters in each sender's brief profile; range 40–300."
    ),
    "查询工具默认条数": "Default query-tool result count",
    "规划器查询记忆时没有指定条数，就使用这个默认条数，范围 1–20。": (
        "Default result count when Planner queries memory without specifying a count; range 1–20."
    ),
    "多轮召回字符上限": "Multi-query retrieval character limit",
    "规划器合并多轮记忆查询时的总字符预算，范围 100–20000；只保留放得下的完整条目。": (
        "Total character budget when Planner combines multiple memory queries; range 100–20,000. "
        "Keep only complete entries that fit."
    ),
    "长期记忆索引批量条数": "Long-term memory index batch size",
    "每次最多增量写入多少条长期记忆。": "Maximum long-term memory records per incremental write.",
    "后台记忆整理": "Background memory consolidation",
    "允许在后台整理之前尚未处理的记忆记录。": (
        "Allow background consolidation of memory records not yet processed."
    ),
    "记忆整理批量条数": "Memory-consolidation batch size",
    "每批后台整理最多读取多少条候选记录。": (
        "Maximum candidate records read per background-consolidation batch."
    ),
    "记忆基础半衰期（天）": "Base memory half-life (days)",
    "一条尚未想起过的记忆，每过这么多天，时间权重减半。权重低的记忆在召回时排得更靠后。": (
        "For a memory not yet recalled, its time weight halves every this many days. Lower-weight "
        "memories rank lower during retrieval."
    ),
    "整理时提取记忆要点": "Extract memory insights during consolidation",
    "开启后台记忆整理后，是否再用总结器官提取事实或关系。": (
        "Whether to use the summarizer organ to extract facts or relationships after background "
        "memory consolidation is enabled."
    ),
    "长期记忆衰减与强化": "Long-term-memory decay and reinforcement",
    (
        "长期记忆进入规划器（Planner）的实际输入就算想起，即使本轮没有回复。"
        "想起后重新计时，衰减也会变慢。"
    ): (
        "A long-term memory counts as recalled when it actually enters Planner's input, even if "
        "there is no reply this round. Recollection resets its timer and slows decay."
    ),
    "强化后最长半衰期（天）": "Maximum half-life after reinforcement (days)",
    "每想起一次，半衰期增加基础时长的一半，最多延长到这里设定的天数。": (
        "Each recollection adds half the base duration to the half-life, up to this "
        "configured number of days."
    ),
    "最长联系间隔（小时）": "Maximum contact interval (hours)",
    "私聊连续未获回应时，等待间隔逐次翻倍，最多延长到这里。": (
        "Double the interval for unanswered private contacts up to this limit."
    ),
    "回应等待时间（小时）": "Response wait window (hours)",
    "主动联系后，多久以内的回复算作这次联系的回应。": (
        "How long after proactive contact a reply counts as a response to that contact."
    ),
    "未回应次数上限": "Maximum unanswered contacts",
    "连续多少次联系没有收到回应后停止尝试。": (
        "Stop trying after this many consecutive contacts receive no response."
    ),
    "主动私聊好友": "Proactive DMs to friends",
    "允许联系高好感且已开启自动回复的好友。": (
        "Allow proactive contact with high-affinity friends who have enabled auto-reply."
    ),
    "好友最低好感": "Minimum friend affinity",
    "主动私聊好友需要达到的好感度。": "Affinity required for proactive DMs to friends.",
    "主动群聊发言": "Proactive group-chat messages",
    "允许在近期活跃且已开启自动回复的群聊冒泡。": (
        "Allow sending a proactive message in recently active groups with auto-reply enabled."
    ),
    "群聊静默时长（分钟）": "Group-chat quiet period (minutes)",
    "群聊静默达到此时长才考虑主动冒泡。": (
        "Consider proactive messaging only after the group has been quiet for this long."
    ),
    "群聊联系间隔（小时）": "Group-contact interval (hours)",
    "两次主动在同一个群发言的最短间隔。": (
        "Minimum interval between proactive messages in the same group."
    ),
    "主动分享探索收获": "Proactively share exploration findings",
    "允许尚未分享的探索收获独立触发主动联系。": (
        "Allow unshared exploration findings to independently trigger proactive contact."
    ),
    "主动分享反思": "Proactively share reflection",
    "允许近期尚未分享的反思独立触发主动联系，仍遵守主动联系限制。": (
        "Let recent unshared reflections trigger outreach under the usual contact limits."
    ),
    "复评间隔（分钟）": "Reconsideration interval (minutes)",
    "规划器暂不开口后，到再次考虑同一目标的间隔。": (
        "Wait this long after Planner chooses not to speak before reconsidering the same target."
    ),
    "heartbeat.qq_emoji_collection_enabled.title": "Emoji collection",
    "heartbeat.qq_emoji_collection_enabled.hint": (
        "Collect and identify incoming QQ stickers. Manual registration enables sending."
    ),
    "heartbeat.qq_emoji_selection_enabled.title": "Emoji selection for replies",
    "heartbeat.qq_emoji_selection_enabled.hint": (
        "Select registered stickers. Disabling also prevents follow-ups, duels, "
        "planned face repeats and image echoes. Collection and random reactions "
        "remain independent."
    ),
    "heartbeat.qq_emoji_followup_enabled.title": "Send emoji after the text",
    "heartbeat.qq_emoji_followup_enabled.hint": (
        "After all text has been delivered, send an emoji that was not selected for the plan. If "
        "no emoji was planned this round, match one to the tone of the text; send nothing if no "
        "suitable emoji is found."
    ),
    "heartbeat.qq_emoji_followup_seconds.title": "Emoji follow-up deadline (seconds)",
    "heartbeat.qq_emoji_followup_seconds.hint": (
        "Maximum time to wait before sending a follow-up emoji. Do not send it after the deadline."
    ),
    "heartbeat.qq_emoji_followup_threshold.title": "Follow-up image match threshold",
    "heartbeat.qq_emoji_followup_threshold.hint": (
        "Minimum label-match score for follow-up images after text delivery, from 0 to 1. Does "
        "not affect emojis explicitly selected by Planner."
    ),
    "heartbeat.qq_emoji_followup_quiet_seconds.title": (
        "Quiet period before follow-up image (seconds)"
    ),
    "heartbeat.qq_emoji_followup_quiet_seconds.hint": (
        "After all text is delivered, wait at least this long before trying to select an image; a "
        "new message in the same conversation cancels the attempt."
    ),
    "heartbeat.qq_emoji_followup_round_window_seconds.title": (
        "Random follow-up image round deadline (seconds)"
    ),
    "heartbeat.qq_emoji_followup_round_window_seconds.hint": (
        "Count from the start of this round's delivery and use the earlier of this deadline and "
        "the emoji follow-up deadline."
    ),
    "heartbeat.qq_emoji_followup_cooldown_seconds.title": "Text-follow-up image cooldown (seconds)",
    "heartbeat.qq_emoji_followup_cooldown_seconds.hint": (
        "Starts after the most recent successful follow-up image or automatic emoji duel in the "
        "same conversation; failures do not reset it. Range 0–86400, default 60; 0 disables the "
        "follow-up-image interval limit."
    ),
    "heartbeat.qq_emoji_duel_cooldown_seconds.title": "Automatic emoji-duel cooldown (seconds)",
    "heartbeat.qq_emoji_duel_cooldown_seconds.hint": (
        "Starts after the most recent successful follow-up image or automatic emoji duel in the "
        "same conversation; failures do not reset it. Range 0–86400, default 180; 0 disables the "
        "duel interval limit."
    ),
    "heartbeat.qq_emoji_had_emoji_window_seconds.title": "Recent emoji activity window (seconds)",
    "heartbeat.qq_emoji_had_emoji_window_seconds.hint": (
        "If an image emoji was sent or an emoji reaction was added within this period before the "
        "round began, do not send a random follow-up image."
    ),
    "heartbeat.qq_emoji_play_enabled.title": "Planned emoji duels and echoing",
    "heartbeat.qq_emoji_play_enabled.hint": (
        "One confirmed planned play per group per two minutes. Non-text play "
        "requires sticker selection. Faces also require native QQ actions."
    ),
    "heartbeat.qq_emoji_duel_enabled.title": "Random emoji duel",
    "heartbeat.qq_emoji_duel_enabled.hint": (
        "Randomly respond with a registered sticker after different members send "
        "images. Requires sticker selection."
    ),
    "heartbeat.qq_emoji_duel_threshold.title": "Participants required for random emoji duel",
    "heartbeat.qq_emoji_duel_threshold.hint": (
        "Attempt an emoji duel only when consecutive images come from at least this many "
        "different group members."
    ),
    "heartbeat.qq_emoji_duel_probability.title": "Random emoji-duel probability",
    "heartbeat.qq_emoji_duel_probability.hint": (
        "0–1; 0 disables random emoji duels and does not affect explicitly planned "
        "group-chat actions."
    ),
    "heartbeat.qq_emoji_duel_window_seconds.title": "Consecutive group-image window (seconds)",
    "heartbeat.qq_emoji_duel_window_seconds.hint": (
        "Consider only consecutive images within this period."
    ),
    "heartbeat.qq_reaction_enabled.title": "Random native emoji reactions",
    "heartbeat.qq_reaction_enabled.hint": (
        "Requires native QQ actions and a nonempty face list. React to other group "
        "members without a text reply."
    ),
    "heartbeat.qq_reaction_probability.title": "Emoji-reaction probability for ordinary messages",
    "heartbeat.qq_reaction_probability.hint": (
        "0–1; applies to group-chat messages without obvious emotion keywords."
    ),
    "heartbeat.qq_reaction_keyword_probability.title": (
        "Emoji-reaction probability for keyword messages"
    ),
    "heartbeat.qq_reaction_keyword_probability.hint": (
        "0–1; applies to group-chat messages containing obvious emotion keywords."
    ),
    "heartbeat.qq_reaction_cooldown_seconds.title": "Emoji-reaction cooldown (seconds)",
    "heartbeat.qq_reaction_cooldown_seconds.hint": (
        "Independent of random follow-up images and emoji duels; starts only after a successful "
        "random emoji reaction in the same conversation."
    ),
    "heartbeat.qq_reaction_min_text_length.title": "Minimum text length for emoji reaction",
    "heartbeat.qq_reaction_min_text_length.hint": (
        "Do not compare or react to text shorter than this length."
    ),
    "heartbeat.qq_reaction_allowed_ids.title": "Random emoji-reaction allowlist",
    "heartbeat.qq_reaction_allowed_ids.hint": (
        "Enter numeric IDs of QQ native emojis, separated by commas or spaces; leave blank to "
        "disable random reactions."
    ),
    "heartbeat.qq_emoji_maintenance_enabled.title": "Periodic emoji review",
    "heartbeat.qq_emoji_maintenance_enabled.hint": (
        "Periodically check the availability of emoji-library candidates and update which "
        "candidates can be sent."
    ),
    "heartbeat.qq_emoji_registration_limit.title": "Emoji registration limit",
    "heartbeat.qq_emoji_registration_limit.hint": (
        "Limit new active registrations; existing registrations are not automatically revoked."
    ),
    "heartbeat.qq_emoji_review_auto_register.title": "Register automatically after review",
    "heartbeat.qq_emoji_review_auto_register.hint": (
        "Register automatically after approval when the original image and description are "
        "available and capacity remains; when full, explicitly show that registration is pending."
    ),
    "heartbeat.qq_emoji_candidate_limit.title": "Emoji candidate limit",
    "heartbeat.qq_emoji_candidate_limit.hint": (
        "Apply this limit after vector-ranking the entire candidate set. Range: 1–200."
    ),
    "heartbeat.qq_emoji_image_similarity_enabled.title": "Image-similarity emoji selection",
    "heartbeat.qq_emoji_image_similarity_enabled.hint": (
        "Use image vectors only for emoji duels or similar-image selection; do not match text "
        "against image vectors."
    ),
    "heartbeat.qq_emoji_inbound_match_enabled.title": "Match incoming images against emoji library",
    "heartbeat.qq_emoji_inbound_match_enabled.hint": (
        "Reuse known meanings for identical QQ stickers. Similarity requires registration. "
        "With one image space, automatic indexing builds image vectors in the background "
        "even when outgoing selection is off. Disabling incoming matching keeps the "
        "original recognition flow."
    ),
    "heartbeat.qq_emoji_inbound_match_threshold.title": "Incoming emoji-match threshold",
    "heartbeat.qq_emoji_inbound_match_threshold.hint": (
        "A match requires the highest cosine similarity to reach this value. Range: 0.50–0.99; "
        "higher values are more conservative."
    ),
    "heartbeat.qq_emoji_inbound_match_margin.title": "Incoming emoji-match lead margin",
    "heartbeat.qq_emoji_inbound_match_margin.hint": (
        "A match requires the top result to exceed the second result by at least this margin. "
        "Range: 0–0.20; helps distinguish similar candidates."
    ),
    "heartbeat.qq_emoji_cooldown_seconds.title": "Same-image weight recovery (seconds)",
    "heartbeat.qq_emoji_cooldown_seconds.hint": (
        "After a successful send, vector selection gradually restores the weight of the "
        "same image across chats. A sole suitable image can still win. Range 0–86400 seconds. "
        "Zero removes only the timed penalty. Recent-use diversity and separate follow-up "
        "and duel intervals still apply."
    ),
    "heartbeat.qq_emoji_replacement_suggestion_enabled.title": "Emoji replacement suggestions",
    "heartbeat.qq_emoji_replacement_suggestion_enabled.hint": (
        "Disabled by default. Only on manual request, ask the emoji organ to suggest a "
        "replacement for an old registration; this may incur a cost and does not automatically "
        "modify the catalog."
    ),
    "heartbeat.qq_emoji_visual_enabled.title": "Visual emoji selection",
    "heartbeat.qq_emoji_visual_enabled.hint": (
        "Vector matching runs first. If it selects no emoji, enable this option to let the "
        "vision model inspect candidate images or disable it to select by text."
    ),
    "heartbeat.qq_emoji_semantic_refresh_seconds.title": (
        "Emoji semantic-cache refresh interval (seconds)"
    ),
    "heartbeat.qq_emoji_semantic_refresh_seconds.hint": (
        "Accepted in existing TOML files for compatibility. This interval has no runtime effect."
    ),
    "heartbeat.qq_emoji_semantic_threshold.title": "Minimum semantic similarity for emoji",
    "heartbeat.qq_emoji_semantic_threshold.hint": (
        "Minimum similarity between an emoji and the current context required for "
        "semantic selection."
    ),
}
