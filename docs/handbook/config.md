# 运行配置参考

本页由代码声明生成。修改声明后运行 `uv run python scripts/export_handbook.py` 更新。[返回开发手册](README.md)

配置文件位于数据根目录的 `config/aureus.toml`。字段名前缀表示所在配置节，如 `web.port` 表示 `[web]` 中的 `port`。嵌套规则的结构见表格末尾。表中列出程序默认值，`null` 表示未指定，在 TOML 中应省略此项。取值范围、长度和格式约束来自 JSON Schema。跨字段约束见各节的源码。

控制台权限以[配置编辑规则](../../aureus/web/config_files.py)为准。隐藏项不出现在普通表单中。外观页可即时应用主题包。修改 `safety` 和 `web` 配置时由同一服务校验密码。生效方式列展示字段声明，具体变更以保存回执为准。

[顶层字段](#顶层字段) · [safety](#safety) · [style_guard](#style_guard) · [speech_rules](#speech_rules) · [chinese_typo](#chinese_typo) · [heartbeat](#heartbeat) · [attention_drift](#attention_drift) · [indexing](#indexing) · [vision](#vision) · [body](#body) · [time](#time) · [snapshots](#snapshots) · [background](#background) · [web](#web) · [qq](#qq) · [qzone](#qzone) · [feedback](#feedback) · [judge](#judge) · [hormones](#hormones) · [cortisol](#cortisol) · [people](#people) · [empathy](#empathy) · [mood](#mood) · [agenda](#agenda) · [initiative](#initiative) · [interests](#interests) · [exploration](#exploration) · [memory](#memory) · [language](#language) · [diary](#diary) · [persona_growth](#persona_growth) · [SpeechRule](#speechrule) · [SpeechRuleGroup](#speechrulegroup) · [StyleRule](#stylerule)

## 顶层字段

字段声明见 [RuntimeConfig](../../aureus/common/config.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `config_version` | `integer` | `1` | minimum=1 | 只读 / 重启 | 配置版本。标记程序应按哪个版本的格式读取这份配置。配置格式由程序维护，网页仅显示当前版本。 |
| `log_level` | `DEBUG / INFO / WARNING / ERROR` | `"INFO"` | — | 可编辑 / 重启 | 日志级别。控制日志记录的详细程度。可选值为 `DEBUG`（调试）、`ERROR`（错误）、`INFO`（信息）、`WARNING`（警告）。 |

## safety

限制模型调用的总用量、并发数和失败重试频率。

字段声明见 [SafetyConfig](../../aureus/common/config_operation.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `safety.failure_pause_seconds` | `integer` | `300` | minimum=1 | 可编辑 / 重启 | 失败暂停时长（秒）。连续失败触发暂停后，该器官等待多少秒才允许再试。 |
| `safety.max_calls_per_minute` | `integer / null` | `null` | integer(minimum=1) | 可编辑 / 重启 | 每个器官每分钟调用上限。每个器官单独统计最近一分钟的调用次数。一个器官达到上限，其他器官仍可使用。留空不限。 |
| `safety.max_concurrent_organ_calls` | `integer` | `5` | minimum=1, maximum=8 | 可编辑 / 重启 | 器官并发上限。所有器官共用 1–8 个并发名额。模型测试使用独立名额。 |
| `safety.max_consecutive_failures` | `integer` | `5` | minimum=1 | 可编辑 / 重启 | 连续失败上限。同一器官连续失败多少次后暂停该器官，成功一次清零。模型测试不因连续失败暂停。 |
| `safety.model_test_calls_per_minute` | `integer / null` | `null` | integer(minimum=1) | 可编辑 / 重启 | 模型测试每分钟上限。模型测试共用独立的频率限制，不占用各器官的次数。留空不限，仍计入全站用量。 |
| `safety.monthly_token_limit` | `integer / null` | `null` | integer(exclusiveMinimum=0) | 可编辑 / 重启 | 全站每月 Token 额度。按输入和输出的 Token 总量累计。达到额度后拒绝新调用，已放行的请求仍可能使总量超额。费用按模型价格估算，实际账单金额由供应商结算，不受此额度直接限制。 |
| `safety.runaway_guard_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 失控保护。关闭后不限制调用频率和连续失败。月度额度和并发限制仍有效。 |

## style_guard

在回复发出前检查异常内容，按规则调整表达和格式。

字段声明见 [StyleGuardConfig](../../aureus/common/config_speech.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `style_guard.clean_ai_tropes` | `boolean` | `true` | — | 可编辑 / 重启 | 移除客服尾句。清理日常闲聊中多余的客服话术。 |
| `style_guard.enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 整理发送前的语气。控制替换规则、闲聊格式和客服尾句清理，不影响模型报错拦截。 |
| `style_guard.intercept_model_errors` | `boolean` | `true` | — | 可编辑 / 重启 | 拦截模型风控报错。独立检查聊天、主动回复和 QQ 空间正文，命中的上游报错按调用失败处理，发送前再次检查。 |
| `style_guard.max_replace_per_rule` | `integer` | `3` | minimum=1, maximum=20 | 可编辑 / 重启 | 单条规则的替换次数。限制一条回复内每条规则可以替换多少处。 |
| `style_guard.policy_error_patterns` | `array<string>` | `["(?i)\\b(?:i cannot\|i can't\|i am unable to)\\b.*\\b(?:policy\|safety\|request)\\b", "(?i)\\bthis request (?:violates\|is against) (?:our )?(?:policy\|guidelines)\\b"]` | — | 可编辑 / 重启 | 风控报错识别规则。每条匹配式独立判断。清空后不会匹配任何报错。 |
| `style_guard.rules` | `array<StyleRule>` | `[]` | — | 可编辑 / 重启 | 语气替换规则。按顺序使用启用的正则规则替换正文，保留代码和网址。 |
| `style_guard.strip_markdown_in_casual_chat` | `boolean` | `true` | — | 可编辑 / 重启 | 简化闲聊格式。移除闲聊中的标题、粗体和列表符号。 |

## speech_rules

配置全局发言规则，也可按会话指定规则组。

字段声明见 [SpeechRulesConfig](../../aureus/common/config_speech.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `speech_rules.active` | `string` | `""` | — | 可编辑 / 重启 | 全局规则组。填写默认组名，空白表示未选择。 |
| `speech_rules.bindings` | `map<string, string>` | `{}` | — | 可编辑 / 重启 | 会话绑定。指定会话优先使用绑定，未绑定时使用全局组。QQ 空间可以单独绑定。 |
| `speech_rules.groups` | `array<SpeechRuleGroup>` | `[]` | — | 可编辑 / 重启 | 发言规则组。启用的要求会交给回复器。闲聊组还允许清理格式与客服尾句。改名或删除前请先检查下方绑定。 |

## chinese_typo

离线模拟中文输入错误，默认关闭。

字段声明见 [TypoConfig](../../aureus/common/config_speech.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `chinese_typo.blacklist` | `array<string>` | `[]` | — | 可编辑 / 重启 | 受保护的汉字。输入多个字会逐字保护。例如输入“北京”，其他词里的“北”和“京”也会受保护。 |
| `chinese_typo.correction_delay_seconds` | `string` | `"1.5-3"` | — | 可编辑 / 重启 | 纠错延迟。所有错别字纠错方式（直接补发、引用、撤回）共用的等待秒数。支持填写范围（如 1.5-3，表示区间内随机等待）或固定秒数（如 2），范围 0–30 秒。 |
| `chinese_typo.correction_max_cjk` | `integer` | `20` | minimum=1, maximum=200 | 可编辑 / 重启 | 纠错汉字上限。限制后续纠错片段的汉字数；原句总字数由「纠错原句字数上限」单独限制。 |
| `chinese_typo.correction_max_text_chars` | `integer` | `25` | minimum=0, maximum=500 | 可编辑 / 重启 | 纠错原句字数上限。单条回复超过该字数时，仍可能产生错字，但不再补发、引用或撤回纠错；设为 0 表示不限制。 |
| `chinese_typo.disable_recall_in_private` | `boolean` | `true` | — | 可编辑 / 重启 | 私聊禁用撤回纠错。开启后私聊不会撤回重发。关闭后也需通道支持撤回，其他纠错方式仍可用。 |
| `chinese_typo.enabled` | `boolean` | `false` | — | 可编辑 / 重启 | 启用中文错别字。让 QQ 普通文字回复偶尔写错字。可能补发、引用、撤回重发或保留错字；可用方式权重全为零时保留错字。 |
| `chinese_typo.error_rate` | `number` | `0.01` | minimum=0.0, maximum=0.5 | 可编辑 / 重启 | 单字替换概率。未触发或未命中整词替换时，每个汉字尝试替换为同音易混字的概率（实际替换还受字频权重筛选）。仅在触发单字替换后，才会按「错声调概率」额外混入其他声调候选。 |
| `chinese_typo.last_correction_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 允许推迟至末段纠错。分段发送时允许把纠错延后到最后一段。 |
| `chinese_typo.last_correction_probability` | `number` | `0.5` | minimum=0.0, maximum=1.0 | 可编辑 / 重启 | 推迟纠错概率。允许延迟纠错时，决定将纠错延至最后一段的概率。 |
| `chinese_typo.min_freq` | `integer` | `9` | minimum=0, maximum=1000 | 可编辑 / 重启 | 最低字频。按结巴词典聚合归一化到 0–1000 的汉字使用频率筛选替换候选，数值越大候选越常见。 |
| `chinese_typo.recall_resend_delay_multiplier` | `number` | `1.5` | minimum=0.0, maximum=10.0 | 可编辑 / 重启 | 撤回重发延迟倍率。撤回成功后再等待“纠错延迟 × 倍率”后重发，默认 1.5 倍；设为 0 则撤回后立即重发。 |
| `chinese_typo.tone_error_rate` | `number` | `0.1` | minimum=0.0, maximum=1.0 | 可编辑 / 重启 | 错声调概率。替换时选取错声调候选的概率。 |
| `chinese_typo.weight_direct` | `number` | `0.35` | minimum=0.0 | 可编辑 / 重启 | 直接纠错权重。决定是否采用直接补发纠错的相对概率。 |
| `chinese_typo.weight_none` | `number` | `0.2` | minimum=0.0 | 可编辑 / 重启 | 保留错字权重。决定是否保留错字的相对概率。 |
| `chinese_typo.weight_quote` | `number` | `0.25` | minimum=0.0 | 可编辑 / 重启 | 引用纠错权重。决定是否采用引用原消息纠错的相对概率。 |
| `chinese_typo.weight_recall` | `number` | `0.2` | minimum=0.0 | 可编辑 / 重启 | 撤回重发权重。决定是否采用撤回并重发的相对概率。 |
| `chinese_typo.word_replace_rate` | `number` | `0.006` | minimum=0.0, maximum=0.5 | 可编辑 / 重启 | 整词替换概率。将整词替换为易混词的概率。 |

## heartbeat

控制心跳调度、规划、工具调用、回复和后台活动。

字段声明见 [HeartbeatConfig](../../aureus/common/config_heartbeat.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `heartbeat.advance_biomodel` | `boolean / null` | `null` | — | 隐藏 / 重启 | 兼容旧配置，原生物模型已移除，设置此项不再生效。 |
| `heartbeat.associative_thought_interval_minutes` | `integer` | `30` | minimum=1, maximum=1440 | 可编辑 / 重启 | 联想间隔。两次空闲联想取材之间至少相隔的分钟数。 |
| `heartbeat.associative_thoughts_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 空闲联想。空闲时从记忆和黑话中联想念头。 |
| `heartbeat.broadcast_cognitive_state` | `boolean` | `true` | — | 可编辑 / 重启 | 状态变化记录。是否把认知状态的变化记进时间线。 |
| `heartbeat.chat_assets_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 受托发送素材。bot 只能发送维护者为当前 QQ 会话授权的普通图片或文件。此功能无权访问其他本机文件。 |
| `heartbeat.chat_group_lookup_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 查询 QQ 群。主人私聊可问账号所在的群；群友只能按完整群名或群号确认当前群，不能列群。 |
| `heartbeat.chat_meme_glossary` | `map<string, string>` | `{}` | maxProperties=500, propertyNames(minLength=1, maxLength=60) | 只读 / 重启 | 自定义梗词典。这里只显示本机补充的条数。要添加或更改释义，请编辑数据目录的 config/aureus.toml。此项只能在本机配置文件修改。 |
| `heartbeat.chat_meme_lookup_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 查询通用梗。允许聊天工具查本机词条和已启用的本地上游副本。查询本身不联网。QQ 主人指令 /梗 还需在插件中启用上游词库。 |
| `heartbeat.chat_nudges_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 主人的限时叮嘱。验证过的主人可在私聊里给获准会话留叮嘱。该会话实际发言成功后，这条叮嘱就用掉。 |
| `heartbeat.chat_rechecks_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 稍后回看与续话。允许等一会儿再看本会话，也可以在正文送达后再看一次。新来信会取消原来的等待。 |
| `heartbeat.chat_reminders_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 聊天提醒。用户可创建、查看和取消自己的提醒。到期时，bot 根据会话情况决定是否发消息。 |
| `heartbeat.conversation_affinity_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 会话亲和度偏好。主动聊天时优先选择亲和度较高的 QQ 会话。关闭后仍显示亲和度。 |
| `heartbeat.emoji_selection_cancel_wait_seconds` | `number` | `1.0` | minimum=0.1, maximum=5.0 | 可编辑 / 重启 | 表情取消等待（秒）。取消表情选择后最多再等多久；超时只发文字。 |
| `heartbeat.emoji_selection_grace_seconds` | `number` | `0.8` | minimum=0, maximum=5 | 可编辑 / 重启 | 表情等待宽限（秒）。正文就绪后最多等多久让表情一起发。超过时先发文字；启用补发后，仍可在本轮稍后发表情。 |
| `heartbeat.fact_boundary_guard_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 私聊事实边界。在私聊中提醒区分已确认事实与猜测。 |
| `heartbeat.focus_activity_retain` | `integer` | `10` | minimum=5, maximum=40 | 隐藏 / 重启 | 焦点记忆保留的最近活动条数。 |
| `heartbeat.identity_changes_in_prompt` | `boolean` | `true` | — | 可编辑 / 重启 | 设定变更提示。回复时提醒模型哪些人设层发生过修改。 |
| `heartbeat.impulse_arbiter_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 空闲冲动竞争。按当下状态选择空闲行为，关闭时恢复原有顺序。 |
| `heartbeat.impulse_jitter` | `number` | `0.08` | minimum=0, maximum=0.25 | 可编辑 / 重启 | 冲动分数浮动。为接近的候选分数添加轻微随机浮动。依赖 `heartbeat.impulse_arbiter_enabled`。 |
| `heartbeat.impulse_min_score` | `number` | `0.35` | minimum=0, maximum=1 | 可编辑 / 重启 | 空闲行动最低分。没有候选达到此分时保持安静。依赖 `heartbeat.impulse_arbiter_enabled`。 |
| `heartbeat.impulse_repeat_penalty` | `number` | `0.25` | minimum=0, maximum=1 | 可编辑 / 重启 | 重复行动扣分。近期完成过的同类行动分数暂时降低。依赖 `heartbeat.impulse_arbiter_enabled`。 |
| `heartbeat.inbox_attention_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 自主翻阅和特别关心调整。允许自主翻阅收件箱，并由规划器调整特别关心；关闭后仍会因重要来信唤醒。 |
| `heartbeat.inbox_idle_before_reading_seconds` | `number` | `300.0` | minimum=0, maximum=3600 | 可编辑 / 重启 | 群聊空闲翻阅等待（秒）。收件箱巡检前需要连续空闲多久。设为 0 表示无需空闲等待，统一唤醒仍遵守大厅的等待期限。 |
| `heartbeat.inbox_read_limit` | `integer` | `15` | minimum=1, maximum=200 | 可编辑 / 重启 | 每次进入会话处理的最新未读条数。成功接收本批后，更早的普通未读也会标为已读，仍可在收件箱查找。主人来信超出上限仍有后续处理机会。此项与每页显示条数、工作记忆分开。 |
| `heartbeat.inbox_residence_seconds` | `number` | `300.0` | minimum=0, maximum=3600 | 可编辑 / 重启 | 会话驻留时长（秒）。回复后留在当前会话继续接收消息的时间；设为零关闭，其他值为三十到三千六百秒。 |
| `heartbeat.inbox_stale_message_seconds` | `number` | `1800.0` | minimum=0.0, maximum=86400.0 | 可编辑 / 重启 | 旧消息过期间隔（秒）。超过此时长的未读优先来信和被抢占退回的旧批次不再作为新消息自动触发回复；设为 0 表示不按时长过期。 |
| `heartbeat.incomplete_reply_grace_minutes` | `integer` | `10` | minimum=1, maximum=1440 | 可编辑 / 重启 | 旧草稿核对宽限（分钟）。启动后核对超过宽限的未结清草稿，只检查已记录内容与回执，不自动补发。 |
| `heartbeat.inner_monologue_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | 允许生成内心独白。 |
| `heartbeat.inner_monologue_max_age_seconds` | `integer` | `7200` | minimum=300, maximum=86400 | 隐藏 / 重启 | 内心独白可供后续使用的最长时间，单位为秒。 |
| `heartbeat.lobby_idle_wakeup_minutes` | `integer` | `15` | minimum=0, maximum=180 | 可编辑 / 重启 | 大厅自然巡检间隔（分钟）。空闲后查看大厅。设为 0 时，仅新的未读消息触发常规巡检，不重复查看同一批未读。 |
| `heartbeat.low_message_limit` | `integer` | `5` | minimum=1 | 可编辑 / 重启 | 低电量对话条数。低电量时可以参考最近多少条对话。 |
| `heartbeat.max_reply_messages` | `integer` | `4` | minimum=1 | 可编辑 / 重启 | 回复条数上限。一次回复最多拆成多少条。 |
| `heartbeat.memos_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 备忘录。允许长期记录并手动维护正在推进的事项，不会按时间过期。 |
| `heartbeat.memos_max_items` | `integer` | `20` | minimum=1, maximum=100 | 可编辑 / 即时 | 备忘录条数上限。所有会话共用此上限。满额时新增会替换最久未更新的一条。降低上限前先核对清单，确认后永久删除列出的备忘录。已有条数超出上限时保留全部备忘录，暂停新增，仍可编辑和删除。依赖 `heartbeat.memos_enabled`。 |
| `heartbeat.mention_pull_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 聊天中提示其他会话的点名和特别关心。只控制驻留时的跨会话提示。关闭后仍可优先排队；特别关心不会授予主人权限。 |
| `heartbeat.message_debounce_mode` | `off / fast / natural / steady` | `"steady"` | — | 可编辑 / 重启 | 等待连续来信。合并同一会话短时间内连续来信的等待档位：关闭不等待；快速安静 1 秒、活跃 3 秒、同人 1 秒、换人 0.5 秒；自然 2/5/2/0.5 秒；沉稳 4/7/4/2 秒。三档共用规则：裸图开批至少 4 秒，批次内纯表情包不延长，整批最多 8 秒，@或提及最多 1 秒。群聊和私聊共用一个档位。保存后重启生效。可选值为 `fast`（快速）、`natural`（自然）、`off`（关闭）、`steady`（沉稳）。 |
| `heartbeat.nightly_reflection_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 自主反思。有新经历且自然空闲时可反思，白天和夜间均可进行。 |
| `heartbeat.planner_context_max_tokens` | `integer` | `0` | minimum=0 | 可编辑 / 重启 | 规划上下文目标（Token）。0 按可用模型的窗口自动计算，未知时按 12000 估算。正整数可手动指定目标。为保留近期原文和摘要，实际输入可超过目标，但不会突破已知输入上限。上下文越长，模型用量可能越高。 |
| `heartbeat.planner_deferred_tools_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | 允许规划器按需加载工具说明。 |
| `heartbeat.planner_duplicate_call_limit` | `integer` | `2` | minimum=1, maximum=5 | 可编辑 / 重启 | 重复规划工具上限。同一工具与同一参数最多允许重复调用多少次，避免无限查询。 |
| `heartbeat.planner_input_limit_tokens` | `integer / null` | `null` | integer(exclusiveMinimum=0) | 隐藏 / 重启 | 规划输入的 Token 上限，还受模型输入限制约束。 |
| `heartbeat.planner_max_calls_per_round` | `integer` | `4` | minimum=1, maximum=8 | 可编辑 / 重启 | 每轮规划工具上限。一次规划响应最多允许执行多少个工具调用。 |
| `heartbeat.planner_max_lobby_hops` | `integer` | `3` | minimum=1, maximum=10 | 隐藏 / 重启 | 规划器连续切换会话的次数上限。 |
| `heartbeat.planner_max_rounds` | `integer` | `8` | minimum=1, maximum=32 | 可编辑 / 重启 | 规划工具轮数上限。一轮思考中最多执行多少轮工具查询，达到上限后停止继续查询。 |
| `heartbeat.planner_max_total_calls` | `integer` | `12` | minimum=1, maximum=64 | 可编辑 / 重启 | 本次规划工具总上限。一次思考的所有规划轮次合计最多执行多少个工具调用。 |
| `heartbeat.planner_message_steering` | `boolean` | `true` | — | 可编辑 / 重启 | 规划时如何处理新来信。普通模式等待完整规划结果，流式模式逐步接收。仅允许重来时，符合条件的新来信才会打断规划。重来可能增加模型调用，任何模式都可能选择不回复。 |
| `heartbeat.planner_steering_max_interrupts` | `integer` | `0` | minimum=0, maximum=20 | 可编辑 / 重启 | 打断重来上限。仅在流式规划且允许重来时生效。达到上限后，bot 继续当前规划，再决定是否回复。 |
| `heartbeat.planner_subagent_async_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 后台执行并在完成时通知。交出任务后可以继续聊天，完成后结果送回并唤醒规划器。关闭后等待任务完成。依赖 `heartbeat.planner_subagent_enabled`。 |
| `heartbeat.planner_subagent_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 允许委派查询和整理任务。可交给另一个模型独立使用已授权工具，完成后返回结论。可能额外调用模型并产生费用。 |
| `heartbeat.planner_subagent_max_concurrent_per_session` | `integer` | `3` | minimum=1, maximum=8 | 隐藏 / 重启 | 单个会话可并行的委派任务上限。 |
| `heartbeat.planner_subagent_max_rounds` | `integer` | `6` | minimum=1, maximum=16 | 隐藏 / 重启 | 单次委派的执行轮数上限。 |
| `heartbeat.planner_subagent_max_total_calls` | `integer` | `10` | minimum=1, maximum=32 | 隐藏 / 重启 | 单次委派调用工具的总次数上限。 |
| `heartbeat.planner_subagent_organ` | `string` | `""` | — | 可编辑 / 重启 | 委派任务使用的模型分工。可选：指定子代理执行多轮工具调用时使用的器官名；留空时默认复用 planner 器官。保存后重启生效。 |
| `heartbeat.planner_subagent_result_max_chars` | `integer` | `1200` | minimum=200, maximum=4000 | 隐藏 / 重启 | 返回委派结果的字符上限。 |
| `heartbeat.planner_subagent_timeout_seconds` | `integer` | `45` | minimum=5, maximum=300 | 隐藏 / 重启 | 单次委派的超时时间，单位为秒。 |
| `heartbeat.planner_tool_budget_seconds` | `number` | `20.0` | minimum=0, maximum=180 | 可编辑 / 重启 | 规划工具执行预算（秒）。只累计工具执行时间，不含模型调用。0 关闭工具计时，整轮思考时限仍独立生效。 |
| `heartbeat.planning_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | 兼容旧配置，各档位均先请求规划器。 |
| `heartbeat.priority_handoff_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 回复发完后优先切换会话。发完当前回复后，优先处理其他会话的高优先级消息，再返回原会话。关闭后按正常会话顺序排队。 |
| `heartbeat.priority_preempt_background` | `boolean` | `true` | — | 可编辑 / 重启 | 高优先级来信抢占后台思考。点名或特别关心来信可取消后台思考，不会截断正在发送的分段。 |
| `heartbeat.qq_emoji_candidate_limit` | `integer` | `50` | minimum=1, maximum=200 | 可编辑 / 重启 | 表情候选上限。向量排序整个候选集之后再取此上限，范围 1–200。 |
| `heartbeat.qq_emoji_collection_enabled` | `boolean` | `false` | — | 可编辑 / 重启 | 表情收集。收集收到的 QQ 表情并识别内容。识别后需手动登记，Aureus 才能发送。 |
| `heartbeat.qq_emoji_cooldown_seconds` | `number` | `180.0` | minimum=0, maximum=86400 | 可编辑 / 重启 | 同图重复降权时间（秒）。表情发送成功后，跨会话降低向量选图再次选中同一张图的概率，随时间恢复。只有一张合适时仍可选中。范围 0–86400 秒，0 仅关闭按时间降权，仍会尽量避开近期用图。补发和斗图间隔单独设置。 |
| `heartbeat.qq_emoji_duel_cooldown_seconds` | `number` | `180.0` | minimum=0, maximum=86400 | 可编辑 / 重启 | 自动斗图冷却（秒）。从同一会话最近一次补图或自动斗图成功起算；失败不刷新。范围 0–86400，默认 180，0 不限制斗图间隔。 |
| `heartbeat.qq_emoji_duel_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 随机斗图。需开启回复表情选择。不同群友连续发图时，偶尔接一张相近的已登记表情。 |
| `heartbeat.qq_emoji_duel_probability` | `number` | `0.4` | minimum=0, maximum=1 | 可编辑 / 重启 | 随机斗图概率。0–1；0 关闭随机斗图，不影响明确安排的群聊动作。 |
| `heartbeat.qq_emoji_duel_threshold` | `integer` | `2` | minimum=2, maximum=20 | 可编辑 / 重启 | 随机斗图人数。连续发图至少来自这么多不同群友，才会尝试斗图。 |
| `heartbeat.qq_emoji_duel_window_seconds` | `number` | `120.0` | maximum=3600, exclusiveMinimum=0 | 可编辑 / 重启 | 群友连续发图窗口（秒）。只看这段时间内的连续图片。 |
| `heartbeat.qq_emoji_followup_cooldown_seconds` | `number` | `60.0` | minimum=0, maximum=86400 | 可编辑 / 重启 | 正文补图冷却（秒）。从同一会话最近一次补图或自动斗图成功起算；失败不刷新。范围 0–86400，默认 60，0 不限制补图间隔。 |
| `heartbeat.qq_emoji_followup_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 正文后补发表情。正文全部送达后，可补发计划中尚未选好的表情。本轮未安排表情时，可按所回复的消息和正文自动匹配，没选到合适的就不发。 |
| `heartbeat.qq_emoji_followup_quiet_seconds` | `number` | `4.0` | minimum=0, maximum=120 | 可编辑 / 重启 | 补图前静默（秒）。正文全部送达之后，至少安静这么久才尝试选图；同会话新来信会取消。 |
| `heartbeat.qq_emoji_followup_round_window_seconds` | `number` | `90.0` | maximum=120, exclusiveMinimum=0 | 可编辑 / 重启 | 随机补图轮次时限（秒）。从本轮开始投递计时，与表情补发时限相比取更早的期限。 |
| `heartbeat.qq_emoji_followup_seconds` | `number` | `15.0` | maximum=120, exclusiveMinimum=0 | 可编辑 / 重启 | 表情补发时限（秒）。补发表情最多等多久。超过时限就不再补发。 |
| `heartbeat.qq_emoji_followup_threshold` | `number` | `0.42` | minimum=0, maximum=1 | 可编辑 / 重启 | 补图匹配阈值。自动补图时，每张候选都要达到此分数，内容相关度还须至少为 0.35。缺少可用向量或没有合适的图就不补发。调高可减少补图，不影响主动选图。 |
| `heartbeat.qq_emoji_had_emoji_window_seconds` | `number` | `15.0` | minimum=0, maximum=120 | 可编辑 / 重启 | 近期已发表情窗口（秒）。本轮开始前这么久内发过图片表情或贴过表情，就不再随机补图。 |
| `heartbeat.qq_emoji_image_similarity_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 表情图片相似选择。仅用图片向量进行斗图或相似图选择，不用文字匹配图片向量。 |
| `heartbeat.qq_emoji_inbound_match_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 入站表情库匹配。收到相同表情时可复用已识别的说明，相似匹配只用已登记表情。开启自动索引且只有一个可用图片向量空间时，即使关闭回复选图也会在后台补建相似匹配索引。关闭后按原流程识别。 |
| `heartbeat.qq_emoji_inbound_match_margin` | `number` | `0.03` | minimum=0.0, maximum=0.2 | 可编辑 / 重启 | 入站表情匹配领先差距。第一名要比第二名至少高出此差值才命中，范围 0–0.20，避免相似候选难以区分。 |
| `heartbeat.qq_emoji_inbound_match_threshold` | `number` | `0.9` | minimum=0.5, maximum=0.99 | 可编辑 / 重启 | 入站表情匹配阈值。最高余弦相似度至少达到此值才命中，范围 0.50–0.99；越高越保守。 |
| `heartbeat.qq_emoji_maintenance_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 表情定期复查。定期检查表情可用性。每 3 小时在空闲时补全缺少的情绪标签、内容标签和画面描述，每批最多 30 张，间隔至少 1 分钟。识别会消耗视觉模型额度，不会自动登记。 |
| `heartbeat.qq_emoji_play_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 计划斗图与复读。同群两分钟内只跟一次，失败不计。图片和斗图需开启回复表情选择，原生表情还需 QQ 原生聊天动作。 |
| `heartbeat.qq_emoji_registration_limit` | `integer` | `500` | minimum=1 | 可编辑 / 重启 | 表情登记上限。限制新增活跃登记；不自动撤销旧登记。 |
| `heartbeat.qq_emoji_replacement_suggestion_enabled` | `boolean` | `false` | — | 可编辑 / 重启 | 表情替换建议。默认关闭。只在手动请求时通过表情器官建议一个旧登记，可能收费，不自动改动目录。 |
| `heartbeat.qq_emoji_review_auto_register` | `boolean` | `true` | — | 可编辑 / 重启 | 审核后自动登记。审核通过且有原件、描述和容量时自动登记；容量满会明确显示待登记。 |
| `heartbeat.qq_emoji_selection_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 回复表情选择。允许从已登记的表情中选图，关闭后停用补图、斗图、图片复读和计划复读原生表情。收集和随机贴表情独立。 |
| `heartbeat.qq_emoji_semantic_refresh_seconds` | `number` | `300.0` | exclusiveMinimum=0 | 隐藏 / 重启 | 兼容旧配置，向量选图不再定时刷新。 |
| `heartbeat.qq_emoji_semantic_threshold` | `number` | `0.3` | minimum=0, maximum=1 | 可编辑 / 重启 | 表情语义相似度下限。表情与当前语境的相似度至少达到多少才允许按语义选中。 |
| `heartbeat.qq_emoji_visual_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 表情视觉选择。主动选图时优先匹配向量。未选中时，开启后让视觉模型查看候选图片，关闭时按文字选择。自动补图只用向量匹配。 |
| `heartbeat.qq_reaction_allowed_ids` | `array<string>` | `["76", "307", "285", "66", "147", "424", "49", "38", "277", "265", "63", "212", "5", "9", "350", "175", "344", "187", "144", "311", "59", "46", "37", "13", "124", "20", "293", "182", "264", "271", "356", "357", "319", "355", "99", "360", "12", "28", "30", "118", "320", "333", "60", "74", "75", "22", "25", "462", "106"]` | maxItems=100, items(pattern=^(?:0\|[1-9][0-9]{0,9})$) | 可编辑 / 重启 | 随机贴表情白名单。填写 QQ 原生表情数字 ID，用逗号或空格分隔；留空不随机贴。 |
| `heartbeat.qq_reaction_cooldown_seconds` | `number` | `180.0` | minimum=0, maximum=86400 | 可编辑 / 重启 | 贴表情冷却（秒）。独立于随机补图和斗图，只在同一会话的随机贴表情成功后开始。 |
| `heartbeat.qq_reaction_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 随机贴原生表情。需要 QQ 原生聊天动作和非空表情名单。只对获准群聊的其他群友原消息贴表情，不发文字。 |
| `heartbeat.qq_reaction_keyword_probability` | `number` | `0.1` | minimum=0, maximum=1 | 可编辑 / 重启 | 关键词贴表情概率。0–1；用于包含明显情绪关键词的群聊消息。 |
| `heartbeat.qq_reaction_min_text_length` | `integer` | `2` | minimum=1, maximum=500 | 可编辑 / 重启 | 贴表情的最短文本。不对比此长度更短的文本贴表情。 |
| `heartbeat.qq_reaction_probability` | `number` | `0.04` | minimum=0, maximum=1 | 可编辑 / 重启 | 普通消息贴表情概率。0–1；用于不含明显情绪关键词的群聊消息。 |
| `heartbeat.qq_repeat_text_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 跟读群友的纯文字。需开启计划斗图与复读。不同群友连续说相同短句时可跟一句，无需图片选取。QQ 原生 +1 独立控制。 |
| `heartbeat.quote_auto_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 自动引用较远的回复目标。只影响 auto；规划器显式 always/never 优先。不支持引用的通道和非文字动作不会引用。 |
| `heartbeat.quote_distance_threshold` | `integer` | `8` | minimum=1, maximum=100 | 可编辑 / 重启 | 自动引用消息距离。目标之后同会话普通消息达到此数量时引用，范围 1–100；默认 8。 |
| `heartbeat.quote_max_age_seconds` | `number` | `120.0` | minimum=0, maximum=86400 | 可编辑 / 重启 | 自动引用时间阈值（秒）。QQ 群聊中，目标消息发出这么多秒后自动引用。范围 0–86400，默认 120。设为 0 仅关闭时间判断。QQ 私聊不按时间自动引用。 |
| `heartbeat.quote_once_per_message` | `boolean` | `true` | — | 可编辑 / 重启 | 同一原件只引用一次。以 QQ 投递回执记录已成功引用的原件。 |
| `heartbeat.recent_message_limit` | `integer` | `20` | minimum=1 | 可编辑 / 重启 | 常规对话条数。平时回复时可以参考最近多少条对话。 |
| `heartbeat.reflection_cooldown_hours` | `number` | `4.0` | minimum=0.25, maximum=168 | 可编辑 / 重启 | 反思间隔（小时）。两次反思调用之间至少经过的时间，重启和换日不重置。依赖 `heartbeat.nightly_reflection_enabled`。 |
| `heartbeat.reflection_daily_limit` | `integer` | `3` | minimum=1, maximum=24 | 可编辑 / 重启 | 每日反思上限。每个预算日最多调用几次反思模型，默认凌晨四点换日。依赖 `heartbeat.nightly_reflection_enabled`。 |
| `heartbeat.reflection_lookback_hours` | `integer` | `24` | minimum=1, maximum=168 | 可编辑 / 重启 | 反思回顾时长（小时）。只考虑最近这段时间内未用于反思的真实经历。依赖 `heartbeat.nightly_reflection_enabled`。 |
| `heartbeat.remember_action_outcomes` | `boolean` | `true` | — | 可编辑 / 重启 | 记住行动结果。将空间操作、日程变化、探索结果和主动联系的回应情况记入短期记忆。可能增加后台整理次数。关闭后保留已有记录和近期活动。保存后重启生效。 |
| `heartbeat.reply_review_escalate_at` | `integer` | `2` | minimum=1, maximum=5 | 可编辑 / 重启 | 第几次驳回时提醒简答或结束。超过重新考虑次数上限时不会触发。 |
| `heartbeat.reply_review_max_vetoes` | `integer` | `3` | minimum=1, maximum=8 | 可编辑 / 重启 | 最多重新考虑几次。驳回后可能再次调用规划和回复模型，增加费用和等待，也可能保持沉默。 |
| `heartbeat.reply_review_window_seconds` | `integer` | `60` | minimum=30, maximum=1800 | 可编辑 / 重启 | 再审窗口（秒）。从首次回复结果返回时计时，超时后不再重试。整轮思考时限从更早阶段开始。 |
| `heartbeat.roleplay_mode` | `boolean` | `false` | — | 隐藏 / 重启 | 启用扮演模式，停用部分状态调节和自主活动。 |
| `heartbeat.saving_message_limit` | `integer` | `10` | minimum=1 | 可编辑 / 重启 | 节省档对话条数。节省精力时可以参考最近多少条对话。 |
| `heartbeat.session_notes_cooldown_seconds` | `integer` | `600` | minimum=0, maximum=86400 | 隐藏 / 重启 | bot 修改会话注意事项的冷却时间，单位为秒。 |
| `heartbeat.session_notes_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | 启用会话注意事项。 |
| `heartbeat.session_notes_judge_guard_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | 由判断器官检查注意事项中的操控指令。 |
| `heartbeat.session_notes_max_item_chars` | `integer` | `80` | minimum=20, maximum=200 | 隐藏 / 重启 | 每条注意事项的字符上限。 |
| `heartbeat.session_notes_max_items` | `integer` | `5` | minimum=1, maximum=15 | 隐藏 / 重启 | 每个会话的注意事项条数上限。 |
| `heartbeat.session_notes_max_total_chars` | `integer` | `300` | minimum=50, maximum=1000 | 隐藏 / 重启 | 每个会话的注意事项总字符上限。 |
| `heartbeat.short_reply_skip_split_max_chars` | `integer` | `0` | minimum=0, maximum=500 | 可编辑 / 重启 | 不分段的最长短回复。清理格式标记后不超过此字数时整条发送。填 0 关闭；保存后重启生效。 |
| `heartbeat.shutdown_grace_seconds` | `number` | `60.0` | minimum=0 | 可编辑 / 重启 | 关机等待上限（秒）。关机时最多给正在执行的任务多少秒收尾。 |
| `heartbeat.split_reply_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 分条回复。允许把一次回复拆成多条消息发出。 |
| `heartbeat.stop_segments_on_failure` | `boolean` | `true` | — | 可编辑 / 重启 | 分段失败停止后续。文字段投递失败时停止本轮尚未发送的后续段，不自动重试。 |
| `heartbeat.thought_deadline_seconds` | `number` | `180.0` | — | 可编辑 / 重启 | 单轮思考时限（秒）。从开始思考计时，超时只结束生成，不发送假回复。填 0 关闭；保存后重启生效。 |
| `heartbeat.thoughts_decay_hours` | `number` | `48.0` | minimum=1, maximum=720 | 可编辑 / 重启 | 念头热情半衰期（小时）。经过这么久未推进，念头热情减半；跌破门槛后自动放下。依赖 `heartbeat.thoughts_enabled`。 |
| `heartbeat.thoughts_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 念头。允许自动记录并继续推进短期念头（来自探索收获、夜间反思与空闲联想）。 |
| `heartbeat.thoughts_max_active` | `integer` | `8` | minimum=1, maximum=30 | 可编辑 / 重启 | 同时保留念头上限。超限时放下热情最低、最久未碰的旧念头。依赖 `heartbeat.thoughts_enabled`。 |
| `heartbeat.tick_interval_seconds` | `number` | `60.0` | minimum=1 | 可编辑 / 重启 | 心跳间隔（秒）。程序每隔多少秒检查一次待处理的事。 |
| `heartbeat.tool_micro_compact_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | 允许精简较早的工具结果。 |
| `heartbeat.tool_micro_compact_keep_recent` | `integer` | `3` | minimum=1, maximum=8 | 隐藏 / 重启 | 精简时保留最近几步的工具结果。 |
| `heartbeat.tool_micro_compact_min_steps` | `integer` | `5` | minimum=3, maximum=16 | 隐藏 / 重启 | 至少执行多少步后可以精简工具结果。 |
| `heartbeat.tool_result_preview_chars` | `integer` | `1000` | minimum=300, maximum=4000 | 隐藏 / 重启 | 工具结果预览的字符上限。 |
| `heartbeat.typing_delay_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 分段打字延迟。模拟输入后续分段所需的用时。保存后重启生效。 |
| `heartbeat.typing_han_seconds` | `number` | `0.9` | minimum=0 | 可编辑 / 重启 | 每个汉字用时（秒）。计算后续分段的打字时间时，每个汉字累加的秒数。保存后重启生效。 |
| `heartbeat.typing_hurry_on_new_message` | `boolean` | `true` | — | 可编辑 / 重启 | 新来信催促未发完的分段。同一会话来信时缩短剩余分段的等待。 |
| `heartbeat.typing_hurry_seconds` | `number` | `0.5` | minimum=0, maximum=5 | 可编辑 / 重启 | 催促后的单段最大延迟（秒）。新来信后每段最多等待多久。 |
| `heartbeat.typing_jitter_max_seconds` | `number` | `1.7` | minimum=0 | 可编辑 / 重启 | 随机延迟上限（秒）。每个后续分段额外等待的最多秒数。保存后重启生效。 |
| `heartbeat.typing_jitter_min_seconds` | `number` | `0.3` | minimum=0 | 可编辑 / 重启 | 随机延迟下限（秒）。每个后续分段额外等待的最少秒数。保存后重启生效。 |
| `heartbeat.typing_other_seconds` | `number` | `0.38` | minimum=0 | 可编辑 / 重启 | 每个其他字符用时（秒）。计算后续分段的打字时间时，每个非汉字字符累加的秒数。保存后重启生效。 |
| `heartbeat.typing_speed_multiplier` | `number` | `2.0` | minimum=0.1, maximum=10 | 可编辑 / 重启 | 分段打字速度倍率。仅在分段打字延迟启用时生效。1 保持原速，2 表示用时减半。保存后重启生效。 |
| `heartbeat.unified_lobby_wakeup_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 大厅统一唤醒。常规巡检和主动联系由大厅统一判断。收获、反思或临期话题可提前唤醒，但不打断等待。 |
| `heartbeat.viewport_max_page_hops` | `integer` | `3` | minimum=1, maximum=10 | 隐藏 / 重启 | 连续翻阅会话消息的页数上限。 |
| `heartbeat.viewport_page_size` | `integer` | `25` | minimum=10, maximum=50 | 可编辑 / 重启 | 伪 CLI 每页消息数。Planner 与 Replyer 当前屏幕显示的会话消息数。 |
| `heartbeat.working_memory_capacity` | `integer` | `50` | minimum=2, maximum=300 | 可编辑 / 重启 | 短期记忆容量。每条对话或行动结果占一组。同次浏览同帖的新增内容每五条一组。达到容量或超过规划目标的一半时，空闲时整理较早经历，保留原件。默认 50 组。保存后重启生效。 |
| `heartbeat.working_memory_retain` | `integer` | `20` | minimum=1 | 可编辑 / 重启 | 保留近期经历组数。整理后完整保留最近这些组中的原件。规划时优先保留它们和中期滚动摘要。须小于短期记忆容量。默认 20 组。保存后重启生效。 |
| `heartbeat.working_memory_summary_max_chars` | `integer` | `1600` | minimum=400, maximum=4000 | 可编辑 / 重启 | 中期滚动摘要字数上限。将较早经历整理成一条中期摘要，目标字数为上限的八分之五。默认 1600。保存后重启生效。 |

## attention_drift

控制回复器在对话中转移注意力的方式。

字段声明见 [AttentionDriftConfig](../../aureus/common/config_speech.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `attention_drift.anchor_policy` | `strict / balanced / loose` | `"balanced"` | — | 可编辑 / 重启 | 回钩策略。控制联想后回到当前话题或回复对象的程度。可选值为 `balanced`（自然回钩）、`loose`（宽松关联）、`strict`（严格回钩）。 |
| `attention_drift.drift_level` | `subtle / active / scattered / wild` | `"scattered"` | — | 可编辑 / 重启 | 漂移档位。控制回复中联想和拐弯的强度。可选值为 `active`（活跃联想）、`scattered`（明显发散）、`subtle`（轻微漂移）、`wild`（强烈跳跃）。 |
| `attention_drift.enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 启用注意力漂移。仅在最近消息有触发点时，提示回复器可以短暂联想。 |
| `attention_drift.reaction_style` | `reserved / natural / lively` | `"lively"` | — | 可编辑 / 重启 | 短反应风格。控制是否用短句、吐槽或语气词开头。可选值为 `lively`（活泼短反应）、`natural`（自然短反应）、`reserved`（少量短反应）。 |

## indexing

配置嵌入模型后，控制后台索引任务。

字段声明见 [IndexingConfig](../../aureus/common/config_memory.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `indexing.auto_build_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 自动构建索引。配置嵌入模型后在后台补建索引；关闭后保留按需索引和人工维护。 |
| `indexing.batch_size` | `integer` | `32` | minimum=1, maximum=200 | 可编辑 / 重启 | 后台向量索引批量条数。每批处理 1–200 个向量目标。表情标签和图片分批处理，知识索引还受自身上限约束。 |
| `indexing.interval_seconds` | `number` | `5.0` | minimum=0, maximum=3600 | 可编辑 / 重启 | 索引批次间隔（秒）。批次间等待 0–3600 秒，切换索引类型也要等待。0 表示让出执行机会后继续。 |

## vision

限制单次请求携带的图片，配置后台图片描述。

字段声明见 [VisionConfig](../../aureus/common/config_vision.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `vision.background_description_limit` | `integer` | `8` | minimum=1, maximum=20 | 可编辑 / 重启 | 每轮后台描述上限。每轮最多处理多少张缺少说明的普通图片。 |
| `vision.background_descriptions` | `boolean` | `true` | — | 可编辑 / 重启 | 后台图片说明。在后台生成缺少的普通图片说明，独立于模型直接看图。 |
| `vision.continue_recognition_on_switch` | `boolean` | `true` | — | 可编辑 / 重启 | 切换会话后继续识图。切换会话后，允许已接收的识图任务继续完成。关闭后会取消原会话的任务。仍需通过权限检查，串行调用时优先处理前台请求。 |
| `vision.enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 视觉模型直接看图。只给支持看图的规划或回复模型附图，不影响后台生成说明。 |
| `vision.high_detail_images_per_request` | `integer` | `3` | minimum=0, maximum=10 | 可编辑 / 重启 | 其中高画质张数。每次请求最多有多少张图片使用高画质，默认 3，包含在单次附图上限内。填 0 时全部使用 128 像素缩略图。 |
| `vision.history_scan_limit` | `integer` | `20` | minimum=1, maximum=50 | 可编辑 / 重启 | 选图回看条数。规划和回复选图时回看的历史记录条数，包含缺少画面说明的表情包，不改变文字上下文。 |
| `vision.image_compression_threshold_mb` | `number` | `1.5` | minimum=0, maximum=8 | 可编辑 / 重启 | 普通图片压缩阈值（MB）。直传、后台说明和图片索引仅在普通静图超过此大小时尝试压缩。1 MB 为 1024 × 1024 字节。填零时每张普通静图都尝试压缩。 |
| `vision.image_max_side` | `integer` | `512` | minimum=256, maximum=2048 | 可编辑 / 重启 | 压缩后最长边（像素）。压缩普通静图时按此上限等比缩小，不放大小图。文件未变小时沿用原图。表情包附图最长边不超过 256 像素。原件不变。 |
| `vision.max_images_per_request` | `integer` | `6` | minimum=0, maximum=10 | 可编辑 / 重启 | 单次附图上限。每次规划或回复请求中普通图片和缺少画面说明的表情包共用上限。默认 6，填 0 不附图。 |
| `vision.similar_caption_hints` | `boolean` | `true` | — | 可编辑 / 重启 | 参考相似图片说明。相似图片的细节可能不同，说明只作未确认的提示。关闭后仍可识别原图、复用相同图片的说明和匹配表情包。 |
| `vision.text_image_wait_seconds` | `number` | `2.0` | minimum=0, maximum=5 | 可编辑 / 重启 | 纯文本识图等待上限（秒）。纯文本规划和回复每轮共用一次等待，只等已在识别的本轮图片。填零或串行调用时不等待，发送前仍会读取已有说明。 |

## body

控制精力、疲劳、压力等信号的计算和影响。

字段声明见 [BodyConfig](../../aureus/common/config_body.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `body.boredom_action_cooldown_minutes` | `number` | `15.0` | minimum=5.0, maximum=720.0 | 可编辑 / 重启 | 解闷行动冷却。同类成功行动之间至少等待的分钟数。 |
| `body.boredom_allow_at_night` | `boolean` | `false` | — | 可编辑 / 重启 | 夜间允许解闷行动。在夜间低谷也允许无聊驱动发起行动。 |
| `body.boredom_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 全局无聊值。独处过久时主动找事或找人聊天。 |
| `body.boredom_high_at` | `number` | `0.5` | minimum=0.2, maximum=0.95 | 可编辑 / 重启 | 无聊行动阈值。达到此比例时评估可以做的事。 |
| `body.boredom_retry_cooldown_minutes` | `number` | `3.0` | minimum=1.0, maximum=180.0 | 可编辑 / 重启 | 解闷行动复评间隔。行动未完成后重新评估该动作需等待的分钟数。 |
| `body.boredom_time_constant_hours` | `number` | `0.35` | minimum=0.1, maximum=24.0 | 可编辑 / 重启 | 无聊上涨时间常数。小时数越小，闲下来时无聊值涨得越快。 |
| `body.emotion_expression_coupling_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 情绪影响表达。用心情、激素与会话心流调节回复快慢、表情和分段。 |
| `body.energy_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 精力调节。有月额度时按每日份额限制可选调用。关闭不会取消月度上限。 |
| `body.fatigue_batch_seconds` | `number` | `20.0` | minimum=0 | 可编辑 / 重启 | 疲劳合并等待（秒）。疲劳时等多少秒，把收到的消息合在一起回。 |
| `body.fatigue_batch_user_override` | `boolean` | `true` | — | 可编辑 / 重启 | 用户来信跳过疲劳合并。绑定用户来信可立即开始回复。 |
| `body.fatigue_decay_half_life_minutes` | `number` | `8.0` | maximum=1440, exclusiveMinimum=0 | 可编辑 / 重启 | 疲劳恢复半衰期（分钟）。每轮聊天产生的负荷每过这么久减半。范围大于 0 到 1440 分钟，默认 8。 |
| `body.fatigue_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 疲劳调节。按近期成功送达的聊天回复计算疲劳，每轮计 3 点。 |
| `body.fatigue_free_calls` | `integer` | `4` | minimum=0, maximum=1000 | 可编辑 / 重启 | 疲劳免计点数。从衰减后的负荷中扣除这么多点。范围 0–1000，默认 4。 |
| `body.fatigue_full_calls` | `integer` | `12` | minimum=1 | 可编辑 / 重启 | 满疲劳点数。扣除免计点数后，剩余负荷达到这么多点时疲劳为 100%。 |
| `body.fatigue_high_at` | `number` | `0.65` | maximum=1, exclusiveMinimum=0 | 可编辑 / 重启 | 高疲劳门槛。疲劳值达到多少算偏高。 |
| `body.fatigue_window_minutes` | `integer` | `30` | minimum=1 | 可编辑 / 重启 | 疲劳统计时段（分钟）。计算疲劳时回看最近多少分钟的聊天回复。 |
| `body.flow_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 会话心流。从近期连续互动计算该会话的兴致。 |
| `body.flow_half_life_minutes` | `number` | `12.0` | maximum=1440, exclusiveMinimum=0 | 可编辑 / 重启 | 心流半衰期（分钟）。停止互动后，兴致降到一半所需的时间。 |
| `body.flow_high_at` | `number` | `0.6` | maximum=1, exclusiveMinimum=0 | 可编辑 / 重启 | 高心流门槛。兴致达到该比例时视为偏高。 |
| `body.low_below` | `number` | `0.2` | maximum=1, exclusiveMinimum=0 | 可编辑 / 重启 | 低电量门槛。剩余精力低于这个比例时进入低电量档。 |
| `body.night_end_hour` | `integer` | `7` | minimum=0, maximum=23 | 可编辑 / 重启 | 夜间结束时间。每天几点结束夜间作息。 |
| `body.night_start_hour` | `integer` | `1` | minimum=0, maximum=23 | 可编辑 / 重启 | 夜间开始时间。每天几点开始夜间作息。 |
| `body.night_tick_interval_seconds` | `number` | `300.0` | minimum=1 | 可编辑 / 重启 | 夜间心跳间隔（秒）。夜间采用此值和普通心跳间隔中较长的一个。新消息仍可唤醒。 |
| `body.overdraft_below` | `number` | `0.05` | minimum=0, maximum=1 | 可编辑 / 重启 | 透支保护门槛。剩余精力低于这个比例时启动透支保护。 |
| `body.sample_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 身体采样。是否定期记录身体状态。 |
| `body.sample_interval_seconds` | `number` | `60.0` | minimum=1 | 可编辑 / 重启 | 采样间隔（秒）。两次身体状态采样之间相隔多少秒。 |
| `body.sample_retention_days` | `integer` | `30` | minimum=1 | 可编辑 / 重启 | 样本保留期（天）。身体状态的历史读数保存多少天。 |
| `body.saving_below` | `number` | `0.5` | maximum=1, exclusiveMinimum=0 | 可编辑 / 重启 | 节省档门槛。剩余精力低于这个比例时进入节省档。 |
| `body.sleep_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 睡眠节律。夜间放慢检查节奏，不影响预算换日。跨午夜时将开始时间设在结束时间之后。 |
| `body.state_in_prompt_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 身体状态提示。回复前是否把当下的身体状态告诉模型。 |
| `body.stress_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 压力调节。是否根据调用失败情况计算压力。 |
| `body.stress_high_at` | `number` | `0.6` | maximum=1, exclusiveMinimum=0 | 可编辑 / 重启 | 高压力门槛。压力值达到多少算偏高。 |
| `body.stress_lowers_tier` | `boolean` | `true` | — | 可编辑 / 重启 | 高压力降档。压力偏高时是否降低回复档位。 |
| `body.stress_window_calls` | `integer` | `20` | minimum=1 | 可编辑 / 重启 | 压力统计次数。计算压力时参考最近多少次调用。 |
| `body.user_reserve_fraction` | `number` | `0.15` | minimum=0, exclusiveMaximum=1 | 可编辑 / 重启 | 用户预留比例。按每日额度限制可选调用，留出这部分给用户回复。月度不限时没有固定预留量。 |

## time

规定日期和预算月份的划分方式。

字段声明见 [TimeConfig](../../aureus/common/config_operation.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `time.day_start_hour` | `integer` | `4` | minimum=0, maximum=23 | 可编辑 / 重启 | 换日时间。按所选时区的当地整点重置每日额度，每月 1 日同一时间重置月额度。睡眠开关不改变换日。 |
| `time.timezone` | `string / null` | `null` | string(minLength=1) | 可编辑 / 重启 | 时区。夜间作息与预算按所选时间计算。固定偏移不随夏令时变化。跟随电脑时以运行 Aureus 的电脑为准。 |

## snapshots

设置快照保留策略。

字段声明见 [SnapshotsConfig](../../aureus/common/config_operation.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `snapshots.max_total_megabytes` | `integer` | `1024` | minimum=1 | 可编辑 / 重启 | 快照容量上限（MB）。所有快照加起来最多能占用多少兆字节。 |

## background

控制控制台所用汇总数据的后台刷新。

字段声明见 [BackgroundConfig](../../aureus/common/config_operation.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `background.enabled` | `boolean` | `true` | — | 隐藏 / 重启 | 启动后台调度器。 |
| `background.interval_minutes` | `integer` | `15` | minimum=1 | 隐藏 / 重启 | 后台定期刷新的间隔，单位为分钟。 |

## web

配置网页控制台的访问范围、连接和外观。

字段声明见 [WebConfig](../../aureus/common/config_platform.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `web.allow_remote` | `boolean` | `false` | — | 只读 / 重启 | 局域网访问。是否允许同一局域网内的其他设备访问网页。此项只能在本机配置文件修改。 |
| `web.enabled` | `boolean` | `true` | — | 只读 / 重启 | 网页服务。是否启动网页管理界面。此项只能在本机配置文件修改。 |
| `web.inbound_queue_limit` | `integer` | `500` | minimum=0, maximum=5000 | 可编辑 / 重启 | 网页私聊等候上限。所有网页共享，满载时拒收新消息。10–5000 条，0 表示不限制队列长度。QQ 和终端不受影响。 |
| `web.incremental_updates_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 网页增量更新。通过事件与增量读取更新聊天和时间线，避免反复重新加载完整列表。 |
| `web.login_lockout_seconds` | `integer` | `30` | minimum=1 | 可编辑 / 重启 | 登录锁定时长（秒）。触发锁定后等待多少秒才能重新登录。 |
| `web.login_max_failures` | `integer` | `7` | minimum=1 | 可编辑 / 重启 | 登录失败上限。按来源 IP 分别统计，成功登录会清空该来源的失败记录。 |
| `web.login_window_seconds` | `integer` | `300` | minimum=1 | 可编辑 / 重启 | 失败统计时段（秒）。统计登录失败次数时回看最近多少秒。 |
| `web.loop_stall_log_seconds` | `number` | `0.5` | minimum=0, maximum=10 | 可编辑 / 重启 | 事件循环卡顿日志。网页或心跳事件循环超过该秒数没有响应时，记录卡顿时长和调用栈。0 关闭日志，范围 0.1–10 秒。重启后生效。 |
| `web.overview_snapshot_cache_enabled` | `boolean` | `false` | — | 隐藏 / 重启 | 允许复用未过期的概览快照。 |
| `web.port` | `integer` | `28976` | minimum=1024, maximum=65535 | 只读 / 重启 | 网页端口。浏览器使用哪个端口连接网页服务。此项只能在本机配置文件修改。 |
| `web.qq_avatars_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 平台会话 QQ 头像。只通过服务端读取获准会话的 QQ 头像；关闭后显示像素头像。 |
| `web.session_days` | `integer` | `7` | minimum=1 | 可编辑 / 重启 | 登录有效期（天）。从上次活动起，多少天没有访问网页就需要重新登录。 |
| `web.theme_pack` | `string` | `"builtin-warm-paper"` | pattern=^[a-z0-9][a-z0-9-]{0,63}$ | 隐藏 / 重启 | 控制台使用的主题包标识。 |

## qq

配置 QQ 正向 WebSocket 连接、会话准入和媒体存储。

字段声明见 [QQConfig](../../aureus/common/config_platform.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `qq.account_id` | `string` | `""` | pattern=^(?:[1-9][0-9]{0,19})?$ | 只读 / 重启 | QQ 机器人账号。用于确认网关登录账号与当前配置一致的 QQ 号。此项只能在本机配置文件修改。 |
| `qq.action_timeout_seconds` | `number` | `10.0` | maximum=120, exclusiveMinimum=0 | 只读 / 重启 | QQ 操作超时（秒）。向 QQ 网关发起一次操作后，最多等待多少秒取得响应。此项只能在本机配置文件修改。 |
| `qq.allowed_group_id` | `string / null` | `null` | string(pattern=^[1-9][0-9]{0,19}$) | 只读 / 重启 | 允许的 QQ 群（可选）。不填时这项不限制群聊和私聊。填写后仅允许指定群、来自该群的临时会话和本人普通私聊。账号和测试群等限制仍生效。此项只能在本机配置文件修改。 |
| `qq.avatar_cache_hours` | `integer` | `24` | minimum=1, maximum=8760 | 隐藏 / 重启 | 头像缓存的有效小时数。 |
| `qq.avatar_negative_seconds` | `integer` | `300` | minimum=1, maximum=86400 | 隐藏 / 重启 | 头像获取失败后缓存该结果的秒数。 |
| `qq.chat_actions_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | QQ 原生聊天动作。允许在获准会话发原生表情、贴表情、戳一戳、撤回自己的消息、发素材、重发原图、复读、名片点赞和打开私聊。禁言、解除禁言、踢人及拒绝再入群默认关闭，需在群会话设置单独授权。关闭此项会停用全部原生动作，但保留群授权。 |
| `qq.enabled` | `boolean` | `false` | — | 只读 / 重启 | 启用 QQ 通道。决定启动时是否连接 QQ 网关收发消息。此项只能在本机配置文件修改。 |
| `qq.endpoint` | `string` | `""` | — | 只读 / 重启 | QQ 网关地址。程序主动连接的 QQ 网关 WebSocket 服务地址。此项只能在本机配置文件修改。 |
| `qq.follow_recall_enabled` | `boolean` | `false` | — | 可编辑 / 重启 | 原消息撤回时跟撤。默认关闭。只有平台通知原消息已撤回，才尝试撤掉自己直接关联且已送达的回复。 |
| `qq.friend_request_mode` | `off / manual / auto / accept_all` | `"off"` | — | 可编辑 / 重启 | 好友申请。手动模式只记录申请，请到 QQ 处理。自主判断会调用模型，全部通过会直接添加符合条件的好友。可选值为 `accept_all`（全部通过）、`auto`（自主判断）、`manual`（手动处理）、`off`（关闭）。 |
| `qq.group_invitation_mode` | `off / manual / auto` | `"off"` | — | 可编辑 / 重启 | 入群邀请。只处理邀请本账号加入群聊的请求。手动模式只记录邀请，请到 QQ 处理。自主判断会调用模型。可选值为 `auto`（自主判断）、`manual`（手动处理）、`off`（关闭）。 |
| `qq.inbound_event_backpressure_timeout_seconds` | `number` | `60.0` | exclusiveMinimum=0 | 隐藏且只读 / 重启 | 队列满时等待空位的秒数上限。 |
| `qq.inbound_event_queue_limit` | `integer` | `2000` | minimum=1 | 隐藏且只读 / 重启 | 入站事件队列的容量。 |
| `qq.inbox_media_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | 允许收件箱保存媒体文件。 |
| `qq.inbox_media_max_bytes` | `integer` | `8388608` | minimum=1, maximum=8388608 | 隐藏 / 重启 | 单个媒体文件的字节上限。 |
| `qq.inbox_media_total_megabytes` | `integer` | `1024` | minimum=1, maximum=1048576 | 隐藏 / 重启 | 收件箱媒体文件总容量上限，单位为 MiB。 |
| `qq.media_retention_days` | `integer` | `30` | minimum=0, maximum=3650 | 隐藏 / 重启 | 收件箱媒体文件的保留天数。 |
| `qq.poke_cooldown_seconds` | `number` | `60.0` | maximum=3600, exclusiveMinimum=0 | 可编辑 / 重启 | 戳一戳冷却（秒）。同一会话面对同一个人时，限制发戳与回应被戳的频率，避免反复打扰。 |
| `qq.poke_response_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 回应戳一戳。收到平台通知有人戳了自己时，允许判断是否回应。 |
| `qq.profile_like_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | 允许向 QQ 个人资料卡点赞。 |
| `qq.profile_like_max_per_target_per_day` | `integer` | `10` | minimum=1, maximum=20 | 隐藏 / 重启 | 每天给同一账号点赞的次数上限。 |
| `qq.profile_like_max_total_per_day` | `integer` | `50` | minimum=1, maximum=500 | 隐藏 / 重启 | 每天给所有账号点赞的总次数上限。 |
| `qq.reconnect_seconds` | `number` | `5.0` | maximum=120, exclusiveMinimum=0 | 只读 / 重启 | QQ 重连等待（秒）。与 QQ 网关断开或连接失败后，等待多久再连接。此项只能在本机配置文件修改。 |
| `qq.token_key` | `string` | `""` | pattern=^(?:AUREUS_KEY_[A-Z0-9_]+)?$ | 隐藏且只读 / 重启 | 连接凭据的引用名称。请勿在此填写凭据原文。 |

## qzone

控制 QQ 空间的读取、互动和配额。

字段声明见 [QzoneConfig](../../aureus/common/config_platform.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `qzone.allowed_friend_account_ids` | `array<string>` | `[]` | items(pattern=^[1-9][0-9]{0,19}$) | 可编辑 / 重启 | 浏览和互动的好友范围。空名单允许所有符合条件的好友。只影响浏览、点赞、评论和回复，不限制发帖读者。 |
| `qzone.bot_work_directory` | `string` | `""` | — | 可编辑 / 重启 | Bot 个人工作目录。填写运行 Aureus 的本机绝对目录。保存并重启后，在 Gallery 子目录手动放入可公开发布的图片。留空关闭图库。 |
| `qzone.browse_cooldown_seconds` | `integer` | `0` | minimum=0, maximum=86400 | 可编辑 / 重启 | 浏览冷却（秒）。两次访问的最短间隔。0 表示无需等待，翻页不受影响。 |
| `qzone.browse_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 允许浏览。允许查看空间动态。 |
| `qzone.comment_cooldown_seconds` | `integer` | `1800` | minimum=60, maximum=86400 | 可编辑 / 重启 | 评论冷却（秒）。两次评论之间至少要等待多少秒。 |
| `qzone.comment_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 允许自主评论和回复。有话想说时可直接评论或回复，两者共用评论额度和冷却时间。 |
| `qzone.enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 启用 QQ 空间。开启后按下方权限和预算处理 QQ 空间动态。 |
| `qzone.like_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 允许动态点赞。允许给空间动态点赞，受每日额度限制。 |
| `qzone.max_browses_per_day` | `integer` | `-1` | minimum=-1, maximum=48 | 可编辑 / 重启 | 每日浏览上限。按访问次数计算，翻页不另计。-1 表示不限，0 表示禁止浏览。 |
| `qzone.max_comments_per_day` | `integer` | `5` | minimum=0, maximum=50 | 可编辑 / 重启 | 每日评论上限。评论和回复共用，0 表示禁止。 |
| `qzone.max_likes_per_day` | `integer` | `15` | minimum=0, maximum=100 | 可编辑 / 重启 | 每日动态点赞上限。点赞和取消点赞合计次数，0 表示禁止。 |
| `qzone.max_posts_per_day` | `integer` | `1` | minimum=0, maximum=10 | 可编辑 / 重启 | 每日发帖上限。只统计平台确认的发帖，0 禁止发帖，仍可删除自己的说说。 |
| `qzone.post_cooldown_seconds` | `integer` | `21600` | minimum=600, maximum=604800 | 可编辑 / 重启 | 发帖冷却（秒）。两次发帖之间至少要等待多少秒。 |
| `qzone.post_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 允许自主发说说和删帖。会公开发布说说，好友筛选不能限制读者。只能删除平台已确认由自己发布的说说，删帖尝试间隔 60 秒，不占用或返还发帖额度。关闭后也不能删帖。 |

## feedback

配置反馈采集、结果评估和置信度更新。

字段声明见 [FeedbackConfig](../../aureus/common/config_social.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `feedback.dialogue_feedback_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | 根据实际对话收发采集反馈。 |
| `feedback.dialogue_feedback_window_seconds` | `integer` | `600` | minimum=60, maximum=3600 | 隐藏 / 重启 | 等待后续对话反馈的时间窗口，单位为秒。 |
| `feedback.enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 记录影响信心和心情的行动结果。关闭后不再记录结果或用它们计算信心和心情。不会直接设置回复概率。 |
| `feedback.min_samples` | `integer` | `10` | minimum=1 | 可编辑 / 重启 | 样本下限。不足时按样本量向 0.5 靠拢，只有结果明确的行动计入。 |
| `feedback.window_size` | `integer` | `50` | minimum=1 | 可编辑 / 重启 | 反馈统计窗口。统计时最多参考最近多少次结果。 |

## judge

控制规划器对新消息的可选评估。

字段声明见 [JudgeConfig](../../aureus/common/config_social.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `judge.context_messages` | `integer` | `5` | minimum=0 | 可编辑 / 重启 | 判断参考消息数。提示规划器最多参考本会话已显示的最近几条历史消息。设为 0 时只判断本批来信。 |
| `judge.enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 来信情绪判断。精力允许时，规划器在决定是否回复的同时判断来信情绪，无需单独调用模型。 |
| `judge.state_context_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 判断时参考自身状态。允许判断时参考规划器已有的自身状态。关闭后仍可调节回复方式。 |

## hormones

调节短期情绪信号的强度、衰减和行为影响。

字段声明见 [HormonesConfig](../../aureus/common/config_body.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `hormones.anger_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 怒气反应。是否允许事件引起怒气变化。 |
| `hormones.anger_half_life_seconds` | `number` | `600.0` | exclusiveMinimum=0 | 只读 / 重启 | 怒气半衰期（秒）。没有新刺激时，怒气降到一半需要多少秒。调整此项需编辑本机配置文件。 |
| `hormones.base_amount` | `number` | `0.5` | maximum=1, exclusiveMinimum=0 | 只读 / 重启 | 基础增量。计算一次激素反应时采用的起始增量。调整此项需编辑本机配置文件。 |
| `hormones.calm_below` | `number` | `0.2` | minimum=0, maximum=1 | 只读 / 重启 | 怒气平息门槛。怒气降到多少以下算冲突平息。调整此项需编辑本机配置文件。 |
| `hormones.cold_shoulder_at` | `number` | `0.8` | maximum=1, exclusiveMinimum=0 | 只读 / 重启 | 冷处理门槛。怒气达到多少时开始冷处理。调整此项需编辑本机配置文件。 |
| `hormones.enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 激素调节。关闭后停止新的激素反应，已有的心情影响仍会逐渐减弱。 |
| `hormones.hurt_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 低落反应。是否允许事件引起低落变化。 |
| `hormones.hurt_half_life_seconds` | `number` | `1800.0` | exclusiveMinimum=0 | 只读 / 重启 | 低落半衰期（秒）。没有新刺激时，低落降到一半需要多少秒。调整此项需编辑本机配置文件。 |
| `hormones.hurt_shorten_at` | `number` | `0.5` | maximum=1, exclusiveMinimum=0 | 只读 / 重启 | 低落短回复门槛。低落达到多少时缩短回复。调整此项需编辑本机配置文件。 |
| `hormones.joy_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 愉悦反应。是否允许事件引起愉悦变化。 |
| `hormones.joy_half_life_seconds` | `number` | `900.0` | exclusiveMinimum=0 | 只读 / 重启 | 愉悦半衰期（秒）。没有新刺激时，愉悦降到一半需要多少秒。调整此项需编辑本机配置文件。 |
| `hormones.max_retaliations` | `integer` | `3` | minimum=0 | 只读 / 重启 | 回击次数上限。同一场冲突中最多允许回击多少次。调整此项需编辑本机配置文件。 |
| `hormones.max_single_rise` | `number` | `0.4` | maximum=1, exclusiveMinimum=0 | 只读 / 重启 | 单次增幅上限。一个事件最多让激素值上涨多少。调整此项需编辑本机配置文件。 |
| `hormones.min_confidence` | `number` | `0.3` | minimum=0, maximum=1 | 只读 / 重启 | 判断把握下限。判断的把握达到多少才会触发反应。调整此项需编辑本机配置文件。 |
| `hormones.repeat_decay` | `number` | `0.6` | maximum=1, exclusiveMinimum=0 | 只读 / 重启 | 重复触发系数。同类刺激重复出现时，后续反应按多大比例减弱。调整此项需编辑本机配置文件。 |
| `hormones.repeat_window_seconds` | `number` | `600.0` | exclusiveMinimum=0 | 只读 / 重启 | 重复统计时段（秒）。相隔多少秒以内的同类刺激算重复触发。调整此项需编辑本机配置文件。 |
| `hormones.retaliate_at` | `number` | `0.5` | maximum=1, exclusiveMinimum=0 | 只读 / 重启 | 回击门槛。怒气达到多少时允许回击。调整此项需编辑本机配置文件。 |
| `hormones.surprise_at` | `number` | `0.5` | maximum=1, exclusiveMinimum=0 | 只读 / 重启 | 惊讶即时回复门槛。惊讶达到多少时触发即时回复。调整此项需编辑本机配置文件。 |
| `hormones.surprise_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 惊讶反应。是否允许事件引起惊讶变化。 |
| `hormones.surprise_gap` | `number` | `0.5` | maximum=1, exclusiveMinimum=0 | 只读 / 重启 | 预期偏差门槛。实际结果和预期相差多少才算意外。调整此项需编辑本机配置文件。 |
| `hormones.surprise_half_life_seconds` | `number` | `180.0` | exclusiveMinimum=0 | 只读 / 重启 | 惊讶半衰期（秒）。没有新刺激时，惊讶降到一半需要多少秒。调整此项需编辑本机配置文件。 |

## cortisol

以压力信号调节主动联系的频率。

字段声明见 [CortisolConfig](../../aureus/common/config_body.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `cortisol.baseline_span` | `number` | `0.4` | minimum=0, maximum=1 | 只读 / 重启 | 昼夜跨度。本地昼夜基线从谷值到峰值的无量纲跨度。调整此项需编辑本机配置文件。 |
| `cortisol.defer_at` | `number` | `0.75` | maximum=1, exclusiveMinimum=0 | 只读 / 重启 | 延后门槛。读数达到门槛时，后续心跳会重新评估可选主动联系。调整此项需编辑本机配置文件。 |
| `cortisol.enabled` | `boolean` | `false` | — | 只读 / 重启 | 启用调节。根据本地时相和已结算的承诺失败推迟可选主动联系。此项只能在本机配置文件修改。 |
| `cortisol.failure_peak` | `number` | `0.55` | minimum=0, maximum=1 | 只读 / 重启 | 单次失败增量峰值。一次结算失败可带来的最大无量纲增量。调整此项需编辑本机配置文件。 |
| `cortisol.half_life_seconds` | `number` | `3960.0` | minimum=1, maximum=86400 | 只读 / 重启 | 峰后半衰期（秒）。达到峰值后增量降到一半所需的时间。调整此项需编辑本机配置文件。 |
| `cortisol.rise_seconds` | `number` | `600.0` | minimum=1, maximum=86400 | 只读 / 重启 | 上升时间（秒）。从失败结算到该次增量达到峰值的时间。调整此项需编辑本机配置文件。 |

## people

配置好感、互动记录和关系跟进。

字段声明见 [PeopleConfig](../../aureus/common/config_social.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `people.affinity_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 好感调节。是否根据互动经历调整好感。 |
| `people.daily_fall_cap` | `number` | `8.0` | minimum=0 | 可编辑 / 重启 | 每日降幅上限。一天内好感最多可以减少多少。 |
| `people.daily_rise_cap` | `number` | `5.0` | minimum=0 | 可编辑 / 重启 | 每日增幅上限。一天内好感最多可以增加多少。 |
| `people.group_reflection_batch_size` | `integer` | `20` | minimum=5, maximum=100 | 隐藏 / 重启 | 群聊反思每批处理的消息条数。 |
| `people.group_reflection_cooldown_seconds` | `integer` | `1800` | minimum=60, maximum=86400 | 隐藏 / 重启 | 群聊反思的冷却时间，单位为秒。 |
| `people.history_in_reply_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 回复参考人物资料。是否在正常回复时带上与当前对话有关的迁入人物资料；关闭后仍可查看来源。 |
| `people.history_in_reply_limit` | `integer` | `5` | minimum=1, maximum=20 | 可编辑 / 重启 | 回复里的人物历史条数。回复上下文里最多带几条这个人的迁移资料，范围 1–20。 |
| `people.interaction_amount` | `number` | `0.5` | minimum=0 | 可编辑 / 重启 | 日常互动增量。当天有过交流时好感增加多少。 |
| `people.neglect_daily_decay` | `number` | `0.1` | minimum=0, maximum=0.5 | 隐藏 / 重启 | 冷落度每天减少的数值。 |
| `people.neglect_initiative_block_at` | `number` | `0.6` | minimum=0.1, maximum=1 | 隐藏 / 重启 | 冷落度达到此值时限制主动联系。 |
| `people.offense_amount` | `number` | `4.0` | minimum=0 | 可编辑 / 重启 | 冒犯减量。受到冒犯后好感减少多少。 |
| `people.praise_amount` | `number` | `3.0` | minimum=0 | 可编辑 / 重启 | 夸奖增量。受到夸奖后好感增加多少。 |
| `people.profile_alias_maintenance_in_reply_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 回复使用本地人物别名。回复检索人物资料时，是否也用本地维护的别名匹配人物。 |
| `people.profile_content_maintenance_in_reply_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 回复使用本地画像修订。关闭只影响回复使用本地画像正文或证据覆盖；网页仍保留维护记录。 |
| `people.reconciliation_affinity_below` | `number` | `35.0` | minimum=1, maximum=80 | 隐藏 / 重启 | 好感低于此值时才检查和解条件。 |
| `people.reconciliation_positive_streak` | `integer` | `3` | minimum=2, maximum=10 | 隐藏 / 重启 | 产生和解信号所需的连续正面评价次数。 |
| `people.rejection_amount` | `number` | `2.0` | minimum=0 | 可编辑 / 重启 | 拒绝减量。被拒绝后好感减少多少。 |
| `people.social_ledger_budget_chars` | `integer` | `350` | minimum=0, maximum=1200 | 隐藏 / 重启 | 上下文中社交记录的字符预算。 |
| `people.social_ledger_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | 启用社交记录。 |
| `people.stranger_affinity` | `number` | `30.0` | exclusiveMinimum=0, exclusiveMaximum=100 | 可编辑 / 重启 | 陌生人初始好感。初次遇到陌生人时采用的好感值。 |
| `people.thread_default_ttl_days` | `integer` | `10` | minimum=1, maximum=30 | 隐藏 / 重启 | 跟进事项的默认有效天数。 |
| `people.thread_max_open_per_person` | `integer` | `5` | minimum=1, maximum=15 | 隐藏 / 重启 | 每个人同时保留的未结事项上限。 |
| `people.thread_max_ttl_days` | `integer` | `30` | minimum=1, maximum=30 | 隐藏 / 重启 | 跟进事项的最长有效天数。 |
| `people.user_initial_affinity` | `number` | `80.0` | exclusiveMinimum=0, exclusiveMaximum=100 | 可编辑 / 重启 | 用户初始好感。首次建立用户资料时采用的好感值。 |

## empathy

配置对他人情绪的响应。

字段声明见 [EmpathyConfig](../../aureus/common/config_body.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `empathy.affinity_floor` | `number` | `0.2` | minimum=0, maximum=1 | 可编辑 / 重启 | 好感系数下限。好感很低时，计算共情至少使用这个系数。 |
| `empathy.base_amount` | `number` | `0.3` | maximum=1, exclusiveMinimum=0 | 可编辑 / 重启 | 共情基础量。计算一次共情反应时采用的起始强度。 |
| `empathy.enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 同理心。需要来信判断、激素调节和合格的来信证据。关闭后仍可对直接刺激产生反应。 |

## mood

配置较长时间尺度上的心情变化。

字段声明见 [MoodConfig](../../aureus/common/config_body.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `mood.cautious_below` | `number` | `-0.3` | minimum=-1, maximum=1 | 可编辑 / 重启 | 谨慎门槛。心情低于多少时进入谨慎状态。 |
| `mood.enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 心情调节。是否让近期经历影响心情。 |
| `mood.failure_amount` | `number` | `0.1` | minimum=0 | 可编辑 / 重启 | 失败减量。一次失败让心情降低多少。 |
| `mood.half_life_seconds` | `number` | `21600.0` | exclusiveMinimum=0 | 只读 / 重启 | 心情半衰期（秒）。心情偏离平常水平的幅度减半需要多少秒。调整此项需编辑本机配置文件。 |
| `mood.hormone_weight` | `number` | `0.5` | minimum=0 | 可编辑 / 重启 | 激素影响权重。激素变化对心情有多大影响。 |
| `mood.max_single_change` | `number` | `0.2` | maximum=1, exclusiveMinimum=0 | 可编辑 / 重启 | 单次变化上限。一件事最多能让心情改变多少。 |
| `mood.recover_above` | `number` | `-0.15` | minimum=-1, maximum=1 | 可编辑 / 重启 | 恢复门槛。心情必须高于此值才退出谨慎，恰好相等时维持原状态。 |
| `mood.stress_weight` | `number` | `0.3` | minimum=0, maximum=1 | 可编辑 / 重启 | 压力影响权重。压力对心情的下拉作用有多强。 |
| `mood.success_amount` | `number` | `0.05` | minimum=0 | 可编辑 / 重启 | 成功增量。一次成功让心情提高多少。 |

## agenda

配置日程记录与提醒。

字段声明见 [AgendaConfig](../../aureus/common/config_social.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `agenda.context_items` | `integer` | `5` | minimum=1 | 可编辑 / 重启 | 回复待办条数。回复时最多带上多少条相关待办。 |
| `agenda.enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 日程管理。是否记录并跟进承诺和待办。 |
| `agenda.expire_grace_days` | `number` | `3.0` | minimum=0 | 可编辑 / 重启 | 逾期宽限期（天）。到期后再等多少天才标为过期。 |
| `agenda.max_due_days` | `integer` | `90` | minimum=1 | 可编辑 / 重启 | 最远到期日（天）。更远的承诺仍会记录，但不保存截止时间。 |
| `agenda.max_open_per_person` | `integer` | `20` | minimum=1 | 可编辑 / 重启 | 每人待办上限。同一个人的未完成事项达到上限时，新的承诺不会记入日程。 |

## initiative

设置主动联系的条件和频率。

字段声明见 [InitiativeConfig](../../aureus/common/config_social.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `initiative.allow_friends` | `boolean` | `true` | — | 可编辑 / 重启 | 主动私聊好友。允许联系高好感且已开启自动回复的好友。 |
| `initiative.allow_groups` | `boolean` | `true` | — | 可编辑 / 重启 | 主动群聊发言。允许大厅在已开启自动回复且满足静默和间隔要求的群聊主动发言。 |
| `initiative.answer_window_hours` | `number` | `6.0` | exclusiveMinimum=0 | 可编辑 / 重启 | 私聊回应时限（小时）。主动私聊首次确认送达后，时限内收到的首条有效来信算作回应。恰好到期算超时，重启后新设置只用于新发出的联系。 |
| `initiative.enabled` | `boolean` | `false` | — | 可编辑 / 重启 | 主动联系。开启后可主动联系符合条件的主人。关闭好友和群聊选项仍可联系主人；关闭总开关仍可浏览和回复来信。 |
| `initiative.friend_min_affinity` | `number` | `55.0` | minimum=0.0, maximum=100.0 | 可编辑 / 重启 | 好友最低好感。主动私聊好友需要达到的好感度。 |
| `initiative.give_up_after` | `integer` | `3` | minimum=1 | 可编辑 / 重启 | 未回应次数上限。连续多少次联系没有收到回应后停止尝试。 |
| `initiative.group_answer_window_hours` | `number` | `6.0` | exclusiveMinimum=0 | 可编辑 / 重启 | 群聊回应时限（小时）。主动群聊首次确认送达后，时限内收到的首条有效群消息算作回应。恰好到期算超时。重启后新设置只用于新发言，不改变群聊联系间隔。 |
| `initiative.group_cooldown_hours` | `number` | `6.0` | minimum=0.5, maximum=72.0 | 可编辑 / 重启 | 群聊联系间隔（小时）。两次主动在同一个群发言的最短间隔。 |
| `initiative.group_silent_minutes` | `number` | `90.0` | minimum=5.0, maximum=1440.0 | 可编辑 / 重启 | 群聊静默时长（分钟）。群聊静默达到此时长才考虑主动冒泡。 |
| `initiative.max_interval_hours` | `number` | `48.0` | exclusiveMinimum=0 | 可编辑 / 重启 | 最长联系间隔（小时）。私聊连续未获回应时，等待间隔逐次翻倍，最多延长到这里。 |
| `initiative.max_per_day` | `integer` | `6` | minimum=1, maximum=50 | 可编辑 / 重启 | 每日联系上限。按预算日统计，首次确认送达时计一次，谨慎时减半。 |
| `initiative.min_interval_hours` | `number` | `1.0` | minimum=0.1, maximum=24.0 | 可编辑 / 重启 | 最短联系间隔（小时）。两次主动联系至少相隔多少小时。 |
| `initiative.share_findings_independently` | `boolean` | `true` | — | 可编辑 / 重启 | 主动分享探索收获。允许尚未分享的探索收获独立触发主动联系。 |
| `initiative.share_reflection_independently` | `boolean` | `true` | — | 可编辑 / 重启 | 主动分享反思。允许近期尚未分享的反思独立触发主动联系，仍遵守主动联系限制。 |
| `initiative.skip_cooldown_minutes` | `number` | `30.0` | minimum=5.0, maximum=360.0 | 可编辑 / 重启 | 复评间隔（分钟）。规划器暂不开口后，到再次考虑同一目标的间隔。 |

## interests

限制兴趣条目的数量和自动调整幅度。

字段声明见 [InterestsConfig](../../aureus/common/config_social.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `interests.enabled` | `boolean` | `false` | — | 可编辑 / 重启 | 兴趣管理。可以只记录和调整兴趣。开启自主探索前须先开启此项，关闭前请先停止探索。 |
| `interests.max_active` | `integer` | `10` | minimum=1, maximum=50 | 可编辑 / 重启 | 活跃兴趣上限。同时可以保留多少个活跃兴趣。 |
| `interests.max_changes_per_day` | `integer` | `3` | minimum=0 | 可编辑 / 重启 | 每日兴趣变更上限。一天最多自行调整兴趣多少次。 |

## exploration

限制只读探索的频率和网页读取范围。

字段声明见 [ExplorationConfig](../../aureus/common/config_social.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `exploration.enabled` | `boolean` | `false` | — | 可编辑 / 重启 | 自主探索。空闲时可向搜索服务发送兴趣关键词、读取外部网页，并调用总结模型，可能产生费用。 |
| `exploration.fetch_timeout_seconds` | `number` | `10.0` | maximum=60, exclusiveMinimum=0 | 可编辑 / 重启 | 网页读取超时（秒）。读取一个网页最多等待多少秒。 |
| `exploration.max_page_bytes` | `integer` | `1048576` | minimum=1024, maximum=10485760 | 可编辑 / 重启 | 网页体积上限（字节）。读取一个网页时最多接收多少字节。 |
| `exploration.max_page_chars` | `integer` | `6000` | minimum=200, maximum=20000 | 可编辑 / 重启 | 网页字数上限。每个网页最多提取多少字符作为资料。 |
| `exploration.max_per_day` | `integer` | `3` | minimum=1 | 可编辑 / 重启 | 每日探索上限。一天最多发起多少次探索。 |
| `exploration.max_results` | `integer` | `5` | minimum=1, maximum=10 | 可编辑 / 重启 | 搜索结果上限。一次探索最多查看多少条搜索结果。 |
| `exploration.min_interval_hours` | `number` | `4.0` | exclusiveMinimum=0 | 可编辑 / 重启 | 探索间隔下限（小时）。两次探索至少相隔多少小时。 |
| `exploration.search_endpoint` | `string` | `""` | — | 可编辑，不可恢复默认值 / 重启 | 搜索服务地址。填写 SearXNG 的完整搜索地址，例如 https://search.example.com/search。 |
| `exploration.search_provider` | `none / searxng` | `"none"` | — | 可编辑 / 重启 | 搜索服务。探索时使用哪个搜索服务。可选值为 `none`（不使用搜索服务）、`searxng`（SearXNG 搜索）。 |
| `exploration.share_within_days` | `number` | `3.0` | exclusiveMinimum=0 | 可编辑 / 重启 | 发现分享期限（天）。多少天以内的探索发现可以在对话中分享。 |

## memory

配置记忆写入、检索、图片召回和整理。

字段声明见 [MemoryConfig](../../aureus/common/config_memory.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `memory.auto_correction_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | 允许在后台刷新人物画像。 |
| `memory.consolidation_attempt_limit` | `integer` | `2` | minimum=1, maximum=3 | 可编辑 / 重启 | 会话整理自动尝试上限。同一批原件每个阶段的自动尝试总次数，包含首次。失败后至少等待 1 分钟，达到上限后暂停。依赖 `memory.consolidation_extract_enabled`。 |
| `memory.consolidation_batch` | `integer` | `64` | minimum=1, maximum=500 | 可编辑 / 重启 | 记忆整理批量条数。后台整理每批最多读取的记录数，也是会话批量条数的上限。非会话记忆需满一批。 |
| `memory.consolidation_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 后台记忆整理。空闲时整理记忆。夜间照常整理，白天每次一批，成功后按设置的最短间隔冷却，重启不重置。关闭睡眠节律时沿用白天规则。停止整理后仍能召回已有的有效记忆。 |
| `memory.consolidation_extract_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 整理时提取记忆要点。开启后台记忆整理后，是否再用总结器官提取事实或关系。关闭后已有的有效事实和摘要仍可召回。 |
| `memory.consolidation_half_life_days` | `number` | `30.0` | exclusiveMinimum=0 | 可编辑 / 重启 | 记忆基础半衰期（天）。一条尚未想起过的记忆，每过这么多天，时间权重减半。权重低的记忆在召回时排得更靠后。 |
| `memory.consolidation_min_interval_seconds` | `integer` | `60` | minimum=1, maximum=3600 | 可编辑 / 重启 | 白天整理最短间隔（秒）。白天或关闭睡眠节律时，从上一次成功整理开始计时。重启后继续计时，设为 3600 可恢复每小时一批。依赖 `memory.consolidation_enabled`。 |
| `memory.conversation_batch` | `integer` | `36` | minimum=1, maximum=500 | 可编辑 / 重启 | 会话整理批量条数。同一会话积累到此条数即可整理，最多取记忆整理批量条数。不足时，连续 1 小时没有新消息后也可整理。依赖 `memory.consolidation_extract_enabled`。 |
| `memory.conversation_episodes_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 整理会话事件。空闲时用总结模型将有关联的事实和摘要整理成带时间的会话事件，可能产生费用。关闭后保留已有事件，不影响亲历事件的记录。依赖 `memory.consolidation_extract_enabled`。 |
| `memory.enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 记忆索引。是否为记忆建立可搜索的索引。 |
| `memory.graph_recall_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 关系图谱检索。允许检索关系图中的人物和关联证据作为回复参考。 |
| `memory.heuristic_impression_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | 允许根据近期消息生成检索用的会话印象。 |
| `memory.heuristic_impression_min_interval_seconds` | `integer` | `30` | minimum=1, maximum=3600 | 可编辑 / 重启 | 聊天印象最短间隔（秒）。同一会话两次调用快速模型至少间隔多少秒，范围 1–3600。失败和超时也计入间隔。依赖 `memory.heuristic_recall_enabled`。 |
| `memory.heuristic_impression_min_new_messages` | `integer` | `3` | minimum=1, maximum=20 | 隐藏 / 重启 | 刷新会话印象所需的最少新消息数。 |
| `memory.heuristic_impression_ttl_seconds` | `integer` | `120` | minimum=10, maximum=600 | 隐藏 / 重启 | 会话印象的有效秒数。 |
| `memory.heuristic_impression_window` | `integer` | `20` | minimum=3, maximum=64 | 可编辑 / 重启 | 聊天印象消息数。生成搜索用的聊天印象时，最多参考同一会话最近多少条消息，范围 3–64。依赖 `memory.heuristic_recall_enabled`。 |
| `memory.heuristic_max_results` | `integer` | `5` | minimum=1, maximum=20 | 可编辑 / 重启 | 自然召回条数。每轮规划前自动召回的记忆和事实合计最多多少条，范围 1–20。简略画像单独计数。 |
| `memory.heuristic_profile_chars` | `integer` | `120` | minimum=40, maximum=300 | 可编辑 / 重启 | 简略画像字数。每位发送者的简略画像字数上限，范围 40–300。 |
| `memory.heuristic_profile_max_results` | `integer` | `2` | minimum=0, maximum=5 | 可编辑 / 重启 | 简略画像条数。每轮规划前最多提供几位已认识发送者的画像，范围 0–5，0 关闭。 |
| `memory.heuristic_recall_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 规划前自动召回。开启自然联想和发送者简略画像。关闭后仍可响应明确的回忆提示或工具请求。 |
| `memory.heuristic_topic_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 日常话题联想。从普通来信提取话题，在本机查找有关记忆。关闭后仍可用明确的回忆提示和查询工具。依赖 `memory.heuristic_recall_enabled`。 |
| `memory.image_auto_recall_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 自动联想图片记忆。需开启规划前自动召回，工具查询单独控制。依赖 `memory.image_recall_enabled`。 |
| `memory.image_candidate_limit` | `integer` | `8` | minimum=1, maximum=100 | 可编辑 / 重启 | 每次查图候选上限。每次查图最多保留多少张不同原图，范围 1–100。依赖 `memory.image_recall_enabled`。 |
| `memory.image_exact_recall_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 查找相同原图。关闭后相同原图也不算相似图，不影响当前识图。依赖 `memory.image_recall_enabled`。 |
| `memory.image_forwards_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 记录转发内容中的图片。允许记录转发消息内的图片。转发中的表情包还需开启表情包记录。依赖 `memory.image_write_enabled`。 |
| `memory.image_local_compensation_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 在本机补充图片关联。图片说明稍后到达时，在本机核对已有记忆并补充关联。这一步不额外调用模型。依赖 `memory.image_write_enabled`。 |
| `memory.image_paid_compensation_enabled` | `boolean` | `false` | — | 可编辑 / 重启 | 允许模型补充图片关联。本机核对仍有疑问时，允许在权限和预算内调用总结模型复核新消息，可能产生费用。需开启后台记忆整理和记忆要点提取。开启不会自动补跑积压或历史任务。依赖 `memory.image_local_compensation_enabled`。 |
| `memory.image_planner_chars` | `integer` | `800` | minimum=0, maximum=4000 | 可编辑 / 重启 | 规划器图片记忆字数。最多 4000 字。与其他记忆共用预算，填零关闭。依赖 `memory.image_auto_recall_enabled`。 |
| `memory.image_query_count` | `integer` | `3` | minimum=1, maximum=8 | 可编辑 / 重启 | 每轮查图上限。每轮最多查询多少张图，范围 1–8。依赖 `memory.image_recall_enabled`。 |
| `memory.image_query_tool_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 允许规划器主动查图。按消息、文字或记忆查图，不上传历史图片。依赖 `memory.image_recall_enabled`。 |
| `memory.image_recall_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 查找图片记忆。控制自动联想和工具查询，不影响记录和管理。依赖 `memory.recall_enabled`。 |
| `memory.image_replyer_chars` | `integer` | `400` | minimum=0, maximum=2000 | 可编辑 / 重启 | 回复器图片记忆字数。自动联想最多使用 0–2000 字，不超出本轮规划器已见范围。填零不提供。依赖 `memory.image_replyer_enabled`。 |
| `memory.image_replyer_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 回复时参考图片记忆。仅向回复器提供规划器本轮已经看到的相关自动联想。工具查询独立。依赖 `memory.image_auto_recall_enabled`。 |
| `memory.image_result_limit` | `integer` | `3` | minimum=1, maximum=20 | 可编辑 / 重启 | 自动联想图片条数。每轮最多保留多少条图片记忆，范围 1–20，与其他自然召回共用总上限。依赖 `memory.image_auto_recall_enabled`。 |
| `memory.image_self_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 记录自己发出的图片。只记录已确认发出的图片。要记录已发出的表情包，还需开启「记录表情包」。依赖 `memory.image_write_enabled`。 |
| `memory.image_similar_recall_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 联想相似图片。仅用已有向量查找相似图片。画面相似时，图中的对象仍可能不同。当前识图单独控制。依赖 `memory.image_recall_enabled`。 |
| `memory.image_similarity_context` | `number` | `0.8` | minimum=0, maximum=1 | 可编辑 / 重启 | 需佐证的相似图最低分。还需话题、说话人或有效关联佐证。须在明确查找和高度相似的最低分之间。依赖 `memory.image_similar_recall_enabled`。 |
| `memory.image_similarity_explicit` | `number` | `0.72` | minimum=0, maximum=1 | 可编辑 / 重启 | 明确查找相似图的最低分。仅在明确要求相似图时使用，须低于需佐证的最低分。依赖 `memory.image_similar_recall_enabled`。 |
| `memory.image_similarity_high` | `number` | `0.9` | minimum=0, maximum=1 | 可编辑 / 重启 | 高度相似的最低分。达到此分可独立联想，仍标为相似图。须高于需佐证的最低分。依赖 `memory.image_similar_recall_enabled`。 |
| `memory.image_sticker_auto_enabled` | `boolean` | `false` | — | 可编辑 / 重启 | 主动联想日常表情包。关闭后仍可按明确指示、已核实的事件关联或工具查询查找表情包。依赖 `memory.image_auto_recall_enabled`。 |
| `memory.image_stickers_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 记录表情包。允许记录会话中出现的表情包。与表情包的收集、登记和发送权限分别控制。依赖 `memory.image_write_enabled`。 |
| `memory.image_text_recall_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 按文字和记忆查图。从文字、事实或事件查图，工具查询也受此限制。依赖 `memory.image_recall_enabled`。 |
| `memory.image_write_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 记录新的图片记忆。在获准学习的会话中记录新图片、说明和关联。关闭后保留已有记忆，不影响当前对话看图或发送记录。开启不会补录历史图片。依赖 `memory.enabled`。 |
| `memory.index_batch` | `integer` | `200` | minimum=1, maximum=5000 | 可编辑 / 重启 | 长期记忆索引批量条数。每次最多增量写入多少条长期记忆。 |
| `memory.knowledge_vector_backfill_batch` | `integer` | `32` | minimum=1, maximum=200 | 隐藏 / 重启 | 每批补建知识向量的条数。 |
| `memory.knowledge_vector_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | 启用知识向量。 |
| `memory.max_recall_chars` | `integer` | `4000` | minimum=100, maximum=20000 | 可编辑 / 重启 | 多轮召回字符上限。规划器合并多轮记忆查询时共用此字符上限（100–20000）。自动召回单独计数，上限取此值与 900 中的较小值。两种召回都只保留能完整放下的条目。 |
| `memory.person_fact_writeback_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 回复后提取人物事实。确认回复送达后，在空闲时从实际回复对象的原话提取事实。需要开启后台整理和记忆要点提取，关闭后保留已有事实。依赖 `memory.consolidation_extract_enabled`。 |
| `memory.query_default_limit` | `integer` | `8` | minimum=1, maximum=20 | 可编辑 / 重启 | 查询工具默认条数。规划器查询记忆时没有指定条数，就使用这个默认条数，范围 1–20。 |
| `memory.recall_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 回复记忆检索。回复时是否允许查找长期记忆，包括规划工具查询。 |
| `memory.recall_feedback_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 人工召回评价。评价已投递回复的记忆依据。标为有用可提高后续排序，标为无用可降低排序。 |
| `memory.record_lived_episodes` | `boolean` | `true` | — | 可编辑 / 重启 | 记录长期亲历事件。记录新收到的定向空间评论、已确认的互动、完成的约定和探索收获，供日后按主题或日期查找。关闭后保留已有记录，常规探索收获仍会进入索引。重启后生效。依赖 `memory.enabled`。 |
| `memory.reinforcement_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 长期记忆衰减与强化。长期记忆进入规划器（Planner）的实际输入就算想起，即使本轮没有回复。想起后重新计时，衰减也会变慢。 |
| `memory.reinforcement_max_half_life_days` | `number` | `180.0` | minimum=30.0, maximum=730.0 | 可编辑 / 重启 | 强化后最长半衰期（天）。每想起一次，半衰期增加基础时长的一半，最多延长到这里设定的天数。依赖 `memory.reinforcement_enabled`。 |
| `memory.replyer_automatic_facts_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 回复时参考自动召回的事实。允许回复器使用本轮已发给规划器、与回复对象和话题相关的完整事实。关闭后仍可使用主动查询的结果。依赖 `memory.recall_enabled`。 |
| `memory.rerank_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | 允许对召回候选重新排序。 |
| `memory.rrf_graph_weight` | `number` | `0.15` | minimum=0, maximum=1 | 隐藏 / 重启 | 排名融合时图检索结果的权重。 |
| `memory.rrf_k` | `integer` | `60` | minimum=1, maximum=200 | 隐藏 / 重启 | 倒数排名融合（RRF）的平滑常数。 |
| `memory.rrf_sparse_weight` | `number` | `0.4` | minimum=0, maximum=1 | 隐藏 / 重启 | 排名融合时稀疏检索结果的权重。 |
| `memory.rrf_vector_weight` | `number` | `0.45` | minimum=0, maximum=1 | 隐藏 / 重启 | 排名融合时向量检索结果的权重。 |
| `memory.semantic_deduplication_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 比较含义相近的事实。空闲时可使用总结模型和已配置的向量模型比较相近说法，可能产生费用。关闭后仍会核对来源、完全相同的事实和明确更正。依赖 `memory.consolidation_extract_enabled`。 |

## language

控制表达、黑话和表情的学习与筛选。

字段声明见 [LanguageConfig](../../aureus/common/config_memory.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `language.cleanup_batch_limit` | `integer` | `200` | minimum=1, maximum=1000 | 可编辑 / 重启 | 每批学习整理上限。每次自动合并完全重复项的总上限，也是每类轮换复核的批次上限。 |
| `language.cleanup_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 定期整理学习条目。默认仅合并用法和内容完全相同的表达与黑话，保留原件可恢复。相似、人设和闲置问题只建议。 |
| `language.cleanup_interval_hours` | `integer` | `24` | minimum=1, maximum=168 | 可编辑 / 重启 | 学习整理间隔（小时）。后台检查重复和无用学习条目的间隔；恢复的条目至少保护一天。 |
| `language.curation_emoji_similarity` | `number` | `0.95` | minimum=0.8, maximum=0.99 | 隐藏 / 重启 | 整理表情时判定相似图片的阈值。 |
| `language.curation_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | 启用学习内容的扩展检查。 |
| `language.curation_expression_similarity` | `number` | `0.92` | minimum=0.7, maximum=0.99 | 隐藏 / 重启 | 整理表达时判定相似内容的阈值。 |
| `language.curation_jargon_recheck_days` | `integer` | `30` | minimum=7, maximum=365 | 隐藏 / 重启 | 重复检查同一黑话的最短间隔天数。 |
| `language.curation_jargon_window_days` | `integer` | `14` | minimum=1, maximum=90 | 隐藏 / 重启 | 检查黑话时回看的天数。 |
| `language.curation_mode` | `exact / report / apply` | `"exact"` | — | 可编辑 / 重启 | 学习整理方式。exact 仅自动合并完全重复项；report 仅生成建议；apply 允许额外执行相似表达合并、人设筛选、黑话复核和表情整理。可选值为 `apply`（执行扩展整理）、`exact`（仅合并完全重复项）、`report`（仅生成建议）。 |
| `language.curation_persona_mode` | `conservative / adapt` | `"conservative"` | — | 隐藏 / 重启 | 按保守或适应模式检查表达与人设的相容性。 |
| `language.expression_clusters_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 按表达方式簇召回。将相同使用情景的不同说法归为一簇。普通和向量召回时，每个相关簇随机取一条可用表达。关闭后按单条召回。控制台始终展示全部可用表达方式簇。 |
| `language.expression_quality_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 独立质检表达。默认开启。判断器官每批最多额外检查 10 个表达，按可选模型预算计费。不合适、检查失败或预算拒绝的条目不入库；质检通过的条目无需人工批准。 |
| `language.expression_rerank_dedup_similarity` | `number` | `0.85` | minimum=0.5, maximum=1.0 | 隐藏 / 重启 | 表达重排后去重的相似度阈值。 |
| `language.expression_rerank_enabled` | `boolean` | `true` | — | 隐藏 / 重启 | 允许对表达候选重新排序。 |
| `language.expression_rerank_min_score` | `number` | `0.25` | minimum=-10.0, maximum=10.0 | 可编辑 / 重启 | 重排序最低相关度分数。纯重排序直接选表达时，低于该分数的候选会被过滤，全不达标则本轮不注入表达；按所用重排序模型分值区间调整。 |
| `language.expression_rerank_pool_size` | `integer` | `50` | minimum=10, maximum=100 | 隐藏 / 重启 | 参与表达重排的候选数量上限。 |
| `language.expression_rerank_top_k` | `integer` | `15` | minimum=5, maximum=30 | 隐藏 / 重启 | 表达重排后选取的条数上限。 |
| `language.expression_selector_enabled` | `boolean` | `false` | — | 可编辑 / 重启 | 表达二次模型终选。启用重排序后，是否再调用快速模型从精排候选中挑选 0–5 条表达；默认关闭以省去额外模型耗时。未配置重排序时自动回退快速模型。 |
| `language.expression_vector_candidates` | `integer` | `20` | minimum=1, maximum=50 | 可编辑 / 重启 | 表达召回候选数。未启用或回退重排序时，表达向量召回最多取多少条候选，范围 1–50，默认 20；启用重排序时改用重排序粗召回上限（默认 50）。 |
| `language.recall_enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 回复参考习得语言。回复前检索可用的表达方式和黑话。配好本机嵌入模型后，自动使用表达向量；没有向量结果时使用普通候选。 |

## diary

设置日记的写作时间和长度。

字段声明见 [DiaryConfig](../../aureus/common/config_memory.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `diary.enabled` | `boolean` | `true` | — | 可编辑 / 重启 | 日记。是否根据当天的经历写日记。 |
| `diary.max_chars` | `integer` | `1500` | minimum=100, maximum=10000 | 可编辑 / 重启 | 日记字数上限。单篇日记最多保留多少字符。 |
| `diary.max_input_chars` | `integer` | `6000` | minimum=1000, maximum=50000 | 可编辑 / 重启 | 经历字数上限。写日记时最多参考多少字符的经历。 |
| `diary.write_after_hour` | `integer` | `22` | minimum=0, maximum=23 | 可编辑 / 重启 | 每日回顾最早时间（当地小时）。日记和人设成长共用此时间。关闭日记后，成长仍需等到此时。开启日记时须先尝试写日记。 |

## persona_growth

限制可变人设层的调整范围，自动改变行为默认关闭。

字段声明见 [PersonaGrowthConfig](../../aureus/common/config_memory.py)。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `persona_growth.check_immutable_conflict` | `boolean` | `true` | — | 隐藏 / 重启 | 检查变更建议是否与固定人设冲突。 |
| `persona_growth.enabled` | `boolean` | `false` | — | 可编辑 / 重启 | 人设成长。是否允许根据经历调整可成长的人设层。 |
| `persona_growth.include_diary` | `boolean` | `false` | — | 隐藏 / 重启 | 允许人设回顾引用日记。 |
| `persona_growth.include_reflection` | `boolean` | `true` | — | 可编辑 / 重启 | 人设回顾参考反思。只将有效的自主反思作为背景。改变仍需独立的原始经历和审查。 |
| `persona_growth.include_whitelisted_friends` | `boolean` | `false` | — | 隐藏 / 重启 | 允许人设回顾参考指定好友的互动。 |
| `persona_growth.layer_cooldown_days` | `integer` | `7` | minimum=1, maximum=365 | 可编辑 / 重启 | 同层调整间隔（天）。同一层人设两次调整至少相隔多少天。 |
| `persona_growth.max_chars_from_empty` | `integer` | `200` | minimum=20, maximum=1000 | 可编辑 / 重启 | 空层首写字数上限。首次填写空白人设层时最多可以写多少字符。 |
| `persona_growth.max_input_chars` | `integer` | `6000` | minimum=1000, maximum=50000 | 可编辑 / 重启 | 材料字数上限。提出建议前最多参考多少字符的材料。 |
| `persona_growth.max_layer_chars` | `integer` | `1000` | minimum=100, maximum=5000 | 可编辑 / 重启 | 单层字数上限。一层人设最多可以保留多少字符。 |
| `persona_growth.min_similarity` | `number` | `0.7` | minimum=0.3, maximum=0.99 | 可编辑 / 重启 | 新旧相似度下限。新内容和原内容至少要有多相似才允许采用。 |
| `persona_growth.whitelisted_friend_min_affinity` | `number` | `70.0` | minimum=50.0, maximum=99.0 | 隐藏 / 重启 | 参考指定好友互动所需的最低好感。 |
| `persona_growth.whitelisted_friend_person_ids` | `array<integer>` | `[]` | — | 隐藏 / 重启 | 准许参考的人物标识列表。 |

## SpeechRule

发言规则组内的单条要求。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `enabled` | `boolean` | `true` | — | 随父字段 | 是否启用这条要求。 |
| `text` | `string` | 必填 | minLength=1, maxLength=400 | 随父字段 | 提交给回复器的发言要求。 |

## SpeechRuleGroup

可供全局或特定会话选择的一组发言规则。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `casual` | `boolean` | `true` | — | 随父字段 | 标记闲聊组，允许按语气设置清理格式和套话。 |
| `name` | `string` | 必填 | minLength=1, maxLength=80 | 随父字段 | 全局或会话绑定使用的组名。 |
| `rules` | `array<SpeechRule>` | `[]` | maxItems=20 | 随父字段 | 此组的发言规则列表。 |

## StyleRule

在本地执行的正则替换规则。

| 字段 | 类型 | 默认值 | 约束 | 控制台权限 / 生效方式 | 说明 |
|---|---|---|---|---|---|
| `enabled` | `boolean` | `true` | — | 随父字段 | 是否应用此替换规则。 |
| `name` | `string` | 必填 | minLength=1, maxLength=80 | 随父字段 | 替换规则名称。 |
| `pattern` | `string` | 必填 | minLength=1, maxLength=500 | 随父字段 | 匹配原文的正则表达式。 |
| `replacement` | `string` | 必填 | maxLength=500 | 随父字段 | 替换匹配内容的文本。 |
