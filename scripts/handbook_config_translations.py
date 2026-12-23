"""English handbook-only translations for runtime configuration metadata."""

TRANSLATIONS: dict[str, str] = {
    "top.config_version.title": "Configuration Version",
    "top.config_version.hint": (
        "Marks the configuration format version that the program should use to read this file."
    ),
    "top.config_version.readonly_reason": (
        "The program maintains the configuration format; the web interface only displays the "
        "current version."
    ),
    "top.log_level.title": "Log Level",
    "top.log_level.hint": "Controls how much detail is recorded in logs.",
    "top.log_level.choice.DEBUG": "Debug",
    "top.log_level.choice.INFO": "Info",
    "top.log_level.choice.WARNING": "Warning",
    "top.log_level.choice.ERROR": "Error",
    "style_guard.enabled.title": "Clean up outgoing style",
    "style_guard.enabled.hint": (
        "Controls replacements, casual formatting and service-phrase removal "
        "independently of model error detection."
    ),
    "style_guard.strip_markdown_in_casual_chat.title": "Simplify Casual-Chat Formatting",
    "style_guard.strip_markdown_in_casual_chat.hint": (
        "Remove headings, bold text, and list markers from casual chat."
    ),
    "style_guard.clean_ai_tropes.title": "Remove Formulaic Openers and Closers",
    "style_guard.clean_ai_tropes.hint": (
        "Remove excessive customer-service phrasing from casual conversation."
    ),
    "style_guard.intercept_model_errors.title": "Intercept upstream policy errors",
    "style_guard.intercept_model_errors.hint": (
        "Detect configured errors independently of cleanup for replies, outreach and "
        "Qzone. Count detected model errors as failed calls and check again before "
        "delivery."
    ),
    "section.style_guard": "Local style-guard settings applied before replies are sent.",
    "section.body": (
        "Tunable bodily-signal parameters (`[body]` in `aureus.toml`; design in "
        "document 04 and D53)."
    ),
    "section.time": (
        "Definitions of a ‘day’ and a ‘month’ (`[time]` in `aureus.toml`; item 4 of D53)."
    ),
    "section.snapshots": "Snapshot retention rules (D46).",
    "section.background": (
        "Background read-model refresh settings (`[background]` in `aureus.toml`; D283)."
    ),
    "section.interests": "Interest switches, capacity, and autonomous-change limits (D79).",
    "section.exploration": (
        "Read-only lightweight exploration frequency, webpage limits, and summarizer organ (D79)."
    ),
    "heartbeat.inbox_read_limit.title": "Latest unread messages handled per visit",
    "heartbeat.inbox_read_limit.hint": (
        "After a batch is accepted, older ordinary unread messages are marked read "
        "and remain accessible in the inbox. Excess owner messages can still receive "
        "later attention. Independent of page size and working memory."
    ),
    "heartbeat.mention_pull_enabled.title": (
        "Show mentions and priority contacts from other conversations"
    ),
    "heartbeat.mention_pull_enabled.hint": (
        "Affects cross-session hints during an active conversation. Priority queuing "
        "can still occur when off. Priority contacts do not gain owner permissions."
    ),
    "heartbeat.message_debounce_mode.title": "Wait for consecutive incoming messages",
    "heartbeat.planner_message_steering.title": "New arrivals during planning",
    "heartbeat.planner_message_steering.hint": (
        "Normal mode awaits the complete result. Streaming receives it "
        "incrementally. Only restart mode can interrupt planning on eligible "
        "arrivals. Restarts can add model calls and all modes allow silence."
    ),
    "heartbeat.planner_steering_max_interrupts.hint": (
        "Applies only to streaming with restarts. At the limit, continue the current "
        "plan without guaranteeing a reply."
    ),
    "heartbeat.planner_subagent_async_enabled.title": (
        "Run in background and notify on completion"
    ),
    "heartbeat.planner_subagent_async_enabled.hint": (
        "Continue chatting while a delegated task runs. Its result wakes the "
        "Planner. When off, wait for completion."
    ),
    "heartbeat.planner_subagent_enabled.title": "Delegate research and synthesis",
    "heartbeat.planner_subagent_enabled.hint": (
        "Another model may use authorized tools independently and return "
        "conclusions. This can incur extra calls and costs."
    ),
    "heartbeat.planner_subagent_organ.title": "Model organ for delegated tasks",
    "heartbeat.planner_tool_budget_seconds.hint": (
        "Counts tool execution only. Zero disables this timer. The overall thinking "
        "limit still applies."
    ),
    "heartbeat.priority_handoff_enabled.title": ("Switch to priority conversations after sending"),
    "heartbeat.priority_preempt_background.hint": (
        "Mentions or priority messages may cancel background thinking without "
        "cutting off a segmented reply in progress."
    ),
    "heartbeat.chat_meme_lookup_enabled.hint": (
        "Allow chat tools to check local entries and the enabled downloaded catalog offline. "
        "The QQ owner command also requires the plugin catalog to be enabled."
    ),
    "heartbeat.qq_repeat_text_enabled.title": "Repeat plain text from group members",
    "heartbeat.qq_repeat_text_enabled.hint": (
        "Requires planned play. Short lines repeated by different members can be "
        "echoed without sticker selection. The native QQ +1 action is independent."
    ),
    "heartbeat.reply_review_escalate_at.title": ("Veto count for a brief reply or stopping prompt"),
    "heartbeat.reply_review_escalate_at.hint": (
        "No escalation occurs if this exceeds the reconsideration limit."
    ),
    "heartbeat.reply_review_max_vetoes.title": "Maximum reconsiderations",
    "heartbeat.reply_review_max_vetoes.hint": (
        "A veto may invoke planning and reply models again, increasing cost and "
        "latency. Silence remains possible."
    ),
    "heartbeat.reply_review_window_seconds.title": "Reply review window (seconds)",
    "heartbeat.reply_review_window_seconds.hint": (
        "Starts at the first returned reply. No retries after expiry. The overall "
        "thinking deadline starts earlier."
    ),
    "heartbeat.qq_emoji_collection_enabled.title": "Emoji Collection",
    "heartbeat.qq_emoji_collection_enabled.hint": (
        "Collect and identify incoming QQ stickers. Manual registration enables sending."
    ),
    "heartbeat.qq_emoji_selection_enabled.title": "Reply Emoji Selection",
    "heartbeat.qq_emoji_selection_enabled.hint": (
        "Select registered stickers. Disabling also prevents follow-ups, duels, "
        "planned face repeats and image echoes. Collection and random reactions "
        "remain independent."
    ),
    "heartbeat.qq_emoji_followup_enabled.title": "Send Emoji After the Main Reply",
    "heartbeat.qq_emoji_followup_enabled.hint": (
        "After the full main reply is delivered, an emoji not yet selected by the plan may be "
        "sent. If none was planned, match one to the reply's tone; send nothing if no "
        "suitable emoji is found."
    ),
    "heartbeat.qq_emoji_followup_seconds.title": "Emoji Follow-Up Deadline (Seconds)",
    "heartbeat.qq_emoji_followup_seconds.hint": (
        "Maximum time to wait before sending a follow-up emoji. Do not send it after the deadline."
    ),
    "heartbeat.qq_emoji_followup_threshold.title": "Follow-Up Emoji Match Threshold",
    "heartbeat.qq_emoji_followup_threshold.hint": (
        "Minimum match score for follow-up emoji tags after the main reply is delivered; range "
        "0–1. Does not affect emojis explicitly selected by Planner."
    ),
    "heartbeat.qq_emoji_followup_quiet_seconds.title": "Quiet Period Before Follow-Up (Seconds)",
    "heartbeat.qq_emoji_followup_quiet_seconds.hint": (
        "After the main reply is fully delivered, wait at least this long before selecting an "
        "emoji; a new message in the same session cancels the attempt."
    ),
    "heartbeat.qq_emoji_followup_round_window_seconds.title": (
        "Random Follow-Up Round Deadline (Seconds)"
    ),
    "heartbeat.qq_emoji_followup_round_window_seconds.hint": (
        "Start timing when delivery of this round begins; use the earlier of this deadline and "
        "the emoji follow-up deadline."
    ),
    "heartbeat.qq_emoji_followup_cooldown_seconds.title": "Main-Reply Emoji Cooldown (Seconds)",
    "heartbeat.qq_emoji_followup_cooldown_seconds.hint": (
        "Starts after the most recent successful follow-up emoji or automatic emoji duel in the "
        "same session; failures do not reset it. Range 0–86400; default 60; 0 imposes no "
        "follow-up cooldown."
    ),
    "heartbeat.qq_emoji_duel_cooldown_seconds.title": "Automatic Emoji-Duel Cooldown (Seconds)",
    "heartbeat.qq_emoji_duel_cooldown_seconds.hint": (
        "Starts after the most recent successful follow-up emoji or automatic emoji duel in the "
        "same session; failures do not reset it. Range 0–86400; default 180; 0 imposes "
        "no duel cooldown."
    ),
    "heartbeat.qq_emoji_had_emoji_window_seconds.title": "Recent Emoji Window (Seconds)",
    "heartbeat.qq_emoji_had_emoji_window_seconds.hint": (
        "If an image emoji was sent or a native emoji was used within this period before the "
        "round began, do not send a random follow-up emoji."
    ),
    "heartbeat.qq_emoji_play_enabled.title": "Planned Emoji Duels and Repetition",
    "heartbeat.qq_emoji_play_enabled.hint": (
        "One confirmed planned play per group per two minutes. Non-text play "
        "requires sticker selection. Faces also require native QQ actions."
    ),
    "heartbeat.qq_emoji_duel_enabled.title": "Random Emoji Duels",
    "heartbeat.qq_emoji_duel_enabled.hint": (
        "Randomly respond with a registered sticker after different members send "
        "images. Requires sticker selection."
    ),
    "heartbeat.qq_emoji_duel_threshold.title": "Group Size for Random Emoji Duels",
    "heartbeat.qq_emoji_duel_threshold.hint": (
        "At least this many distinct group members must post images in succession before "
        "attempting a duel."
    ),
    "heartbeat.qq_emoji_duel_probability.title": "Random Emoji-Duel Probability",
    "heartbeat.qq_emoji_duel_probability.hint": (
        "Range 0–1; 0 disables random duels and does not affect explicitly planned "
        "group-chat actions."
    ),
    "heartbeat.qq_emoji_duel_window_seconds.title": "Consecutive Group-Image Window (Seconds)",
    "heartbeat.qq_emoji_duel_window_seconds.hint": (
        "Only consider consecutive images posted within this time window."
    ),
    "heartbeat.qq_reaction_enabled.title": "Random Native-Emoji Reactions",
    "heartbeat.qq_reaction_enabled.hint": (
        "Requires native QQ actions and a nonempty face list. React to other group "
        "members without a text reply."
    ),
    "heartbeat.qq_reaction_probability.title": "Ordinary-Message Reaction Probability",
    "heartbeat.qq_reaction_probability.hint": (
        "Range 0–1; applies to group messages without obvious emotion keywords."
    ),
    "heartbeat.qq_reaction_keyword_probability.title": "Keyword-Message Reaction Probability",
    "heartbeat.qq_reaction_keyword_probability.hint": (
        "Range 0–1; applies to group messages containing obvious emotion keywords."
    ),
    "heartbeat.qq_reaction_cooldown_seconds.title": "Reaction Cooldown (Seconds)",
    "heartbeat.qq_reaction_cooldown_seconds.hint": (
        "Independent of random follow-up emojis and duels; starts only after a successful random "
        "native-emoji reaction in the same session."
    ),
    "heartbeat.qq_reaction_min_text_length.title": "Minimum Text Length for a Reaction",
    "heartbeat.qq_reaction_min_text_length.hint": "Do not react to text shorter than this length.",
    "heartbeat.qq_reaction_allowed_ids.title": "Native-Emoji Reaction Allowlist",
    "heartbeat.qq_reaction_allowed_ids.hint": (
        "Enter QQ native-emoji numeric IDs separated by commas or spaces; leave empty to disable "
        "random reactions."
    ),
    "heartbeat.qq_emoji_maintenance_enabled.title": "Periodic Emoji Review",
    "heartbeat.qq_emoji_maintenance_enabled.hint": (
        "Periodically check candidate availability. While idle, process up to 30 stickers "
        "every three hours to fill missing emotion tags, content tags or scene descriptions. "
        "This consumes vision model quota and never registers stickers for sending."
    ),
    "heartbeat.qq_emoji_registration_limit.title": "Emoji Registration Limit",
    "heartbeat.qq_emoji_registration_limit.hint": (
        "Limits new active registrations; does not automatically revoke existing registrations."
    ),
    "heartbeat.qq_emoji_review_auto_register.title": "Register Automatically After Review",
    "heartbeat.qq_emoji_review_auto_register.hint": (
        "Register automatically when review passes and the original, description, and capacity "
        "are available; if capacity is full, clearly show that registration is pending."
    ),
    "heartbeat.qq_emoji_candidate_limit.title": "Emoji Candidate Limit",
    "heartbeat.qq_emoji_candidate_limit.hint": (
        "Limit applied after vector-ranking the full candidate set; range 1–200."
    ),
    "heartbeat.qq_emoji_image_similarity_enabled.title": "Image-Similarity Emoji Selection",
    "heartbeat.qq_emoji_image_similarity_enabled.hint": (
        "Use image vectors only for emoji duels or similar-image selection; do not match text "
        "against image vectors."
    ),
    "heartbeat.qq_emoji_inbound_match_enabled.title": "Match Incoming Emojis Against the Library",
    "heartbeat.qq_emoji_inbound_match_enabled.hint": (
        "Reuse known meanings for identical QQ stickers. Similarity requires registration. "
        "With one image space, automatic indexing builds image vectors in the background "
        "even when outgoing selection is off. Disabling incoming matching keeps the "
        "original recognition flow."
    ),
    "heartbeat.qq_emoji_inbound_match_threshold.title": "Incoming-Emoji Match Threshold",
    "heartbeat.qq_emoji_inbound_match_threshold.hint": (
        "A match requires the highest cosine similarity to reach this value; range 0.50–0.99. "
        "Higher values are more conservative."
    ),
    "heartbeat.qq_emoji_inbound_match_margin.title": "Incoming-Emoji Match Lead Margin",
    "heartbeat.qq_emoji_inbound_match_margin.hint": (
        "A match requires the top result to exceed the second result by at least this margin; "
        "range 0–0.20, to avoid ambiguous similar candidates."
    ),
    "heartbeat.qq_emoji_cooldown_seconds.title": "Same-Image Weight Recovery (Seconds)",
    "heartbeat.qq_emoji_cooldown_seconds.hint": (
        "After a successful send, vector selection gradually restores the weight of the "
        "same image across chats. A sole suitable image can still win. Range 0–86400 seconds. "
        "Zero removes only the timed penalty. Recent-use diversity and separate follow-up "
        "and duel intervals still apply."
    ),
    "heartbeat.qq_emoji_replacement_suggestion_enabled.title": "Emoji Replacement Suggestions",
    "heartbeat.qq_emoji_replacement_suggestion_enabled.hint": (
        "Disabled by default. Only when manually requested, the emoji organ may suggest an "
        "existing registration, which may incur charges; the catalog is not changed automatically."
    ),
    "heartbeat.qq_emoji_visual_enabled.title": "Visual Emoji Selection",
    "heartbeat.qq_emoji_visual_enabled.hint": (
        "Vector matching runs first. If it selects no emoji, enable this option to let the "
        "vision model inspect candidate images or disable it to select by text."
    ),
    "heartbeat.qq_emoji_semantic_refresh_seconds.title": (
        "Emoji Semantic-Cache Refresh Interval (Seconds)"
    ),
    "heartbeat.qq_emoji_semantic_refresh_seconds.hint": (
        "Accepted in existing TOML files for compatibility. This interval has no runtime effect."
    ),
    "heartbeat.qq_emoji_semantic_threshold.title": "Minimum Emoji Semantic Similarity",
    "heartbeat.qq_emoji_semantic_threshold.hint": (
        "Minimum similarity between an emoji and the current context required for "
        "semantic selection."
    ),
    "style_guard.max_replace_per_rule.title": "Maximum Replacements per Rule",
    "style_guard.max_replace_per_rule.hint": (
        "Limit how many times each rule can replace text in one reply."
    ),
    "style_guard.rules.title": "Style Replacement Rules",
    "style_guard.rules.hint": (
        "Apply enabled regular expressions in order, protecting code and links."
    ),
    "style_guard.policy_error_patterns.title": "Policy-Error Detection Patterns",
    "style_guard.policy_error_patterns.hint": (
        "Each regular expression is checked separately. An empty list matches nothing."
    ),
    "attention_drift.drift_level.choice.subtle": "Subtle Drift",
    "attention_drift.drift_level.choice.scattered": "Scattered Attention",
    "attention_drift.drift_level.choice.active": "Active Drift",
    "attention_drift.drift_level.choice.wild": "Strong Activation",
    "attention_drift.anchor_policy.choice.strict": "Strict Return",
    "attention_drift.anchor_policy.choice.balanced": "Balanced Return",
    "attention_drift.anchor_policy.choice.loose": "Loose Return",
    "attention_drift.reaction_style.choice.reserved": "Reserved Short Replies",
    "attention_drift.reaction_style.choice.natural": "Natural Short Replies",
    "attention_drift.reaction_style.choice.lively": "Lively Short Replies",
    "section.chinese_typo": "Offline Chinese typo experiment settings; disabled by default.",
    "chinese_typo.enabled.title": "Enable Chinese Typos",
    "chinese_typo.enabled.hint": (
        "QQ text may contain typos. Follow-up, quote, recall or leaving the typo "
        "depend on eligible weights. Zero eligible weight leaves the typo unchanged."
    ),
    "chinese_typo.error_rate.title": "Character Replacement Probability",
    "chinese_typo.error_rate.hint": (
        "Probability that each character tries to be replaced with a homophone when whole-word "
        "replacement does not trigger or match (still filtered by character-frequency weights). "
        "Only after single-character replacement triggers can Tone Error Probability mix in "
        "other-tone candidates."
    ),
    "chinese_typo.min_freq.title": "Minimum Character Frequency",
    "chinese_typo.min_freq.hint": (
        "Filter replacement candidates by normalized Chinese character frequency from the jieba "
        "dictionary (0–1000); higher values select more common candidates."
    ),
    "chinese_typo.tone_error_rate.title": "Tone Error Probability",
    "chinese_typo.tone_error_rate.hint": (
        "Probability of selecting a candidate with the wrong tone during replacement."
    ),
    "chinese_typo.word_replace_rate.title": "Whole-Word Replacement Probability",
    "chinese_typo.word_replace_rate.hint": (
        "Probability of replacing an entire word with a commonly confused word."
    ),
    "chinese_typo.correction_max_cjk.title": "Maximum Correction Length",
    "chinese_typo.correction_max_cjk.hint": (
        "Limit Chinese characters in the correction fragment; original segment total length "
        "is capped separately by Maximum Original Length for Correction."
    ),
    "chinese_typo.correction_max_text_chars.title": "Maximum Original Length for Correction",
    "chinese_typo.correction_max_text_chars.hint": (
        "When a reply segment exceeds this total character count, typos may still be introduced "
        "but follow-up, quote, and recall corrections are skipped. Set to 0 to disable."
    ),
    "chinese_typo.blacklist.title": "Protected Chinese characters",
    "chinese_typo.blacklist.hint": (
        "Each character in a multi-character entry is protected separately."
    ),
    "chinese_typo.weight_direct.title": "Direct Correction Weight",
    "chinese_typo.weight_direct.hint": "Relative probability of choosing direct correction.",
    "chinese_typo.weight_quote.title": "Quoted-Message Correction Weight",
    "chinese_typo.weight_quote.hint": (
        "Relative probability of correcting by quoting the original message."
    ),
    "chinese_typo.weight_recall.title": "Recall-and-Resend Weight",
    "chinese_typo.weight_recall.hint": (
        "Relative probability of recalling and resending the message."
    ),
    "chinese_typo.weight_none.title": "Keep-Typo Weight",
    "chinese_typo.weight_none.hint": "Relative probability of leaving the typo unchanged.",
    "chinese_typo.last_correction_enabled.title": "Allow Correction in Final Segment",
    "chinese_typo.last_correction_enabled.hint": (
        "When sending segmented replies, allow correction to be delayed until the final segment."
    ),
    "chinese_typo.last_correction_probability.title": "Delayed-Correction Probability",
    "chinese_typo.last_correction_probability.hint": (
        "When delayed correction is allowed, probability of postponing it until the final segment."
    ),
    "chinese_typo.correction_delay_seconds.title": "Correction Delay",
    "chinese_typo.correction_delay_seconds.hint": (
        "Wait time in seconds shared by all typo correction modes (direct, quote, recall). "
        "Accepts a range (e.g. 1.5-3 for a uniform random delay) or a fixed value (e.g. 2) "
        "within 0–30 seconds."
    ),
    "chinese_typo.recall_resend_delay_multiplier.title": "Recall Resend Delay Multiplier",
    "chinese_typo.recall_resend_delay_multiplier.hint": (
        "After a successful recall, wait correction delay × multiplier before resending. "
        "Default 1.5; set to 0 to resend immediately."
    ),
    "chinese_typo.disable_recall_in_private.title": "Disable Recall-Correction in Direct Messages",
    "chinese_typo.disable_recall_in_private.hint": (
        "Disable recall-and-resend in private chats. Recall also requires channel support."
    ),
    "section.attention_drift": "Attention-drift intensity and anchor-policy settings.",
    "attention_drift.enabled.title": "Enable Attention Drift",
    "attention_drift.enabled.hint": (
        "When extended periods of passive input occur, show more follow-up prompts and join more "
        "conversations proactively."
    ),
    "attention_drift.drift_level.title": "Drift Level",
    "attention_drift.drift_level.hint": (
        "Controls the intensity of proactive replies and topic changes."
    ),
    "attention_drift.anchor_policy.title": "Return-to-Anchor Policy",
    "attention_drift.anchor_policy.hint": (
        "Controls how strongly the agent returns to its current task after a topic change."
    ),
    "attention_drift.reaction_style.title": "Short-Reply Style",
    "attention_drift.reaction_style.hint": (
        "Controls whether short replies use brief text, an emoji, or a colloquial opener."
    ),
    "section.indexing": "Background-indexing settings.",
    "indexing.auto_build_enabled.title": "Build Indexes Automatically",
    "indexing.auto_build_enabled.hint": (
        "Build indexes in the background when a vector model is configured. When disabled, only "
        "indexes explicitly maintained by the application are built."
    ),
    "indexing.batch_size.title": "Background Vector Index Batch Size",
    "indexing.batch_size.hint": (
        "Process 1–200 vector targets per background batch. Sticker tags and images use "
        "separate batches. Knowledge indexing also respects its own limit."
    ),
    "indexing.interval_seconds.title": "Indexing Interval (Seconds)",
    "indexing.interval_seconds.hint": (
        "Wait 0–3600 seconds between productive batches, including across index kinds. "
        "Zero yields control before continuing."
    ),
    "section.vision": "Vision-model settings.",
    "vision.enabled.title": "Allow Vision Models to View Images",
    "vision.enabled.hint": (
        "Only planner and reply models configured for image input receive images. This does not "
        "affect the monitor's access to image descriptions."
    ),
    "vision.max_images_per_request.title": "Maximum Images per Request",
    "vision.max_images_per_request.hint": (
        "Each Planner or Replyer request shares this limit between ordinary images and "
        "stickers without a scene description. Zero disables image input."
    ),
    "vision.history_scan_limit.title": "Image-Selection History Scan Limit",
    "vision.history_scan_limit.hint": (
        "Planner and Replyer scan up to this many history records for ordinary images and "
        "stickers without a scene description. This does not change the text context."
    ),
    "vision.image_compression_threshold_mb.title": "Ordinary Image Compression Threshold (MB)",
    "vision.image_compression_threshold_mb.hint": (
        "Direct vision, background captions and image indexing attempt compression only for "
        "ordinary static images above this size. One MB is 1024 × 1024 bytes. Set zero to "
        "attempt compression on every ordinary static image."
    ),
    "vision.image_max_side.title": "Maximum Side After Compression (Pixels)",
    "vision.image_max_side.hint": (
        "Compress ordinary static images to this side limit without changing the aspect ratio "
        "or enlarging them. Use the original if compression does not reduce file size. "
        "Sticker thumbnails have a maximum long side of 256 pixels. Stored originals stay intact."
    ),
    "vision.background_descriptions.title": "Background Image Descriptions",
    "vision.background_descriptions.hint": (
        "Provide descriptions of ordinary images missing from the current conversation's "
        "background when making a plan."
    ),
    "vision.background_description_limit.title": "Maximum Background Descriptions per Kind",
    "vision.background_description_limit.hint": (
        "Maximum number of missing descriptions for each kind of ordinary image "
        "processed per batch."
    ),
    "time.timezone.title": "Time Zone",
    "time.timezone.hint": (
        "Fixed UTC offsets for night hours and budgets ignore daylight saving time. "
        "A null value follows the Aureus host. Existing IANA names retain regional rules."
    ),
    "time.day_start_hour.title": "Day Start Hour",
    "time.day_start_hour.hint": (
        "Reset daily limits at this local hour and monthly limits at that hour on the first "
        "day of the month, independently of sleep."
    ),
    "snapshots.max_total_megabytes.title": "Maximum Snapshot Storage (MB)",
    "snapshots.max_total_megabytes.hint": "Maximum total storage space used by all snapshots.",
    "section.web": "Web-server settings.",
    "web.enabled.title": "Enable Web Interface",
    "web.enabled.hint": "Whether to enable the Web interface.",
    "web.enabled.readonly_reason": (
        "This setting can only be changed in the local configuration file."
    ),
    "web.allow_remote.title": "Allow Remote Connections",
    "web.allow_remote.hint": (
        "Whether other devices on the same network may access the Web interface."
    ),
    "web.allow_remote.readonly_reason": (
        "This setting can only be changed in the local configuration file."
    ),
    "web.port.title": "Web Port",
    "web.port.hint": "Port used to serve the Web interface.",
    "web.port.readonly_reason": "This setting can only be changed in the local configuration file.",
    "web.session_days.title": "Login Session Lifetime (Days)",
    "web.session_days.hint": ("Number of inactive days before the next visit requires login."),
    "web.login_max_failures.title": "Maximum Login Failures",
    "web.login_max_failures.hint": (
        "Count failures per source IP. A successful login clears that source’s record."
    ),
    "web.login_window_seconds.title": "Failure Counting Window (Seconds)",
    "web.login_window_seconds.hint": "Window length for counting failed login attempts.",
    "web.login_lockout_seconds.title": "Login Lockout Duration (Seconds)",
    "web.login_lockout_seconds.hint": "How long to wait before another login attempt is allowed.",
    "web.qq_avatars_enabled.title": "Platform-Session QQ Avatars",
    "web.qq_avatars_enabled.hint": (
        "Read standard-session QQ avatars through the backend only; when disabled, show "
        "default avatars."
    ),
    "web.incremental_updates_enabled.title": "Incremental Web Updates",
    "web.incremental_updates_enabled.hint": (
        "Use event-triggered refreshes to keep pages up to date while avoiding repeated "
        "full-list reads."
    ),
    "web.inbound_queue_limit.title": "Web Direct-Message Queue Limit",
    "web.inbound_queue_limit.hint": (
        "Shared Web queue (10–5000). A full queue rejects messages. Zero removes the limit. QQ "
        "and terminal messages are unaffected. Takes effect after restart."
    ),
    "web.loop_stall_log_seconds.title": "Event-Loop Stall Logging Threshold",
    "web.loop_stall_log_seconds.hint": (
        "Log a traceback if the Web or heartbeat event loop stalls longer than this threshold. "
        "Choose 0.1–10 seconds or 0 to disable logging. Takes effect after restart."
    ),
    "section.qq": "QQ channel settings.",
    "qq.enabled.title": "Enable QQ Channel",
    "qq.enabled.hint": "Whether to receive and send QQ messages while the application is running.",
    "qq.enabled.readonly_reason": (
        "This setting can only be changed in the local configuration file."
    ),
    "qq.endpoint.title": "QQ Gateway Address",
    "qq.endpoint.hint": "WebSocket address of the QQ gateway to connect to.",
    "qq.endpoint.readonly_reason": (
        "This setting can only be changed in the local configuration file."
    ),
    "qq.account_id.title": "QQ Bot Account ID",
    "qq.account_id.hint": "Ensure the account logged in to the gateway matches this QQ number.",
    "qq.account_id.readonly_reason": (
        "This setting can only be changed in the local configuration file."
    ),
    "qq.allowed_group_id.title": "Allowed QQ Group ID (Optional)",
    "qq.allowed_group_id.hint": (
        "Omit to leave group and private chats unrestricted by this setting. When set, allow "
        "only the specified group, temporary chats from that group and ordinary private chats "
        "with the owner. Account and test group restrictions still apply."
    ),
    "qq.allowed_group_id.readonly_reason": (
        "This setting can only be changed in the local configuration file."
    ),
    "qq.action_timeout_seconds.title": "QQ Action Timeout (Seconds)",
    "qq.action_timeout_seconds.hint": (
        "Maximum wait for a response from the QQ gateway after an action request."
    ),
    "qq.action_timeout_seconds.readonly_reason": (
        "This setting can only be changed in the local configuration file."
    ),
    "qq.reconnect_seconds.title": "QQ Reconnect Wait (Seconds)",
    "qq.reconnect_seconds.hint": (
        "Wait duration before reconnecting after the QQ gateway disconnects or connection fails."
    ),
    "qq.reconnect_seconds.readonly_reason": (
        "This setting can only be changed in the local configuration file."
    ),
    "qq.chat_actions_enabled.title": "QQ Native Chat Actions",
    "qq.chat_actions_enabled.hint": (
        "Allow faces, reactions, pokes, recall, assets, image resend, +1, profile "
        "likes and opening private chats. Moderation requires an explicit per-group "
        "grant and a live role. Disabling retains grants."
    ),
    "qq.poke_response_enabled.title": "Respond to Pokes",
    "qq.poke_response_enabled.hint": (
        "When a platform notification indicates that the bot was poked, decide whether to respond."
    ),
    "qq.poke_cooldown_seconds.title": "Poke Cooldown (Seconds)",
    "qq.poke_cooldown_seconds.hint": (
        "Minimum interval between poke responses from the same sender in the same session, to "
        "avoid repeated poking."
    ),
    "qq.follow_recall_enabled.title": "Recall on Original-Message Recall",
    "qq.follow_recall_enabled.hint": (
        "Disabled by default. Recall only when the platform reports the source message was "
        "recalled; ignore attempts to recall the bot's own messages and direct replies to them."
    ),
    "section.qzone": "QQ Qzone settings.",
    "qzone.enabled.title": "Enable QQ Qzone",
    "qzone.enabled.hint": "Enable Qzone activity, subject to permissions and budget.",
    "qzone.browse_enabled.title": "Allow Feed Browsing",
    "qzone.browse_enabled.hint": "Allow viewing Qzone feeds.",
    "qzone.like_enabled.title": "Allow Liking Feeds",
    "qzone.like_enabled.hint": "Allow liking Qzone feeds, subject to the daily limit.",
    "qzone.comment_enabled.title": "Allow Autonomous Comments and Replies",
    "qzone.comment_enabled.hint": (
        "Comments and replies share a daily limit and cooldown. "
        "Neither requires individual approval."
    ),
    "qzone.post_enabled.title": "Allow Autonomous Posts and Deletions",
    "qzone.post_enabled.hint": (
        "Public posts and deletion of confirmed own posts share one permission. "
        "Deletion attempts are paced independently at 60 seconds and never consume "
        "or refund a post. The friend filter does not set the audience."
    ),
    "qzone.bot_work_directory.title": "Bot Library Working Directory",
    "qzone.bot_work_directory.hint": (
        "Directory for the Bot-generated image library. The Gallery field must point inside this "
        "directory; disabling the library disables image expansion."
    ),
    "qzone.browse_cooldown_seconds.title": "Browse Cooldown (Seconds)",
    "qzone.browse_cooldown_seconds.hint": (
        "Minimum wait between visits. Zero allows immediate reentry. Paging is unrestricted."
    ),
    "qzone.post_cooldown_seconds.title": "Post Cooldown (Seconds)",
    "qzone.post_cooldown_seconds.hint": "Minimum wait between posts.",
    "qzone.comment_cooldown_seconds.title": "Comment Cooldown (Seconds)",
    "qzone.comment_cooldown_seconds.hint": "Minimum wait between comments.",
    "qzone.max_browses_per_day.title": "Maximum Daily Browses",
    "qzone.max_browses_per_day.hint": (
        "Counts visits, not pages. Use -1 for unlimited visits or 0 to disable browsing."
    ),
    "qzone.max_posts_per_day.title": "Maximum Daily Posts",
    "qzone.max_posts_per_day.hint": (
        "Count confirmed posts only. Zero prevents posting while deletion remains available."
    ),
    "qzone.max_comments_per_day.title": "Maximum Daily Comments",
    "qzone.max_comments_per_day.hint": (
        "Comments and replies share this limit. Zero disables both."
    ),
    "qzone.max_likes_per_day.title": "Maximum Daily Likes",
    "qzone.max_likes_per_day.hint": "Likes and unlikes share this limit. Zero disables both.",
    "qzone.allowed_friend_account_ids.title": "Friends eligible for browsing and interaction",
    "qzone.allowed_friend_account_ids.hint": (
        "An empty list allows all otherwise eligible friends for browsing, likes, "
        "comments and replies. It does not restrict the audience of new posts."
    ),
    "section.feedback": "Feedback-statistics settings.",
    "feedback.enabled.title": "Record Action Outcomes for Confidence and Mood",
    "feedback.enabled.hint": (
        "Turning this off stops recording and using outcomes for confidence and mood. "
        "It does not directly set the reply probability."
    ),
    "feedback.window_size.title": "Feedback Sample Window",
    "feedback.window_size.hint": (
        "Number of recent outcomes to consider for statistical evaluation."
    ),
    "feedback.min_samples.title": "Minimum Sample Count",
    "feedback.min_samples.hint": (
        "Only definite outcomes count. Below this threshold, estimates tend toward 0.5."
    ),
    "section.judge": "Planner assessment of incoming messages.",
    "judge.enabled.title": "Assess incoming emotion",
    "judge.enabled.hint": (
        "Eligible turns return a judgment with the Planner action in one model response."
    ),
    "judge.state_context_enabled.title": "Consider existing self-state readings",
    "judge.state_context_enabled.hint": (
        "Allow Planner to use available self-state readings for judgment outside roleplay."
    ),
    "judge.context_messages.title": "Judgment history limit",
    "judge.context_messages.hint": (
        "Ask Planner to consider at most this many visible messages from the same session. "
        "Zero limits assessment to the incoming batch."
    ),
    "section.cortisol": "Cortisol settings.",
    "cortisol.enabled.title": "Enable Cortisol",
    "cortisol.enabled.hint": (
        "Use local time and promise-failure feedback to delay optional actions."
    ),
    "cortisol.enabled.readonly_reason": (
        "This setting can only be changed in the local configuration file."
    ),
    "cortisol.rise_seconds.title": "Rise Time (Seconds)",
    "cortisol.rise_seconds.hint": "Time from a failure event until cortisol reaches its peak.",
    "cortisol.rise_seconds.readonly_reason": (
        "This value must be edited in the local configuration file."
    ),
    "cortisol.half_life_seconds.title": "Decay Half-Life (Seconds)",
    "cortisol.half_life_seconds.hint": "Time for the value to halve after reaching its peak.",
    "cortisol.half_life_seconds.readonly_reason": (
        "This value must be edited in the local configuration file."
    ),
    "cortisol.baseline_span.title": "Overnight Baseline Range",
    "cortisol.baseline_span.hint": "The range of overnight baseline drift from its peak value.",
    "cortisol.baseline_span.readonly_reason": (
        "This value must be edited in the local configuration file."
    ),
    "cortisol.failure_peak.title": "Failure-Induced Peak",
    "cortisol.failure_peak.hint": "Amount added by a single failure event.",
    "cortisol.failure_peak.readonly_reason": (
        "This value must be edited in the local configuration file."
    ),
    "cortisol.defer_at.title": "Delay Threshold",
    "cortisol.defer_at.hint": (
        "When this threshold is reached, delay optional actions using this factor."
    ),
    "cortisol.defer_at.readonly_reason": (
        "This value must be edited in the local configuration file."
    ),
    "section.diary": "Daily-diary organ, local writing time, and length-limit settings (D80).",
    "diary.enabled.title": "Enable Diary",
    "diary.enabled.hint": "Whether to write a diary from the day's experiences.",
    "diary.write_after_hour.title": "Earliest Daily Review Hour (Local Time)",
    "diary.write_after_hour.hint": (
        "Diary and persona growth share this hour, even with the diary disabled. "
        "When enabled, a diary attempt must precede growth."
    ),
    "diary.max_input_chars.title": "Maximum Input Characters",
    "diary.max_input_chars.hint": (
        "Maximum number of experience characters referenced when writing a diary."
    ),
    "diary.max_chars.title": "Maximum Diary Length",
    "diary.max_chars.hint": "Maximum characters retained in one diary entry.",
    "section.persona_growth": (
        "Slow persona-adjustment rules that may change behavior; disabled by default (D81)."
    ),
    "persona_growth.enabled.title": "Enable Persona Growth",
    "persona_growth.enabled.hint": (
        "Whether experience may adjust the persona layers that are allowed to grow."
    ),
    "persona_growth.include_reflection.title": "Use Reflection as Persona Background",
    "persona_growth.include_reflection.hint": (
        "Only live notes may supply background. Each edit needs independent evidence and review."
    ),
    "persona_growth.max_input_chars.title": "Maximum Input Characters",
    "persona_growth.max_input_chars.hint": (
        "Maximum number of material characters considered before making a proposal."
    ),
    "persona_growth.layer_cooldown_days.title": "Per-Layer Cooldown (Days)",
    "persona_growth.layer_cooldown_days.hint": (
        "Minimum number of days between adjustments to the same persona layer."
    ),
    "persona_growth.min_similarity.title": "Minimum Similarity to Existing Text",
    "persona_growth.min_similarity.hint": (
        "Minimum similarity required between proposed content and existing content "
        "before accepting it."
    ),
    "persona_growth.max_chars_from_empty.title": "Maximum Initial Text for Empty Layer",
    "persona_growth.max_chars_from_empty.hint": (
        "Maximum characters allowed when first filling an empty persona layer."
    ),
    "persona_growth.max_layer_chars.title": "Maximum Layer Length",
    "persona_growth.max_layer_chars.hint": "Maximum characters retained in one persona layer.",
    "def.SpeechRule": "A speech rule configured by the maintainer.",
    "def.SpeechRuleGroup": "A group of rules selectable globally or for a specific session.",
    "def.StyleRule": "A zero-token outbound text replacement rule.",
    "section.hormones": (
        "Hormone settings (`[hormones]` in `aureus.toml`; see D69 in `docs/10-decisions.md`)."
    ),
    "hormones.enabled.title": "Hormone Regulation",
    "hormones.enabled.hint": (
        "Disabling stops new hormone reactions. Earlier effects on mood continue to decay."
    ),
    "hormones.anger_enabled.title": "Anger Response",
    "hormones.anger_enabled.hint": "Whether events may cause changes in anger.",
    "hormones.joy_enabled.title": "Joy Response",
    "hormones.joy_enabled.hint": "Whether events may cause changes in joy.",
    "hormones.hurt_enabled.title": "Hurt Response",
    "hormones.hurt_enabled.hint": "Whether events may cause changes in hurt.",
    "hormones.surprise_enabled.title": "Surprise Response",
    "hormones.surprise_enabled.hint": "Whether events may cause changes in surprise.",
    "hormones.anger_half_life_seconds.title": "Anger Half-Life (Seconds)",
    "hormones.anger_half_life_seconds.hint": (
        "Seconds required for anger to halve without a new stimulus."
    ),
    "hormones.joy_half_life_seconds.title": "Joy Half-Life (Seconds)",
    "hormones.joy_half_life_seconds.hint": (
        "Seconds required for joy to halve without a new stimulus."
    ),
    "hormones.hurt_half_life_seconds.title": "Hurt Half-Life (Seconds)",
    "hormones.hurt_half_life_seconds.hint": (
        "Seconds required for hurt to halve without a new stimulus."
    ),
    "hormones.surprise_half_life_seconds.title": "Surprise Half-Life (Seconds)",
    "hormones.surprise_half_life_seconds.hint": (
        "Seconds required for surprise to halve without a new stimulus."
    ),
    "hormones.base_amount.title": "Base Increase",
    "hormones.base_amount.hint": "Starting increase used when calculating one hormone response.",
    "hormones.max_single_rise.title": "Maximum Single Increase",
    "hormones.max_single_rise.hint": "Maximum amount by which one event may raise a hormone value.",
    "hormones.min_confidence.title": "Minimum Confidence",
    "hormones.min_confidence.hint": "Minimum confidence required to trigger a response.",
    "hormones.repeat_decay.title": "Repeat-Stimulus Factor",
    "hormones.repeat_decay.hint": (
        "Factor by which later responses weaken when the same kind of stimulus repeats."
    ),
    "hormones.repeat_window_seconds.title": "Repeat-Counting Window (Seconds)",
    "hormones.repeat_window_seconds.hint": (
        "Stimuli of the same kind within this many seconds count as repeats."
    ),
    "hormones.calm_below.title": "Anger Resolution Threshold",
    "hormones.calm_below.hint": "Anger level below which a conflict is considered resolved.",
    "hormones.retaliate_at.title": "Retaliation Threshold",
    "hormones.retaliate_at.hint": "Anger level at which retaliation is allowed.",
    "hormones.cold_shoulder_at.title": "Withdrawal Threshold",
    "hormones.cold_shoulder_at.hint": "Anger level at which withdrawal begins.",
    "hormones.max_retaliations.title": "Maximum Retaliations",
    "hormones.max_retaliations.hint": "Maximum number of retaliations allowed in one conflict.",
    "hormones.hurt_shorten_at.title": "Short-Reply Threshold for Hurt",
    "hormones.hurt_shorten_at.hint": "Hurt level at which replies become shorter.",
    "hormones.surprise_at.title": "Immediate-Reply Threshold for Surprise",
    "hormones.surprise_at.hint": "Surprise level that triggers an immediate reply.",
    "hormones.surprise_gap.title": "Expectation-Deviation Threshold",
    "hormones.surprise_gap.hint": (
        "Difference between the actual and expected outcome required to count as surprising."
    ),
    "section.people": (
        "People settings (`[people]` in `aureus.toml`; affinity design is in D71 of "
        "`docs/10-decisions.md`)."
    ),
    "section.empathy": (
        "Empathy settings (`[empathy]` in `aureus.toml`; see D72 in `docs/10-decisions.md`)."
    ),
    "empathy.enabled.title": "Empathy",
    "empathy.enabled.hint": (
        "Requires judgment, hormone responses and eligible incoming evidence. "
        "Direct reactions remain possible when empathy is off."
    ),
    "body.energy_enabled.hint": (
        "With a monthly limit, restrict optional calls using a daily allocation. "
        "Disabling regulation leaves the monthly limit in effect."
    ),
    "body.user_reserve_fraction.hint": (
        "Keep this fraction of the daily allocation for user replies by limiting optional calls. "
        "Unlimited monthly usage has no fixed reserve."
    ),
    "mood.recover_above.hint": (
        "Mood must rise above this threshold to leave caution. Equality preserves the prior state."
    ),
    "section.mood": "Mood settings (`[mood]` in `aureus.toml`; see D73 in `docs/10-decisions.md`).",
    "mood.enabled.title": "Mood Regulation",
    "mood.enabled.hint": "Whether recent experiences affect mood.",
    "section.agenda": (
        "Agenda settings (`[agenda]` in `aureus.toml`; see D74 in `docs/10-decisions.md`)."
    ),
    "agenda.enabled.title": "Agenda Management",
    "agenda.enabled.hint": "Whether to record and follow up on commitments and to-dos.",
    "section.initiative": (
        "Proactive-contact settings (`[initiative]` in `aureus.toml`; see D76 and D338)."
    ),
    "initiative.enabled.title": "Proactive Contact",
    "initiative.enabled.hint": (
        "Eligible owners remain reachable with both friends and groups off. Disabling proactive "
        "contact still allows browsing and replies."
    ),
    "initiative.max_per_day.title": "Daily Contact Limit",
    "initiative.max_per_day.hint": (
        "Count each contact on its first confirmed delivery per budget day. Halve when cautious."
    ),
    "initiative.min_interval_hours.title": "Minimum Contact Interval (Hours)",
    "initiative.min_interval_hours.hint": "Minimum number of hours between proactive contacts.",
    "initiative.allow_friends.title": "Proactive DMs to Friends",
    "initiative.allow_friends.hint": (
        "Allow contact with high-affinity friends who have enabled auto-reply."
    ),
    "initiative.allow_groups.title": "Proactive Group-Chat Messages",
    "initiative.allow_groups.hint": (
        "Allow the lobby to post in opted-in groups after silence and cooldown checks."
    ),
    "initiative.answer_window_hours.title": "Private Response Window (Hours)",
    "initiative.answer_window_hours.hint": (
        "Count the first eligible private reply strictly before expiry from first confirmed "
        "delivery. Changes apply to new contacts after restart."
    ),
    "initiative.group_answer_window_hours.title": "Group Response Window (Hours)",
    "initiative.group_answer_window_hours.hint": (
        "Count the first eligible group message strictly before expiry from first confirmed "
        "delivery. Changes apply to new contacts after restart and leave the group cooldown intact."
    ),
    "initiative.friend_min_affinity.title": "Minimum Friend Affinity",
    "initiative.friend_min_affinity.hint": "Affinity required for proactive DMs to friends.",
    "initiative.give_up_after.title": "Maximum Unanswered Contacts",
    "initiative.give_up_after.hint": (
        "Stop trying after this many consecutive contacts receive no response."
    ),
    "initiative.group_cooldown_hours.title": "Group-Contact Interval (Hours)",
    "initiative.group_cooldown_hours.hint": (
        "Minimum interval between proactive messages in the same group."
    ),
    "initiative.group_silent_minutes.title": "Group Quiet Period (Minutes)",
    "initiative.group_silent_minutes.hint": (
        "Consider proactive posting only after a group has been quiet this long."
    ),
    "initiative.max_interval_hours.title": "Maximum Contact Interval (Hours)",
    "initiative.max_interval_hours.hint": "Maximum interval when adjusting contact frequency.",
    "initiative.share_findings_independently.title": "Share Exploration Findings Proactively",
    "initiative.share_findings_independently.hint": (
        "Allow unshared exploration findings to independently trigger proactive contact."
    ),
    "initiative.share_reflection_independently.title": "Share Reflection Proactively",
    "initiative.share_reflection_independently.hint": (
        "Let recent unshared reflections trigger outreach under the usual contact limits."
    ),
    "initiative.skip_cooldown_minutes.title": "Reconsideration Interval (Minutes)",
    "initiative.skip_cooldown_minutes.hint": (
        "Wait this long after Planner chooses not to speak before reconsidering the same target."
    ),
    "section.language": (
        "Recall, incremental learning, and expression-vector candidate limits for learned "
        "language (D89 and D119)."
    ),
    "language.cleanup_enabled.title": "Periodic Learning-Entry Cleanup",
    "language.cleanup_enabled.hint": (
        "By default, merge only verified duplicates with identical wording and usage or "
        "meaning. Keep originals available for restoration. Report similar expressions, "
        "persona mismatches and unused entries for review."
    ),
    "language.cleanup_interval_hours.title": "Learning Cleanup Interval (Hours)",
    "language.cleanup_interval_hours.hint": (
        "Wait this many hours before the next idle maintenance run. The interval survives "
        "restarts. Restored entries are protected for at least one day."
    ),
    "language.cleanup_batch_limit.title": "Learning Cleanup Batch Limit",
    "language.cleanup_batch_limit.hint": (
        "Limit exact merges across expressions and jargon per run. The same limit applies "
        "separately to each category during rotating reviews."
    ),
    "language.curation_mode.title": "Learning Maintenance Mode",
    "language.curation_mode.hint": (
        "Use exact to merge only exact duplicates automatically. Use report for suggestions "
        "without vocabulary changes. Use apply to allow similar-expression merges, persona "
        "filtering, jargon verification and emoji maintenance."
    ),
    "language.curation_mode.choice.exact": "Merge exact duplicates only",
    "language.curation_mode.choice.report": "Suggest changes only",
    "language.curation_mode.choice.apply": "Apply extended maintenance",
    "language.expression_clusters_enabled.title": "Recall by Expression Cluster (表达方式簇)",
    "language.expression_clusters_enabled.hint": (
        "Group expressions by situation. Ordinary and vector recall each draw one eligible "
        "expression at random per relevant cluster. Turn off to select individual expressions. "
        "The signed-in console shows all usable groups independently of this setting."
    ),
    "language.expression_quality_enabled.title": "Independent Expression Quality Check",
    "language.expression_quality_enabled.hint": (
        "Enabled by default. The judge organ checks at most 10 extra expressions per batch, using "
        "the optional model budget. Unsuitable entries, failed checks, and budget-rejected "
        "entries are not stored; approved entries need no manual approval."
    ),
    "language.expression_vector_candidates.title": "Expression Retrieval Candidates",
    "language.expression_vector_candidates.hint": (
        "When reranking is disabled or unavailable, the expression-vector retrieval candidate "
        "limit (range 1–50; default 20). With reranking enabled, the reranker's coarse-retrieval "
        "limit is used instead (default 50)."
    ),
    "language.expression_selector_enabled.title": "Second-Stage Model Expression Selection",
    "language.expression_selector_enabled.hint": (
        "After reranking, optionally call a fast model to select 0–5 expressions from the "
        "reranked candidates. Disabled by default to avoid extra model latency. If reranking is "
        "not configured, fall back to the fast model."
    ),
    "language.expression_rerank_min_score.title": "Minimum Reranking Relevance Score",
    "language.expression_rerank_min_score.hint": (
        "When selecting expressions directly from reranked results, candidates below this score "
        "are filtered. If none qualify, no expressions are injected. Adjust for the score range "
        "of the reranking model."
    ),
    "language.recall_enabled.title": "Use Learned Language as Reply Context",
    "language.recall_enabled.hint": (
        "Retrieve usable expressions and slang before replying. When a local embedding model is "
        "configured, expression vectors are used automatically; ordinary candidates are used when "
        "no vector results are available."
    ),
    "memory.enabled.title": "Memory Index",
    "memory.enabled.hint": "Whether to maintain a searchable index for memories.",
    "memory.consolidation_enabled.title": "Background Memory Consolidation",
    "memory.consolidation_enabled.hint": (
        "Consolidate pending memories when idle. Nighttime checks run normally. "
        "Daytime checks wait one hour after each successful batch, even across restarts. "
        "Disabling sleep uses the daytime rules. Turning off consolidation stops new batches "
        "and keeps existing valid facts and summaries eligible for recall."
    ),
    "memory.consolidation_batch.title": "Memory-Consolidation Batch Size",
    "memory.consolidation_batch.hint": (
        "Maximum number of candidate records per background consolidation batch. "
        "After an hour without new messages, a shorter conversation batch is eligible "
        "for consolidation. Other sources require a full batch."
    ),
    "memory.consolidation_extract_enabled.title": "Extract Memory Insights During Consolidation",
    "memory.consolidation_extract_enabled.hint": (
        "Use the summarizer organ to extract facts or relationships during background "
        "consolidation. Turning off extraction keeps existing valid facts and summaries "
        "eligible for recall."
    ),
    "memory.consolidation_half_life_days.title": "Base Memory Half-Life (Days)",
    "memory.consolidation_half_life_days.hint": (
        "For a memory not yet recalled, its time weight halves every this many days. Lower-weight "
        "memories rank lower during retrieval."
    ),
    "memory.reinforcement_enabled.title": "Long-Term Memory Decay and Reinforcement",
    "memory.reinforcement_enabled.hint": (
        "A long-term memory counts as recalled when it actually enters Planner's input, even if "
        "there is no reply this round. Recollection resets its timer and slows decay."
    ),
    "memory.reinforcement_max_half_life_days.title": "Maximum Half-Life After Reinforcement (Days)",
    "memory.reinforcement_max_half_life_days.hint": (
        "Each recollection adds half the base duration to the half-life, up to this "
        "configured number of days."
    ),
    "memory.heuristic_max_results.title": "Natural Retrieval Count",
    "memory.heuristic_max_results.hint": (
        "Maximum combined number of memories and facts recalled automatically before each "
        "planning round (1–20). Brief profiles count separately."
    ),
    "memory.heuristic_profile_max_results.title": "Brief Profile Count",
    "memory.heuristic_profile_max_results.hint": (
        "Maximum number of known senders' profiles provided before each planning round; range "
        "0–5, with 0 disabling it."
    ),
    "memory.heuristic_profile_chars.title": "Brief Profile Character Limit",
    "memory.heuristic_profile_chars.hint": (
        "Maximum characters in each sender's brief profile; range 40–300."
    ),
    "memory.query_default_limit.title": "Default Query-Tool Result Count",
    "memory.query_default_limit.hint": (
        "Default result count when Planner queries memory without specifying a count; range 1–20."
    ),
    "memory.max_recall_chars.title": "Multi-Query Retrieval Character Limit",
    "memory.max_recall_chars.hint": (
        "Planner shares this character limit across multiple memory queries (100–20,000). "
        "Automatic recall has a separate limit of 900 characters or this setting, "
        "whichever is smaller. Both modes keep only complete entries that fit."
    ),
    "memory.index_batch.title": "Long-Term Memory Index Batch Size",
    "memory.index_batch.hint": "Maximum long-term memory records per incremental write.",
}
