# 运行参数

此页由声明生成。`uv run python scripts/export_handbook.py` 更新。[手册目录](README.md)

点号前是 `aureus.toml` 配置节。表中是代码默认值，`null` 表示未指定。数值范围、长度和格式约束来自 JSON Schema，跨字段校验见各节源文件。

网页列沿用[配置编辑规则](../../aureus/web/config_files.py)。“隐藏”指普通表单不展示。外观页可即时应用材质包。`safety`、`web` 的密码验证见同一服务。

[顶层](#顶层) · [safety](#safety) · [style_guard](#style_guard) · [speech_rules](#speech_rules) · [chinese_typo](#chinese_typo) · [heartbeat](#heartbeat) · [attention_drift](#attention_drift) · [indexing](#indexing) · [vision](#vision) · [body](#body) · [time](#time) · [snapshots](#snapshots) · [background](#background) · [web](#web) · [qq](#qq) · [qzone](#qzone) · [feedback](#feedback) · [judge](#judge) · [hormones](#hormones) · [cortisol](#cortisol) · [people](#people) · [empathy](#empathy) · [mood](#mood) · [agenda](#agenda) · [initiative](#initiative) · [interests](#interests) · [exploration](#exploration) · [memory](#memory) · [language](#language) · [diary](#diary) · [persona_growth](#persona_growth) · [SpeechRule](#speechrule) · [SpeechRuleGroup](#speechrulegroup) · [StyleRule](#stylerule)

## 顶层

声明：[RuntimeConfig](../../aureus/common/config.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `config_version` | `integer` | `1` | minimum=1 | 只读 / 重启 | 配置版本 标记程序应按哪个版本的格式读取这份配置。 配置格式由程序维护，网页仅显示当前版本。 |
| `log_level` | `DEBUG / INFO / WARNING / ERROR` | `"INFO"` | — | 可编辑 / 重启 | 日志级别 控制日志记录的详细程度。 |

## safety

安全网关的配置（aureus.toml 的 [safety]，设计见 docs/06-safety.md 第 12 节，D39）。

声明：[SafetyConfig](../../aureus/common/config_operation.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `safety.failure_pause_seconds` | `integer` | `300` | minimum=1 | 可编辑 / 重启 | 失败暂停时长（秒） 触发失败保护后，等多少秒才允许再试。 |
| `safety.max_calls_per_minute` | `integer / null` | `null` | integer(minimum=1) | 可编辑 / 重启 | 每分钟调用上限 一分钟内最多允许发起多少次模型调用。不写表示不限。 |
| `safety.max_concurrent_organ_calls` | `integer` | `5` | minimum=1, maximum=8 | 可编辑 / 重启 | 器官并发上限 同时最多放行多少个器官调用，范围 1–8。保存后重启生效。 |
| `safety.max_consecutive_failures` | `integer` | `5` | minimum=1 | 可编辑 / 重启 | 连续失败上限 连续失败达到多少次后暂停调用。 |
| `safety.model_test_calls_per_minute` | `integer / null` | `null` | integer(minimum=1) | 可编辑 / 重启 | 测速每分钟上限 一分钟内最多允许发起多少次模型测速。不写表示不限。 |
| `safety.monthly_token_limit` | `integer / null` | `null` | integer(exclusiveMinimum=0) | 可编辑 / 重启 | 月度Token额度 每月能用多少模型额度。用完后暂停新的模型调用。 |
| `safety.runaway_guard_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 失控保护 调用过密或连续失败时，暂停新的调用。 |

## style_guard

回复出站前的本地语气守卫配置。

声明：[StyleGuardConfig](../../aureus/common/config_speech.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `style_guard.block_upstream_policy_errors` | `boolean` | `true` | — | 可编辑 / 重启 | 拦截模型风控报错 将命中的上游报错计为调用失败。 |
| `style_guard.clean_ai_tropes` | `boolean` | `true` | — | 可编辑 / 重启 | 移除客服尾句 清理日常闲聊中多余的客服话术。 |
| `style_guard.enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 启用语气守卫 使用本地规则整理回复。 |
| `style_guard.max_replace_per_rule` | `integer` | `3` | minimum=1, maximum=20 | 可编辑 / 重启 | 单条规则的替换次数 限制一条回复内每条规则可以替换多少处。 |
| `style_guard.policy_error_patterns` | `array<string>` | `["(?i)\\b(?:i cannot\|i can't\|i am unable to)\\b.*\\b(?:policy\|safety\|request)\\b", "(?i)\\bthis request (?:violates\|is against) (?:our )?(?:policy\|guidelines)\\b"]` | — | 可编辑 / 重启 | 风控报错识别规则 填写由正则字符串组成的 JSON 数组。 |
| `style_guard.rules` | `array<StyleRule>` | `[]` | — | 可编辑 / 重启 | 语气替换规则 填写 JSON 数组，每条规则包含 name、pattern、replacement 和 enabled。 |
| `style_guard.strip_markdown_in_casual_chat` | `boolean` | `true` | — | 可编辑 / 重启 | 简化闲聊格式 移除闲聊中的标题、粗体和列表符号。 |

## speech_rules

按稳定会话键选择当前发言规则。

声明：[SpeechRulesConfig](../../aureus/common/config_speech.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `speech_rules.active` | `string` | `""` | — | 可编辑 / 重启 | 全局规则组 填写默认组名，空白表示未选择。 |
| `speech_rules.bindings` | `map<string, string>` | `{}` | — | 可编辑 / 重启 | 会话绑定 填写以会话键为属性、规则组名为值的 JSON 对象。 |
| `speech_rules.groups` | `array<SpeechRuleGroup>` | `[]` | — | 可编辑 / 重启 | 发言规则组 填写 JSON 数组，每组包含 name、rules 和 casual，规则条目为 text 与 enabled。 |

## chinese_typo

离线中文错别字实验配置，默认关闭。

声明：[TypoConfig](../../aureus/common/config_speech.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `chinese_typo.blacklist` | `array<string>` | `[]` | — | 可编辑 / 重启 | 错字黑名单 填写由受保护字词组成的 JSON 数组。 |
| `chinese_typo.correction_max_cjk` | `integer` | `20` | minimum=1, maximum=200 | 可编辑 / 重启 | 纠错汉字上限 最多对含多少个汉字的文本尝试纠错。 |
| `chinese_typo.disable_recall_in_private` | `boolean` | `true` | — | 可编辑 / 重启 | 私聊禁用撤回纠错 普通私聊保留其他纠错方式，关闭撤回重发。 |
| `chinese_typo.enabled` | `boolean` | `false` | — | 可编辑 / 重启 | 启用中文错别字 让 QQ 普通文字回复偶尔出现可纠正的中文错字。 |
| `chinese_typo.error_rate` | `number` | `0.01` | minimum=0.0, maximum=0.5 | 可编辑 / 重启 | 单字替换概率 单个字符被替换为易混字的概率。 |
| `chinese_typo.last_correction_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 允许推迟至末段纠错 分段发送时允许把纠错延后到最后一段。 |
| `chinese_typo.last_correction_probability` | `number` | `0.5` | minimum=0.0, maximum=1.0 | 可编辑 / 重启 | 推迟纠错概率 允许延迟纠错时，决定将纠错延至最后一段的概率。 |
| `chinese_typo.min_freq` | `integer` | `9` | minimum=0, maximum=1000 | 可编辑 / 重启 | 最低字频 按结巴词典聚合归一化到 0–1000 的汉字使用频率筛选替换候选，数值越大候选越常见。 |
| `chinese_typo.recall_delay_seconds` | `number / null` | `null` | number(minimum=0.0, maximum=30.0) | 可编辑 / 重启 | 撤回延迟秒数 错字消息送达后，至少等待多少秒再撤回。 |
| `chinese_typo.tone_error_rate` | `number` | `0.1` | minimum=0.0, maximum=1.0 | 可编辑 / 重启 | 错声调概率 替换时选取错声调候选的概率。 |
| `chinese_typo.weight_direct` | `number` | `0.35` | minimum=0.0 | 可编辑 / 重启 | 直接纠错权重 决定是否采用直接补发纠错的相对概率。 |
| `chinese_typo.weight_none` | `number` | `0.2` | minimum=0.0 | 可编辑 / 重启 | 保留错字权重 决定是否保留错字的相对概率。 |
| `chinese_typo.weight_quote` | `number` | `0.25` | minimum=0.0 | 可编辑 / 重启 | 引用纠错权重 决定是否采用引用原消息纠错的相对概率。 |
| `chinese_typo.weight_recall` | `number` | `0.2` | minimum=0.0 | 可编辑 / 重启 | 撤回重发权重 决定是否采用撤回并重发的相对概率。 |
| `chinese_typo.word_replace_rate` | `number` | `0.006` | minimum=0.0, maximum=0.5 | 可编辑 / 重启 | 整词替换概率 将整词替换为易混词的概率。 |

## heartbeat

心跳的配置（aureus.toml 的 [heartbeat]，设计见 docs/10-decisions.md 的 D41）。

声明：[HeartbeatConfig](../../aureus/common/config_heartbeat.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `heartbeat.advance_biomodel` | `boolean / null` | `null` | — | 隐藏 / 重启 | — |
| `heartbeat.associative_thought_interval_minutes` | `integer` | `30` | minimum=1, maximum=1440 | 可编辑 / 重启 | 联想间隔 两次空闲联想取材之间至少相隔的分钟数。 |
| `heartbeat.associative_thoughts_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 空闲联想 空闲时从记忆和黑话中联想念头。 |
| `heartbeat.broadcast_cognitive_state` | `boolean` | `true` | — | 可编辑 / 重启 | 状态变化记录 是否把认知状态的变化记进时间线。 |
| `heartbeat.chat_assets_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 受托发送素材 只发送维护者给当前 QQ 会话放行的普通图片或文件。开启不代表能访问任意本机文件。 |
| `heartbeat.chat_group_lookup_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 查询 QQ 群 主人私聊可问账号所在的群；群友只能按完整群名或群号确认当前群，不能列群。 |
| `heartbeat.chat_meme_glossary` | `map<string, string>` | `{}` | maxProperties=500, propertyNames(minLength=1, maxLength=60) | 只读 / 重启 | 自定义梗词典 这里只显示本机补充的条数。要添加或更改释义，请编辑数据目录的 config/aureus.toml。 此项只能在本机配置文件修改。 |
| `heartbeat.chat_meme_lookup_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 查询通用梗 只查内置和本机补充的公开释义；未收录时不猜，也不联网。 |
| `heartbeat.chat_nudges_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 主人的限时叮嘱 验证过的主人可在私聊里给获准会话留叮嘱。该会话实际发言成功后，这条叮嘱就用掉。 |
| `heartbeat.chat_rechecks_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 稍后回看与续话 允许等一会儿再看本会话，也可以在正文送达后再看一次。新来信会取消原来的等待。 |
| `heartbeat.chat_reminders_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 聊天提醒 允许建立、查看和取消自己的提醒。到期后重新判断是否开口，不保证一定发消息。 |
| `heartbeat.emoji_selection_cancel_wait_seconds` | `number` | `1.0` | minimum=0.1, maximum=5.0 | 可编辑 / 重启 | 表情取消等待（秒） 取消表情选择后最多再等多久；超时只发文字。 |
| `heartbeat.emoji_selection_grace_seconds` | `number` | `0.8` | minimum=0, maximum=5 | 可编辑 / 重启 | 表情等待宽限（秒） 正文就绪后最多等多久让表情一起发。超过时先发文字；启用补发后，仍可在本轮稍后发表情。 |
| `heartbeat.fact_boundary_guard_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 私聊事实边界 在私聊中提醒区分已确认事实与猜测。 |
| `heartbeat.focus_activity_retain` | `integer` | `15` | minimum=5, maximum=40 | 隐藏 / 重启 | — |
| `heartbeat.focus_working_memory_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 精选工作记忆 并行筛选当前页消息并记录行为轨迹。 |
| `heartbeat.identity_changes_in_prompt` | `boolean` | `true` | — | 可编辑 / 重启 | 设定变更提示 回复时提醒模型你修改过哪些人设层。 |
| `heartbeat.impulse_arbiter_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 空闲冲动竞争 按当下状态选择空闲行为，关闭时恢复原有顺序。 |
| `heartbeat.impulse_jitter` | `number` | `0.08` | minimum=0, maximum=0.25 | 可编辑 / 重启 | 冲动分数浮动 为接近的候选分数添加轻微随机浮动。 依赖 `heartbeat.impulse_arbiter_enabled`。 |
| `heartbeat.impulse_min_score` | `number` | `0.35` | minimum=0, maximum=1 | 可编辑 / 重启 | 空闲行动最低分 没有候选达到此分时保持安静。 依赖 `heartbeat.impulse_arbiter_enabled`。 |
| `heartbeat.impulse_repeat_penalty` | `number` | `0.25` | minimum=0, maximum=1 | 可编辑 / 重启 | 重复行动扣分 近期完成过的同类行动分数暂时降低。 依赖 `heartbeat.impulse_arbiter_enabled`。 |
| `heartbeat.inbox_attention_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 自主翻阅和特别关心调整 允许自主翻阅收件箱，并由规划器调整特别关心；关闭后仍会因重要来信唤醒。 |
| `heartbeat.inbox_idle_before_reading_seconds` | `number` | `300.0` | minimum=0, maximum=3600 | 可编辑 / 重启 | 群聊空闲翻阅等待（秒） 自主翻阅群聊前需要连续空闲多久；设为零表示不设置空闲门槛。 |
| `heartbeat.inbox_read_limit` | `integer` | `15` | minimum=1, maximum=200 | 可编辑 / 重启 | 自主翻阅条数上限 每轮每会话最多读这么多条最新未读，回复针对这批；更早没读到的自动标已读，不堆积。优先来信单独处理。保存后重启生效。 |
| `heartbeat.inbox_residence_seconds` | `number` | `300.0` | minimum=0, maximum=3600 | 可编辑 / 重启 | 会话驻留时长（秒） 回复后留在当前会话继续接收消息的时间；设为零关闭，其他值为三十到三千六百秒。 |
| `heartbeat.inbox_stale_message_seconds` | `number` | `1800.0` | minimum=0.0, maximum=86400.0 | 可编辑 / 重启 | 旧消息过期间隔（秒） 超过此时长的未读优先来信和被抢占退回的旧批次不再作为新消息自动触发回复；设为 0 表示不按时长过期。 |
| `heartbeat.incomplete_reply_grace_minutes` | `integer` | `10` | minimum=1, maximum=1440 | 可编辑 / 重启 | 旧草稿核对宽限（分钟） 启动后核对超过宽限的未结清草稿，只检查已记录内容与回执，不自动补发。 |
| `heartbeat.inner_monologue_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | — |
| `heartbeat.inner_monologue_max_age_seconds` | `integer` | `7200` | minimum=300, maximum=86400 | 隐藏 / 重启 | — |
| `heartbeat.lobby_idle_wakeup_minutes` | `integer` | `15` | minimum=0, maximum=180 | 可编辑 / 重启 | 大厅自然巡检间隔（分钟） 空闲一段时间后自然醒来查看大厅，0 表示仅在有未读时巡检。 |
| `heartbeat.low_message_limit` | `integer` | `5` | minimum=1 | 可编辑 / 重启 | 低电量对话条数 低电量时可以参考最近多少条对话。 |
| `heartbeat.max_reply_messages` | `integer` | `4` | minimum=1 | 可编辑 / 重启 | 回复条数上限 一次回复最多拆成多少条。 |
| `heartbeat.mention_pull_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 优先读取点名消息 优先读取提及自己或特别关心联系人的消息；不会授予抢占当前思考的权限。 |
| `heartbeat.message_debounce_mode` | `off / fast / natural / steady` | `"steady"` | — | 可编辑 / 重启 | 消息防抖档位 合并同一会话短时间内连续来信的等待档位：关闭不等待；快速安静 1 秒、活跃 3 秒、同人 1 秒、换人 0.5 秒；自然 2/5/2/0.5 秒；沉稳 4/7/4/2 秒。三档共用规则：裸图开批至少 4 秒，批次内纯表情包不延长，整批最多 8 秒，@或提及最多 1 秒。群聊和私聊共用一个档位。保存后重启生效。 |
| `heartbeat.nightly_reflection_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 夜间沉淀 在日记收尾后生成沉淀笔记，次日进入工作记忆。 |
| `heartbeat.open_loops_decay_hours` | `number` | `48.0` | minimum=1, maximum=720 | 可编辑 / 重启 | 念头热情半衰期（小时） 经过这么久未推进，念头热情减半。 依赖 `heartbeat.open_loops_enabled`。 |
| `heartbeat.open_loops_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 自主未完之事 允许记录并继续推进惦记的事。 |
| `heartbeat.open_loops_max_active` | `integer` | `8` | minimum=1, maximum=30 | 可编辑 / 重启 | 同时惦记的事上限 超限时放下热情最低、最久未碰的旧条目。 依赖 `heartbeat.open_loops_enabled`。 |
| `heartbeat.planner_context_max_tokens` | `integer` | `12000` | minimum=2000, maximum=128000 | 隐藏 / 重启 | — |
| `heartbeat.planner_deferred_tools_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | — |
| `heartbeat.planner_duplicate_call_limit` | `integer` | `2` | minimum=1, maximum=5 | 可编辑 / 重启 | 重复规划工具上限 同一工具与同一参数最多允许重复调用多少次，避免无限查询。 |
| `heartbeat.planner_max_calls_per_round` | `integer` | `4` | minimum=1, maximum=8 | 可编辑 / 重启 | 每轮规划工具上限 一次规划响应最多允许执行多少个工具调用。 |
| `heartbeat.planner_max_lobby_hops` | `integer` | `3` | minimum=1, maximum=10 | 隐藏 / 重启 | — |
| `heartbeat.planner_max_rounds` | `integer` | `8` | minimum=1, maximum=32 | 可编辑 / 重启 | 规划工具轮数上限 一轮思考中最多执行多少轮工具查询，达到上限后停止继续查询。 |
| `heartbeat.planner_max_total_calls` | `integer` | `12` | minimum=1, maximum=64 | 可编辑 / 重启 | 本次规划工具总上限 一次思考的所有规划轮次合计最多执行多少个工具调用。 |
| `heartbeat.planner_message_steering` | `boolean` | `true` | — | 可编辑 / 重启 | 快速反应模式 开启时规划器使用流式请求，思考期间的新消息可以打断并带上新消息重来；关闭后规划器不被打断，只按防抖等待。保存后重启生效。 |
| `heartbeat.planner_steering_max_interrupts` | `integer` | `0` | minimum=0, maximum=20 | 可编辑 / 重启 | 打断重来上限 一轮规划最多因新消息打断重来几次，范围 0–20；0 表示从不打断。用尽后本轮不再打断，保证最终回复。保存后重启生效。 |
| `heartbeat.planner_subagent_async_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 高级子代理 子代理改为在后台运行：派发后立刻返回任务id，Bot可以继续聊天，子代理结束时结论作为一条新消息送回并唤醒Planner；同时提供查看和终止后台任务的工具。需要先开启“子代理任务派发”。 依赖 `heartbeat.planner_subagent_enabled`。 |
| `heartbeat.planner_subagent_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 子代理任务派发 给 Planner 提供 subagent 工具：把自包含的查询或整理任务交给子代理，子代理在独立上下文里多轮调用被授权的工具，只把结论交还给 Planner。 |
| `heartbeat.planner_subagent_max_concurrent_per_session` | `integer` | `3` | minimum=1, maximum=8 | 隐藏 / 重启 | — |
| `heartbeat.planner_subagent_max_rounds` | `integer` | `6` | minimum=1, maximum=16 | 隐藏 / 重启 | — |
| `heartbeat.planner_subagent_max_total_calls` | `integer` | `10` | minimum=1, maximum=32 | 隐藏 / 重启 | — |
| `heartbeat.planner_subagent_organ` | `string` | `""` | — | 可编辑 / 重启 | 子代理使用器官 可选：指定子代理执行多轮工具调用时使用的器官名；留空时默认复用 planner 器官。保存后重启生效。 |
| `heartbeat.planner_subagent_result_max_chars` | `integer` | `1200` | minimum=200, maximum=4000 | 隐藏 / 重启 | — |
| `heartbeat.planner_subagent_timeout_seconds` | `integer` | `45` | minimum=5, maximum=300 | 隐藏 / 重启 | — |
| `heartbeat.planner_tool_budget_seconds` | `number` | `20.0` | minimum=0, maximum=180 | 可编辑 / 重启 | 规划工具执行预算（秒） 限制规划工具执行时间的累计值，不含规划模型调用；设为零关闭此预算。 |
| `heartbeat.planning_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | — |
| `heartbeat.priority_handoff_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 高优先级消息跨会话插队 发完当前回复后，优先处理其他会话的高优先级消息，再返回原会话。关闭后按正常会话顺序排队。 |
| `heartbeat.priority_preempt_background` | `boolean` | `true` | — | 可编辑 / 重启 | 高优先级来信抢占后台思考 提及或特别关心来信可取消后台思考。 |
| `heartbeat.qq_emoji_candidate_limit` | `integer` | `50` | minimum=1, maximum=200 | 可编辑 / 重启 | 表情候选上限 向量排序整个候选集之后再取此上限，范围 1–200。 |
| `heartbeat.qq_emoji_collection_enabled` | `boolean` | `false` | — | 可编辑 / 重启 | 表情收集 允许从收到的 QQ 消息收集表情，并识别表情内容。 |
| `heartbeat.qq_emoji_cooldown_seconds` | `number` | `180.0` | minimum=0, maximum=86400 | 可编辑 / 重启 | 表情冷却（秒） 自动或补发表情之间的最短间隔；0 关闭冷却，范围 0–86400 秒。 |
| `heartbeat.qq_emoji_duel_cooldown_seconds` | `number` | `180.0` | minimum=0, maximum=86400 | 可编辑 / 重启 | 自动斗图冷却（秒） 从同一会话最近一次补图或自动斗图成功起算；失败不刷新。范围 0–86400，默认 180，0 不限制斗图间隔。 |
| `heartbeat.qq_emoji_duel_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 随机斗图 不同群友连续发图时，偶尔接一张相近的已登记表情。 |
| `heartbeat.qq_emoji_duel_probability` | `number` | `0.4` | minimum=0, maximum=1 | 可编辑 / 重启 | 随机斗图概率 0–1；0 关闭随机斗图，不影响明确安排的群聊动作。 |
| `heartbeat.qq_emoji_duel_threshold` | `integer` | `2` | minimum=2, maximum=20 | 可编辑 / 重启 | 随机斗图人数 连续发图至少来自这么多不同群友，才会尝试斗图。 |
| `heartbeat.qq_emoji_duel_window_seconds` | `number` | `120.0` | maximum=3600, exclusiveMinimum=0 | 可编辑 / 重启 | 群友连续发图窗口（秒） 只看这段时间内的连续图片。 |
| `heartbeat.qq_emoji_followup_cooldown_seconds` | `number` | `60.0` | minimum=0, maximum=86400 | 可编辑 / 重启 | 正文补图冷却（秒） 从同一会话最近一次补图或自动斗图成功起算；失败不刷新。范围 0–86400，默认 60，0 不限制补图间隔。 |
| `heartbeat.qq_emoji_followup_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 正文后补发表情 正文全部送达后，可补发计划中尚未选好的表情；本轮未安排表情时，按正文语气匹配，没选到合适的就不发。 |
| `heartbeat.qq_emoji_followup_quiet_seconds` | `number` | `4.0` | minimum=0, maximum=120 | 可编辑 / 重启 | 补图前静默（秒） 正文全部送达之后，至少安静这么久才尝试选图；同会话新来信会取消。 |
| `heartbeat.qq_emoji_followup_round_window_seconds` | `number` | `90.0` | maximum=120, exclusiveMinimum=0 | 可编辑 / 重启 | 随机补图轮次时限（秒） 从本轮开始投递计时，与表情补发时限相比取更早的期限。 |
| `heartbeat.qq_emoji_followup_seconds` | `number` | `15.0` | maximum=120, exclusiveMinimum=0 | 可编辑 / 重启 | 表情补发时限（秒） 补发表情最多等多久。超过时限就不再补发。 |
| `heartbeat.qq_emoji_followup_threshold` | `number` | `0.3` | minimum=0, maximum=1 | 可编辑 / 重启 | 补图匹配阈值 正文送达后的补图标签匹配下限，范围 0–1；不影响规划器点名的表情。 |
| `heartbeat.qq_emoji_had_emoji_window_seconds` | `number` | `15.0` | minimum=0, maximum=120 | 可编辑 / 重启 | 近期已发表情窗口（秒） 本轮开始前这么久内发过图片表情或贴过表情，就不再随机补图。 |
| `heartbeat.qq_emoji_image_similarity_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 表情图片相似选择 仅用图片向量进行斗图或相似图选择，不用文字匹配图片向量。 |
| `heartbeat.qq_emoji_inbound_match_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 入站表情库匹配 QQ 标为表情的图片先在唯一主图片向量空间中查找已登记表情；命中后复用已有说明，不调用看图器官。关闭后按原流程识别。 |
| `heartbeat.qq_emoji_inbound_match_margin` | `number` | `0.03` | minimum=0.0, maximum=0.2 | 可编辑 / 重启 | 入站表情匹配领先差距 第一名要比第二名至少高出此差值才命中，范围 0–0.20，避免相似候选难以区分。 |
| `heartbeat.qq_emoji_inbound_match_threshold` | `number` | `0.9` | minimum=0.5, maximum=0.99 | 可编辑 / 重启 | 入站表情匹配阈值 最高余弦相似度至少达到此值才命中，范围 0.50–0.99；越高越保守。 |
| `heartbeat.qq_emoji_maintenance_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 表情定期复查 定期检查表情库候选的可用状态，更新可发送的候选。 |
| `heartbeat.qq_emoji_play_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 计划斗图与复读 允许回复计划在不同群友接连发同类内容时跟一次表情、图片或短句。 |
| `heartbeat.qq_emoji_registration_limit` | `integer` | `500` | minimum=1 | 可编辑 / 重启 | 表情登记上限 限制新增活跃登记；不自动撤销旧登记。 |
| `heartbeat.qq_emoji_replacement_suggestion_enabled` | `boolean` | `false` | — | 可编辑 / 重启 | 表情替换建议 默认关闭。只在手动请求时通过表情器官建议一个旧登记，可能收费，不自动改动目录。 |
| `heartbeat.qq_emoji_review_auto_register` | `boolean` | `true` | — | 可编辑 / 重启 | 审核后自动登记 审核通过且有原件、描述和容量时自动登记；容量满会明确显示待登记。 |
| `heartbeat.qq_emoji_selection_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 回复表情选择 回复计划需要表情时，允许从可发送的候选中选取。 |
| `heartbeat.qq_emoji_semantic_refresh_seconds` | `number` | `300.0` | exclusiveMinimum=0 | 可编辑 / 重启 | 表情语义缓存刷新间隔（秒） 表情描述的向量候选使用多久后需要重新检查。 |
| `heartbeat.qq_emoji_semantic_threshold` | `number` | `0.3` | minimum=0, maximum=1 | 可编辑 / 重启 | 表情语义相似度下限 表情与当前语境的相似度至少达到多少才允许按语义选中。 |
| `heartbeat.qq_emoji_visual_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 表情视觉选择 让视觉模型直接看候选表情图片来选择，开启后不走语义或文字选择。 |
| `heartbeat.qq_reaction_allowed_ids` | `array<string>` | `["76", "307", "285", "66", "147", "424", "49", "38", "277", "265", "63", "212", "5", "9", "350", "175", "344", "187", "144", "311", "59", "46", "37", "13", "124", "20", "293", "182", "264", "271", "356", "357", "319", "355", "99", "360", "12", "28", "30", "118", "320", "333", "60", "74", "75", "22", "25", "462", "106"]` | maxItems=100, items(pattern=^(?:0\|[1-9][0-9]{0,9})$) | 可编辑 / 重启 | 随机贴表情白名单 填写 QQ 原生表情数字 ID，用逗号或空格分隔；留空不随机贴。 |
| `heartbeat.qq_reaction_cooldown_seconds` | `number` | `180.0` | minimum=0, maximum=86400 | 可编辑 / 重启 | 贴表情冷却（秒） 独立于随机补图和斗图，只在同一会话的随机贴表情成功后开始。 |
| `heartbeat.qq_reaction_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 随机贴原生表情 只对获准群聊里的其他群友原消息贴表情，不发文字。 |
| `heartbeat.qq_reaction_keyword_probability` | `number` | `0.1` | minimum=0, maximum=1 | 可编辑 / 重启 | 关键词贴表情概率 0–1；用于包含明显情绪关键词的群聊消息。 |
| `heartbeat.qq_reaction_min_text_length` | `integer` | `2` | minimum=1, maximum=500 | 可编辑 / 重启 | 贴表情的最短文本 不对比此长度更短的文本贴表情。 |
| `heartbeat.qq_reaction_probability` | `number` | `0.04` | minimum=0, maximum=1 | 可编辑 / 重启 | 普通消息贴表情概率 0–1；用于不含明显情绪关键词的群聊消息。 |
| `heartbeat.quote_auto_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 自动引用较远的回复目标 只影响 auto；规划器显式 always/never 优先。不支持引用的通道和非文字动作不会引用。 |
| `heartbeat.quote_distance_threshold` | `integer` | `8` | minimum=1, maximum=100 | 可编辑 / 重启 | 自动引用消息距离 目标之后同会话普通消息达到此数量时引用，范围 1–100；默认 8。 |
| `heartbeat.quote_max_age_seconds` | `number` | `120.0` | minimum=0, maximum=86400 | 可编辑 / 重启 | 自动引用时间阈值（秒） 目标达到此年龄时引用，范围 0–86400；默认 120，0 仅关闭时间条件。 |
| `heartbeat.quote_once_per_message` | `boolean` | `true` | — | 可编辑 / 重启 | 同一原件只引用一次 以 QQ 投递回执记录已成功引用的原件。 |
| `heartbeat.recent_message_limit` | `integer` | `20` | minimum=1 | 可编辑 / 重启 | 常规对话条数 平时回复时可以参考最近多少条对话。 |
| `heartbeat.reply_review_escalate_at` | `integer` | `2` | minimum=1, maximum=5 | 可编辑 / 重启 | 再审升级次数 达到此次数后增加收敛提示。 |
| `heartbeat.reply_review_max_vetoes` | `integer` | `3` | minimum=1, maximum=8 | 可编辑 / 重启 | 再审上限 达到上限后关闭本轮的再审标记。 |
| `heartbeat.reply_review_window_seconds` | `integer` | `60` | minimum=30, maximum=1800 | 可编辑 / 重启 | 再审窗口 单位秒。 |
| `heartbeat.roleplay_mode` | `boolean` | `false` | — | 隐藏 / 重启 | — |
| `heartbeat.saving_message_limit` | `integer` | `10` | minimum=1 | 可编辑 / 重启 | 节省档对话条数 节省精力时可以参考最近多少条对话。 |
| `heartbeat.session_notes_cooldown_seconds` | `integer` | `600` | minimum=0, maximum=86400 | 隐藏 / 重启 | — |
| `heartbeat.session_notes_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | — |
| `heartbeat.session_notes_judge_guard_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | — |
| `heartbeat.session_notes_max_item_chars` | `integer` | `80` | minimum=20, maximum=200 | 隐藏 / 重启 | — |
| `heartbeat.session_notes_max_items` | `integer` | `5` | minimum=1, maximum=15 | 隐藏 / 重启 | — |
| `heartbeat.session_notes_max_total_chars` | `integer` | `300` | minimum=50, maximum=1000 | 隐藏 / 重启 | — |
| `heartbeat.short_reply_skip_split_max_chars` | `integer` | `0` | minimum=0, maximum=500 | 可编辑 / 重启 | 不分段的最长短回复 清理格式标记后不超过此字数时整条发送。填 0 关闭；保存后重启生效。 |
| `heartbeat.shutdown_grace_seconds` | `number` | `60.0` | minimum=0 | 可编辑 / 重启 | 关机等待上限（秒） 关机时最多给正在执行的任务多少秒收尾。 |
| `heartbeat.split_reply_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 分条回复 允许把一次回复拆成多条消息发出。 |
| `heartbeat.stop_segments_on_failure` | `boolean` | `true` | — | 可编辑 / 重启 | 分段失败停止后续 文字段投递失败时停止本轮尚未发送的后续段，不自动重试。 |
| `heartbeat.thought_deadline_seconds` | `number` | `180.0` | — | 可编辑 / 重启 | 单轮思考时限（秒） 从开始思考计时，超时只结束生成，不发送假回复。填 0 关闭；保存后重启生效。 |
| `heartbeat.tick_interval_seconds` | `number` | `60.0` | minimum=1 | 可编辑 / 重启 | 心跳间隔（秒） 程序每隔多少秒检查一次待处理的事。 |
| `heartbeat.tool_micro_compact_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | — |
| `heartbeat.tool_micro_compact_keep_recent` | `integer` | `3` | minimum=1, maximum=8 | 隐藏 / 重启 | — |
| `heartbeat.tool_micro_compact_min_steps` | `integer` | `5` | minimum=3, maximum=16 | 隐藏 / 重启 | — |
| `heartbeat.tool_result_preview_chars` | `integer` | `1000` | minimum=300, maximum=4000 | 隐藏 / 重启 | — |
| `heartbeat.typing_delay_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 分段打字延迟 模拟输入后续分段所需的用时。保存后重启生效。 |
| `heartbeat.typing_han_seconds` | `number` | `0.9` | minimum=0 | 可编辑 / 重启 | 每个汉字用时（秒） 计算后续分段的打字时间时，每个汉字累加的秒数。保存后重启生效。 |
| `heartbeat.typing_hurry_on_new_message` | `boolean` | `true` | — | 可编辑 / 重启 | 新来信催促未发完的分段 同一会话来信时缩短剩余分段的等待。 |
| `heartbeat.typing_hurry_seconds` | `number` | `0.5` | minimum=0, maximum=5 | 可编辑 / 重启 | 催促后的单段最大延迟（秒） 新来信后每段最多等待多久。 |
| `heartbeat.typing_jitter_max_seconds` | `number` | `1.7` | minimum=0 | 可编辑 / 重启 | 随机延迟上限（秒） 每个后续分段额外等待的最多秒数。保存后重启生效。 |
| `heartbeat.typing_jitter_min_seconds` | `number` | `0.3` | minimum=0 | 可编辑 / 重启 | 随机延迟下限（秒） 每个后续分段额外等待的最少秒数。保存后重启生效。 |
| `heartbeat.typing_other_seconds` | `number` | `0.38` | minimum=0 | 可编辑 / 重启 | 每个其他字符用时（秒） 计算后续分段的打字时间时，每个非汉字字符累加的秒数。保存后重启生效。 |
| `heartbeat.typing_speed_multiplier` | `number` | `1.0` | minimum=0.1, maximum=10 | 可编辑 / 重启 | 分段打字速度倍率 仅在分段打字延迟启用时生效。1 保持原速，2 表示用时减半。保存后重启生效。 |
| `heartbeat.unified_lobby_wakeup_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 大厅统一唤醒 白日空闲行为由自然大厅巡检统一规划。 |
| `heartbeat.viewport_max_page_hops` | `integer` | `3` | minimum=1, maximum=10 | 隐藏 / 重启 | — |
| `heartbeat.viewport_page_size` | `integer` | `25` | minimum=10, maximum=50 | 可编辑 / 重启 | 伪 CLI 每页消息数 Planner 与 Replyer 当前屏幕显示的会话消息数。 |
| `heartbeat.working_memory_capacity` | `integer` | `50` | minimum=2, maximum=300 | 可编辑 / 重启 | 工作记忆容量 每轮上下文最多保留最新这么多条，更早的丢弃出上下文（不删除原件）；累计达到此条数时整理最早的经历。默认 50。保存后重启生效。 |
| `heartbeat.working_memory_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 工作记忆 把已感知的近期经历和滚动摘要作为对话资料。保存后重启生效。 |
| `heartbeat.working_memory_retain` | `integer` | `20` | minimum=1 | 可编辑 / 重启 | 保留近期经历条数 每次整理后保留在工作记忆中的原始经历条数。默认 20。保存后重启生效。 |

## attention_drift

回复器的注意力漂移风格（D177）。

声明：[AttentionDriftConfig](../../aureus/common/config_speech.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `attention_drift.anchor_policy` | `strict / balanced / loose` | `"balanced"` | — | 可编辑 / 重启 | 回钩策略 控制联想后回到当前话题或回复对象的程度。 |
| `attention_drift.drift_level` | `subtle / active / scattered / wild` | `"scattered"` | — | 可编辑 / 重启 | 漂移档位 控制回复中联想和拐弯的强度。 |
| `attention_drift.enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 启用注意力漂移 仅在最近消息有触发点时，提示回复器可以短暂联想。 |
| `attention_drift.reaction_style` | `reserved / natural / lively` | `"lively"` | — | 可编辑 / 重启 | 短反应风格 控制是否用短句、吐槽或语气词开头。 |

## indexing

配置好嵌入模型后自动持续建索引（aureus.toml 的 [indexing]，设计见 D125）。

声明：[IndexingConfig](../../aureus/common/config_memory.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `indexing.auto_build_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 自动构建索引 配置嵌入模型后在后台补建索引；关闭后保留按需索引和人工维护。 |
| `indexing.batch_size` | `integer` | `32` | minimum=1, maximum=200 | 可编辑 / 重启 | 每批索引条数 后台每批最多处理多少条表达、表情描述或图片，范围一到二百。 |
| `indexing.interval_seconds` | `number` | `5.0` | minimum=0, maximum=3600 | 可编辑 / 重启 | 索引批次间隔（秒） 两批后台索引之间等待的秒数；零表示让出执行机会后继续。 |

## vision

普通会话图片的直连预算与后台描述开关（D185）。

声明：[VisionConfig](../../aureus/common/config_memory.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `vision.background_description_limit` | `integer` | `8` | minimum=1, maximum=20 | 可编辑 / 重启 | 每轮后台描述上限 每轮最多处理多少张缺少说明的普通图片。 |
| `vision.background_descriptions` | `boolean` | `true` | — | 可编辑 / 重启 | 后台图片说明 在当前会话后台生成缺少的普通图片说明，不阻塞规划。 |
| `vision.enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 视觉模型直接看图 只给支持看图的规划或回复模型附图，不影响后台生成说明。 |
| `vision.history_scan_limit` | `integer` | `20` | minimum=1, maximum=50 | 可编辑 / 重启 | 选图回看条数 筛选普通图片时回看多少条历史记录，不改变规划器的文字上下文。 |
| `vision.image_max_side` | `integer` | `512` | minimum=256, maximum=2048 | 可编辑 / 重启 | 附图最长边（像素） 等比缩小超过此尺寸的图片，不放大小图或改变原件。 |
| `vision.max_images_per_request` | `integer` | `3` | minimum=0, maximum=10 | 可编辑 / 重启 | 单次附图上限 每次请求最多附带几张普通图片；填零不附图。 |

## body

身体信号的可调参数（aureus.toml 的 [body]，设计见 04 号文档、D53）。

声明：[BodyConfig](../../aureus/common/config_body.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `body.boredom_action_cooldown_minutes` | `number` | `15.0` | minimum=5.0, maximum=720.0 | 可编辑 / 重启 | 解闷行动冷却 同类成功行动之间至少等待的分钟数。 |
| `body.boredom_allow_at_night` | `boolean` | `false` | — | 可编辑 / 重启 | 夜间允许解闷行动 在夜间低谷也允许无聊驱动发起行动。 |
| `body.boredom_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 全局无聊值 独处过久时主动找事或找人聊天。 |
| `body.boredom_high_at` | `number` | `0.5` | minimum=0.2, maximum=0.95 | 可编辑 / 重启 | 无聊行动阈值 达到此比例时评估可以做的事。 |
| `body.boredom_retry_cooldown_minutes` | `number` | `3.0` | minimum=1.0, maximum=180.0 | 可编辑 / 重启 | 解闷行动复评间隔 行动未完成后重新评估该动作需等待的分钟数。 |
| `body.boredom_time_constant_hours` | `number` | `0.35` | minimum=0.1, maximum=24.0 | 可编辑 / 重启 | 无聊上涨时间常数 小时数越小，闲下来时无聊值涨得越快。 |
| `body.emotion_expression_coupling_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 情绪影响表达 用心情、激素与会话心流调节回复快慢、表情和分段。 |
| `body.energy_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 精力调节 是否根据剩余额度调节活动。 |
| `body.fatigue_batch_seconds` | `number` | `20.0` | minimum=0 | 可编辑 / 重启 | 疲劳合并等待（秒） 疲劳时等多少秒，把收到的消息合在一起回。 |
| `body.fatigue_batch_user_override` | `boolean` | `true` | — | 可编辑 / 重启 | 用户来信跳过疲劳合并 绑定用户来信可立即开始回复。 |
| `body.fatigue_decay_half_life_minutes` | `number` | `8.0` | maximum=1440, exclusiveMinimum=0 | 可编辑 / 重启 | 疲劳恢复半衰期（分钟） 每轮聊天产生的负荷每过这么久减半。范围大于 0 到 1440 分钟，默认 8。 |
| `body.fatigue_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 疲劳调节 按近期成功送达的聊天回复计算疲劳，每轮计 3 点。 |
| `body.fatigue_free_calls` | `integer` | `4` | minimum=0, maximum=1000 | 可编辑 / 重启 | 疲劳免计点数 从衰减后的负荷中扣除这么多点。范围 0–1000，默认 4。 |
| `body.fatigue_full_calls` | `integer` | `12` | minimum=1 | 可编辑 / 重启 | 满疲劳点数 扣除免计点数后，剩余负荷达到这么多点时疲劳为 100%。 |
| `body.fatigue_high_at` | `number` | `0.65` | maximum=1, exclusiveMinimum=0 | 可编辑 / 重启 | 高疲劳门槛 疲劳值达到多少算偏高。 |
| `body.fatigue_window_minutes` | `integer` | `30` | minimum=1 | 可编辑 / 重启 | 疲劳统计时段（分钟） 计算疲劳时回看最近多少分钟的聊天回复。 |
| `body.flow_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 会话心流 从近期连续互动计算该会话的兴致。 |
| `body.flow_half_life_minutes` | `number` | `12.0` | maximum=1440, exclusiveMinimum=0 | 可编辑 / 重启 | 心流半衰期（分钟） 停止互动后，兴致降到一半所需的时间。 |
| `body.flow_high_at` | `number` | `0.6` | maximum=1, exclusiveMinimum=0 | 可编辑 / 重启 | 高心流门槛 兴致达到该比例时视为偏高。 |
| `body.low_below` | `number` | `0.2` | maximum=1, exclusiveMinimum=0 | 可编辑 / 重启 | 低电量门槛 剩余精力低于这个比例时进入低电量档。 |
| `body.night_end_hour` | `integer` | `7` | minimum=0, maximum=23 | 可编辑 / 重启 | 夜间结束时间 每天几点结束夜间作息。 |
| `body.night_start_hour` | `integer` | `1` | minimum=0, maximum=23 | 可编辑 / 重启 | 夜间开始时间 每天几点开始夜间作息。 |
| `body.night_tick_interval_seconds` | `number` | `300.0` | minimum=1 | 可编辑 / 重启 | 夜间心跳间隔（秒） 夜里每隔多少秒检查一次待办。 |
| `body.overdraft_below` | `number` | `0.05` | minimum=0, maximum=1 | 可编辑 / 重启 | 透支保护门槛 剩余精力低于这个比例时启动透支保护。 |
| `body.sample_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 身体采样 是否定期记录身体状态。 |
| `body.sample_interval_seconds` | `number` | `60.0` | minimum=1 | 可编辑 / 重启 | 采样间隔（秒） 两次身体状态采样之间相隔多少秒。 |
| `body.sample_retention_days` | `integer` | `30` | minimum=1 | 可编辑 / 重启 | 样本保留期（天） 身体状态的历史读数保存多少天。 |
| `body.saving_below` | `number` | `0.5` | maximum=1, exclusiveMinimum=0 | 可编辑 / 重启 | 节省档门槛 剩余精力低于这个比例时进入节省档。 |
| `body.sleep_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 睡眠节律 是否采用夜间作息。 |
| `body.state_in_prompt_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 身体状态提示 回复前是否把当下的身体状态告诉模型。 |
| `body.stress_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 压力调节 是否根据调用失败情况计算压力。 |
| `body.stress_high_at` | `number` | `0.6` | maximum=1, exclusiveMinimum=0 | 可编辑 / 重启 | 高压力门槛 压力值达到多少算偏高。 |
| `body.stress_lowers_tier` | `boolean` | `true` | — | 可编辑 / 重启 | 高压力降档 压力偏高时是否降低回复档位。 |
| `body.stress_window_calls` | `integer` | `20` | minimum=1 | 可编辑 / 重启 | 压力统计次数 计算压力时参考最近多少次调用。 |
| `body.user_reserve_fraction` | `number` | `0.15` | minimum=0, exclusiveMaximum=1 | 可编辑 / 重启 | 用户预留比例 留出多大比例的额度供用户对话使用。 |

## time

「一天」和「一个月」怎么划分（aureus.toml 的 [time]，D53 第 4 条）。

声明：[TimeConfig](../../aureus/common/config_operation.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `time.day_start_hour` | `integer` | `4` | minimum=0, maximum=23 | 可编辑 / 重启 | 换日时间 每天从几点开始算新的一天。 |
| `time.timezone` | `string / null` | `null` | string(minLength=1) | 可编辑 / 重启 | 时区 程序按哪个地区的当地时间运行。 |

## snapshots

快照的保留规则（D46）。

声明：[SnapshotsConfig](../../aureus/common/config_operation.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `snapshots.max_total_megabytes` | `integer` | `1024` | minimum=1 | 可编辑 / 重启 | 快照容量上限（MB） 所有快照加起来最多能占用多少兆字节。 |

## background

后台读模型刷新的配置（aureus.toml 的 [background]，D283）。

声明：[BackgroundConfig](../../aureus/common/config_operation.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `background.enabled` | `boolean` | `true` | — | 隐藏 / 重启 | — |
| `background.interval_minutes` | `integer` | `15` | minimum=1 | 隐藏 / 重启 | — |

## web

网页通道的配置（aureus.toml 的 [web]，设计见 docs/10-decisions.md 的 D63、D53 第 5 条）。

声明：[WebConfig](../../aureus/common/config_platform.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `web.allow_remote` | `boolean` | `false` | — | 只读 / 重启 | 局域网访问 是否允许同一局域网内的其他设备访问网页。 此项只能在本机配置文件修改。 |
| `web.enabled` | `boolean` | `true` | — | 只读 / 重启 | 网页服务 是否启动网页管理界面。 此项只能在本机配置文件修改。 |
| `web.inbound_queue_limit` | `integer` | `500` | minimum=0, maximum=5000 | 可编辑 / 重启 | 网页私聊等候上限 所有网页共享；满载明确拒收，QQ 和终端不受影响。范围 10～5000，0 关闭。重启后生效。 |
| `web.incremental_updates_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 网页增量更新 通过事件与增量读取更新聊天和时间线，避免反复重新加载完整列表。 |
| `web.login_lockout_seconds` | `integer` | `30` | minimum=1 | 可编辑 / 重启 | 登录锁定时长（秒） 触发锁定后等待多少秒才能重新登录。 |
| `web.login_max_failures` | `integer` | `7` | minimum=1 | 可编辑 / 重启 | 登录失败上限 统计时段内失败多少次后暂时锁定登录。 |
| `web.login_window_seconds` | `integer` | `300` | minimum=1 | 可编辑 / 重启 | 失败统计时段（秒） 统计登录失败次数时回看最近多少秒。 |
| `web.loop_stall_log_seconds` | `number` | `0.5` | minimum=0, maximum=10 | 可编辑 / 重启 | 事件循环卡顿日志 事件循环超过该秒数没有响应时，记录卡顿时长和调用栈；0 关闭。范围 0.1～10，重启后生效。 |
| `web.overview_snapshot_cache_enabled` | `boolean` | `false` | — | 隐藏 / 重启 | — |
| `web.port` | `integer` | `28976` | minimum=1024, maximum=65535 | 只读 / 重启 | 网页端口 浏览器使用哪个端口连接网页服务。 此项只能在本机配置文件修改。 |
| `web.qq_avatars_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 平台会话 QQ 头像 只通过服务端读取获准会话的 QQ 头像；关闭后显示像素头像。 |
| `web.session_days` | `integer` | `7` | minimum=1 | 可编辑 / 重启 | 登录有效期（天） 登录后最多多少天需要重新验证。 |
| `web.theme_pack` | `string` | `"builtin-warm-paper"` | pattern=^[a-z0-9][a-z0-9-]{0,63}$ | 隐藏 / 重启 | — |

## qq

QQ 正向 WebSocket 的部署参数（路线图 3.6）

声明：[QQConfig](../../aureus/common/config_platform.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `qq.account_id` | `string` | `""` | pattern=^(?:[1-9][0-9]{0,19})?$ | 只读 / 重启 | QQ 机器人账号 用于确认网关登录账号与当前配置一致的 QQ 号。 此项只能在本机配置文件修改。 |
| `qq.action_timeout_seconds` | `number` | `10.0` | maximum=120, exclusiveMinimum=0 | 只读 / 重启 | QQ 操作超时（秒） 向 QQ 网关发起一次操作后，最多等待多少秒取得响应。 此项只能在本机配置文件修改。 |
| `qq.allowed_group_id` | `string / null` | `null` | string(pattern=^[1-9][0-9]{0,19}$) | 只读 / 重启 | 允许的 QQ 群（可选） 不写表示允许所有群和私聊；填写后只允许该群和本人普通私聊。 此项只能在本机配置文件修改。 |
| `qq.avatar_cache_hours` | `integer` | `24` | minimum=1, maximum=8760 | 隐藏 / 重启 | — |
| `qq.avatar_negative_seconds` | `integer` | `300` | minimum=1, maximum=86400 | 隐藏 / 重启 | — |
| `qq.chat_actions_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | QQ 原生聊天动作 允许在获准会话发原生表情、贴表情、戳一戳或撤回自己的消息；平台未确认不算成功。 |
| `qq.enabled` | `boolean` | `false` | — | 只读 / 重启 | 启用 QQ 通道 决定启动时是否连接 QQ 网关收发消息。 此项只能在本机配置文件修改。 |
| `qq.endpoint` | `string` | `""` | — | 只读 / 重启 | QQ 网关地址 程序主动连接的 QQ 网关 WebSocket 服务地址。 此项只能在本机配置文件修改。 |
| `qq.follow_recall_enabled` | `boolean` | `false` | — | 可编辑 / 重启 | 原消息撤回时跟撤 默认关闭。只有平台通知原消息已撤回，才尝试撤掉自己直接关联且已送达的回复。 |
| `qq.inbound_event_backpressure_timeout_seconds` | `number` | `60.0` | exclusiveMinimum=0 | 隐藏、只读 / 重启 | — |
| `qq.inbound_event_queue_limit` | `integer` | `2000` | minimum=1 | 隐藏、只读 / 重启 | — |
| `qq.inbox_media_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | — |
| `qq.inbox_media_max_bytes` | `integer` | `8388608` | minimum=1, maximum=8388608 | 隐藏 / 重启 | — |
| `qq.inbox_media_total_megabytes` | `integer` | `1024` | minimum=1, maximum=1048576 | 隐藏 / 重启 | — |
| `qq.media_retention_days` | `integer` | `30` | minimum=0, maximum=3650 | 隐藏 / 重启 | — |
| `qq.poke_cooldown_seconds` | `number` | `60.0` | maximum=3600, exclusiveMinimum=0 | 可编辑 / 重启 | 戳一戳冷却（秒） 同一会话面对同一个人时，限制发戳与回应被戳的频率，避免反复打扰。 |
| `qq.poke_response_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 回应戳一戳 收到平台通知有人戳了自己时，允许判断是否回应。 |
| `qq.profile_like_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | — |
| `qq.profile_like_max_per_target_per_day` | `integer` | `10` | minimum=1, maximum=20 | 隐藏 / 重启 | — |
| `qq.profile_like_max_total_per_day` | `integer` | `50` | minimum=1, maximum=500 | 隐藏 / 重启 | — |
| `qq.reconnect_seconds` | `number` | `5.0` | maximum=120, exclusiveMinimum=0 | 只读 / 重启 | QQ 重连等待（秒） 与 QQ 网关断开或连接失败后，等待多久再连接。 此项只能在本机配置文件修改。 |
| `qq.token_key` | `string` | `""` | pattern=^(?:AUREUS_KEY_[A-Z0-9_]+)?$ | 隐藏、只读 / 重启 | — |

## qzone

独立的 QQ 空间开关与行动配额。

声明：[QzoneConfig](../../aureus/common/config_platform.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `qzone.allowed_friend_account_ids` | `array<string>` | `[]` | items(pattern=^[1-9][0-9]{0,19}$) | 可编辑 / 重启 | 空间好友账号白名单 填写 QQ 账号字符串的 JSON 数组。 |
| `qzone.bot_work_directory` | `string` | `""` | — | 可编辑 / 重启 | Bot 个人工作目录 填写运行 Aureus 的本机绝对目录。保存并重启后，在 Gallery 子目录手动放入可公开发布的图片。留空关闭图库。 |
| `qzone.browse_cooldown_seconds` | `integer` | `3600` | minimum=300, maximum=86400 | 可编辑 / 重启 | 浏览冷却（秒） 距离上一次浏览至少要等待多少秒。 |
| `qzone.browse_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 允许浏览 允许查看空间动态。 |
| `qzone.comment_cooldown_seconds` | `integer` | `1800` | minimum=60, maximum=86400 | 可编辑 / 重启 | 评论冷却（秒） 两次评论之间至少要等待多少秒。 |
| `qzone.comment_enabled` | `boolean` | `false` | — | 可编辑 / 重启 | 允许评论（需权限） 允许给空间动态留言，仍需开通评论权限。 |
| `qzone.enabled` | `boolean` | `false` | — | 可编辑 / 重启 | 启用 QQ 空间 开启后按下方权限和预算处理 QQ 空间动态。 |
| `qzone.like_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 允许动态点赞 允许给空间动态点赞，受每日额度限制。 |
| `qzone.max_browses_per_day` | `integer` | `6` | minimum=0, maximum=48 | 可编辑 / 重启 | 每日浏览上限 每天最多可浏览空间多少次。 |
| `qzone.max_comments_per_day` | `integer` | `5` | minimum=0, maximum=50 | 可编辑 / 重启 | 每日评论上限 每天最多可发布多少条评论。 |
| `qzone.max_likes_per_day` | `integer` | `15` | minimum=0, maximum=100 | 可编辑 / 重启 | 每日动态点赞上限 每天最多可给多少条动态点赞。 |
| `qzone.max_posts_per_day` | `integer` | `1` | minimum=0, maximum=10 | 可编辑 / 重启 | 每日发帖上限 每天最多可发布多少条动态。 |
| `qzone.post_cooldown_seconds` | `integer` | `21600` | minimum=600, maximum=604800 | 可编辑 / 重启 | 发帖冷却（秒） 两次发帖之间至少要等待多少秒。 |
| `qzone.post_enabled` | `boolean` | `false` | — | 可编辑 / 重启 | 允许发说说（需权限） 允许发布动态，仍需开通发帖权限。 |

## feedback

反馈的配置（aureus.toml 的 [feedback]，设计见 docs/10-decisions.md 的 D67）。

声明：[FeedbackConfig](../../aureus/common/config_social.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `feedback.dialogue_feedback_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | — |
| `feedback.dialogue_feedback_window_seconds` | `integer` | `600` | minimum=60, maximum=3600 | 隐藏 / 重启 | — |
| `feedback.enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 反馈统计 是否根据过去的结果统计反馈。 |
| `feedback.min_samples` | `integer` | `10` | minimum=1 | 可编辑 / 重启 | 样本下限 至少积累多少次结果，系统才认为样本足够。 |
| `feedback.window_size` | `integer` | `50` | minimum=1 | 可编辑 / 重启 | 反馈统计窗口 统计时最多参考最近多少次结果。 |

## judge

判断器官的配置（aureus.toml 的 [judge]，设计见 docs/10-decisions.md 的 D68）。

声明：[JudgeConfig](../../aureus/common/config_social.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `judge.context_messages` | `integer` | `5` | minimum=0 | 可编辑 / 重启 | 判断参考消息数 判断时额外参考最近多少条对话。 |
| `judge.enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 事件判断 是否让判断器官解读事件。 |
| `judge.state_context_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 判断前读取自身状态 判断时参考当前可用的身体、情绪和心情读数；关闭不影响判断器调用或回复调节。 |
| `judge.timeout_seconds` | `number` | `120.0` | exclusiveMinimum=0 | 可编辑 / 重启 | 判断超时（秒） 一次判断最多等多少秒。 |

## hormones

激素的配置（aureus.toml 的 [hormones]，设计见 docs/10-decisions.md 的 D69）。

声明：[HormonesConfig](../../aureus/common/config_body.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `hormones.anger_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 怒气反应 是否允许事件引起怒气变化。 |
| `hormones.anger_half_life_seconds` | `number` | `600.0` | exclusiveMinimum=0 | 只读 / 重启 | 怒气半衰期（秒） 没有新刺激时，怒气降到一半需要多少秒。 调整此项需编辑本机配置文件。 |
| `hormones.base_amount` | `number` | `0.5` | maximum=1, exclusiveMinimum=0 | 只读 / 重启 | 基础增量 计算一次激素反应时采用的起始增量。 调整此项需编辑本机配置文件。 |
| `hormones.calm_below` | `number` | `0.2` | minimum=0, maximum=1 | 只读 / 重启 | 怒气平息门槛 怒气降到多少以下算冲突平息。 调整此项需编辑本机配置文件。 |
| `hormones.cold_shoulder_at` | `number` | `0.8` | maximum=1, exclusiveMinimum=0 | 只读 / 重启 | 冷处理门槛 怒气达到多少时开始冷处理。 调整此项需编辑本机配置文件。 |
| `hormones.enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 激素调节 是否启用整套激素反应。 |
| `hormones.hurt_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 低落反应 是否允许事件引起低落变化。 |
| `hormones.hurt_half_life_seconds` | `number` | `1800.0` | exclusiveMinimum=0 | 只读 / 重启 | 低落半衰期（秒） 没有新刺激时，低落降到一半需要多少秒。 调整此项需编辑本机配置文件。 |
| `hormones.hurt_shorten_at` | `number` | `0.5` | maximum=1, exclusiveMinimum=0 | 只读 / 重启 | 低落短回复门槛 低落达到多少时缩短回复。 调整此项需编辑本机配置文件。 |
| `hormones.joy_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 愉悦反应 是否允许事件引起愉悦变化。 |
| `hormones.joy_half_life_seconds` | `number` | `900.0` | exclusiveMinimum=0 | 只读 / 重启 | 愉悦半衰期（秒） 没有新刺激时，愉悦降到一半需要多少秒。 调整此项需编辑本机配置文件。 |
| `hormones.max_retaliations` | `integer` | `3` | minimum=0 | 只读 / 重启 | 回击次数上限 同一场冲突中最多允许回击多少次。 调整此项需编辑本机配置文件。 |
| `hormones.max_single_rise` | `number` | `0.4` | maximum=1, exclusiveMinimum=0 | 只读 / 重启 | 单次增幅上限 一个事件最多让激素值上涨多少。 调整此项需编辑本机配置文件。 |
| `hormones.min_confidence` | `number` | `0.3` | minimum=0, maximum=1 | 只读 / 重启 | 判断把握下限 判断的把握达到多少才会触发反应。 调整此项需编辑本机配置文件。 |
| `hormones.repeat_decay` | `number` | `0.6` | maximum=1, exclusiveMinimum=0 | 只读 / 重启 | 重复触发系数 同类刺激重复出现时，后续反应按多大比例减弱。 调整此项需编辑本机配置文件。 |
| `hormones.repeat_window_seconds` | `number` | `600.0` | exclusiveMinimum=0 | 只读 / 重启 | 重复统计时段（秒） 相隔多少秒以内的同类刺激算重复触发。 调整此项需编辑本机配置文件。 |
| `hormones.retaliate_at` | `number` | `0.5` | maximum=1, exclusiveMinimum=0 | 只读 / 重启 | 回击门槛 怒气达到多少时允许回击。 调整此项需编辑本机配置文件。 |
| `hormones.surprise_at` | `number` | `0.5` | maximum=1, exclusiveMinimum=0 | 只读 / 重启 | 惊讶即时回复门槛 惊讶达到多少时触发即时回复。 调整此项需编辑本机配置文件。 |
| `hormones.surprise_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 惊讶反应 是否允许事件引起惊讶变化。 |
| `hormones.surprise_gap` | `number` | `0.5` | maximum=1, exclusiveMinimum=0 | 只读 / 重启 | 预期偏差门槛 实际结果和预期相差多少才算意外。 调整此项需编辑本机配置文件。 |
| `hormones.surprise_half_life_seconds` | `number` | `180.0` | exclusiveMinimum=0 | 只读 / 重启 | 惊讶半衰期（秒） 没有新刺激时，惊讶降到一半需要多少秒。 调整此项需编辑本机配置文件。 |

## cortisol

皮质醇启发的主动联系调节（D89、D91 与 3.8）。

声明：[CortisolConfig](../../aureus/common/config_body.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `cortisol.baseline_span` | `number` | `0.4` | minimum=0, maximum=1 | 只读 / 重启 | 昼夜跨度 本地昼夜基线从谷值到峰值的无量纲跨度。 调整此项需编辑本机配置文件。 |
| `cortisol.defer_at` | `number` | `0.75` | maximum=1, exclusiveMinimum=0 | 只读 / 重启 | 延后门槛 读数达到门槛时，后续心跳会重新评估可选主动联系。 调整此项需编辑本机配置文件。 |
| `cortisol.enabled` | `boolean` | `false` | — | 只读 / 重启 | 启用调节 根据本地时相和已结算的承诺失败推迟可选主动联系。 此项只能在本机配置文件修改。 |
| `cortisol.failure_peak` | `number` | `0.55` | minimum=0, maximum=1 | 只读 / 重启 | 单次失败增量峰值 一次结算失败可带来的最大无量纲增量。 调整此项需编辑本机配置文件。 |
| `cortisol.half_life_seconds` | `number` | `3960.0` | minimum=1, maximum=86400 | 只读 / 重启 | 峰后半衰期（秒） 达到峰值后增量降到一半所需的时间。 调整此项需编辑本机配置文件。 |
| `cortisol.rise_seconds` | `number` | `600.0` | minimum=1, maximum=86400 | 只读 / 重启 | 上升时间（秒） 从失败结算到该次增量达到峰值的时间。 调整此项需编辑本机配置文件。 |

## people

人际的配置（aureus.toml 的 [people]，好感的设计见 docs/10-decisions.md 的 D71）。

声明：[PeopleConfig](../../aureus/common/config_social.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `people.affinity_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 好感调节 是否根据互动经历调整好感。 |
| `people.daily_fall_cap` | `number` | `8.0` | minimum=0 | 可编辑 / 重启 | 每日降幅上限 一天内好感最多可以减少多少。 |
| `people.daily_rise_cap` | `number` | `5.0` | minimum=0 | 可编辑 / 重启 | 每日增幅上限 一天内好感最多可以增加多少。 |
| `people.group_reflection_batch_size` | `integer` | `20` | minimum=5, maximum=100 | 隐藏 / 重启 | — |
| `people.group_reflection_cooldown_seconds` | `integer` | `1800` | minimum=60, maximum=86400 | 隐藏 / 重启 | — |
| `people.history_in_reply_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 回复参考人物资料 是否在正常回复时带上与当前对话有关的迁入人物资料；关闭后仍可查看来源。 |
| `people.history_in_reply_limit` | `integer` | `5` | minimum=1, maximum=20 | 可编辑 / 重启 | 回复里的人物历史条数 回复上下文里最多带几条这个人的迁移资料，范围 1–20。 |
| `people.interaction_amount` | `number` | `0.5` | minimum=0 | 可编辑 / 重启 | 日常互动增量 当天有过交流时好感增加多少。 |
| `people.neglect_daily_decay` | `number` | `0.1` | minimum=0, maximum=0.5 | 隐藏 / 重启 | — |
| `people.neglect_initiative_block_at` | `number` | `0.6` | minimum=0.1, maximum=1 | 隐藏 / 重启 | — |
| `people.offense_amount` | `number` | `4.0` | minimum=0 | 可编辑 / 重启 | 冒犯减量 受到冒犯后好感减少多少。 |
| `people.praise_amount` | `number` | `3.0` | minimum=0 | 可编辑 / 重启 | 夸奖增量 受到夸奖后好感增加多少。 |
| `people.profile_alias_maintenance_in_reply_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 回复使用本地人物别名 回复检索人物资料时，是否也用本地维护的别名匹配人物。 |
| `people.profile_content_maintenance_in_reply_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 回复使用本地画像修订 关闭只影响回复使用本地画像正文或证据覆盖；网页仍保留维护记录。 |
| `people.reconciliation_affinity_below` | `number` | `35.0` | minimum=1, maximum=80 | 隐藏 / 重启 | — |
| `people.reconciliation_positive_streak` | `integer` | `3` | minimum=2, maximum=10 | 隐藏 / 重启 | — |
| `people.rejection_amount` | `number` | `2.0` | minimum=0 | 可编辑 / 重启 | 拒绝减量 被拒绝后好感减少多少。 |
| `people.social_ledger_budget_chars` | `integer` | `350` | minimum=0, maximum=1200 | 隐藏 / 重启 | — |
| `people.social_ledger_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | — |
| `people.stranger_affinity` | `number` | `30.0` | exclusiveMinimum=0, exclusiveMaximum=100 | 可编辑 / 重启 | 陌生人初始好感 初次遇到陌生人时采用的好感值。 |
| `people.thread_default_ttl_days` | `integer` | `10` | minimum=1, maximum=30 | 隐藏 / 重启 | — |
| `people.thread_max_open_per_person` | `integer` | `5` | minimum=1, maximum=15 | 隐藏 / 重启 | — |
| `people.thread_max_ttl_days` | `integer` | `30` | minimum=1, maximum=30 | 隐藏 / 重启 | — |
| `people.user_initial_affinity` | `number` | `80.0` | exclusiveMinimum=0, exclusiveMaximum=100 | 可编辑 / 重启 | 用户初始好感 首次建立用户资料时采用的好感值。 |

## empathy

同理心的配置（aureus.toml 的 [empathy]，设计见 docs/10-decisions.md 的 D72）。

声明：[EmpathyConfig](../../aureus/common/config_body.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `empathy.affinity_floor` | `number` | `0.2` | minimum=0, maximum=1 | 可编辑 / 重启 | 好感系数下限 好感很低时，计算共情至少使用这个系数。 |
| `empathy.base_amount` | `number` | `0.3` | maximum=1, exclusiveMinimum=0 | 可编辑 / 重启 | 共情基础量 计算一次共情反应时采用的起始强度。 |
| `empathy.enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 同理心 是否根据对方的感受产生共情反应。 |

## mood

心情的配置（aureus.toml 的 [mood]，设计见 docs/10-decisions.md 的 D73）。

声明：[MoodConfig](../../aureus/common/config_body.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `mood.cautious_below` | `number` | `-0.3` | minimum=-1, maximum=1 | 可编辑 / 重启 | 谨慎门槛 心情低于多少时进入谨慎状态。 |
| `mood.enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 心情调节 是否让近期经历影响心情。 |
| `mood.failure_amount` | `number` | `0.1` | minimum=0 | 可编辑 / 重启 | 失败减量 一次失败让心情降低多少。 |
| `mood.half_life_seconds` | `number` | `21600.0` | exclusiveMinimum=0 | 只读 / 重启 | 心情半衰期（秒） 心情偏离平常水平的幅度减半需要多少秒。 调整此项需编辑本机配置文件。 |
| `mood.hormone_weight` | `number` | `0.5` | minimum=0 | 可编辑 / 重启 | 激素影响权重 激素变化对心情有多大影响。 |
| `mood.max_single_change` | `number` | `0.2` | maximum=1, exclusiveMinimum=0 | 可编辑 / 重启 | 单次变化上限 一件事最多能让心情改变多少。 |
| `mood.recover_above` | `number` | `-0.15` | minimum=-1, maximum=1 | 可编辑 / 重启 | 恢复门槛 心情回升到多少时退出谨慎状态。 |
| `mood.stress_weight` | `number` | `0.3` | minimum=0, maximum=1 | 可编辑 / 重启 | 压力影响权重 压力对心情的下拉作用有多强。 |
| `mood.success_amount` | `number` | `0.05` | minimum=0 | 可编辑 / 重启 | 成功增量 一次成功让心情提高多少。 |

## agenda

日程的配置（aureus.toml 的 [agenda]，设计见 docs/10-decisions.md 的 D74）。

声明：[AgendaConfig](../../aureus/common/config_social.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `agenda.context_items` | `integer` | `5` | minimum=1 | 可编辑 / 重启 | 回复待办条数 回复时最多带上多少条相关待办。 |
| `agenda.enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 日程管理 是否记录并跟进承诺和待办。 |
| `agenda.expire_grace_days` | `number` | `3.0` | minimum=0 | 可编辑 / 重启 | 逾期宽限期（天） 到期后再等多少天才标为过期。 |
| `agenda.max_due_days` | `integer` | `90` | minimum=1 | 可编辑 / 重启 | 最远到期日（天） 新事项的截止日期最远能定在多少天后。 |
| `agenda.max_open_per_person` | `integer` | `20` | minimum=1 | 可编辑 / 重启 | 每人待办上限 同一个人名下最多同时保留多少条未完成事项。 |

## initiative

主动联系的配置（aureus.toml 的 [initiative]，设计见 D76、D338）。

声明：[InitiativeConfig](../../aureus/common/config_social.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `initiative.allow_friends` | `boolean` | `true` | — | 可编辑 / 重启 | 主动私聊好友 允许联系高好感且已开启自动回复的好友。 |
| `initiative.allow_groups` | `boolean` | `true` | — | 可编辑 / 重启 | 主动群聊发言 允许在近期活跃且已开启自动回复的群聊冒泡。 |
| `initiative.answer_window_hours` | `number` | `6.0` | exclusiveMinimum=0 | 可编辑 / 重启 | 回应等待时间（小时） 主动联系后，多久以内的回复算作这次联系的回应。 |
| `initiative.enabled` | `boolean` | `false` | — | 可编辑 / 重启 | 主动联系 开启后允许多目标主动发言与无聊时找人聊天。 |
| `initiative.friend_min_affinity` | `number` | `55.0` | minimum=0.0, maximum=100.0 | 可编辑 / 重启 | 好友最低好感 主动私聊好友需要达到的好感度。 |
| `initiative.give_up_after` | `integer` | `3` | minimum=1 | 可编辑 / 重启 | 未回应次数上限 连续多少次联系没有收到回应后停止尝试。 |
| `initiative.group_cooldown_hours` | `number` | `6.0` | minimum=0.5, maximum=72.0 | 可编辑 / 重启 | 群聊联系间隔（小时） 两次主动在同一个群发言的最短间隔。 |
| `initiative.group_silent_minutes` | `number` | `90.0` | minimum=5.0, maximum=1440.0 | 可编辑 / 重启 | 群聊静默时长（分钟） 群聊静默达到此时长才考虑主动冒泡。 |
| `initiative.max_interval_hours` | `number` | `48.0` | exclusiveMinimum=0 | 可编辑 / 重启 | 最长联系间隔（小时） 调整联系频率时，间隔最多延长到多少小时。 |
| `initiative.max_per_day` | `integer` | `6` | minimum=1, maximum=50 | 可编辑 / 重启 | 每日联系上限 一天最多主动联系多少次。 |
| `initiative.min_interval_hours` | `number` | `1.0` | minimum=0.1, maximum=24.0 | 可编辑 / 重启 | 最短联系间隔（小时） 两次主动联系至少相隔多少小时。 |
| `initiative.share_findings_independently` | `boolean` | `true` | — | 可编辑 / 重启 | 主动分享探索收获 允许尚未分享的探索收获独立触发主动联系。 |
| `initiative.share_reflection_independently` | `boolean` | `true` | — | 可编辑 / 重启 | 主动分享夜间沉淀 允许昨晚尚未分享的沉淀独立触发主动联系。 |
| `initiative.skip_cooldown_minutes` | `number` | `30.0` | minimum=5.0, maximum=360.0 | 可编辑 / 重启 | 复评间隔（分钟） 规划器暂不开口后，到再次考虑同一目标的间隔。 |

## interests

兴趣的开关、容量和自行改动限额（D79）。

声明：[InterestsConfig](../../aureus/common/config_social.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `interests.enabled` | `boolean` | `false` | — | 可编辑 / 重启 | 兴趣管理 是否允许记录和调整兴趣。 |
| `interests.max_active` | `integer` | `10` | minimum=1, maximum=50 | 可编辑 / 重启 | 活跃兴趣上限 同时可以保留多少个活跃兴趣。 |
| `interests.max_changes_per_day` | `integer` | `3` | minimum=0 | 可编辑 / 重启 | 每日兴趣变更上限 一天最多自行调整兴趣多少次。 |

## exploration

只读小探索的频率、网页限制和总结器官（D79）。

声明：[ExplorationConfig](../../aureus/common/config_social.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `exploration.enabled` | `boolean` | `false` | — | 可编辑 / 重启 | 自主探索 是否允许围绕兴趣主动查找资料。 |
| `exploration.fetch_timeout_seconds` | `number` | `10.0` | maximum=60, exclusiveMinimum=0 | 可编辑 / 重启 | 网页读取超时（秒） 读取一个网页最多等待多少秒。 |
| `exploration.max_page_bytes` | `integer` | `1048576` | minimum=1024, maximum=10485760 | 可编辑 / 重启 | 网页体积上限（字节） 读取一个网页时最多接收多少字节。 |
| `exploration.max_page_chars` | `integer` | `6000` | minimum=200, maximum=20000 | 可编辑 / 重启 | 网页字数上限 每个网页最多提取多少字符作为资料。 |
| `exploration.max_per_day` | `integer` | `3` | minimum=1 | 可编辑 / 重启 | 每日探索上限 一天最多发起多少次探索。 |
| `exploration.max_results` | `integer` | `5` | minimum=1, maximum=10 | 可编辑 / 重启 | 搜索结果上限 一次探索最多查看多少条搜索结果。 |
| `exploration.min_interval_hours` | `number` | `4.0` | exclusiveMinimum=0 | 可编辑 / 重启 | 探索间隔下限（小时） 两次探索至少相隔多少小时。 |
| `exploration.search_endpoint` | `string` | `""` | — | 可编辑、不可恢复默认 / 重启 | 搜索服务地址 填写 SearXNG 的完整搜索地址，例如 https://search.example.com/search。 |
| `exploration.search_provider` | `none / searxng` | `"none"` | — | 可编辑 / 重启 | 搜索服务 探索时使用哪个搜索服务。 |
| `exploration.share_within_days` | `number` | `3.0` | exclusiveMinimum=0 | 可编辑 / 重启 | 发现分享期限（天） 多少天以内的探索发现可以在对话中分享。 |

## memory

增量记忆索引和按关键词召回的开关与上限（D80）。

声明：[MemoryConfig](../../aureus/common/config_memory.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `memory.auto_correction_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | — |
| `memory.consolidation_batch` | `integer` | `64` | minimum=1, maximum=500 | 可编辑 / 重启 | 记忆整理批量条数 每批后台整理最多读取多少条候选记录。 |
| `memory.consolidation_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 后台记忆整理 允许在后台整理之前尚未处理的记忆记录。 |
| `memory.consolidation_extract_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 整理时提取记忆要点 开启后台记忆整理后，是否再用总结器官提取事实或关系。 |
| `memory.consolidation_half_life_days` | `number` | `30.0` | exclusiveMinimum=0 | 可编辑 / 重启 | 记忆基础半衰期（天） 一条尚未想起过的记忆，每过这么多天，时间权重减半。权重低的记忆在召回时排得更靠后。 |
| `memory.enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 记忆索引 是否为记忆建立可搜索的索引。 |
| `memory.graph_recall_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 关系图谱检索 允许检索关系图中的人物和关联证据作为回复参考。 |
| `memory.heuristic_fact_max_results` | `integer` | `0` | minimum=0, maximum=20 | 可编辑 / 重启 | 自然召回事实条数 每轮规划前单独提供的事实条数，范围 0–20，0 关闭，不影响主动查询。 |
| `memory.heuristic_impression_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | — |
| `memory.heuristic_impression_min_new_messages` | `integer` | `3` | minimum=1, maximum=20 | 隐藏 / 重启 | — |
| `memory.heuristic_impression_ttl_seconds` | `integer` | `120` | minimum=10, maximum=600 | 隐藏 / 重启 | — |
| `memory.heuristic_max_results` | `integer` | `3` | minimum=1, maximum=20 | 可编辑 / 重启 | 自然召回条数 每轮规划前按回忆提示词自然召回的条数，范围 1–20。 |
| `memory.heuristic_profile_chars` | `integer` | `120` | minimum=40, maximum=300 | 可编辑 / 重启 | 简略画像字数 每位发送者的简略画像字数上限，范围 40–300。 |
| `memory.heuristic_profile_max_results` | `integer` | `2` | minimum=0, maximum=5 | 可编辑 / 重启 | 简略画像条数 每轮规划前最多提供几位已认识发送者的画像，范围 0–5，0 关闭。 |
| `memory.heuristic_recall_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 规划前自动召回 按当前对话里的回忆提示词预取记忆，并为规划器补充当前批次发送者的简略画像。 |
| `memory.index_batch` | `integer` | `200` | minimum=1, maximum=5000 | 可编辑 / 重启 | 索引批量条数 每次最多把多少条记录加入索引。 |
| `memory.knowledge_vector_backfill_batch` | `integer` | `32` | minimum=1, maximum=200 | 隐藏 / 重启 | — |
| `memory.knowledge_vector_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | — |
| `memory.max_recall_chars` | `integer` | `4000` | minimum=100, maximum=20000 | 可编辑 / 重启 | 多轮召回字符上限 规划器合并多轮记忆查询时的总字符预算，范围 100–20000；只保留放得下的完整条目。 |
| `memory.max_results` | `integer` | `6` | minimum=1, maximum=20 | 可编辑 / 重启 | 记忆检索上限 一次最多找回多少条相关记忆。 |
| `memory.query_default_limit` | `integer` | `8` | minimum=1, maximum=20 | 可编辑 / 重启 | 查询工具默认条数 规划器查询记忆时没有指定条数，就使用这个默认条数，范围 1–20。 |
| `memory.recall_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 回复记忆检索 回复前是否查找相关旧记忆。 |
| `memory.recall_feedback_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 人工召回评价 评价已投递回复的记忆依据。标为有用可提高后续排序，标为无用可降低排序。 |
| `memory.reinforcement_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 长期记忆衰减与强化 长期记忆进入规划器（Planner）的实际输入就算想起，即使本轮没有回复。想起后重新计时，衰减也会变慢。 |
| `memory.reinforcement_max_half_life_days` | `number` | `180.0` | minimum=30.0, maximum=730.0 | 可编辑 / 重启 | 强化后最长半衰期（天） 每想起一次，半衰期增加基础时长的一半，最多延长到这里设定的天数。 依赖 `memory.reinforcement_enabled`。 |
| `memory.removal_operations_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 允许可逆移除记忆资料 是否开放对记忆资料的移除与撤销操作；不是删除原始记录。 |
| `memory.rerank_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | — |
| `memory.rrf_graph_weight` | `number` | `0.15` | minimum=0, maximum=1 | 隐藏 / 重启 | — |
| `memory.rrf_k` | `integer` | `60` | minimum=1, maximum=200 | 隐藏 / 重启 | — |
| `memory.rrf_sparse_weight` | `number` | `0.4` | minimum=0, maximum=1 | 隐藏 / 重启 | — |
| `memory.rrf_vector_weight` | `number` | `0.45` | minimum=0, maximum=1 | 隐藏 / 重启 | — |

## language

习得语言的召回、增量学习与表达向量候选上限（D89、D119）。

声明：[LanguageConfig](../../aureus/common/config_memory.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `language.cleanup_batch_limit` | `integer` | `200` | minimum=1, maximum=1000 | 可编辑 / 重启 | 每批学习整理上限 每次维护最多停用的条目总数，由表达和黑话共享，余下留到后续批次。 |
| `language.cleanup_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 定期整理学习条目 合并重复表达与黑话，停用无释义且从未进入回复参考的学习条目；不删除，可恢复。 |
| `language.cleanup_interval_hours` | `integer` | `24` | minimum=1, maximum=168 | 可编辑 / 重启 | 学习整理间隔（小时） 后台检查重复和无用学习条目的间隔；恢复的条目至少保护一天。 |
| `language.curation_emoji_similarity` | `number` | `0.95` | minimum=0.8, maximum=0.99 | 隐藏 / 重启 | — |
| `language.curation_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | — |
| `language.curation_expression_similarity` | `number` | `0.92` | minimum=0.7, maximum=0.99 | 隐藏 / 重启 | — |
| `language.curation_jargon_recheck_days` | `integer` | `30` | minimum=7, maximum=365 | 隐藏 / 重启 | — |
| `language.curation_jargon_window_days` | `integer` | `14` | minimum=1, maximum=90 | 隐藏 / 重启 | — |
| `language.curation_mode` | `report / apply` | `"report"` | — | 隐藏 / 重启 | — |
| `language.curation_persona_mode` | `conservative / adapt` | `"conservative"` | — | 隐藏 / 重启 | — |
| `language.expression_quality_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 独立质检表达 默认开启。判断器官每批最多额外检查 10 个表达，按可选模型预算计费。不合适、检查失败或预算拒绝的条目不入库；质检通过的条目无需人工批准。 |
| `language.expression_rerank_dedup_similarity` | `number` | `0.85` | minimum=0.5, maximum=1.0 | 隐藏 / 重启 | — |
| `language.expression_rerank_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | — |
| `language.expression_rerank_min_score` | `number` | `0.25` | minimum=-10.0, maximum=10.0 | 可编辑 / 重启 | 重排序最低相关度分数 纯重排序直接选表达时，低于该分数的候选会被过滤，全不达标则本轮不注入表达；按所用重排序模型分值区间调整。 |
| `language.expression_rerank_pool_size` | `integer` | `50` | minimum=10, maximum=100 | 隐藏 / 重启 | — |
| `language.expression_rerank_top_k` | `integer` | `15` | minimum=5, maximum=30 | 隐藏 / 重启 | — |
| `language.expression_selector_enabled` | `boolean` | `false` | — | 可编辑 / 重启 | 表达二次模型终选 启用重排序后，是否再调用快速模型从精排候选中挑选 0–5 条表达；默认关闭以省去额外模型耗时。未配置重排序时自动回退快速模型。 |
| `language.expression_vector_candidates` | `integer` | `20` | minimum=1, maximum=50 | 可编辑 / 重启 | 表达召回候选数 未启用或回退重排序时，表达向量召回最多取多少条候选，范围 1–50，默认 20；启用重排序时改用重排序粗召回上限（默认 50）。 |
| `language.recall_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 回复参考习得语言 回复前检索可用的表达方式和黑话。配好本机嵌入模型后，自动使用表达向量；没有向量结果时使用普通候选。 |

## diary

每日日记的器官、当地写作时刻和长度限制（D80）。

声明：[DiaryConfig](../../aureus/common/config_memory.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `diary.enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 日记 是否根据当天的经历写日记。 |
| `diary.max_chars` | `integer` | `1500` | minimum=100, maximum=10000 | 可编辑 / 重启 | 日记字数上限 单篇日记最多保留多少字符。 |
| `diary.max_input_chars` | `integer` | `6000` | minimum=1000, maximum=50000 | 可编辑 / 重启 | 经历字数上限 写日记时最多参考多少字符的经历。 |
| `diary.write_after_hour` | `integer` | `22` | minimum=0, maximum=23 | 可编辑 / 重启 | 日记起写时间 每天几点以后可以开始写日记。 |

## persona_growth

人设成长的慢速调整规则；会改自己的行为默认关闭（D81）。

声明：[PersonaGrowthConfig](../../aureus/common/config_memory.py)。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `persona_growth.check_immutable_conflict` | `boolean` | `true` | — | 隐藏 / 重启 | — |
| `persona_growth.enabled` | `boolean` | `false` | — | 可编辑 / 重启 | 人设成长 是否允许根据经历调整可成长的人设层。 |
| `persona_growth.include_diary` | `boolean` | `false` | — | 隐藏 / 重启 | — |
| `persona_growth.include_whitelisted_friends` | `boolean` | `false` | — | 隐藏 / 重启 | — |
| `persona_growth.layer_cooldown_days` | `integer` | `7` | minimum=1, maximum=365 | 可编辑 / 重启 | 同层调整间隔（天） 同一层人设两次调整至少相隔多少天。 |
| `persona_growth.max_chars_from_empty` | `integer` | `200` | minimum=20, maximum=1000 | 可编辑 / 重启 | 空层首写字数上限 首次填写空白人设层时最多可以写多少字符。 |
| `persona_growth.max_input_chars` | `integer` | `6000` | minimum=1000, maximum=50000 | 可编辑 / 重启 | 材料字数上限 提出建议前最多参考多少字符的材料。 |
| `persona_growth.max_layer_chars` | `integer` | `1000` | minimum=100, maximum=5000 | 可编辑 / 重启 | 单层字数上限 一层人设最多可以保留多少字符。 |
| `persona_growth.min_similarity` | `number` | `0.7` | minimum=0.3, maximum=0.99 | 可编辑 / 重启 | 新旧相似度下限 新内容和原内容至少要有多相似才允许采用。 |
| `persona_growth.whitelisted_friend_min_affinity` | `number` | `70.0` | minimum=50.0, maximum=99.0 | 隐藏 / 重启 | — |
| `persona_growth.whitelisted_friend_person_ids` | `array<integer>` | `[]` | — | 隐藏 / 重启 | — |

## SpeechRule

一句由维护者配置的发言规则。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `enabled` | `boolean` | `true` | — | 随所属字段 | — |
| `text` | `string` | 必填 | minLength=1, maxLength=400 | 随所属字段 | — |

## SpeechRuleGroup

可供全局或特定会话选择的一组规则。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `casual` | `boolean` | `true` | — | 随所属字段 | — |
| `name` | `string` | 必填 | minLength=1, maxLength=80 | 随所属字段 | — |
| `rules` | `array<SpeechRule>` | `[]` | maxItems=20 | 随所属字段 | — |

## StyleRule

一条零 Token 出站替换规则。

| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |
|---|---|---|---|---|---|
| `enabled` | `boolean` | `true` | — | 随所属字段 | — |
| `name` | `string` | 必填 | minLength=1, maxLength=80 | 随所属字段 | — |
| `pattern` | `string` | 必填 | minLength=1, maxLength=500 | 随所属字段 | — |
| `replacement` | `string` | 必填 | maxLength=500 | 随所属字段 | — |
