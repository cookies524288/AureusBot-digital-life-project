# Runtime Configuration

This page is generated from declarations. Run `uv run python scripts/export_handbook.py` to update it. [Handbook index](README.md)

The prefix before the dot is the section in `aureus.toml`. Values in the table are code defaults; `null` means unspecified. Numeric ranges, lengths, and format constraints come from JSON Schema; see each section's source for cross-field validation.

The web column follows the [configuration editing rules](../../aureus/web/config_files.py). “Hidden” means omitted from ordinary forms. The appearance page can apply theme packs immediately. Password verification for `safety` and `web` is handled by the same service.

[Top-level](#top-level) · [safety](#safety) · [style_guard](#style_guard) · [speech_rules](#speech_rules) · [chinese_typo](#chinese_typo) · [heartbeat](#heartbeat) · [attention_drift](#attention_drift) · [indexing](#indexing) · [vision](#vision) · [body](#body) · [time](#time) · [snapshots](#snapshots) · [background](#background) · [web](#web) · [qq](#qq) · [qzone](#qzone) · [feedback](#feedback) · [judge](#judge) · [hormones](#hormones) · [cortisol](#cortisol) · [people](#people) · [empathy](#empathy) · [mood](#mood) · [agenda](#agenda) · [initiative](#initiative) · [interests](#interests) · [exploration](#exploration) · [memory](#memory) · [language](#language) · [diary](#diary) · [persona_growth](#persona_growth) · [SpeechRule](#speechrule) · [SpeechRuleGroup](#speechrulegroup) · [StyleRule](#stylerule)

## Top-level

Declared by [RuntimeConfig](../../aureus/common/config.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `config_version` | `integer` | `1` | minimum=1 | Read-only / Restart | Configuration Version Marks the configuration format version that the program should use to read this file. The program maintains the configuration format; the web interface only displays the current version. |
| `log_level` | `DEBUG / INFO / WARNING / ERROR` | `"INFO"` | — | Editable / Restart | Log Level Controls how much detail is recorded in logs. Choices: `DEBUG`: Debug; `ERROR`: Error; `INFO`: Info; `WARNING`: Warning |

## safety

Model-call safety limits and protections.

Declared by [SafetyConfig](../../aureus/common/config_operation.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `safety.failure_pause_seconds` | `integer` | `300` | minimum=1 | Editable / Restart | Failure pause (seconds) How long the affected organ must wait before calling again. |
| `safety.max_calls_per_minute` | `integer / null` | `null` | integer(minimum=1) | Editable / Restart | Calls per minute per organ Each organ has its own rolling one-minute window. Leave unset for no limit. |
| `safety.max_concurrent_organ_calls` | `integer` | `5` | minimum=1, maximum=8 | Editable / Restart | Concurrent organ-call limit All organs share 1–8 concurrent slots. Model tests have separate slots. |
| `safety.max_consecutive_failures` | `integer` | `5` | minimum=1 | Editable / Restart | Consecutive failure limit Pause only the failing organ. A success clears its streak. Tests are exempt. |
| `safety.model_test_calls_per_minute` | `integer / null` | `null` | integer(minimum=1) | Editable / Restart | Model tests per-minute limit Model tests share a separate rate limit and still consume the global budget. Leave unset for no rate limit. |
| `safety.monthly_token_limit` | `integer / null` | `null` | integer(exclusiveMinimum=0) | Editable / Restart | Site-wide monthly token limit Count input and output tokens. New calls stop at the limit. In-flight calls can cause an overrun. Estimated costs do not cap the actual bill. |
| `safety.runaway_guard_enabled` | `boolean` | `true` | — | Editable / Restart | Runaway protection Disabling rate and failure protection preserves monthly and concurrency limits. |

## style_guard

Local style-guard settings applied before replies are sent.

Declared by [StyleGuardConfig](../../aureus/common/config_speech.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `style_guard.clean_ai_tropes` | `boolean` | `true` | — | Editable / Restart | Remove Formulaic Openers and Closers Remove excessive customer-service phrasing from casual conversation. |
| `style_guard.enabled` | `boolean` | `true` | — | Editable / Restart | Clean up outgoing style Controls replacements, casual formatting and service-phrase removal independently of model error detection. |
| `style_guard.intercept_model_errors` | `boolean` | `true` | — | Editable / Restart | Intercept upstream policy errors Detect configured errors independently of cleanup for replies, outreach and Qzone. Count detected model errors as failed calls and check again before delivery. |
| `style_guard.max_replace_per_rule` | `integer` | `3` | minimum=1, maximum=20 | Editable / Restart | Maximum Replacements per Rule Limit how many times each rule can replace text in one reply. |
| `style_guard.policy_error_patterns` | `array<string>` | `["(?i)\\b(?:i cannot\|i can't\|i am unable to)\\b.*\\b(?:policy\|safety\|request)\\b", "(?i)\\bthis request (?:violates\|is against) (?:our )?(?:policy\|guidelines)\\b"]` | — | Editable / Restart | Policy-Error Detection Patterns Each regular expression is checked separately. An empty list matches nothing. |
| `style_guard.rules` | `array<StyleRule>` | `[]` | — | Editable / Restart | Style Replacement Rules Apply enabled regular expressions in order, protecting code and links. |
| `style_guard.strip_markdown_in_casual_chat` | `boolean` | `true` | — | Editable / Restart | Simplify Casual-Chat Formatting Remove headings, bold text, and list markers from casual chat. |

## speech_rules

Maintainer-configured speech rules selected globally or for specific sessions.

Declared by [SpeechRulesConfig](../../aureus/common/config_speech.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `speech_rules.active` | `string` | `""` | — | Editable / Restart | Global rule group Enter the default group name; leave blank to select none. |
| `speech_rules.bindings` | `map<string, string>` | `{}` | — | Editable / Restart | Session bindings A session binding takes precedence over the global group. Qzone has its own binding. |
| `speech_rules.groups` | `array<SpeechRuleGroup>` | `[]` | — | Editable / Restart | Speech-rule groups The Replier receives enabled instructions. Casual groups also allow formatting and customer-service phrase cleanup. Review bindings before removing or renaming a group. |

## chinese_typo

Offline Chinese typo experiment settings; disabled by default.

Declared by [TypoConfig](../../aureus/common/config_speech.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `chinese_typo.blacklist` | `array<string>` | `[]` | — | Editable / Restart | Protected Chinese characters Each character in a multi-character entry is protected separately. |
| `chinese_typo.correction_delay_seconds` | `string` | `"1.5-3"` | — | Editable / Restart | Correction Delay Wait time in seconds shared by all typo correction modes (direct, quote, recall). Accepts a range (e.g. 1.5-3 for a uniform random delay) or a fixed value (e.g. 2) within 0–30 seconds. |
| `chinese_typo.correction_max_cjk` | `integer` | `20` | minimum=1, maximum=200 | Editable / Restart | Maximum Correction Length Limit Chinese characters in the correction fragment; original segment total length is capped separately by Maximum Original Length for Correction. |
| `chinese_typo.correction_max_text_chars` | `integer` | `25` | minimum=0, maximum=500 | Editable / Restart | Maximum Original Length for Correction When a reply segment exceeds this total character count, typos may still be introduced but follow-up, quote, and recall corrections are skipped. Set to 0 to disable. |
| `chinese_typo.disable_recall_in_private` | `boolean` | `true` | — | Editable / Restart | Disable Recall-Correction in Direct Messages Disable recall-and-resend in private chats. Recall also requires channel support. |
| `chinese_typo.enabled` | `boolean` | `false` | — | Editable / Restart | Enable Chinese Typos QQ text may contain typos. Follow-up, quote, recall or leaving the typo depend on eligible weights. Zero eligible weight leaves the typo unchanged. |
| `chinese_typo.error_rate` | `number` | `0.01` | minimum=0.0, maximum=0.5 | Editable / Restart | Character Replacement Probability Probability that each character tries to be replaced with a homophone when whole-word replacement does not trigger or match (still filtered by character-frequency weights). Only after single-character replacement triggers can Tone Error Probability mix in other-tone candidates. |
| `chinese_typo.last_correction_enabled` | `boolean` | `true` | — | Editable / Restart | Allow Correction in Final Segment When sending segmented replies, allow correction to be delayed until the final segment. |
| `chinese_typo.last_correction_probability` | `number` | `0.5` | minimum=0.0, maximum=1.0 | Editable / Restart | Delayed-Correction Probability When delayed correction is allowed, probability of postponing it until the final segment. |
| `chinese_typo.min_freq` | `integer` | `9` | minimum=0, maximum=1000 | Editable / Restart | Minimum Character Frequency Filter replacement candidates by normalized Chinese character frequency from the jieba dictionary (0–1000); higher values select more common candidates. |
| `chinese_typo.recall_resend_delay_multiplier` | `number` | `1.5` | minimum=0.0, maximum=10.0 | Editable / Restart | Recall Resend Delay Multiplier After a successful recall, wait correction delay × multiplier before resending. Default 1.5; set to 0 to resend immediately. |
| `chinese_typo.tone_error_rate` | `number` | `0.1` | minimum=0.0, maximum=1.0 | Editable / Restart | Tone Error Probability Probability of selecting a candidate with the wrong tone during replacement. |
| `chinese_typo.weight_direct` | `number` | `0.35` | minimum=0.0 | Editable / Restart | Direct Correction Weight Relative probability of choosing direct correction. |
| `chinese_typo.weight_none` | `number` | `0.2` | minimum=0.0 | Editable / Restart | Keep-Typo Weight Relative probability of leaving the typo unchanged. |
| `chinese_typo.weight_quote` | `number` | `0.25` | minimum=0.0 | Editable / Restart | Quoted-Message Correction Weight Relative probability of correcting by quoting the original message. |
| `chinese_typo.weight_recall` | `number` | `0.2` | minimum=0.0 | Editable / Restart | Recall-and-Resend Weight Relative probability of recalling and resending the message. |
| `chinese_typo.word_replace_rate` | `number` | `0.006` | minimum=0.0, maximum=0.5 | Editable / Restart | Whole-Word Replacement Probability Probability of replacing an entire word with a commonly confused word. |

## heartbeat

Heartbeat configuration (`[heartbeat]` in `aureus.toml`; see D41 in `docs/10-decisions.md`).

Declared by [HeartbeatConfig](../../aureus/common/config_heartbeat.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `heartbeat.advance_biomodel` | `boolean / null` | `null` | — | Hidden / Restart | — |
| `heartbeat.associative_thought_interval_minutes` | `integer` | `30` | minimum=1, maximum=1440 | Editable / Restart | Association interval Minimum minutes between material gathering for idle associations. |
| `heartbeat.associative_thoughts_enabled` | `boolean` | `true` | — | Editable / Restart | Idle association During idle periods, form thoughts from memories and jargon. |
| `heartbeat.broadcast_cognitive_state` | `boolean` | `true` | — | Editable / Restart | Record state changes Whether changes in cognitive state are recorded in the timeline. |
| `heartbeat.chat_assets_enabled` | `boolean` | `true` | — | Editable / Restart | Send authorized assets Send only ordinary images or files that the maintainer authorized for the current QQ session. Enabling this does not grant access to arbitrary local files. |
| `heartbeat.chat_group_lookup_enabled` | `boolean` | `true` | — | Editable / Restart | Look up QQ groups The owner can ask in a DM which groups an account belongs to; group members can identify only the current group by its full name or ID, not list groups. |
| `heartbeat.chat_meme_glossary` | `map<string, string>` | `{}` | maxProperties=500, propertyNames(minLength=1, maxLength=60) | Read-only / Restart | Custom meme glossary Shows only the number of locally added entries. To add or edit definitions, modify `config/aureus.toml` in the data directory. This setting can only be changed in the local configuration file. |
| `heartbeat.chat_meme_lookup_enabled` | `boolean` | `true` | — | Editable / Restart | Look up general memes Allow chat tools to check local entries and the enabled downloaded catalog offline. The QQ owner command also requires the plugin catalog to be enabled. |
| `heartbeat.chat_nudges_enabled` | `boolean` | `true` | — | Editable / Restart | Owner's timed nudge A verified owner may leave a nudge in a DM for an authorized session. The nudge is consumed after the Bot successfully speaks in that session. |
| `heartbeat.chat_rechecks_enabled` | `boolean` | `true` | — | Editable / Restart | Review later and continue conversation Allow checking this session again after a delay, including another check after the body is delivered. New incoming messages cancel the existing wait. |
| `heartbeat.chat_reminders_enabled` | `boolean` | `true` | — | Editable / Restart | Chat reminders Allow the Bot to create, view, and cancel its reminders. Reassess whether to speak when due; sending a message is not guaranteed. |
| `heartbeat.conversation_affinity_enabled` | `boolean` | `true` | — | Editable / Restart | Conversation affinity preference Prefer QQ conversations with higher affinity when initiating a chat. The score stays visible when this preference is off. |
| `heartbeat.emoji_selection_cancel_wait_seconds` | `number` | `1.0` | minimum=0.1, maximum=5.0 | Editable / Restart | Emoji-cancellation wait (seconds) Maximum wait after cancelling emoji selection; on timeout, send text only. |
| `heartbeat.emoji_selection_grace_seconds` | `number` | `0.8` | minimum=0, maximum=5 | Editable / Restart | Emoji-selection grace period (seconds) Maximum wait after text is ready to send an emoji with it. After this, send text first; if follow-up is enabled, the emoji may still be sent later in the round. |
| `heartbeat.fact_boundary_guard_enabled` | `boolean` | `true` | — | Editable / Restart | Private-chat fact boundary In private chats, remind the model to distinguish confirmed facts from guesses. |
| `heartbeat.focus_activity_retain` | `integer` | `10` | minimum=5, maximum=40 | Hidden / Restart | — |
| `heartbeat.identity_changes_in_prompt` | `boolean` | `true` | — | Editable / Restart | Persona-change prompt When replying, remind the model which persona layers you changed. |
| `heartbeat.impulse_arbiter_enabled` | `boolean` | `true` | — | Editable / Restart | Idle-impulse arbitration Choose idle behavior based on current state; when off, restore the original order. |
| `heartbeat.impulse_jitter` | `number` | `0.08` | minimum=0, maximum=0.25 | Editable / Restart | Impulse score jitter Add slight random jitter to close candidate scores. Depends on `heartbeat.impulse_arbiter_enabled`. |
| `heartbeat.impulse_min_score` | `number` | `0.35` | minimum=0, maximum=1 | Editable / Restart | Minimum idle-action score Remain quiet if no candidate reaches this score. Depends on `heartbeat.impulse_arbiter_enabled`. |
| `heartbeat.impulse_repeat_penalty` | `number` | `0.25` | minimum=0, maximum=1 | Editable / Restart | Repeated-action penalty Temporarily lower scores for actions of the same kind completed recently. Depends on `heartbeat.impulse_arbiter_enabled`. |
| `heartbeat.inbox_attention_enabled` | `boolean` | `true` | — | Editable / Restart | Autonomous inbox browsing and special-interest adjustment Allow autonomous inbox browsing and let Planner adjust special interests; important incoming messages can still wake it when disabled. |
| `heartbeat.inbox_idle_before_reading_seconds` | `number` | `300.0` | minimum=0, maximum=3600 | Editable / Restart | Group-chat idle wait before browsing (seconds) Required idle time before inbox patrol. Zero removes the idle delay. Unified wake-up still honors an explicit lobby wait. |
| `heartbeat.inbox_read_limit` | `integer` | `15` | minimum=1, maximum=200 | Editable / Restart | Latest unread messages handled per visit After a batch is accepted, older ordinary unread messages are marked read and remain accessible in the inbox. Excess owner messages can still receive later attention. Independent of page size and working memory. |
| `heartbeat.inbox_residence_seconds` | `number` | `300.0` | minimum=0, maximum=3600 | Editable / Restart | Session residence duration (seconds) How long to remain in the current session after replying to receive more messages; set to zero to disable, otherwise use 30–3600 seconds. |
| `heartbeat.inbox_stale_message_seconds` | `number` | `1800.0` | minimum=0.0, maximum=86400.0 | Editable / Restart | Stale-message interval (seconds) Unread priority messages and preempted batches older than this are no longer treated as new messages that automatically trigger replies; set to 0 to disable age-based expiry. |
| `heartbeat.incomplete_reply_grace_minutes` | `integer` | `10` | minimum=1, maximum=1440 | Editable / Restart | Grace period for checking old drafts (minutes) After startup, check unsettled drafts older than the grace period; verify recorded content and receipts only, without automatically resending. |
| `heartbeat.inner_monologue_enabled` | `boolean` | `true` | — | Hidden / Restart | — |
| `heartbeat.inner_monologue_max_age_seconds` | `integer` | `7200` | minimum=300, maximum=86400 | Hidden / Restart | — |
| `heartbeat.lobby_idle_wakeup_minutes` | `integer` | `15` | minimum=0, maximum=180 | Editable / Restart | Natural lobby-check interval (minutes) Check the lobby after idle time. At zero, only fresh unread messages trigger a routine check. The same unread messages do not trigger another check. |
| `heartbeat.low_message_limit` | `integer` | `5` | minimum=1 | Editable / Restart | Conversation history in low-energy tier Number of recent messages available as context at low energy. |
| `heartbeat.max_reply_messages` | `integer` | `4` | minimum=1 | Editable / Restart | Maximum reply segments Maximum number of messages into which one reply may be split. |
| `heartbeat.memos_enabled` | `boolean` | `true` | — | Editable / Restart | Memos Allow long-term manual notes for ongoing tasks; memos never expire by age. |
| `heartbeat.memos_max_items` | `integer` | `20` | minimum=1, maximum=100 | Editable / Live | Maximum memo items All sessions share this limit. At capacity, adding a memo replaces the least recently updated entry. Review the list before lowering the limit. Confirmation permanently deletes the listed memos. Above capacity, keep all entries and pause additions. Edits and deletions remain available. Depends on `heartbeat.memos_enabled`. |
| `heartbeat.mention_pull_enabled` | `boolean` | `true` | — | Editable / Restart | Show mentions and priority contacts from other conversations Affects cross-session hints during an active conversation. Priority queuing can still occur when off. Priority contacts do not gain owner permissions. |
| `heartbeat.message_debounce_mode` | `off / fast / natural / steady` | `"steady"` | — | Editable / Restart | Wait for consecutive incoming messages Wait profile for batching consecutive messages received close together in the same session: off means no wait; fast uses 1s quiet, 3s active, 1s same sender, 0.5s sender change; natural uses 2/5/2/0.5s; steady uses 4/7/4/2s. Shared rules for all three profiles: image-only batches start after at least 4s, emoji-only messages within a batch do not extend it, the whole batch is limited to 8s, and @mentions to 1s. Group and private chats share one profile. Takes effect after restart. Choices: `fast`: Fast; `natural`: Natural; `off`: Off; `steady`: Steady |
| `heartbeat.nightly_reflection_enabled` | `boolean` | `true` | — | Editable / Restart | Autonomous reflection Reflect on new experience during natural idle time, day or night. |
| `heartbeat.planner_context_max_tokens` | `integer` | `0` | minimum=0 | Editable / Restart | Planner context target (tokens) Zero uses the available models' windows, estimating 12,000 tokens for unknown routes. A positive integer sets the target manually. Recent originals and the summary can exceed this target within known input limits. Longer contexts can increase model usage. |
| `heartbeat.planner_deferred_tools_enabled` | `boolean` | `true` | — | Hidden / Restart | — |
| `heartbeat.planner_duplicate_call_limit` | `integer` | `2` | minimum=1, maximum=5 | Editable / Restart | Planner duplicate-call limit Maximum repetitions of the same tool with the same arguments, preventing unbounded queries. |
| `heartbeat.planner_input_limit_tokens` | `integer / null` | `null` | integer(exclusiveMinimum=0) | Hidden / Restart | — |
| `heartbeat.planner_max_calls_per_round` | `integer` | `4` | minimum=1, maximum=8 | Editable / Restart | Planner-tool limit per round Maximum tool calls allowed in one planning response. |
| `heartbeat.planner_max_lobby_hops` | `integer` | `3` | minimum=1, maximum=10 | Hidden / Restart | — |
| `heartbeat.planner_max_rounds` | `integer` | `8` | minimum=1, maximum=32 | Editable / Restart | Maximum planner-tool rounds Maximum tool-query rounds in one thinking round; stop querying when the limit is reached. |
| `heartbeat.planner_max_total_calls` | `integer` | `12` | minimum=1, maximum=64 | Editable / Restart | Total planner-tool limit per run Maximum total tool calls across all planning rounds in one thinking run. |
| `heartbeat.planner_message_steering` | `boolean` | `true` | — | Editable / Restart | New arrivals during planning Normal mode awaits the complete result. Streaming receives it incrementally. Only restart mode can interrupt planning on eligible arrivals. Restarts can add model calls and all modes allow silence. |
| `heartbeat.planner_steering_max_interrupts` | `integer` | `0` | minimum=0, maximum=20 | Editable / Restart | Maximum interrupt-and-restart count Applies only to streaming with restarts. At the limit, continue the current plan without guaranteeing a reply. |
| `heartbeat.planner_subagent_async_enabled` | `boolean` | `true` | — | Editable / Restart | Run in background and notify on completion Continue chatting while a delegated task runs. Its result wakes the Planner. When off, wait for completion. Depends on `heartbeat.planner_subagent_enabled`. |
| `heartbeat.planner_subagent_enabled` | `boolean` | `true` | — | Editable / Restart | Delegate research and synthesis Another model may use authorized tools independently and return conclusions. This can incur extra calls and costs. |
| `heartbeat.planner_subagent_max_concurrent_per_session` | `integer` | `3` | minimum=1, maximum=8 | Hidden / Restart | — |
| `heartbeat.planner_subagent_max_rounds` | `integer` | `6` | minimum=1, maximum=16 | Hidden / Restart | — |
| `heartbeat.planner_subagent_max_total_calls` | `integer` | `10` | minimum=1, maximum=32 | Hidden / Restart | — |
| `heartbeat.planner_subagent_organ` | `string` | `""` | — | Editable / Restart | Model organ for delegated tasks Optional organ for subagent multi-turn tool calls; leave blank to reuse the `planner` organ. Takes effect after restart. |
| `heartbeat.planner_subagent_result_max_chars` | `integer` | `1200` | minimum=200, maximum=4000 | Hidden / Restart | — |
| `heartbeat.planner_subagent_timeout_seconds` | `integer` | `45` | minimum=5, maximum=300 | Hidden / Restart | — |
| `heartbeat.planner_tool_budget_seconds` | `number` | `20.0` | minimum=0, maximum=180 | Editable / Restart | Planner-tool execution budget (seconds) Counts tool execution only. Zero disables this timer. The overall thinking limit still applies. |
| `heartbeat.planning_enabled` | `boolean` | `true` | — | Hidden / Restart | — |
| `heartbeat.priority_handoff_enabled` | `boolean` | `true` | — | Editable / Restart | Switch to priority conversations after sending After the current reply is sent, handle high-priority messages in other sessions first, then return to the original session. When disabled, queue in normal session order. |
| `heartbeat.priority_preempt_background` | `boolean` | `true` | — | Editable / Restart | High-priority messages preempt background thinking Mentions or priority messages may cancel background thinking without cutting off a segmented reply in progress. |
| `heartbeat.qq_emoji_candidate_limit` | `integer` | `50` | minimum=1, maximum=200 | Editable / Restart | Emoji Candidate Limit Limit applied after vector-ranking the full candidate set; range 1–200. |
| `heartbeat.qq_emoji_collection_enabled` | `boolean` | `false` | — | Editable / Restart | Emoji Collection Collect and identify incoming QQ stickers. Manual registration enables sending. |
| `heartbeat.qq_emoji_cooldown_seconds` | `number` | `180.0` | minimum=0, maximum=86400 | Editable / Restart | Same-Image Weight Recovery (Seconds) After a successful send, vector selection gradually restores the weight of the same image across chats. A sole suitable image can still win. Range 0–86400 seconds. Zero removes only the timed penalty. Recent-use diversity and separate follow-up and duel intervals still apply. |
| `heartbeat.qq_emoji_duel_cooldown_seconds` | `number` | `180.0` | minimum=0, maximum=86400 | Editable / Restart | Automatic Emoji-Duel Cooldown (Seconds) Starts after the most recent successful follow-up emoji or automatic emoji duel in the same session; failures do not reset it. Range 0–86400; default 180; 0 imposes no duel cooldown. |
| `heartbeat.qq_emoji_duel_enabled` | `boolean` | `true` | — | Editable / Restart | Random Emoji Duels Randomly respond with a registered sticker after different members send images. Requires sticker selection. |
| `heartbeat.qq_emoji_duel_probability` | `number` | `0.4` | minimum=0, maximum=1 | Editable / Restart | Random Emoji-Duel Probability Range 0–1; 0 disables random duels and does not affect explicitly planned group-chat actions. |
| `heartbeat.qq_emoji_duel_threshold` | `integer` | `2` | minimum=2, maximum=20 | Editable / Restart | Group Size for Random Emoji Duels At least this many distinct group members must post images in succession before attempting a duel. |
| `heartbeat.qq_emoji_duel_window_seconds` | `number` | `120.0` | maximum=3600, exclusiveMinimum=0 | Editable / Restart | Consecutive Group-Image Window (Seconds) Only consider consecutive images posted within this time window. |
| `heartbeat.qq_emoji_followup_cooldown_seconds` | `number` | `60.0` | minimum=0, maximum=86400 | Editable / Restart | Main-Reply Emoji Cooldown (Seconds) Starts after the most recent successful follow-up emoji or automatic emoji duel in the same session; failures do not reset it. Range 0–86400; default 60; 0 imposes no follow-up cooldown. |
| `heartbeat.qq_emoji_followup_enabled` | `boolean` | `true` | — | Editable / Restart | Send Emoji After the Main Reply After the full main reply is delivered, an emoji not yet selected by the plan may be sent. If none was planned, match one to the reply's tone; send nothing if no suitable emoji is found. |
| `heartbeat.qq_emoji_followup_quiet_seconds` | `number` | `4.0` | minimum=0, maximum=120 | Editable / Restart | Quiet Period Before Follow-Up (Seconds) After the main reply is fully delivered, wait at least this long before selecting an emoji; a new message in the same session cancels the attempt. |
| `heartbeat.qq_emoji_followup_round_window_seconds` | `number` | `90.0` | maximum=120, exclusiveMinimum=0 | Editable / Restart | Random Follow-Up Round Deadline (Seconds) Start timing when delivery of this round begins; use the earlier of this deadline and the emoji follow-up deadline. |
| `heartbeat.qq_emoji_followup_seconds` | `number` | `15.0` | maximum=120, exclusiveMinimum=0 | Editable / Restart | Emoji Follow-Up Deadline (Seconds) Maximum time to wait before sending a follow-up emoji. Do not send it after the deadline. |
| `heartbeat.qq_emoji_followup_threshold` | `number` | `0.3` | minimum=0, maximum=1 | Editable / Restart | Follow-Up Emoji Match Threshold Minimum match score for follow-up emoji tags after the main reply is delivered; range 0–1. Does not affect emojis explicitly selected by Planner. |
| `heartbeat.qq_emoji_had_emoji_window_seconds` | `number` | `15.0` | minimum=0, maximum=120 | Editable / Restart | Recent Emoji Window (Seconds) If an image emoji was sent or a native emoji was used within this period before the round began, do not send a random follow-up emoji. |
| `heartbeat.qq_emoji_image_similarity_enabled` | `boolean` | `true` | — | Editable / Restart | Image-Similarity Emoji Selection Use image vectors only for emoji duels or similar-image selection; do not match text against image vectors. |
| `heartbeat.qq_emoji_inbound_match_enabled` | `boolean` | `true` | — | Editable / Restart | Match Incoming Emojis Against the Library Reuse known meanings for identical QQ stickers. Similarity requires registration. With one image space, automatic indexing builds image vectors in the background even when outgoing selection is off. Disabling incoming matching keeps the original recognition flow. |
| `heartbeat.qq_emoji_inbound_match_margin` | `number` | `0.03` | minimum=0.0, maximum=0.2 | Editable / Restart | Incoming-Emoji Match Lead Margin A match requires the top result to exceed the second result by at least this margin; range 0–0.20, to avoid ambiguous similar candidates. |
| `heartbeat.qq_emoji_inbound_match_threshold` | `number` | `0.9` | minimum=0.5, maximum=0.99 | Editable / Restart | Incoming-Emoji Match Threshold A match requires the highest cosine similarity to reach this value; range 0.50–0.99. Higher values are more conservative. |
| `heartbeat.qq_emoji_maintenance_enabled` | `boolean` | `true` | — | Editable / Restart | Periodic Emoji Review Periodically check candidate availability. While idle, process up to 30 stickers every three hours to fill missing emotion tags, content tags or scene descriptions. This consumes vision model quota and never registers stickers for sending. |
| `heartbeat.qq_emoji_play_enabled` | `boolean` | `true` | — | Editable / Restart | Planned Emoji Duels and Repetition One confirmed planned play per group per two minutes. Non-text play requires sticker selection. Faces also require native QQ actions. |
| `heartbeat.qq_emoji_registration_limit` | `integer` | `500` | minimum=1 | Editable / Restart | Emoji Registration Limit Limits new active registrations; does not automatically revoke existing registrations. |
| `heartbeat.qq_emoji_replacement_suggestion_enabled` | `boolean` | `false` | — | Editable / Restart | Emoji Replacement Suggestions Disabled by default. Only when manually requested, the emoji organ may suggest an existing registration, which may incur charges; the catalog is not changed automatically. |
| `heartbeat.qq_emoji_review_auto_register` | `boolean` | `true` | — | Editable / Restart | Register Automatically After Review Register automatically when review passes and the original, description, and capacity are available; if capacity is full, clearly show that registration is pending. |
| `heartbeat.qq_emoji_selection_enabled` | `boolean` | `true` | — | Editable / Restart | Reply Emoji Selection Select registered stickers. Disabling also prevents follow-ups, duels, planned face repeats and image echoes. Collection and random reactions remain independent. |
| `heartbeat.qq_emoji_semantic_refresh_seconds` | `number` | `300.0` | exclusiveMinimum=0 | Hidden / Restart | Emoji Semantic-Cache Refresh Interval (Seconds) Accepted in existing TOML files for compatibility. This interval has no runtime effect. |
| `heartbeat.qq_emoji_semantic_threshold` | `number` | `0.3` | minimum=0, maximum=1 | Editable / Restart | Minimum Emoji Semantic Similarity Minimum similarity between an emoji and the current context required for semantic selection. |
| `heartbeat.qq_emoji_visual_enabled` | `boolean` | `true` | — | Editable / Restart | Visual Emoji Selection Vector matching runs first. If it selects no emoji, enable this option to let the vision model inspect candidate images or disable it to select by text. |
| `heartbeat.qq_reaction_allowed_ids` | `array<string>` | `["76", "307", "285", "66", "147", "424", "49", "38", "277", "265", "63", "212", "5", "9", "350", "175", "344", "187", "144", "311", "59", "46", "37", "13", "124", "20", "293", "182", "264", "271", "356", "357", "319", "355", "99", "360", "12", "28", "30", "118", "320", "333", "60", "74", "75", "22", "25", "462", "106"]` | maxItems=100, items(pattern=^(?:0\|[1-9][0-9]{0,9})$) | Editable / Restart | Native-Emoji Reaction Allowlist Enter QQ native-emoji numeric IDs separated by commas or spaces; leave empty to disable random reactions. |
| `heartbeat.qq_reaction_cooldown_seconds` | `number` | `180.0` | minimum=0, maximum=86400 | Editable / Restart | Reaction Cooldown (Seconds) Independent of random follow-up emojis and duels; starts only after a successful random native-emoji reaction in the same session. |
| `heartbeat.qq_reaction_enabled` | `boolean` | `true` | — | Editable / Restart | Random Native-Emoji Reactions Requires native QQ actions and a nonempty face list. React to other group members without a text reply. |
| `heartbeat.qq_reaction_keyword_probability` | `number` | `0.1` | minimum=0, maximum=1 | Editable / Restart | Keyword-Message Reaction Probability Range 0–1; applies to group messages containing obvious emotion keywords. |
| `heartbeat.qq_reaction_min_text_length` | `integer` | `2` | minimum=1, maximum=500 | Editable / Restart | Minimum Text Length for a Reaction Do not react to text shorter than this length. |
| `heartbeat.qq_reaction_probability` | `number` | `0.04` | minimum=0, maximum=1 | Editable / Restart | Ordinary-Message Reaction Probability Range 0–1; applies to group messages without obvious emotion keywords. |
| `heartbeat.qq_repeat_text_enabled` | `boolean` | `true` | — | Editable / Restart | Repeat plain text from group members Requires planned play. Short lines repeated by different members can be echoed without sticker selection. The native QQ +1 action is independent. |
| `heartbeat.quote_auto_enabled` | `boolean` | `true` | — | Editable / Restart | Automatically quote a more distant reply target Affects `auto` only; explicit Planner `always`/`never` takes precedence. Channels without quote support and non-text actions do not quote. |
| `heartbeat.quote_distance_threshold` | `integer` | `8` | minimum=1, maximum=100 | Editable / Restart | Automatic-quote message distance Quote when this number of ordinary messages in the same session have followed the target; range 1–100, default 8. |
| `heartbeat.quote_max_age_seconds` | `number` | `120.0` | minimum=0, maximum=86400 | Editable / Restart | Automatic-quote age threshold (seconds) In QQ groups, quote a message after this many seconds. Range 0–86400, default 120. Set to 0 to disable only the time condition. Private QQ chats ignore message age. |
| `heartbeat.quote_once_per_message` | `boolean` | `true` | — | Editable / Restart | Quote each original only once Use QQ delivery receipts to track originals that were quoted successfully. |
| `heartbeat.recent_message_limit` | `integer` | `20` | minimum=1 | Editable / Restart | Regular conversation history length Number of recent conversation messages available as context for regular replies. |
| `heartbeat.reflection_cooldown_hours` | `number` | `4.0` | minimum=0.25, maximum=168 | Editable / Restart | Reflection cooldown (hours) Minimum elapsed time between calls, including restarts and budget day changes. Depends on `heartbeat.nightly_reflection_enabled`. |
| `heartbeat.reflection_daily_limit` | `integer` | `3` | minimum=1, maximum=24 | Editable / Restart | Daily reflection limit Limit reflection calls per budget day. The day starts at 04:00 by default. Depends on `heartbeat.nightly_reflection_enabled`. |
| `heartbeat.reflection_lookback_hours` | `integer` | `24` | minimum=1, maximum=168 | Editable / Restart | Reflection lookback (hours) Only consider unused experience from this recent interval. Depends on `heartbeat.nightly_reflection_enabled`. |
| `heartbeat.remember_action_outcomes` | `boolean` | `true` | — | Editable / Restart | Remember action outcomes Keep Qzone actions, agenda changes, exploration outcomes and responses to proactive contact in short-term memory. This can increase background compaction. Turning it off preserves existing records and recent activity. Takes effect after restart. |
| `heartbeat.reply_review_escalate_at` | `integer` | `2` | minimum=1, maximum=5 | Editable / Restart | Veto count for a brief reply or stopping prompt No escalation occurs if this exceeds the reconsideration limit. |
| `heartbeat.reply_review_max_vetoes` | `integer` | `3` | minimum=1, maximum=8 | Editable / Restart | Maximum reconsiderations A veto may invoke planning and reply models again, increasing cost and latency. Silence remains possible. |
| `heartbeat.reply_review_window_seconds` | `integer` | `60` | minimum=30, maximum=1800 | Editable / Restart | Reply review window (seconds) Starts at the first returned reply. No retries after expiry. The overall thinking deadline starts earlier. |
| `heartbeat.roleplay_mode` | `boolean` | `false` | — | Hidden / Restart | — |
| `heartbeat.saving_message_limit` | `integer` | `10` | minimum=1 | Editable / Restart | Conversation history in conserve tier Number of recent messages available as context when conserving energy. |
| `heartbeat.session_notes_cooldown_seconds` | `integer` | `600` | minimum=0, maximum=86400 | Hidden / Restart | — |
| `heartbeat.session_notes_enabled` | `boolean` | `true` | — | Hidden / Restart | — |
| `heartbeat.session_notes_judge_guard_enabled` | `boolean` | `true` | — | Hidden / Restart | — |
| `heartbeat.session_notes_max_item_chars` | `integer` | `80` | minimum=20, maximum=200 | Hidden / Restart | — |
| `heartbeat.session_notes_max_items` | `integer` | `5` | minimum=1, maximum=15 | Hidden / Restart | — |
| `heartbeat.session_notes_max_total_chars` | `integer` | `300` | minimum=50, maximum=1000 | Hidden / Restart | — |
| `heartbeat.short_reply_skip_split_max_chars` | `integer` | `0` | minimum=0, maximum=500 | Editable / Restart | Maximum short reply sent as one segment Send as one message when no longer than this after formatting markers are removed. Set to 0 to disable. Takes effect after restart. |
| `heartbeat.shutdown_grace_seconds` | `number` | `60.0` | minimum=0 | Editable / Restart | Shutdown grace limit (seconds) Maximum seconds allowed for running tasks to finish during shutdown. |
| `heartbeat.split_reply_enabled` | `boolean` | `true` | — | Editable / Restart | Segment replies Allow one reply to be delivered as multiple messages. |
| `heartbeat.stop_segments_on_failure` | `boolean` | `true` | — | Editable / Restart | Stop remaining segments after failure If text-segment delivery fails, stop unsent later segments in this round; do not automatically retry. |
| `heartbeat.thought_deadline_seconds` | `number` | `180.0` | — | Editable / Restart | Per-round thinking deadline (seconds) Start timing when thinking begins; on timeout, stop generation without sending a fake reply. Set to 0 to disable. Takes effect after restart. |
| `heartbeat.thoughts_decay_hours` | `number` | `48.0` | minimum=1, maximum=720 | Editable / Restart | Thought enthusiasm half-life (hours) Enthusiasm halves after this long without progress; thoughts below the threshold are dropped. Depends on `heartbeat.thoughts_enabled`. |
| `heartbeat.thoughts_enabled` | `boolean` | `true` | — | Editable / Restart | Thoughts Allow automatically recording and pursuing short-term thoughts from exploration findings, nightly reflection, and idle associations. |
| `heartbeat.thoughts_max_active` | `integer` | `8` | minimum=1, maximum=30 | Editable / Restart | Maximum active thoughts When over the limit, drop the least enthusiastic thought untouched for the longest time. Depends on `heartbeat.thoughts_enabled`. |
| `heartbeat.tick_interval_seconds` | `number` | `60.0` | minimum=1 | Editable / Restart | Heartbeat interval (seconds) How often, in seconds, the program checks for pending work. |
| `heartbeat.tool_micro_compact_enabled` | `boolean` | `true` | — | Hidden / Restart | — |
| `heartbeat.tool_micro_compact_keep_recent` | `integer` | `3` | minimum=1, maximum=8 | Hidden / Restart | — |
| `heartbeat.tool_micro_compact_min_steps` | `integer` | `5` | minimum=3, maximum=16 | Hidden / Restart | — |
| `heartbeat.tool_result_preview_chars` | `integer` | `1000` | minimum=300, maximum=4000 | Hidden / Restart | — |
| `heartbeat.typing_delay_enabled` | `boolean` | `true` | — | Editable / Restart | Typing delay for segmented replies Simulate the time needed to type subsequent segments. Takes effect after restart. |
| `heartbeat.typing_han_seconds` | `number` | `0.9` | minimum=0 | Editable / Restart | Typing time per Chinese character (seconds) Seconds added for each Chinese character when calculating typing time for later segments. Takes effect after restart. |
| `heartbeat.typing_hurry_on_new_message` | `boolean` | `true` | — | Editable / Restart | New messages hurry remaining segments Shorten the wait for remaining segments when a new message arrives in the same session. |
| `heartbeat.typing_hurry_seconds` | `number` | `0.5` | minimum=0, maximum=5 | Editable / Restart | Maximum per-segment delay after a nudge (seconds) Maximum wait per segment after a new incoming message. |
| `heartbeat.typing_jitter_max_seconds` | `number` | `1.7` | minimum=0 | Editable / Restart | Random-delay maximum (seconds) Maximum extra wait for each subsequent segment. Takes effect after restart. |
| `heartbeat.typing_jitter_min_seconds` | `number` | `0.3` | minimum=0 | Editable / Restart | Random-delay minimum (seconds) Minimum extra wait for each subsequent segment. Takes effect after restart. |
| `heartbeat.typing_other_seconds` | `number` | `0.38` | minimum=0 | Editable / Restart | Typing time per other character (seconds) Seconds added for each non-Chinese character when calculating typing time for later segments. Takes effect after restart. |
| `heartbeat.typing_speed_multiplier` | `number` | `2.0` | minimum=0.1, maximum=10 | Editable / Restart | Segment typing-speed multiplier Applies only when segmented typing delay is enabled. 1 keeps normal speed; 2 halves the duration. Takes effect after restart. |
| `heartbeat.unified_lobby_wakeup_enabled` | `boolean` | `true` | — | Editable / Restart | Unified lobby wake-up The lobby decides on routine browsing and outreach together. New findings, reflections or urgent topics may wake it early while respecting explicit waits. |
| `heartbeat.viewport_max_page_hops` | `integer` | `3` | minimum=1, maximum=10 | Hidden / Restart | — |
| `heartbeat.viewport_page_size` | `integer` | `25` | minimum=10, maximum=50 | Editable / Restart | Pseudo-CLI messages per page Number of conversation messages currently displayed on Planner and Replyer's screen. |
| `heartbeat.working_memory_capacity` | `integer` | `50` | minimum=2, maximum=300 | Editable / Restart | Short-term memory capacity in groups Each chat or action result uses one group. Every five new items viewed on a Qzone post share a group per visit. Idle work summarizes older experiences at capacity or half the Planner target, keeping originals. Default 50 groups. Takes effect after restart. |
| `heartbeat.working_memory_retain` | `integer` | `20` | minimum=1 | Editable / Restart | Recent experience groups to protect Protect every original in the newest groups. Planner gives them priority alongside the rolling summary. Must be below short-term capacity. Default 20. Takes effect after restart. |
| `heartbeat.working_memory_summary_max_chars` | `integer` | `1600` | minimum=400, maximum=4000 | Editable / Restart | Mid-term rolling summary character limit Roll older experiences into one mid-term summary with a target length of five eighths of this limit. Default 1600. Takes effect after restart. |

## attention_drift

Attention-drift intensity and anchor-policy settings.

Declared by [AttentionDriftConfig](../../aureus/common/config_speech.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `attention_drift.anchor_policy` | `strict / balanced / loose` | `"balanced"` | — | Editable / Restart | Return-to-Anchor Policy Controls how strongly the agent returns to its current task after a topic change. Choices: `balanced`: Balanced Return; `loose`: Loose Return; `strict`: Strict Return |
| `attention_drift.drift_level` | `subtle / active / scattered / wild` | `"scattered"` | — | Editable / Restart | Drift Level Controls the intensity of proactive replies and topic changes. Choices: `active`: Active Drift; `scattered`: Scattered Attention; `subtle`: Subtle Drift; `wild`: Strong Activation |
| `attention_drift.enabled` | `boolean` | `true` | — | Editable / Restart | Enable Attention Drift When extended periods of passive input occur, show more follow-up prompts and join more conversations proactively. |
| `attention_drift.reaction_style` | `reserved / natural / lively` | `"lively"` | — | Editable / Restart | Short-Reply Style Controls whether short replies use brief text, an emoji, or a colloquial opener. Choices: `lively`: Lively Short Replies; `natural`: Natural Short Replies; `reserved`: Reserved Short Replies |

## indexing

Background-indexing settings.

Declared by [IndexingConfig](../../aureus/common/config_memory.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `indexing.auto_build_enabled` | `boolean` | `true` | — | Editable / Restart | Build Indexes Automatically Build indexes in the background when a vector model is configured. When disabled, only indexes explicitly maintained by the application are built. |
| `indexing.batch_size` | `integer` | `32` | minimum=1, maximum=200 | Editable / Restart | Background Vector Index Batch Size Process 1–200 vector targets per background batch. Sticker tags and images use separate batches. Knowledge indexing also respects its own limit. |
| `indexing.interval_seconds` | `number` | `5.0` | minimum=0, maximum=3600 | Editable / Restart | Indexing Interval (Seconds) Wait 0–3600 seconds between productive batches, including across index kinds. Zero yields control before continuing. |

## vision

Vision-model settings.

Declared by [VisionConfig](../../aureus/common/config_memory.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `vision.background_description_limit` | `integer` | `8` | minimum=1, maximum=20 | Editable / Restart | Maximum Background Descriptions per Kind Maximum number of missing descriptions for each kind of ordinary image processed per batch. |
| `vision.background_descriptions` | `boolean` | `true` | — | Editable / Restart | Background Image Descriptions Provide descriptions of ordinary images missing from the current conversation's background when making a plan. |
| `vision.continue_recognition_on_switch` | `boolean` | `true` | — | Editable / Restart | 切换会话后继续识图 切换会话后，允许已接收的识图任务继续完成。关闭后会取消原会话的任务。仍需通过权限检查，串行调用时优先处理前台请求。 |
| `vision.enabled` | `boolean` | `true` | — | Editable / Restart | Allow Vision Models to View Images Only planner and reply models configured for image input receive images. This does not affect the monitor's access to image descriptions. |
| `vision.history_scan_limit` | `integer` | `20` | minimum=1, maximum=50 | Editable / Restart | Image-Selection History Scan Limit Planner and Replyer scan up to this many history records for ordinary images and stickers without a scene description. This does not change the text context. |
| `vision.image_compression_threshold_mb` | `number` | `1.5` | minimum=0, maximum=8 | Editable / Restart | Ordinary Image Compression Threshold (MB) Direct vision, background captions and image indexing attempt compression only for ordinary static images above this size. One MB is 1024 × 1024 bytes. Set zero to attempt compression on every ordinary static image. |
| `vision.image_max_side` | `integer` | `512` | minimum=256, maximum=2048 | Editable / Restart | Maximum Side After Compression (Pixels) Compress ordinary static images to this side limit without changing the aspect ratio or enlarging them. Use the original if compression does not reduce file size. Sticker thumbnails have a maximum long side of 256 pixels. Stored originals stay intact. |
| `vision.max_images_per_request` | `integer` | `3` | minimum=0, maximum=10 | Editable / Restart | Maximum Images per Request Each Planner or Replyer request shares this limit between ordinary images and stickers without a scene description. Zero disables image input. |
| `vision.similar_caption_hints` | `boolean` | `true` | — | Editable / Restart | 参考相似图片说明 相似图片的细节可能不同，说明只作未确认的提示。关闭后仍可识别原图、复用相同图片的说明和匹配表情包。 |
| `vision.text_image_wait_seconds` | `number` | `2.0` | minimum=0, maximum=5 | Editable / Restart | 纯文本识图等待上限（秒） 纯文本规划和回复每轮共用一次等待，只等已在识别的本轮图片。填零或串行调用时不等待，发送前仍会读取已有说明。 |

## body

Tunable bodily-signal parameters (`[body]` in `aureus.toml`; design in document 04 and D53).

Declared by [BodyConfig](../../aureus/common/config_body.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `body.boredom_action_cooldown_minutes` | `number` | `15.0` | minimum=5.0, maximum=720.0 | Editable / Restart | Boredom-action cooldown Minimum minutes between successful actions of the same kind. |
| `body.boredom_allow_at_night` | `boolean` | `false` | — | Editable / Restart | Allow boredom-driven action at night Allow boredom to initiate actions during the nighttime low point. |
| `body.boredom_enabled` | `boolean` | `true` | — | Editable / Restart | Global boredom Proactively find something to do or someone to talk to after being idle for too long. |
| `body.boredom_high_at` | `number` | `0.5` | minimum=0.2, maximum=0.95 | Editable / Restart | Boredom action threshold Evaluate possible actions when this fraction is reached. |
| `body.boredom_retry_cooldown_minutes` | `number` | `3.0` | minimum=1.0, maximum=180.0 | Editable / Restart | Boredom-action retry interval Minutes to wait before reevaluating an action that did not complete. |
| `body.boredom_time_constant_hours` | `number` | `0.35` | minimum=0.1, maximum=24.0 | Editable / Restart | Boredom growth time constant Fewer hours means boredom rises faster while idle. |
| `body.emotion_expression_coupling_enabled` | `boolean` | `true` | — | Editable / Restart | Emotion affects expression Use mood, hormones, and session flow to regulate reply speed, emoji, and segmentation. |
| `body.energy_enabled` | `boolean` | `true` | — | Editable / Restart | Energy regulation With a monthly limit, restrict optional calls using a daily allocation. Disabling regulation leaves the monthly limit in effect. |
| `body.fatigue_batch_seconds` | `number` | `20.0` | minimum=0 | Editable / Restart | Fatigue batching wait (seconds) How many seconds to wait during fatigue before replying to received messages as a batch. |
| `body.fatigue_batch_user_override` | `boolean` | `true` | — | Editable / Restart | Bound-user messages bypass fatigue batching Incoming messages from the bound user may start a reply immediately. |
| `body.fatigue_decay_half_life_minutes` | `number` | `8.0` | maximum=1440, exclusiveMinimum=0 | Editable / Restart | Fatigue recovery half-life (minutes) Chat load halves after this interval. Range greater than 0 to 1440 minutes; default 8. |
| `body.fatigue_enabled` | `boolean` | `true` | — | Editable / Restart | Fatigue regulation Calculate fatigue from recently delivered chat replies; each round adds 3 points. |
| `body.fatigue_free_calls` | `integer` | `4` | minimum=0, maximum=1000 | Editable / Restart | Fatigue-free points Subtract this many points from decayed load. Range 0–1000; default 4. |
| `body.fatigue_full_calls` | `integer` | `12` | minimum=1 | Editable / Restart | Points for maximum fatigue Fatigue reaches 100% when remaining load after free points reaches this value. |
| `body.fatigue_high_at` | `number` | `0.65` | maximum=1, exclusiveMinimum=0 | Editable / Restart | High-fatigue threshold Fatigue level considered high. |
| `body.fatigue_window_minutes` | `integer` | `30` | minimum=1 | Editable / Restart | Fatigue lookback window (minutes) How many recent minutes of chat replies to consider when calculating fatigue. |
| `body.flow_enabled` | `boolean` | `true` | — | Editable / Restart | Session flow Calculate session enthusiasm from recent continuous interaction. |
| `body.flow_half_life_minutes` | `number` | `12.0` | maximum=1440, exclusiveMinimum=0 | Editable / Restart | Flow half-life (minutes) Time for enthusiasm to halve after interaction stops. |
| `body.flow_high_at` | `number` | `0.6` | maximum=1, exclusiveMinimum=0 | Editable / Restart | High-flow threshold Enthusiasm is considered high at this fraction. |
| `body.low_below` | `number` | `0.2` | maximum=1, exclusiveMinimum=0 | Editable / Restart | Low-energy threshold Enter low-energy tier when remaining energy falls below this fraction. |
| `body.night_end_hour` | `integer` | `7` | minimum=0, maximum=23 | Editable / Restart | Night period end Hour at which nighttime schedule ends each day. |
| `body.night_start_hour` | `integer` | `1` | minimum=0, maximum=23 | Editable / Restart | Night period start Hour at which nighttime schedule begins each day. |
| `body.night_tick_interval_seconds` | `number` | `300.0` | minimum=1 | Editable / Restart | Nighttime heartbeat interval (seconds) Use the longer of this and the normal interval at night. New messages can still wake Aureus. |
| `body.overdraft_below` | `number` | `0.05` | minimum=0, maximum=1 | Editable / Restart | Overdraw-protection threshold Enable overdraw protection when remaining energy falls below this fraction. |
| `body.sample_enabled` | `boolean` | `true` | — | Editable / Restart | Body sampling Whether to record bodily state periodically. |
| `body.sample_interval_seconds` | `number` | `60.0` | minimum=1 | Editable / Restart | Sampling interval (seconds) Seconds between bodily-state samples. |
| `body.sample_retention_days` | `integer` | `30` | minimum=1 | Editable / Restart | Sample retention (days) How many days to retain historical bodily-state readings. |
| `body.saving_below` | `number` | `0.5` | maximum=1, exclusiveMinimum=0 | Editable / Restart | Conserve-tier threshold Enter conserve tier when remaining energy falls below this fraction. |
| `body.sleep_enabled` | `boolean` | `true` | — | Editable / Restart | Sleep rhythm Slow night checks independently of budget resets. Start after the end hour to span midnight. |
| `body.state_in_prompt_enabled` | `boolean` | `true` | — | Editable / Restart | Bodily-state context Whether to provide the model with current bodily state before replying. |
| `body.stress_enabled` | `boolean` | `true` | — | Editable / Restart | Stress regulation Whether to calculate stress from call failures. |
| `body.stress_high_at` | `number` | `0.6` | maximum=1, exclusiveMinimum=0 | Editable / Restart | High-stress threshold Stress level considered high. |
| `body.stress_lowers_tier` | `boolean` | `true` | — | Editable / Restart | Lower tier under high stress Whether to lower the reply tier when stress is high. |
| `body.stress_window_calls` | `integer` | `20` | minimum=1 | Editable / Restart | Stress lookback calls How many recent calls to consider when calculating stress. |
| `body.user_reserve_fraction` | `number` | `0.15` | minimum=0, exclusiveMaximum=1 | Editable / Restart | User-reserved fraction Keep this fraction of the daily allocation for user replies by limiting optional calls. Unlimited monthly usage has no fixed reserve. |

## time

Definitions of a ‘day’ and a ‘month’ (`[time]` in `aureus.toml`; item 4 of D53).

Declared by [TimeConfig](../../aureus/common/config_operation.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `time.day_start_hour` | `integer` | `4` | minimum=0, maximum=23 | Editable / Restart | Day Start Hour Reset daily limits at this local hour and monthly limits at that hour on the first day of the month, independently of sleep. |
| `time.timezone` | `string / null` | `null` | string(minLength=1) | Editable / Restart | Time Zone Fixed UTC offsets for night hours and budgets ignore daylight saving time. A null value follows the Aureus host. Existing IANA names retain regional rules. |

## snapshots

Snapshot retention rules (D46).

Declared by [SnapshotsConfig](../../aureus/common/config_operation.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `snapshots.max_total_megabytes` | `integer` | `1024` | minimum=1 | Editable / Restart | Maximum Snapshot Storage (MB) Maximum total storage space used by all snapshots. |

## background

Background read-model refresh settings (`[background]` in `aureus.toml`; D283).

Declared by [BackgroundConfig](../../aureus/common/config_operation.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `background.enabled` | `boolean` | `true` | — | Hidden / Restart | — |
| `background.interval_minutes` | `integer` | `15` | minimum=1 | Hidden / Restart | — |

## web

Web-server settings.

Declared by [WebConfig](../../aureus/common/config_platform.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `web.allow_remote` | `boolean` | `false` | — | Read-only / Restart | Allow Remote Connections Whether other devices on the same network may access the Web interface. This setting can only be changed in the local configuration file. |
| `web.enabled` | `boolean` | `true` | — | Read-only / Restart | Enable Web Interface Whether to enable the Web interface. This setting can only be changed in the local configuration file. |
| `web.inbound_queue_limit` | `integer` | `500` | minimum=0, maximum=5000 | Editable / Restart | Web Direct-Message Queue Limit Shared Web queue (10–5000). A full queue rejects messages. Zero removes the limit. QQ and terminal messages are unaffected. Takes effect after restart. |
| `web.incremental_updates_enabled` | `boolean` | `true` | — | Editable / Restart | Incremental Web Updates Use event-triggered refreshes to keep pages up to date while avoiding repeated full-list reads. |
| `web.login_lockout_seconds` | `integer` | `30` | minimum=1 | Editable / Restart | Login Lockout Duration (Seconds) How long to wait before another login attempt is allowed. |
| `web.login_max_failures` | `integer` | `7` | minimum=1 | Editable / Restart | Maximum Login Failures Count failures per source IP. A successful login clears that source’s record. |
| `web.login_window_seconds` | `integer` | `300` | minimum=1 | Editable / Restart | Failure Counting Window (Seconds) Window length for counting failed login attempts. |
| `web.loop_stall_log_seconds` | `number` | `0.5` | minimum=0, maximum=10 | Editable / Restart | Event-Loop Stall Logging Threshold Log a traceback if the Web or heartbeat event loop stalls longer than this threshold. Choose 0.1–10 seconds or 0 to disable logging. Takes effect after restart. |
| `web.overview_snapshot_cache_enabled` | `boolean` | `false` | — | Hidden / Restart | — |
| `web.port` | `integer` | `28976` | minimum=1024, maximum=65535 | Read-only / Restart | Web Port Port used to serve the Web interface. This setting can only be changed in the local configuration file. |
| `web.qq_avatars_enabled` | `boolean` | `true` | — | Editable / Restart | Platform-Session QQ Avatars Read standard-session QQ avatars through the backend only; when disabled, show default avatars. |
| `web.session_days` | `integer` | `7` | minimum=1 | Editable / Restart | Login Session Lifetime (Days) Number of inactive days before the next visit requires login. |
| `web.theme_pack` | `string` | `"builtin-warm-paper"` | pattern=^[a-z0-9][a-z0-9-]{0,63}$ | Hidden / Restart | — |

## qq

QQ channel settings.

Declared by [QQConfig](../../aureus/common/config_platform.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `qq.account_id` | `string` | `""` | pattern=^(?:[1-9][0-9]{0,19})?$ | Read-only / Restart | QQ Bot Account ID Ensure the account logged in to the gateway matches this QQ number. This setting can only be changed in the local configuration file. |
| `qq.action_timeout_seconds` | `number` | `10.0` | maximum=120, exclusiveMinimum=0 | Read-only / Restart | QQ Action Timeout (Seconds) Maximum wait for a response from the QQ gateway after an action request. This setting can only be changed in the local configuration file. |
| `qq.allowed_group_id` | `string / null` | `null` | string(pattern=^[1-9][0-9]{0,19}$) | Read-only / Restart | Allowed QQ Group ID (Optional) Omit to leave group and private chats unrestricted by this setting. When set, allow only the specified group, temporary chats from that group and ordinary private chats with the owner. Account and test group restrictions still apply. This setting can only be changed in the local configuration file. |
| `qq.avatar_cache_hours` | `integer` | `24` | minimum=1, maximum=8760 | Hidden / Restart | — |
| `qq.avatar_negative_seconds` | `integer` | `300` | minimum=1, maximum=86400 | Hidden / Restart | — |
| `qq.chat_actions_enabled` | `boolean` | `true` | — | Editable / Restart | QQ Native Chat Actions Allow faces, reactions, pokes, recall, assets, image resend, +1, profile likes and opening private chats. Moderation requires an explicit per-group grant and a live role. Disabling retains grants. |
| `qq.enabled` | `boolean` | `false` | — | Read-only / Restart | Enable QQ Channel Whether to receive and send QQ messages while the application is running. This setting can only be changed in the local configuration file. |
| `qq.endpoint` | `string` | `""` | — | Read-only / Restart | QQ Gateway Address WebSocket address of the QQ gateway to connect to. This setting can only be changed in the local configuration file. |
| `qq.follow_recall_enabled` | `boolean` | `false` | — | Editable / Restart | Recall on Original-Message Recall Disabled by default. Recall only when the platform reports the source message was recalled; ignore attempts to recall the bot's own messages and direct replies to them. |
| `qq.inbound_event_backpressure_timeout_seconds` | `number` | `60.0` | exclusiveMinimum=0 | Hidden, read-only / Restart | — |
| `qq.inbound_event_queue_limit` | `integer` | `2000` | minimum=1 | Hidden, read-only / Restart | — |
| `qq.inbox_media_enabled` | `boolean` | `true` | — | Hidden / Restart | — |
| `qq.inbox_media_max_bytes` | `integer` | `8388608` | minimum=1, maximum=8388608 | Hidden / Restart | — |
| `qq.inbox_media_total_megabytes` | `integer` | `1024` | minimum=1, maximum=1048576 | Hidden / Restart | — |
| `qq.media_retention_days` | `integer` | `30` | minimum=0, maximum=3650 | Hidden / Restart | — |
| `qq.poke_cooldown_seconds` | `number` | `60.0` | maximum=3600, exclusiveMinimum=0 | Editable / Restart | Poke Cooldown (Seconds) Minimum interval between poke responses from the same sender in the same session, to avoid repeated poking. |
| `qq.poke_response_enabled` | `boolean` | `true` | — | Editable / Restart | Respond to Pokes When a platform notification indicates that the bot was poked, decide whether to respond. |
| `qq.profile_like_enabled` | `boolean` | `true` | — | Hidden / Restart | — |
| `qq.profile_like_max_per_target_per_day` | `integer` | `10` | minimum=1, maximum=20 | Hidden / Restart | — |
| `qq.profile_like_max_total_per_day` | `integer` | `50` | minimum=1, maximum=500 | Hidden / Restart | — |
| `qq.reconnect_seconds` | `number` | `5.0` | maximum=120, exclusiveMinimum=0 | Read-only / Restart | QQ Reconnect Wait (Seconds) Wait duration before reconnecting after the QQ gateway disconnects or connection fails. This setting can only be changed in the local configuration file. |
| `qq.token_key` | `string` | `""` | pattern=^(?:AUREUS_KEY_[A-Z0-9_]+)?$ | Hidden, read-only / Restart | — |

## qzone

QQ Qzone settings.

Declared by [QzoneConfig](../../aureus/common/config_platform.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `qzone.allowed_friend_account_ids` | `array<string>` | `[]` | items(pattern=^[1-9][0-9]{0,19}$) | Editable / Restart | Friends eligible for browsing and interaction An empty list allows all otherwise eligible friends for browsing, likes, comments and replies. It does not restrict the audience of new posts. |
| `qzone.bot_work_directory` | `string` | `""` | — | Editable / Restart | Bot Library Working Directory Directory for the Bot-generated image library. The Gallery field must point inside this directory; disabling the library disables image expansion. |
| `qzone.browse_cooldown_seconds` | `integer` | `0` | minimum=0, maximum=86400 | Editable / Restart | Browse Cooldown (Seconds) Minimum wait between visits. Zero allows immediate reentry. Paging is unrestricted. |
| `qzone.browse_enabled` | `boolean` | `true` | — | Editable / Restart | Allow Feed Browsing Allow viewing Qzone feeds. |
| `qzone.comment_cooldown_seconds` | `integer` | `1800` | minimum=60, maximum=86400 | Editable / Restart | Comment Cooldown (Seconds) Minimum wait between comments. |
| `qzone.comment_enabled` | `boolean` | `true` | — | Editable / Restart | Allow Autonomous Comments and Replies Comments and replies share a daily limit and cooldown. Neither requires individual approval. |
| `qzone.enabled` | `boolean` | `true` | — | Editable / Restart | Enable QQ Qzone Enable Qzone activity, subject to permissions and budget. |
| `qzone.like_enabled` | `boolean` | `true` | — | Editable / Restart | Allow Liking Feeds Allow liking Qzone feeds, subject to the daily limit. |
| `qzone.max_browses_per_day` | `integer` | `-1` | minimum=-1, maximum=48 | Editable / Restart | Maximum Daily Browses Counts visits, not pages. Use -1 for unlimited visits or 0 to disable browsing. |
| `qzone.max_comments_per_day` | `integer` | `5` | minimum=0, maximum=50 | Editable / Restart | Maximum Daily Comments Comments and replies share this limit. Zero disables both. |
| `qzone.max_likes_per_day` | `integer` | `15` | minimum=0, maximum=100 | Editable / Restart | Maximum Daily Likes Likes and unlikes share this limit. Zero disables both. |
| `qzone.max_posts_per_day` | `integer` | `1` | minimum=0, maximum=10 | Editable / Restart | Maximum Daily Posts Count confirmed posts only. Zero prevents posting while deletion remains available. |
| `qzone.post_cooldown_seconds` | `integer` | `21600` | minimum=600, maximum=604800 | Editable / Restart | Post Cooldown (Seconds) Minimum wait between posts. |
| `qzone.post_enabled` | `boolean` | `true` | — | Editable / Restart | Allow Autonomous Posts and Deletions Public posts and deletion of confirmed own posts share one permission. Deletion attempts are paced independently at 60 seconds and never consume or refund a post. The friend filter does not set the audience. |

## feedback

Feedback-statistics settings.

Declared by [FeedbackConfig](../../aureus/common/config_social.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `feedback.dialogue_feedback_enabled` | `boolean` | `true` | — | Hidden / Restart | — |
| `feedback.dialogue_feedback_window_seconds` | `integer` | `600` | minimum=60, maximum=3600 | Hidden / Restart | — |
| `feedback.enabled` | `boolean` | `true` | — | Editable / Restart | Record Action Outcomes for Confidence and Mood Turning this off stops recording and using outcomes for confidence and mood. It does not directly set the reply probability. |
| `feedback.min_samples` | `integer` | `10` | minimum=1 | Editable / Restart | Minimum Sample Count Only definite outcomes count. Below this threshold, estimates tend toward 0.5. |
| `feedback.window_size` | `integer` | `50` | minimum=1 | Editable / Restart | Feedback Sample Window Number of recent outcomes to consider for statistical evaluation. |

## judge

Planner assessment of incoming messages.

Declared by [JudgeConfig](../../aureus/common/config_social.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `judge.context_messages` | `integer` | `5` | minimum=0 | Editable / Restart | Judgment history limit Ask Planner to consider at most this many visible messages from the same session. Zero limits assessment to the incoming batch. |
| `judge.enabled` | `boolean` | `true` | — | Editable / Restart | Assess incoming emotion Eligible turns return a judgment with the Planner action in one model response. |
| `judge.state_context_enabled` | `boolean` | `true` | — | Editable / Restart | Consider existing self-state readings Allow Planner to use available self-state readings for judgment outside roleplay. |

## hormones

Hormone settings (`[hormones]` in `aureus.toml`; see D69 in `docs/10-decisions.md`).

Declared by [HormonesConfig](../../aureus/common/config_body.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `hormones.anger_enabled` | `boolean` | `true` | — | Editable / Restart | Anger Response Whether events may cause changes in anger. |
| `hormones.anger_half_life_seconds` | `number` | `600.0` | exclusiveMinimum=0 | Read-only / Restart | Anger Half-Life (Seconds) Seconds required for anger to halve without a new stimulus. Edit the local configuration file to adjust this setting. |
| `hormones.base_amount` | `number` | `0.5` | maximum=1, exclusiveMinimum=0 | Read-only / Restart | Base Increase Starting increase used when calculating one hormone response. Edit the local configuration file to adjust this setting. |
| `hormones.calm_below` | `number` | `0.2` | minimum=0, maximum=1 | Read-only / Restart | Anger Resolution Threshold Anger level below which a conflict is considered resolved. Edit the local configuration file to adjust this setting. |
| `hormones.cold_shoulder_at` | `number` | `0.8` | maximum=1, exclusiveMinimum=0 | Read-only / Restart | Withdrawal Threshold Anger level at which withdrawal begins. Edit the local configuration file to adjust this setting. |
| `hormones.enabled` | `boolean` | `true` | — | Editable / Restart | Hormone Regulation Disabling stops new hormone reactions. Earlier effects on mood continue to decay. |
| `hormones.hurt_enabled` | `boolean` | `true` | — | Editable / Restart | Hurt Response Whether events may cause changes in hurt. |
| `hormones.hurt_half_life_seconds` | `number` | `1800.0` | exclusiveMinimum=0 | Read-only / Restart | Hurt Half-Life (Seconds) Seconds required for hurt to halve without a new stimulus. Edit the local configuration file to adjust this setting. |
| `hormones.hurt_shorten_at` | `number` | `0.5` | maximum=1, exclusiveMinimum=0 | Read-only / Restart | Short-Reply Threshold for Hurt Hurt level at which replies become shorter. Edit the local configuration file to adjust this setting. |
| `hormones.joy_enabled` | `boolean` | `true` | — | Editable / Restart | Joy Response Whether events may cause changes in joy. |
| `hormones.joy_half_life_seconds` | `number` | `900.0` | exclusiveMinimum=0 | Read-only / Restart | Joy Half-Life (Seconds) Seconds required for joy to halve without a new stimulus. Edit the local configuration file to adjust this setting. |
| `hormones.max_retaliations` | `integer` | `3` | minimum=0 | Read-only / Restart | Maximum Retaliations Maximum number of retaliations allowed in one conflict. Edit the local configuration file to adjust this setting. |
| `hormones.max_single_rise` | `number` | `0.4` | maximum=1, exclusiveMinimum=0 | Read-only / Restart | Maximum Single Increase Maximum amount by which one event may raise a hormone value. Edit the local configuration file to adjust this setting. |
| `hormones.min_confidence` | `number` | `0.3` | minimum=0, maximum=1 | Read-only / Restart | Minimum Confidence Minimum confidence required to trigger a response. Edit the local configuration file to adjust this setting. |
| `hormones.repeat_decay` | `number` | `0.6` | maximum=1, exclusiveMinimum=0 | Read-only / Restart | Repeat-Stimulus Factor Factor by which later responses weaken when the same kind of stimulus repeats. Edit the local configuration file to adjust this setting. |
| `hormones.repeat_window_seconds` | `number` | `600.0` | exclusiveMinimum=0 | Read-only / Restart | Repeat-Counting Window (Seconds) Stimuli of the same kind within this many seconds count as repeats. Edit the local configuration file to adjust this setting. |
| `hormones.retaliate_at` | `number` | `0.5` | maximum=1, exclusiveMinimum=0 | Read-only / Restart | Retaliation Threshold Anger level at which retaliation is allowed. Edit the local configuration file to adjust this setting. |
| `hormones.surprise_at` | `number` | `0.5` | maximum=1, exclusiveMinimum=0 | Read-only / Restart | Immediate-Reply Threshold for Surprise Surprise level that triggers an immediate reply. Edit the local configuration file to adjust this setting. |
| `hormones.surprise_enabled` | `boolean` | `true` | — | Editable / Restart | Surprise Response Whether events may cause changes in surprise. |
| `hormones.surprise_gap` | `number` | `0.5` | maximum=1, exclusiveMinimum=0 | Read-only / Restart | Expectation-Deviation Threshold Difference between the actual and expected outcome required to count as surprising. Edit the local configuration file to adjust this setting. |
| `hormones.surprise_half_life_seconds` | `number` | `180.0` | exclusiveMinimum=0 | Read-only / Restart | Surprise Half-Life (Seconds) Seconds required for surprise to halve without a new stimulus. Edit the local configuration file to adjust this setting. |

## cortisol

Cortisol settings.

Declared by [CortisolConfig](../../aureus/common/config_body.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `cortisol.baseline_span` | `number` | `0.4` | minimum=0, maximum=1 | Read-only / Restart | Overnight Baseline Range The range of overnight baseline drift from its peak value. This value must be edited in the local configuration file. |
| `cortisol.defer_at` | `number` | `0.75` | maximum=1, exclusiveMinimum=0 | Read-only / Restart | Delay Threshold When this threshold is reached, delay optional actions using this factor. This value must be edited in the local configuration file. |
| `cortisol.enabled` | `boolean` | `false` | — | Read-only / Restart | Enable Cortisol Use local time and promise-failure feedback to delay optional actions. This setting can only be changed in the local configuration file. |
| `cortisol.failure_peak` | `number` | `0.55` | minimum=0, maximum=1 | Read-only / Restart | Failure-Induced Peak Amount added by a single failure event. This value must be edited in the local configuration file. |
| `cortisol.half_life_seconds` | `number` | `3960.0` | minimum=1, maximum=86400 | Read-only / Restart | Decay Half-Life (Seconds) Time for the value to halve after reaching its peak. This value must be edited in the local configuration file. |
| `cortisol.rise_seconds` | `number` | `600.0` | minimum=1, maximum=86400 | Read-only / Restart | Rise Time (Seconds) Time from a failure event until cortisol reaches its peak. This value must be edited in the local configuration file. |

## people

People settings (`[people]` in `aureus.toml`; affinity design is in D71 of `docs/10-decisions.md`).

Declared by [PeopleConfig](../../aureus/common/config_social.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `people.affinity_enabled` | `boolean` | `true` | — | Editable / Restart | Affinity regulation Whether to adjust affinity based on interactions. |
| `people.daily_fall_cap` | `number` | `8.0` | minimum=0 | Editable / Restart | Daily decrease cap Maximum amount affinity can decrease in one day. |
| `people.daily_rise_cap` | `number` | `5.0` | minimum=0 | Editable / Restart | Daily increase cap Maximum amount affinity can increase in one day. |
| `people.group_reflection_batch_size` | `integer` | `20` | minimum=5, maximum=100 | Hidden / Restart | — |
| `people.group_reflection_cooldown_seconds` | `integer` | `1800` | minimum=60, maximum=86400 | Hidden / Restart | — |
| `people.history_in_reply_enabled` | `boolean` | `true` | — | Editable / Restart | Use person records in replies Whether to include migrated person records relevant to the current conversation in regular replies; source remains viewable when disabled. |
| `people.history_in_reply_limit` | `integer` | `5` | minimum=1, maximum=20 | Editable / Restart | Person-history items in replies Maximum migrated records for this person in reply context; range 1–20. |
| `people.interaction_amount` | `number` | `0.5` | minimum=0 | Editable / Restart | Daily interaction increase How much affinity increases after interaction during the day. |
| `people.neglect_daily_decay` | `number` | `0.1` | minimum=0, maximum=0.5 | Hidden / Restart | — |
| `people.neglect_initiative_block_at` | `number` | `0.6` | minimum=0.1, maximum=1 | Hidden / Restart | — |
| `people.offense_amount` | `number` | `4.0` | minimum=0 | Editable / Restart | Offense decrease How much affinity decreases after an offense. |
| `people.praise_amount` | `number` | `3.0` | minimum=0 | Editable / Restart | Praise increase How much affinity increases after praise. |
| `people.profile_alias_maintenance_in_reply_enabled` | `boolean` | `true` | — | Editable / Restart | Use locally maintained person aliases in replies Whether to match people using locally maintained aliases when retrieving person records for replies. |
| `people.profile_content_maintenance_in_reply_enabled` | `boolean` | `true` | — | Editable / Restart | Use local profile edits in replies Disabling affects only use of locally edited profile text or evidence overrides in replies; the web UI still retains maintenance history. |
| `people.reconciliation_affinity_below` | `number` | `35.0` | minimum=1, maximum=80 | Hidden / Restart | — |
| `people.reconciliation_positive_streak` | `integer` | `3` | minimum=2, maximum=10 | Hidden / Restart | — |
| `people.rejection_amount` | `number` | `2.0` | minimum=0 | Editable / Restart | Rejection decrease How much affinity decreases after rejection. |
| `people.social_ledger_budget_chars` | `integer` | `350` | minimum=0, maximum=1200 | Hidden / Restart | — |
| `people.social_ledger_enabled` | `boolean` | `true` | — | Hidden / Restart | — |
| `people.stranger_affinity` | `number` | `30.0` | exclusiveMinimum=0, exclusiveMaximum=100 | Editable / Restart | Initial stranger affinity Affinity value used when first encountering a stranger. |
| `people.thread_default_ttl_days` | `integer` | `10` | minimum=1, maximum=30 | Hidden / Restart | — |
| `people.thread_max_open_per_person` | `integer` | `5` | minimum=1, maximum=15 | Hidden / Restart | — |
| `people.thread_max_ttl_days` | `integer` | `30` | minimum=1, maximum=30 | Hidden / Restart | — |
| `people.user_initial_affinity` | `number` | `80.0` | exclusiveMinimum=0, exclusiveMaximum=100 | Editable / Restart | Initial user affinity Affinity value used when the user's profile is first created. |

## empathy

Empathy settings (`[empathy]` in `aureus.toml`; see D72 in `docs/10-decisions.md`).

Declared by [EmpathyConfig](../../aureus/common/config_body.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `empathy.affinity_floor` | `number` | `0.2` | minimum=0, maximum=1 | Editable / Restart | Minimum affinity factor Minimum factor used when calculating empathy at very low affinity. |
| `empathy.base_amount` | `number` | `0.3` | maximum=1, exclusiveMinimum=0 | Editable / Restart | Base empathy amount Starting intensity used to calculate one empathy response. |
| `empathy.enabled` | `boolean` | `true` | — | Editable / Restart | Empathy Requires judgment, hormone responses and eligible incoming evidence. Direct reactions remain possible when empathy is off. |

## mood

Mood settings (`[mood]` in `aureus.toml`; see D73 in `docs/10-decisions.md`).

Declared by [MoodConfig](../../aureus/common/config_body.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `mood.cautious_below` | `number` | `-0.3` | minimum=-1, maximum=1 | Editable / Restart | Caution threshold Mood level below which cautious state begins. |
| `mood.enabled` | `boolean` | `true` | — | Editable / Restart | Mood Regulation Whether recent experiences affect mood. |
| `mood.failure_amount` | `number` | `0.1` | minimum=0 | Editable / Restart | Failure decrease How much one failure lowers mood. |
| `mood.half_life_seconds` | `number` | `21600.0` | exclusiveMinimum=0 | Read-only / Restart | Mood half-life (seconds) Seconds required for mood deviation from its usual level to halve. Edit the local configuration file to adjust this setting. |
| `mood.hormone_weight` | `number` | `0.5` | minimum=0 | Editable / Restart | Hormone influence weight How strongly hormone changes affect mood. |
| `mood.max_single_change` | `number` | `0.2` | maximum=1, exclusiveMinimum=0 | Editable / Restart | Maximum single change Maximum mood change caused by one event. |
| `mood.recover_above` | `number` | `-0.15` | minimum=-1, maximum=1 | Editable / Restart | Recovery threshold Mood must rise above this threshold to leave caution. Equality preserves the prior state. |
| `mood.stress_weight` | `number` | `0.3` | minimum=0, maximum=1 | Editable / Restart | Stress influence weight How strongly stress lowers mood. |
| `mood.success_amount` | `number` | `0.05` | minimum=0 | Editable / Restart | Success increase How much one success raises mood. |

## agenda

Agenda settings (`[agenda]` in `aureus.toml`; see D74 in `docs/10-decisions.md`).

Declared by [AgendaConfig](../../aureus/common/config_social.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `agenda.context_items` | `integer` | `5` | minimum=1 | Editable / Restart | Open items included in reply Maximum number of relevant open items to include in a reply. |
| `agenda.enabled` | `boolean` | `true` | — | Editable / Restart | Agenda Management Whether to record and follow up on commitments and to-dos. |
| `agenda.expire_grace_days` | `number` | `3.0` | minimum=0 | Editable / Restart | Overdue grace period (days) Number of days after the due date before an item is marked expired. |
| `agenda.max_due_days` | `integer` | `90` | minimum=1 | Editable / Restart | Farthest due date (days) Store later commitments with no due date. |
| `agenda.max_open_per_person` | `integer` | `20` | minimum=1 | Editable / Restart | Open-item limit per person Stop recording new commitments once this person has this many open items. |

## initiative

Proactive-contact settings (`[initiative]` in `aureus.toml`; see D76 and D338).

Declared by [InitiativeConfig](../../aureus/common/config_social.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `initiative.allow_friends` | `boolean` | `true` | — | Editable / Restart | Proactive DMs to Friends Allow contact with high-affinity friends who have enabled auto-reply. |
| `initiative.allow_groups` | `boolean` | `true` | — | Editable / Restart | Proactive Group-Chat Messages Allow the lobby to post in opted-in groups after silence and cooldown checks. |
| `initiative.answer_window_hours` | `number` | `6.0` | exclusiveMinimum=0 | Editable / Restart | Private Response Window (Hours) Count the first eligible private reply strictly before expiry from first confirmed delivery. Changes apply to new contacts after restart. |
| `initiative.enabled` | `boolean` | `false` | — | Editable / Restart | Proactive Contact Eligible owners remain reachable with both friends and groups off. Disabling proactive contact still allows browsing and replies. |
| `initiative.friend_min_affinity` | `number` | `55.0` | minimum=0.0, maximum=100.0 | Editable / Restart | Minimum Friend Affinity Affinity required for proactive DMs to friends. |
| `initiative.give_up_after` | `integer` | `3` | minimum=1 | Editable / Restart | Maximum Unanswered Contacts Stop trying after this many consecutive contacts receive no response. |
| `initiative.group_answer_window_hours` | `number` | `6.0` | exclusiveMinimum=0 | Editable / Restart | Group Response Window (Hours) Count the first eligible group message strictly before expiry from first confirmed delivery. Changes apply to new contacts after restart and leave the group cooldown intact. |
| `initiative.group_cooldown_hours` | `number` | `6.0` | minimum=0.5, maximum=72.0 | Editable / Restart | Group-Contact Interval (Hours) Minimum interval between proactive messages in the same group. |
| `initiative.group_silent_minutes` | `number` | `90.0` | minimum=5.0, maximum=1440.0 | Editable / Restart | Group Quiet Period (Minutes) Consider proactive posting only after a group has been quiet this long. |
| `initiative.max_interval_hours` | `number` | `48.0` | exclusiveMinimum=0 | Editable / Restart | Maximum Contact Interval (Hours) Maximum interval when adjusting contact frequency. |
| `initiative.max_per_day` | `integer` | `6` | minimum=1, maximum=50 | Editable / Restart | Daily Contact Limit Count each contact on its first confirmed delivery per budget day. Halve when cautious. |
| `initiative.min_interval_hours` | `number` | `1.0` | minimum=0.1, maximum=24.0 | Editable / Restart | Minimum Contact Interval (Hours) Minimum number of hours between proactive contacts. |
| `initiative.share_findings_independently` | `boolean` | `true` | — | Editable / Restart | Share Exploration Findings Proactively Allow unshared exploration findings to independently trigger proactive contact. |
| `initiative.share_reflection_independently` | `boolean` | `true` | — | Editable / Restart | Share Reflection Proactively Let recent unshared reflections trigger outreach under the usual contact limits. |
| `initiative.skip_cooldown_minutes` | `number` | `30.0` | minimum=5.0, maximum=360.0 | Editable / Restart | Reconsideration Interval (Minutes) Wait this long after Planner chooses not to speak before reconsidering the same target. |

## interests

Interest switches, capacity, and autonomous-change limits (D79).

Declared by [InterestsConfig](../../aureus/common/config_social.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `interests.enabled` | `boolean` | `false` | — | Editable / Restart | Interest management Enable interest management before exploration. Stop exploration before disabling this. |
| `interests.max_active` | `integer` | `10` | minimum=1, maximum=50 | Editable / Restart | Maximum active interests Number of active interests that may be retained at once. |
| `interests.max_changes_per_day` | `integer` | `3` | minimum=0 | Editable / Restart | Daily interest-change limit Maximum number of times interests may be adjusted autonomously per day. |

## exploration

Read-only lightweight exploration frequency, webpage limits, and summarizer organ (D79).

Declared by [ExplorationConfig](../../aureus/common/config_social.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `exploration.enabled` | `boolean` | `false` | — | Editable / Restart | Autonomous exploration Idle searches may send interest keywords, read external pages and incur summarizer costs. |
| `exploration.fetch_timeout_seconds` | `number` | `10.0` | maximum=60, exclusiveMinimum=0 | Editable / Restart | Webpage-read timeout (seconds) Maximum seconds to wait for one webpage read. |
| `exploration.max_page_bytes` | `integer` | `1048576` | minimum=1024, maximum=10485760 | Editable / Restart | Webpage size limit (bytes) Maximum bytes to receive when reading a webpage. |
| `exploration.max_page_chars` | `integer` | `6000` | minimum=200, maximum=20000 | Editable / Restart | Webpage character limit Maximum number of characters extracted from each webpage as source material. |
| `exploration.max_per_day` | `integer` | `3` | minimum=1 | Editable / Restart | Daily exploration limit Maximum explorations initiated per day. |
| `exploration.max_results` | `integer` | `5` | minimum=1, maximum=10 | Editable / Restart | Search-result limit Maximum number of search results to inspect in one exploration. |
| `exploration.min_interval_hours` | `number` | `4.0` | exclusiveMinimum=0 | Editable / Restart | Minimum exploration interval (hours) Minimum number of hours between explorations. |
| `exploration.search_endpoint` | `string` | `""` | — | Editable, default cannot be restored / Restart | Search service URL Enter the full SearXNG search URL, for example https://search.example.com/search. |
| `exploration.search_provider` | `none / searxng` | `"none"` | — | Editable / Restart | Search provider Search service used during exploration. Choices: `none`: No search service; `searxng`: SearXNG search |
| `exploration.share_within_days` | `number` | `3.0` | exclusiveMinimum=0 | Editable / Restart | Finding-sharing window (days) How recent an exploration finding must be to share in conversation, in days. |

## memory

Switches and limits for incremental memory indexing and keyword-based retrieval (D80).

Declared by [MemoryConfig](../../aureus/common/config_memory.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `memory.auto_correction_enabled` | `boolean` | `true` | — | Hidden / Restart | — |
| `memory.consolidation_attempt_limit` | `integer` | `2` | minimum=1, maximum=3 | Editable / Restart | 会话整理自动尝试上限 同一批原件每个阶段的自动尝试总次数，包含首次。失败后至少等待 1 分钟，达到上限后暂停。 Depends on `memory.consolidation_extract_enabled`. |
| `memory.consolidation_batch` | `integer` | `64` | minimum=1, maximum=500 | Editable / Restart | Memory-Consolidation Batch Size Maximum number of candidate records per background consolidation batch. After an hour without new messages, a shorter conversation batch is eligible for consolidation. Other sources require a full batch. |
| `memory.consolidation_enabled` | `boolean` | `true` | — | Editable / Restart | Background Memory Consolidation Consolidate pending memories when idle. Nighttime checks run normally. Daytime checks wait one hour after each successful batch, even across restarts. Disabling sleep uses the daytime rules. Turning off consolidation stops new batches and keeps existing valid facts and summaries eligible for recall. |
| `memory.consolidation_extract_enabled` | `boolean` | `true` | — | Editable / Restart | Extract Memory Insights During Consolidation Use the summarizer organ to extract facts or relationships during background consolidation. Turning off extraction keeps existing valid facts and summaries eligible for recall. |
| `memory.consolidation_half_life_days` | `number` | `30.0` | exclusiveMinimum=0 | Editable / Restart | Base Memory Half-Life (Days) For a memory not yet recalled, its time weight halves every this many days. Lower-weight memories rank lower during retrieval. |
| `memory.consolidation_min_interval_seconds` | `integer` | `60` | minimum=1, maximum=3600 | Editable / Restart | 白天整理最短间隔（秒） 白天或关闭睡眠节律时，从上一次成功整理开始计时。重启后继续计时，设为 3600 可恢复每小时一批。 Depends on `memory.consolidation_enabled`. |
| `memory.conversation_batch` | `integer` | `36` | minimum=1, maximum=500 | Editable / Restart | 会话整理批量条数 同一会话积累到此条数即可整理，最多取记忆整理批量条数。不足时，连续 1 小时没有新消息后也可整理。 Depends on `memory.consolidation_extract_enabled`. |
| `memory.conversation_episodes_enabled` | `boolean` | `true` | — | Editable / Restart | 整理会话事件 空闲时用总结模型将有关联的事实和摘要整理成带时间的会话事件，可能产生费用。关闭后保留已有事件，不影响亲历事件的记录。 Depends on `memory.consolidation_extract_enabled`. |
| `memory.enabled` | `boolean` | `true` | — | Editable / Restart | Memory Index Whether to maintain a searchable index for memories. |
| `memory.graph_recall_enabled` | `boolean` | `true` | — | Editable / Restart | Relationship-graph retrieval Allow people and relationship evidence from the graph to be retrieved as reply context. |
| `memory.heuristic_impression_enabled` | `boolean` | `true` | — | Hidden / Restart | — |
| `memory.heuristic_impression_min_interval_seconds` | `integer` | `30` | minimum=1, maximum=3600 | Editable / Restart | 聊天印象最短间隔（秒） 同一会话两次调用快速模型至少间隔多少秒，范围 1–3600。失败和超时也计入间隔。 Depends on `memory.heuristic_recall_enabled`. |
| `memory.heuristic_impression_min_new_messages` | `integer` | `3` | minimum=1, maximum=20 | Hidden / Restart | — |
| `memory.heuristic_impression_ttl_seconds` | `integer` | `120` | minimum=10, maximum=600 | Hidden / Restart | — |
| `memory.heuristic_impression_window` | `integer` | `20` | minimum=3, maximum=64 | Editable / Restart | 聊天印象消息数 生成搜索用的聊天印象时，最多参考同一会话最近多少条消息，范围 3–64。 Depends on `memory.heuristic_recall_enabled`. |
| `memory.heuristic_max_results` | `integer` | `5` | minimum=1, maximum=20 | Editable / Restart | Natural Retrieval Count Maximum combined number of memories and facts recalled automatically before each planning round (1–20). Brief profiles count separately. |
| `memory.heuristic_profile_chars` | `integer` | `120` | minimum=40, maximum=300 | Editable / Restart | Brief Profile Character Limit Maximum characters in each sender's brief profile; range 40–300. |
| `memory.heuristic_profile_max_results` | `integer` | `2` | minimum=0, maximum=5 | Editable / Restart | Brief Profile Count Maximum number of known senders' profiles provided before each planning round; range 0–5, with 0 disabling it. |
| `memory.heuristic_recall_enabled` | `boolean` | `true` | — | Editable / Restart | Automatic retrieval before planning Enable natural association and brief sender profiles. Explicit cues and tools still work when off. |
| `memory.heuristic_topic_enabled` | `boolean` | `true` | — | Editable / Restart | 日常话题联想 从普通来信提取话题，在本机查找有关记忆。关闭后仍可用明确的回忆提示和查询工具。 Depends on `memory.heuristic_recall_enabled`. |
| `memory.index_batch` | `integer` | `200` | minimum=1, maximum=5000 | Editable / Restart | Long-Term Memory Index Batch Size Maximum long-term memory records per incremental write. |
| `memory.knowledge_vector_backfill_batch` | `integer` | `32` | minimum=1, maximum=200 | Hidden / Restart | — |
| `memory.knowledge_vector_enabled` | `boolean` | `true` | — | Hidden / Restart | — |
| `memory.max_recall_chars` | `integer` | `4000` | minimum=100, maximum=20000 | Editable / Restart | Multi-Query Retrieval Character Limit Planner shares this character limit across multiple memory queries (100–20,000). Automatic recall has a separate limit of 900 characters or this setting, whichever is smaller. Both modes keep only complete entries that fit. |
| `memory.person_fact_writeback_enabled` | `boolean` | `true` | — | Editable / Restart | 回复后提取人物事实 确认回复送达后，在空闲时从实际回复对象的原话提取事实。需要开启后台整理和记忆要点提取，关闭后保留已有事实。 Depends on `memory.consolidation_extract_enabled`. |
| `memory.query_default_limit` | `integer` | `8` | minimum=1, maximum=20 | Editable / Restart | Default Query-Tool Result Count Default result count when Planner queries memory without specifying a count; range 1–20. |
| `memory.recall_enabled` | `boolean` | `true` | — | Editable / Restart | Memory retrieval for replies Allow reply-time long-term retrieval, including Planner tool requests. |
| `memory.recall_feedback_enabled` | `boolean` | `true` | — | Editable / Restart | Manual recall feedback Rate the memory basis for a delivered reply. Marking it useful raises its future ranking; marking it not useful lowers the ranking. |
| `memory.record_lived_episodes` | `boolean` | `true` | — | Editable / Restart | Record lived episodes in long-term memory Record new directed Qzone comments, confirmed interactions, completed commitments and exploration findings for later retrieval by topic or date. Turning it off preserves existing records and ordinary finding indexing. Takes effect after restart. Depends on `memory.enabled`. |
| `memory.reinforcement_enabled` | `boolean` | `true` | — | Editable / Restart | Long-Term Memory Decay and Reinforcement A long-term memory counts as recalled when it actually enters Planner's input, even if there is no reply this round. Recollection resets its timer and slows decay. |
| `memory.reinforcement_max_half_life_days` | `number` | `180.0` | minimum=30.0, maximum=730.0 | Editable / Restart | Maximum Half-Life After Reinforcement (Days) Each recollection adds half the base duration to the half-life, up to this configured number of days. Depends on `memory.reinforcement_enabled`. |
| `memory.replyer_automatic_facts_enabled` | `boolean` | `true` | — | Editable / Restart | 回复时参考自动召回的事实 允许回复器使用本轮已发给规划器、与回复对象和话题相关的完整事实。关闭后仍可使用主动查询的结果。 Depends on `memory.recall_enabled`. |
| `memory.rerank_enabled` | `boolean` | `true` | — | Hidden / Restart | — |
| `memory.rrf_graph_weight` | `number` | `0.15` | minimum=0, maximum=1 | Hidden / Restart | — |
| `memory.rrf_k` | `integer` | `60` | minimum=1, maximum=200 | Hidden / Restart | — |
| `memory.rrf_sparse_weight` | `number` | `0.4` | minimum=0, maximum=1 | Hidden / Restart | — |
| `memory.rrf_vector_weight` | `number` | `0.45` | minimum=0, maximum=1 | Hidden / Restart | — |
| `memory.semantic_deduplication_enabled` | `boolean` | `true` | — | Editable / Restart | 比较含义相近的事实 空闲时可使用总结模型和已配置的向量模型比较相近说法，可能产生费用。关闭后仍会核对来源、完全相同的事实和明确更正。 Depends on `memory.consolidation_extract_enabled`. |

## language

Recall, incremental learning, and expression-vector candidate limits for learned language (D89 and D119).

Declared by [LanguageConfig](../../aureus/common/config_memory.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `language.cleanup_batch_limit` | `integer` | `200` | minimum=1, maximum=1000 | Editable / Restart | Learning Cleanup Batch Limit Limit exact merges across expressions and jargon per run. The same limit applies separately to each category during rotating reviews. |
| `language.cleanup_enabled` | `boolean` | `true` | — | Editable / Restart | Periodic Learning-Entry Cleanup By default, merge only verified duplicates with identical wording and usage or meaning. Keep originals available for restoration. Report similar expressions, persona mismatches and unused entries for review. |
| `language.cleanup_interval_hours` | `integer` | `24` | minimum=1, maximum=168 | Editable / Restart | Learning Cleanup Interval (Hours) Wait this many hours before the next idle maintenance run. The interval survives restarts. Restored entries are protected for at least one day. |
| `language.curation_emoji_similarity` | `number` | `0.95` | minimum=0.8, maximum=0.99 | Hidden / Restart | — |
| `language.curation_enabled` | `boolean` | `true` | — | Hidden / Restart | — |
| `language.curation_expression_similarity` | `number` | `0.92` | minimum=0.7, maximum=0.99 | Hidden / Restart | — |
| `language.curation_jargon_recheck_days` | `integer` | `30` | minimum=7, maximum=365 | Hidden / Restart | — |
| `language.curation_jargon_window_days` | `integer` | `14` | minimum=1, maximum=90 | Hidden / Restart | — |
| `language.curation_mode` | `exact / report / apply` | `"exact"` | — | Editable / Restart | Learning Maintenance Mode Use exact to merge only exact duplicates automatically. Use report for suggestions without vocabulary changes. Use apply to allow similar-expression merges, persona filtering, jargon verification and emoji maintenance. Choices: `apply`: Apply extended maintenance; `exact`: Merge exact duplicates only; `report`: Suggest changes only |
| `language.curation_persona_mode` | `conservative / adapt` | `"conservative"` | — | Hidden / Restart | — |
| `language.expression_clusters_enabled` | `boolean` | `true` | — | Editable / Restart | Recall by Expression Cluster (表达方式簇) Group expressions by situation. Ordinary and vector recall each draw one eligible expression at random per relevant cluster. Turn off to select individual expressions. The signed-in console shows all usable groups independently of this setting. |
| `language.expression_quality_enabled` | `boolean` | `true` | — | Editable / Restart | Independent Expression Quality Check Enabled by default. The judge organ checks at most 10 extra expressions per batch, using the optional model budget. Unsuitable entries, failed checks, and budget-rejected entries are not stored; approved entries need no manual approval. |
| `language.expression_rerank_dedup_similarity` | `number` | `0.85` | minimum=0.5, maximum=1.0 | Hidden / Restart | — |
| `language.expression_rerank_enabled` | `boolean` | `true` | — | Hidden / Restart | — |
| `language.expression_rerank_min_score` | `number` | `0.25` | minimum=-10.0, maximum=10.0 | Editable / Restart | Minimum Reranking Relevance Score When selecting expressions directly from reranked results, candidates below this score are filtered. If none qualify, no expressions are injected. Adjust for the score range of the reranking model. |
| `language.expression_rerank_pool_size` | `integer` | `50` | minimum=10, maximum=100 | Hidden / Restart | — |
| `language.expression_rerank_top_k` | `integer` | `15` | minimum=5, maximum=30 | Hidden / Restart | — |
| `language.expression_selector_enabled` | `boolean` | `false` | — | Editable / Restart | Second-Stage Model Expression Selection After reranking, optionally call a fast model to select 0–5 expressions from the reranked candidates. Disabled by default to avoid extra model latency. If reranking is not configured, fall back to the fast model. |
| `language.expression_vector_candidates` | `integer` | `20` | minimum=1, maximum=50 | Editable / Restart | Expression Retrieval Candidates When reranking is disabled or unavailable, the expression-vector retrieval candidate limit (range 1–50; default 20). With reranking enabled, the reranker's coarse-retrieval limit is used instead (default 50). |
| `language.recall_enabled` | `boolean` | `true` | — | Editable / Restart | Use Learned Language as Reply Context Retrieve usable expressions and slang before replying. When a local embedding model is configured, expression vectors are used automatically; ordinary candidates are used when no vector results are available. |

## diary

Daily-diary organ, local writing time, and length-limit settings (D80).

Declared by [DiaryConfig](../../aureus/common/config_memory.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `diary.enabled` | `boolean` | `true` | — | Editable / Restart | Enable Diary Whether to write a diary from the day's experiences. |
| `diary.max_chars` | `integer` | `1500` | minimum=100, maximum=10000 | Editable / Restart | Maximum Diary Length Maximum characters retained in one diary entry. |
| `diary.max_input_chars` | `integer` | `6000` | minimum=1000, maximum=50000 | Editable / Restart | Maximum Input Characters Maximum number of experience characters referenced when writing a diary. |
| `diary.write_after_hour` | `integer` | `22` | minimum=0, maximum=23 | Editable / Restart | Earliest Daily Review Hour (Local Time) Diary and persona growth share this hour, even with the diary disabled. When enabled, a diary attempt must precede growth. |

## persona_growth

Slow persona-adjustment rules that may change behavior; disabled by default (D81).

Declared by [PersonaGrowthConfig](../../aureus/common/config_memory.py).

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `persona_growth.check_immutable_conflict` | `boolean` | `true` | — | Hidden / Restart | — |
| `persona_growth.enabled` | `boolean` | `false` | — | Editable / Restart | Enable Persona Growth Whether experience may adjust the persona layers that are allowed to grow. |
| `persona_growth.include_diary` | `boolean` | `false` | — | Hidden / Restart | — |
| `persona_growth.include_reflection` | `boolean` | `true` | — | Editable / Restart | Use Reflection as Persona Background Only live notes may supply background. Each edit needs independent evidence and review. |
| `persona_growth.include_whitelisted_friends` | `boolean` | `false` | — | Hidden / Restart | — |
| `persona_growth.layer_cooldown_days` | `integer` | `7` | minimum=1, maximum=365 | Editable / Restart | Per-Layer Cooldown (Days) Minimum number of days between adjustments to the same persona layer. |
| `persona_growth.max_chars_from_empty` | `integer` | `200` | minimum=20, maximum=1000 | Editable / Restart | Maximum Initial Text for Empty Layer Maximum characters allowed when first filling an empty persona layer. |
| `persona_growth.max_input_chars` | `integer` | `6000` | minimum=1000, maximum=50000 | Editable / Restart | Maximum Input Characters Maximum number of material characters considered before making a proposal. |
| `persona_growth.max_layer_chars` | `integer` | `1000` | minimum=100, maximum=5000 | Editable / Restart | Maximum Layer Length Maximum characters retained in one persona layer. |
| `persona_growth.min_similarity` | `number` | `0.7` | minimum=0.3, maximum=0.99 | Editable / Restart | Minimum Similarity to Existing Text Minimum similarity required between proposed content and existing content before accepting it. |
| `persona_growth.whitelisted_friend_min_affinity` | `number` | `70.0` | minimum=50.0, maximum=99.0 | Hidden / Restart | — |
| `persona_growth.whitelisted_friend_person_ids` | `array<integer>` | `[]` | — | Hidden / Restart | — |

## SpeechRule

A speech rule configured by the maintainer.

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `enabled` | `boolean` | `true` | — | Inherited from parent field | — |
| `text` | `string` | Required | minLength=1, maxLength=400 | Inherited from parent field | — |

## SpeechRuleGroup

A group of rules selectable globally or for a specific session.

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `casual` | `boolean` | `true` | — | Inherited from parent field | — |
| `name` | `string` | Required | minLength=1, maxLength=80 | Inherited from parent field | — |
| `rules` | `array<SpeechRule>` | `[]` | maxItems=20 | Inherited from parent field | — |

## StyleRule

A zero-token outbound text replacement rule.

| Key | Type | Default | Constraints | Web / Effect | Description |
|---|---|---|---|---|---|
| `enabled` | `boolean` | `true` | — | Inherited from parent field | — |
| `name` | `string` | Required | minLength=1, maxLength=80 | Inherited from parent field | — |
| `pattern` | `string` | Required | minLength=1, maxLength=500 | Inherited from parent field | — |
| `replacement` | `string` | Required | maxLength=500 | Inherited from parent field | — |
