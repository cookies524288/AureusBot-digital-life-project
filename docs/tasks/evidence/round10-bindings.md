# R119 · Heartbeat bindings before extraction

[Round 10](../round10.md) · Source revision `07366594f`. The 18 definitions in the `Heartbeat` class body exclude the 204 callable assignments below. Each section is the defining module under `aureus/heartbeat`. An arrow gives a different source function name. Three static wrappers receive no host.

Read the caller column as `module:line` at the source revision. Module names without a slash are relative to `aureus/heartbeat`. Inspect the matching function at that revision with `git show 07366594f:aureus/heartbeat/<module>.py`. Count direct attribute references, including callbacks passed without a call, plus literal attribute lookups such as the Web overview snapshots. Exclude the binding itself and unrelated receivers such as `bridge.run` and `writer.submit`. This is a static inventory. Dynamically assembled names and indirect effects through other objects require the behavior traces in the review.

The read and assignment columns cover direct host fields. Mutating a collection, setting an event or assigning through a host field also marks that field. Follow the calls column and the owning collaborator for downstream effects such as timeline appends and database transactions. A dash means no reference of that kind was found.

| Review | Rationale at the baseline |
|---|---|
| surface | Public entry point used by assembly, callers or another Heartbeat collaborator. Preserve the receiver contract. |
| harness | Public lifecycle or flush operation used by test drivers and replays. Preserve the driver entry. |
| public review | `memos_snapshot` is a public projection. Overview reads the store directly. Retain the callable pending a compatibility decision. |
| fixture | A test invokes or replaces the private binding. One example test module is shown. Migrate the fixture with its real caller before retiring the binding. |
| shared | Other modules call the host or retain a bound callback. Move those callers together with the owner. |
| local | Only the defining module references the private alias. Check the callback signature and issue direct calls inside the module. |

## focus_runtime

| Host method | Production references | Direct reads | Host assignments and collection mutations | Calls or callbacks | Review |
|---|---|---|---|---|---|
| `set_pseudo_cli_snapshot` | `heartbeat_idle_tasks:576,599 · heartbeat_navigation:206,217,501,686 · navigation_pages:254 · navigation_refresh:47,125 · pseudo_cli_context:273` | `_navigation` | `_navigation, _pseudo_cli_snapshot` | `_publish_pseudo_cli_change` | `surface` |
| `pseudo_cli_image` | `web/timeline_api:839` | `_navigation` | — | — | `surface` |
| `pseudo_cli_snapshot` | `heartbeat_idle_tasks:557,577,597 · heartbeat_navigation:195,425,498,653,683,752 · navigation_pages:251 · navigation_refresh:24,68,103 · pseudo_cli_context:172,182,269 · web/timeline_api:777` | `_navigation, _pseudo_cli_snapshot` | `_pseudo_cli_snapshot` | — | `surface` |
| `working_memory_summaries` | `web/timeline_api:619` | `_focus_memory` | — | — | `surface` |
| `pseudo_cli_memory_snapshot` | `web/timeline_api:778` | `_clock, _config, _focus_memory, _memory, _timeline` | — | — | `surface` |
| `selected_timeline_record` | `web/timeline_api:556` | `_focus_memory, _timeline` | — | — | `surface` |
| `_summarize_focus_memory → summarize_focus_memory` | `heartbeat_rounds:131` | `_call_organ, _clock, _config, _context_allowances, _focus_compaction_task, _focus_memory, _focus_tasks` | `_focus_compaction_task, _focus_tasks` | `_current_strategy, _on_focus_task_done, _publish_pseudo_cli_change` | `fixture (test_heartbeat_assembly)` |
| `_publish_pseudo_cli_change → publish_pseudo_cli_change` | `focus_runtime:243,276,284 · heartbeat_navigation:533 · navigation_pages:142` | `live_events` | — | — | `shared` |
| `_on_focus_task_done → on_focus_task_done` | `focus_runtime:246` | `_focus_tasks` | `_focus_tasks` | — | `local` |
| `_record_focus_rule_message → record_focus_rule_message` | `heartbeat_delivery:329` | `_clock, _focus_memory` | — | `_publish_pseudo_cli_change` | `shared` |
| `working_memory_capacity` | `web/timeline_api:699` | `_config` | — | — | `surface` |
| `working_memory_focus` | `web/timeline_api:617` | `_config, _working_memory` | — | — | `surface` |

## heartbeat_channels

| Host method | Production references | Direct reads | Host assignments and collection mutations | Calls or callbacks | Review |
|---|---|---|---|---|---|
| `update_available_organs` | `core/runtime:628` | `_available_organs, _context_allowances, _conversation, _diary, _exploration, _index_lifecycle, _language_curation, _memory_consolidator, _persona_growth, _thought` | `_available_organs, _context_allowances, _conversation, _image_spaces, _index_lifecycle, _language_curation, _memory_consolidator, _text_spaces` | `_cancel_background_images, _cancel_emoji_label, _has_language_organ` | `surface` |
| `_inbox_attention_enabled` | `heartbeat_channels:160 · heartbeat_rounds:783 · main_loop:478` | `_config, _platform_inbox` | — | — | `shared` |
| `planner_tool_definitions` | `web/assemble:172` | `_available_organs, _config, _conversation, _interests, _judge, _navigation, _people, _people_attention, _platform_inbox, _quote_routes` | — | `_current_strategy, _inbox_attention_enabled` | `surface` |
| `attach_channel` | `cli/chat_command:63 · cli/windows_terminal:32 · cli/worker:174 · core/runtime:763 · web/assemble:118` | `_quote_routes, _receipt_channels, _sinks` | `_quote_routes, _receipt_channels, _sinks` | — | `surface` |
| `detach_channel` | `cli/worker:182` | `_quote_routes, _receipt_channels, _sinks` | `_quote_routes, _receipt_channels, _sinks` | — | `surface` |
| `_can_quote_reply` | `heartbeat_delivery:345,362 · heartbeat_outcomes:557 · heartbeat_rounds:782 · heartbeat_typo_delivery:92` | `_quote_routes` | — | — | `shared` |
| `submit` | `channels/qq:299 · channels/terminal:146 · channels/web:118 · heartbeat_social:76` | `_config, _maintenance_paused, _pending, _phase, _reply_outbox, _sinks, _stop_requested, _thought, _wake` | `_pending, _wake` | `_cancel_emoji_label, _cancel_language_maintenance, _web_inbound_full` | `surface` |
| `_web_inbound_full` | `heartbeat_channels:295` | `_pending, _unanswered, _web_inbound_queue_limit` | — | — | `local` |
| `set_inbox_route_filter` | `core/runtime:727,768` | `_background_image_scope, _conversation, _language, _platform_inbox, _platform_summary_source, _wake, session_settings` | `_conversation, _platform_inbox, _platform_route_allowed, _platform_summary_source, _wake, session_settings` | `_cancel_background_images, _handle_session_settings_changed, _session_enabled, _session_learning_enabled` | `surface` |
| `attach_qzone` | `core/runtime:726` | `_conversation, _focus_memory` | `_conversation` | — | `surface` |
| `qzone_status` | `web/session_api:195` | `_conversation` | — | — | `surface` |
| `set_chat_group_reader` | `core/runtime:746` | `_conversation` | `_is_qq_owner` | — | `surface` |
| `set_chat_asset_names` | `core/runtime:749` | `_conversation` | — | — | `surface` |
| `enable_qq_actions` | `core/runtime:745` | `_conversation` | `_conversation` | — | `surface` |
| `set_inbox_attachment_reader` | `core/runtime:762` | `_conversation` | `_conversation` | — | `surface` |
| `set_inbox_image_indexer` | `core/runtime:761` | `_background_image_worker, _conversation` | `_background_image_worker, _conversation, _inbox_image_index` | — | `surface` |
| `on_inbox_message` | `core/runtime:686` | `_clock, _config, _conversation, _inbox_followups, _maintenance_paused, _navigation, _pending, _platform_inbox, _platform_route_allowed, _reflection, _reply_outbox, _sinks, _social_receipts, _sticker_followups, _wake, live_events` | `_inbox_followups, _pending, _priority_inbox_pending, _sticker_followups, _wake` | `_accepts_inbox_followup, _cancel_chat_rechecks, _cancel_emoji_label, _cancel_language_maintenance, _cancel_social_conversation, _observe_debounce, _observe_qq_social, _preempt_background_thought, _preempt_inbox, _schedule_chat_write, _session_enabled` | `surface` |

## heartbeat_controls

| Host method | Production references | Direct reads | Host assignments and collection mutations | Calls or callbacks | Review |
|---|---|---|---|---|---|
| `apply_identity_edit` | `web/settings:122` | `_beat_lock, _persona_lock, _phase, _stop_requested, _timeline` | `_identity, _live_identity_changes` | — | `surface` |
| `halt` | `channels/terminal:160` | `_emergency_stop, _index_lifecycle, _navigation, _reply_outbox, _sticker_followups, _subagent_manager, _wake, live_events` | `_index_lifecycle, _initiative_handoff_generation, _reply_outbox, _sticker_followups, _wake` | `_cancel_emoji_label, _cancel_language_maintenance, _cancel_random_actions, _cancel_social_tasks` | `surface` |
| `resume` | `channels/terminal:173` | `_emergency_stop, _index_lifecycle, _maintenance_paused, _stop_requested, _wake, live_events` | `_wake` | — | `surface` |
| `set_maintenance_paused` | `web/assemble:177` | `_cognitive_state, _conversation, _inbox_followups, _index_lifecycle, _maintenance_paused, _navigation, _platform_inbox, _reply_outbox, _sticker_followups, _subagent_manager, _thought, _wake` | `_cognitive_state, _inbox_followups, _index_lifecycle, _initiative_handoff_generation, _maintenance_paused, _reply_outbox, _sticker_followups, _wake` | `_cancel_background_images, _cancel_emoji_label, _cancel_language_maintenance, _cancel_random_actions, _cancel_social_tasks, _interrupt_inbox, _record_interrupted_round, _requeue_reply, _update_live_pause` | `surface` |
| `_watch_emergency_stop` | `main_loop:638` | `_conversation, _emergency_stop, _halt_status, _index_lifecycle, _navigation, _platform_inbox, _reply_outbox, _sticker_followups, _thought, _timeline` | `_halt_status, _index_lifecycle, _reply_outbox, _sticker_followups` | `_cancel_background_images, _cancel_emoji_label, _cancel_language_maintenance, _cancel_social_tasks, _flush_deferred_records, _interrupt_inbox, _invalidate_all_judgments, _update_live_pause` | `shared` |

## heartbeat_delivery

| Host method | Production references | Direct reads | Host assignments and collection mutations | Calls or callbacks | Review |
|---|---|---|---|---|---|
| `_register_sticker_followup` | `heartbeat_outcomes:705` | `_clock, _config, _followup_policy, _random_images_in_flight, _social_receipts, _sticker_followups, _timeline` | `_random_images_in_flight, _sticker_followups` | `_after_sticker_receipt, _defer_record, _deliver_reply` | `shared` |
| `_after_sticker_receipt` | `heartbeat_delivery:170 · heartbeat_social:385` | `_clock, _conversation, _random_images_in_flight, _social_receipts` | `_random_images_in_flight` | — | `shared` |
| `allows_emoji_delivery` | `core/runtime:693 · heartbeat_idle_tasks:464 · heartbeat_inbox:149,408,741 · heartbeat_outcomes:302,311,442,480,676 · heartbeat_rounds:170 · heartbeat_social:67,107,141,228 · lobby_motives:274 · maintainer_commands:118,151 · web/assemble:202` | `_maintenance_paused, _permissions, _stop_requested` | — | — | `surface` |
| `_send_reply_part` | `heartbeat_delivery:535 · main_loop:409` | `_clock, _config, _dialogue_feedback, _maintenance_paused, _permissions, _platform_inbox, _quote_receipts, _social_receipts, _sticker_followups, _stop_requested, _timeline` | — | `_can_quote_reply, _defer_record, _deliver, _record_focus_rule_message` | `fixture (test_chat_command)` |
| `_after_reply_delivery` | `heartbeat_outcomes:829` | `_agenda_hooks, _clock, _dialogue_feedback, _exploration, _flow, _interests, _social_ledger, _stop_requested, _timeline` | — | — | `shared` |
| `_record_discarded_reply` | `heartbeat_social:392 · main_loop:410` | `_timeline` | — | `_defer_record` | `shared` |
| `_deliver_reply` | `heartbeat_delivery:163,695 · heartbeat_outcomes:849 · heartbeat_social:101,395 · heartbeat_typo_delivery:120` | `_clock, _config, _platform_inbox, _receipt_channels, _reply_outbox, _stop_requested` | — | `_send_reply_part` | `fixture (test_lobby_motive_recovery)` |
| `_record_reply_reference` | `heartbeat_outcomes:262,474` | `_timeline` | — | `_round_metadata` | `shared` |
| `_collect_initiative` | `heartbeat_lifecycle:501 · heartbeat_outcomes:214,368` | `_clock, _people, _permissions, _proactive, _sinks, _social_ledger, _stop_requested` | — | `_defer_record, _deliver_reply` | `shared` |
| `_deliver` | `heartbeat_delivery:399 · heartbeat_lifecycle:518 · heartbeat_observation:462 · heartbeat_outcomes:498,516 · heartbeat_rounds:467 · maintainer_commands:207` | `_clock, _identity, _sinks` | — | — | `shared` |

## heartbeat_idle_tasks

| Host method | Production references | Direct reads | Host assignments and collection mutations | Calls or callbacks | Review |
|---|---|---|---|---|---|
| `_qzone_ready` | `impulse_runtime:175` | `_available_organs, _config, _conversation` | — | `_current_strategy` | `shared` |
| `_maybe_start_initiative` | `impulse_runtime:128,208` | `_clock, _exploration, _halt_status, _initiative, _platform_inbox, _proactive, _reading` | — | `_async_read_mood, _conversation_job, _current_strategy` | `fixture (test_conversation_preference)` |
| `_maybe_start_exploration` | `boredom_drive:216 · heartbeat_navigation:871 · impulse_runtime:130,212 · thought_runtime:129` | `_bound_arrivals, _exploration, _halt_status, _idle, _navigation, _pending, _permissions, _priority_inbox_pending, _reading, _stop_requested, _thought, _thought_runtime, _unanswered` | — | `_async_read_mood, _current_strategy` | `fixture (test_exploration_flow)` |
| `_maybe_visit_qzone` | `boredom_drive:218 · heartbeat_navigation:855,857 · impulse_runtime:131,214` | `_available_organs, _body, _bound_arrivals, _clock, _config, _conversation, _identity, _idle, _impulses, _navigation, _pending, _permissions, _reflection, _thought, _timezone, _unanswered` | `_impulses` | `_current_strategy, allows_emoji_delivery, pseudo_cli_snapshot, set_pseudo_cli_snapshot` | `fixture (test_focus_lifecycle)` |
| `_maybe_start_diary` | `heartbeat_rounds:137` | `_halt_status, _identity, _nightly, _pending, _stop_requested, _thought, _unanswered` | — | `_current_strategy` | `shared` |
| `_finish_persona_review` | `heartbeat_outcomes:330` | `_identity, _nightly, _persona_lock` | `_identity` | — | `shared` |
| `_maybe_start_persona_review` | `main_loop:693` | `_halt_status, _identity, _maintenance_paused, _nightly, _pending, _persona_growth, _reflection, _stop_requested, _thought, _unanswered` | — | `_current_strategy` | `shared` |

## heartbeat_inbox

| Host method | Production references | Direct reads | Host assignments and collection mutations | Calls or callbacks | Review |
|---|---|---|---|---|---|
| `_submit_inbox` | `heartbeat_inbox:171,297,300,333 · heartbeat_outcomes:314 · navigation_enter:70` | `_pending, _sinks` | `_pending` | — | `fixture (test_always_on_memory)` |
| `_thought_conversation` | `heartbeat_inbox:105,302 · heartbeat_observation:573 · heartbeat_outcomes:200,210,233 · heartbeat_trace:185` | `_thought` | — | — | `shared` |
| `_accepts_inbox_followup` | `heartbeat_channels:496` | `_platform_inbox, _unanswered` | — | `_thought_conversation` | `shared` |
| `_debouncer_for` | `heartbeat_inbox:129` | `_debouncers` | `_debouncers` | — | `local` |
| `_observe_debounce` | `heartbeat_channels:481` | `_clock, _config` | — | `_conversation_pace, _debouncer_for` | `fixture (test_busy_group_debounce)` |
| `_take_inbox_priority` | `main_loop:644` | `_clock, _config, _permissions` | — | `_clear_planner_restarts, _interrupt_inbox, _preempt_inbox, _submit_inbox, allows_emoji_delivery` | `fixture (test_fatigue_priority)` |
| `_preempt_background_thought` | `heartbeat_channels:491` | `_thought` | — | — | `shared` |
| `_preempt_inbox` | `heartbeat_channels:485 · heartbeat_inbox:158` | `_thought` | `_bound_arrivals` | `_discard_inbox_thought` | `shared` |
| `_interrupt_inbox` | `heartbeat_controls:153,197 · heartbeat_inbox:152 · heartbeat_lifecycle:139 · heartbeat_navigation:558 · heartbeat_rounds:354` | `_background_image_scope, _conversation, _thought` | — | `_cancel_background_images, _discard_inbox_thought, _discard_residence_batches, _invalidate_judgments, _release_residence_batches` | `fixture (test_busy_group_debounce)` |
| `_release_residence_batches` | `heartbeat_inbox:224 · heartbeat_navigation:556 · heartbeat_outcomes:450 · heartbeat_rounds:164` | `_unanswered` | — | — | `shared` |
| `_discard_residence_batches` | `heartbeat_inbox:226,847 · heartbeat_rounds:178` | `_halt_status, _maintenance_paused, _platform_inbox, _sinks, _stop_requested, _unanswered` | `_unanswered` | `_defer_timeline, _session_enabled` | `shared` |
| `_discard_inbox_thought` | `heartbeat_inbox:205,233 · heartbeat_outcomes:124 · memory_clear:94` | — | — | `_invalidate_judgments` | `fixture (test_thought_slot)` |
| `_take_inbox_followups` | `main_loop:650` | `_clock, _config, _halt_status, _inbox_followups, _planner_restarts, _stop_requested, _thought, _unanswered` | `_inbox_followups, _planner_restarts` | `_restart_planner, _submit_inbox, _take_in_perceptions, _thought_conversation` | `shared` |
| `_take_active_inbox` | `heartbeat_rounds:156` | `_clock, _permissions, _sinks, _stop_requested` | — | `_submit_inbox, _take_in_perceptions` | `shared` |
| `_restart_planner` | `heartbeat_inbox:319` | `_thought` | — | `_invalidate_judgments` | `local` |
| `_requeue_reply` | `heartbeat_controls:174 · heartbeat_outcomes:216,224,289` | `_people` | — | `_enqueue_reply, _reply_priority` | `shared` |
| `_is_bound_user` | `main_loop:688` | `_platform_inbox` | — | — | `shared` |
| `_session_enabled` | `heartbeat_channels:334,442 · heartbeat_delivery:431 · heartbeat_inbox:252,378,561,739,740 · heartbeat_navigation:248 · heartbeat_observation:249,269 · heartbeat_outcomes:687,736 · heartbeat_rounds:173,191,197,208,328 · heartbeat_social:201 · subagent_callbacks:70` | `session_settings` | — | — | `fixture (test_proactive_entry_identity)` |
| `_reply_priority` | `heartbeat_inbox:359,559` | `_platform_inbox` | — | `_session_enabled` | `fixture (test_fatigue_priority)` |
| `_clear_planner_restarts` | `heartbeat_inbox:151 · heartbeat_outcomes:210,412 · heartbeat_rounds:336,341` | `_planner_restarts` | `_planner_restarts` | — | `shared` |
| `_maybe_select_inbox` | `main_loop:675` | `_bound_arrivals, _config, _navigation, _pending, _permissions, _reading, _thought, _unanswered` | — | `_residence_waiting_for_delivery, allows_emoji_delivery` | `fixture (test_autonomous_inbox)` |
| `_take_in_perceptions` | `heartbeat_inbox:298,301,334 · heartbeat_lifecycle:356 · heartbeat_outcomes:316 · main_loop:646 · navigation_enter:90` | `_clock, _diary, _downtime, _flow, _initiative, _last_user_contact_at, _navigation, _pending, _people, _persona_growth, _platform_inbox, _reflection, _social_observer, _timeline` | `_last_user_contact, _last_user_contact_at, _pending` | `_collect_trimmed_learning, _enqueue_reply, _flush_deferred_records, _identify, _reply_priority, _session_enabled, _social_observation_allowed` | `fixture (test_always_on_memory)` |
| `_enqueue_reply` | `heartbeat_inbox:361,592` | `_config, _conversation, _maintenance_paused, _permissions, _platform_inbox, _stop_requested, _thought, _unanswered` | `_unanswered` | — | `fixture (test_inbox_attention)` |
| `_peek_reply_batch` | `heartbeat_rounds:147,261,522` | `_unanswered` | — | — | `fixture (test_inbox_reply_review)` |
| `_identify` | `heartbeat_inbox:461,785` | `_people` | — | — | `local` |
| `_chat_round_current` | `heartbeat_inbox:813 · heartbeat_outcomes:416,683` | `_conversation` | — | — | `shared` |
| `_maybe_recheck_chat` | `main_loop:674` | `_clock, _conversation, _halt_status, _maintenance_paused, _navigation, _pending, _permissions, _reading, _sinks, _stop_requested, _thought, _timeline, _unanswered` | — | `_chat_round_current, _identify, _reply_job, _residence_waiting_for_delivery` | `fixture (test_lobby_release_h05)` |
| `_residence_waiting_for_delivery` | `heartbeat_idle_tasks:147 · heartbeat_inbox:409,763,843 · heartbeat_rounds:153,245,256,351,506` | `_platform_inbox, _reply_outbox` | — | — | `fixture (test_lobby_release_h05)` |
| `_expire_inbox_residence` | `main_loop:673` | `_clock, _thought` | — | `_discard_residence_batches, _residence_waiting_for_delivery` | `shared` |

## heartbeat_indexing

| Host method | Production references | Direct reads | Host assignments and collection mutations | Calls or callbacks | Review |
|---|---|---|---|---|---|
| `_can_label_emoji` | `main_loop:273,710` | `_available_organs, _halt_status, _maintenance_paused, _pending, _stop_requested, _thought, _unanswered` | — | — | `fixture (test_main_loop)` |
| `_can_maintain_language` | `main_loop:714` | `_halt_status, _maintenance_paused, _pending, _stop_requested, _thought, _unanswered` | — | — | `shared` |
| `_cancel_language_maintenance` | `heartbeat_channels:305,469 · heartbeat_controls:94,144,191 · heartbeat_lifecycle:133` | `_language_maintenance` | `_language_maintenance` | — | `shared` |
| `_cancel_emoji_label` | `heartbeat_channels:96,306,470 · heartbeat_controls:95,145,192 · heartbeat_lifecycle:134 · main_loop:711` | `_emoji_maintenance` | — | — | `shared` |
| `_expression_scopes` | `main_loop:318` | `_language, _platform_inbox` | — | — | `shared` |
| `_index_builders` | `heartbeat_indexing:194 · main_loop:667` | `_available_organs, _conversation, _image_spaces, _indexing, _memory, _text_spaces` | — | `_build_expression_batch, _build_image_batch, _image_backfill_available` | `shared` |
| `_image_backfill_available` | `heartbeat_indexing:145` | `_conversation, _inbox_image_index, _platform_inbox` | — | — | `local` |
| `_build_expression_batch` | `heartbeat_indexing:124` | `_conversation, _indexing` | — | — | `local` |
| `_build_image_batch` | `heartbeat_indexing:146` | `_conversation, _inbox_image_index, _indexing, _platform_inbox` | — | — | `local` |
| `_build_indexes` | `main_loop:667` | `_index_lifecycle, _indexing, live_events` | — | `_index_builders, _indexing_allowed` | `fixture (test_live_events)` |
| `_indexing_allowed` | `heartbeat_indexing:193 · main_loop:665` | `_halt_status, _indexing, _maintenance_paused, _stop_requested` | — | — | `shared` |

## heartbeat_judgments

| Host method | Production references | Direct reads | Host assignments and collection mutations | Calls or callbacks | Review |
|---|---|---|---|---|---|
| `_register_judgment` | `heartbeat_rounds:446` | `_pending_judgments, _wake` | `_pending_judgments, _wake` | — | `fixture (test_draft_recall)` |
| `_collect_finished_judgments` | `heartbeat_lifecycle:350 · main_loop:662` | `_pending_judgments` | `_pending_judgments` | `_adopt_judgment, _judgment_source_allowed` | `fixture (test_hormones_flow)` |
| `_adopt_judgment` | `heartbeat_judgments:72` | `_conversation, _hormones, _social_ledger, _thought` | — | `_judgment_source_allowed, _record_adopted_judgment, _record_affinity, _record_triggers` | `fixture (test_empathy_inbox)` |
| `_record_adopted_judgment` | `heartbeat_judgments:92` | `_timeline` | — | — | `local` |
| `_judgment_source_allowed` | `heartbeat_judgments:71,90,93` | `_conversation, _platform_inbox` | — | — | `local` |
| `_invalidate_judgments` | `heartbeat_inbox:222,287,345 · heartbeat_lifecycle:494 · heartbeat_trace:266` | `_pending_judgments` | — | — | `fixture (test_judging_flow)` |
| `_invalidate_all_judgments` | `heartbeat_controls:198` | `_pending_judgments` | — | — | `shared` |
| `_record_affinity` | `heartbeat_judgments:98` | `_affinity, _initiative, _navigation, _social_ledger` | — | — | `fixture (test_lobby_motive_recovery)` |
| `_affinity_for_context` | `heartbeat_rounds:768` | `_affinity` | — | — | `shared` |
| `_record_triggers` | `heartbeat_judgments:95` | `_clock, _empathy_focus, _hormones, _mood, _timeline` | `_hormones` | — | `fixture (test_empathy_inbox)` |
| `_async_read_mood` | `heartbeat_flow:92 · heartbeat_idle_tasks:70,239,402 · navigation_context:42` | `_clock, _empathy_focus` | — | `_async_prepare_mood` | `fixture (test_dialogue_receipts)` |
| `_async_prepare_mood` | `heartbeat_judgments:223 · heartbeat_observation:295 · heartbeat_rounds:772` | `_clock, _feedback, _mood, _timeline` | — | `_mood_outcomes, _prepare_mood` | `shared` |
| `_mood_outcomes` | `heartbeat_judgments:240 · heartbeat_observation:281` | `_feedback` | — | — | `shared` |
| `_prepare_mood` | `heartbeat_judgments:246 · heartbeat_observation:278` | `_clock, _mood, _reading` | — | — | `shared` |

## heartbeat_learning

| Host method | Production references | Direct reads | Host assignments and collection mutations | Calls or callbacks | Review |
|---|---|---|---|---|---|
| `language_learning_status` | `heartbeat_observation:332` | `_language_learners` | — | `_language_due_at, _language_pending` | `surface` |
| `_session_learning_enabled → session_learning_enabled` | `heartbeat_channels:343 · heartbeat_learning:334 · main_loop:267` | `session_settings` | — | — | `shared` |
| `_clear_session_learning_buffer → clear_session_learning_buffer` | `heartbeat_learning:348` | `_language_learners` | `_language_learners` | `_cancel_language_task, _session_learning_enabled` | `local` |
| `_handle_session_settings_changed → handle_session_settings_changed` | `heartbeat_channels:338 · main_loop:269` | `_navigation, _platform_inbox, _wake` | `_wake` | `_clear_session_learning_buffer` | `shared` |
| `_has_language_organ` | `heartbeat_channels:100 · heartbeat_learning:89,393 · heartbeat_lifecycle:393` | `_available_organs, _language_config` | — | — | `shared` |
| `_language_pending` | `heartbeat_learning:410` | `_language_learners` | — | — | `fixture (test_always_on_memory)` |
| `_collect_trimmed_learning` | `heartbeat_inbox:506` | `_language, _language_learners, _people` | `_language_learners` | — | `fixture (test_learning_progress)` |
| `_maybe_learn_language` | `heartbeat_rounds:132` | `_call_organ, _clock, _language, _language_config, _language_learners, _language_permission_blocked, _permissions, _stop_requested, _thought, _unanswered, bot_names` | `_language_permission_blocked` | `_current_strategy, _finish_language_task, _has_language_organ` | `fixture (test_always_on_memory)` |
| `_finish_language_task` | `heartbeat_learning:137` | `_language_last_status, _language_learners, live_events` | `_language_last_status` | `_on_thought_done` | `fixture (test_live_events)` |
| `_cancel_language_task` | `heartbeat_learning:335 · heartbeat_lifecycle:136` | `_thought` | — | — | `shared` |
| `_language_due_at` | `heartbeat_learning:417 · heartbeat_lifecycle:394` | `_clock, _language_learners` | — | — | `shared` |
| `_maybe_summarize_working_memory` | — | `_available_organs, _call_organ, _clock, _maintenance_paused, _pending, _permissions, _stop_requested, _thought, _unanswered, _working_memory` | — | `_current_strategy` | `fixture (test_learning_progress)` |
| `_maybe_consolidate_memory` | `main_loop:694` | `_call_organ, _clock, _identity, _memory_consolidator, _reading` | — | `_current_strategy` | `fixture (test_daytime_consolidation)` |
| `_profile_refresh_allowed` | `heartbeat_learning:312` | `_halt_status, _maintenance_paused, _pending, _permissions, _reading, _stop_requested, _unanswered` | — | `_current_strategy` | `local` |
| `_maybe_refresh_profiles` | `main_loop:698` | `_available_organs, _call_organ, _profile_memory, _thought` | — | `_current_strategy, _profile_refresh_allowed` | `shared` |

## heartbeat_lifecycle

| Host method | Production references | Direct reads | Host assignments and collection mutations | Calls or callbacks | Review |
|---|---|---|---|---|---|
| `run` | `cli/chat_command:78 · cli/windows_launcher:247 · cli/worker:410` | `_clock, _config, _initiative, _language_maintenance, _memory_consolidator, _reflection, _stop_requested, _timeline` | `_last_user_contact, _last_user_contact_at` | `_wait_for_next_beat, beat, request_stop, shut_down` | `surface` |
| `request_stop` | `channels/terminal:211 · cli/chat_command:70,91 · cli/windows_launcher:207,286,291 · cli/worker:394,434 · heartbeat_lifecycle:110,314 · web/assemble:174` | `_conversation, _index_lifecycle, _platform_inbox, _reply_outbox, _sticker_followups, _stop_requested, _wake, live_events` | `_index_lifecycle, _reply_outbox, _sticker_followups, _stop_requested, _wake` | `_cancel_background_images, _cancel_emoji_label, _cancel_language_maintenance, _cancel_language_task, _cancel_random_actions, _cancel_social_tasks, _interrupt_inbox` | `surface` |
| `wake_up` | — | `_clock, _config, _initiative, _language_maintenance, _memory_consolidator, _reflection, _timeline` | `_last_user_contact, _last_user_contact_at` | — | `harness (test_acceptance)` |
| `_restore_hormones` | `heartbeat_lifecycle:197` | `_hormones, _mood` | — | — | `local` |
| `_record_identity_changes` | `heartbeat_lifecycle:196` | `_identity_history, _timeline` | `_identity_changes, _timeline` | `_announced_version` | `local` |
| `_announced_version` | `heartbeat_lifecycle:266` | `_timeline` | — | — | `local` |
| `beat` | `heartbeat_lifecycle:106` | `_beat, _beat_lock, _phase` | — | — | `surface` |
| `shut_down` | `heartbeat_lifecycle:103` | `_beat_lock, _phase` | — | `_finish_shutdown, request_stop` | `surface` |
| `_finish_shutdown` | `heartbeat_lifecycle:317` | — | — | `_finalize_shutdown, _shut_down` | `local` |
| `_shut_down` | `heartbeat_lifecycle:324` | `_background_image_worker, _conversation, _emoji_maintenance, _index_lifecycle, _language_maintenance, _navigation, _pending_social, _phase, _social_observer, _sticker_followups` | `_phase, _shutdown_reason` | `_cancel_background_images, _collect_finished_judgments, _settle_thought_before_shutdown, _take_in_perceptions` | `local` |
| `finalize_shutdown` | `cli/chat_command:77 · cli/windows_launcher:240 · cli/worker:405` | `_beat_lock` | — | `_finalize_shutdown` | `surface` |
| `_finalize_shutdown` | `heartbeat_lifecycle:323,364` | `_phase, _shutdown_reason, _timeline, _unanswered` | `_phase` | `_flush_deferred_records` | `local` |
| `_on_thought_done → on_thought_done` | `heartbeat_learning:172 · thought_slot:40` | `_wake` | `_wake` | — | `shared` |
| `_wait_for_next_beat` | `heartbeat_lifecycle:116` | `_clock, _maintenance_paused, _typo_due, _wake` | `_wake` | `_has_language_organ, _language_due_at, seconds_until_next_beat` | `fixture (test_body_behaviors)` |
| `_settle_thought_before_shutdown` | `heartbeat_lifecycle:352` | `_config, _conversation, _maintenance_task, _thought` | — | `_collect_finished_thought, _record_abandoned` | `fixture (test_thought_deadline)` |
| `_record_abandoned` | `heartbeat_lifecycle:437 · heartbeat_outcomes:231` | `_config, _timeline` | — | `_collect_initiative, _deliver, _flush_deferred_records, _invalidate_judgments, _record_interrupted_round, _round_metadata` | `shared` |

## heartbeat_navigation

| Host method | Production references | Direct reads | Host assignments and collection mutations | Calls or callbacks | Review |
|---|---|---|---|---|---|
| `planner_ui_snapshot` | `web/timeline_api:687` | `_navigation` | — | — | `surface` |

## heartbeat_observation

| Host method | Production references | Direct reads | Host assignments and collection mutations | Calls or callbacks | Review |
|---|---|---|---|---|---|
| `describe_state` | `channels/terminal:131` | `_clock, _empathy_focus, _mood` | — | `_describe_agenda_counts, _describe_state, _mood_outcomes, _prepare_mood` | `surface` |
| `async_describe_state` | `web/timeline_api:686` | `_clock, _empathy_focus, _timeline` | — | `_async_prepare_mood, _describe_agenda_counts, _describe_state` | `surface` |
| `_describe_state` | `heartbeat_observation:288,297` | `_cognitive_state, _conversation, _downtime, _halt_status, _language, _pending, _reflection, _timezone, _unanswered` | — | `_describe_signals, _hormone_levels, language_learning_status` | `fixture (test_learning_progress)` |
| `_describe_signals` | `heartbeat_observation:312` | `_flow, _reading` | — | `vital_signs` | `local` |
| `is_replying_to` | `heartbeat_observation:571,574 · web/chat_api:101 · web/server:338` | `_halt_status, _platform_inbox, _stop_requested, _thought` | — | — | `surface` |
| `_read_body` | `main_loop:670` | `_body, _boredom_drive, _boredom_stimulation, _config, _initiative, _reading` | `_initiative, _reading` | — | `fixture (test_autonomous_inbox)` |
| `vital_signs` | `heartbeat_observation:358 · web/timeline_api:693` | `_body, _boredom_stimulation, _config, _flow, _platform_inbox, _reading` | — | `_conversation_pace, _session_enabled` | `surface` |
| `_record_body_sample` | `main_loop:718` | `_body, _clock, _cognitive_state, _last_sample_at, _pending, _reading, _samples, _unanswered` | `_last_sample_at` | — | `fixture (test_self_observation_h08)` |
| `_check_stress` | `main_loop:671` | `_body, _last_user_contact, _reading, _stress_alarmed, _timeline` | `_stress_alarmed, _stress_lowering` | `_deliver` | `shared` |
| `_describe_agenda_counts` | `heartbeat_observation:288,294` | `_agenda, _clock` | — | — | `local` |
| `_hormone_levels` | `heartbeat_flow:21 · heartbeat_observation:315,525` | `_clock, _hormones` | — | — | `fixture (test_dialogue_receipts)` |
| `_surprised` | `heartbeat_rounds:484` | `_clock, _empathy_focus, _hormones` | — | — | `fixture (test_dialogue_receipts)` |
| `_broadcast_cognitive_state` | `main_loop:717` | `_config, _empathy_focus, _feedback, _halt_status, _last_broadcast, _maintenance_paused, _observer, _reading, _timeline` | `_cognitive_state, _last_broadcast` | `_hormone_levels` | `fixture (test_self_observation_h08)` |
| `_update_live_pause` | `heartbeat_controls:131,183` | `_halt_status, _maintenance_paused, _stop_requested, live_events` | — | — | `shared` |
| `_publish_round_state` | `main_loop:716` | `_last_round_state, live_events` | `_last_round_state` | `_round_state` | `shared` |
| `_round_state` | `heartbeat_observation:556` | — | — | `_thought_conversation, is_replying_to` | `local` |

## heartbeat_outcomes

| Host method | Production references | Direct reads | Host assignments and collection mutations | Calls or callbacks | Review |
|---|---|---|---|---|---|
| `_collect_finished_thought` | `heartbeat_lifecycle:432 · main_loop:660` | `_conversation, _thought` | — | `_discard_inbox_thought` | `fixture (test_always_on_memory)` |
| `_collect_outcome` | `heartbeat_outcomes:136` | `_bound_arrivals, _clock, _config, _conversation, _empathy_focus, _exploration, _focus_memory, _halt_status, _hormones, _initiative, _memory_consolidator, _navigation, _nightly, _people_attention, _permissions, _phase, _planner_restarts, _platform_inbox, _reflection, _reply_outbox, _sinks, _thought_runtime, _timeline, _typos, _unanswered, _working_memory, history_retention, live_events` | `_navigation, _planner_restarts` | `_after_reply_delivery, _can_quote_reply, _chat_round_current, _clear_planner_restarts, _collect_initiative, _defer_record, _deliver, _deliver_reply, _finish_persona_review, _flush_deferred_records, _record_abandoned, _record_declined, _record_interrupted_round, _record_reply_reference, _record_round_delivery_block, _register_sticker_followup, _release_residence_batches, _requeue_reply, _round_metadata, _session_enabled, _submit_inbox, _take_in_perceptions, _thought_conversation, _typo_receipt, allows_emoji_delivery` | `fixture (test_conflict_receipts)` |

## heartbeat_rounds

| Host method | Production references | Direct reads | Host assignments and collection mutations | Calls or callbacks | Review |
|---|---|---|---|---|---|
| `idle_choices_snapshot` | `web/timeline_api:688` | `_impulses, _navigation, _thought_runtime` | — | — | `surface` |
| `memos_snapshot` | — | `_memo_runtime` | — | — | `public review` |
| `_conversation_pace` | `heartbeat_inbox:139 · heartbeat_observation:268 · main_loop:412` | `_config, _flow` | — | — | `fixture (test_flow_and_coupling)` |
| `_maybe_start_thought` | `heartbeat_rounds:128 · navigation_enter:98` | `_available_organs, _clock, _config, _conversation, _debouncers, _maintenance_paused, _navigation, _permissions, _platform_inbox, _priority_inbox_pending, _reading, _reply_outbox, _serial_organ_calls, _stop_requested, _thought, _timeline, _unanswered, _working_memory` | `_unanswered` | `_batch_wait_remaining, _clear_planner_restarts, _debounce_remaining, _decline_unanswered, _interrupt_inbox, _peek_reply_batch, _register_judgment, _reply_job, _residence_waiting_for_delivery, _schedule_background_images, _session_enabled` | `fixture (test_inbox_attention)` |
| `_decline_unanswered` | `heartbeat_rounds:241` | `_conversation, _unanswered` | — | `_deliver` | `local` |
| `_batch_wait_remaining` | `heartbeat_rounds:295,521` | `_body, _clock, _reading, _unanswered` | — | `_surprised` | `fixture (test_feedback_hormones)` |
| `seconds_until_next_beat` | `heartbeat_lifecycle:389` | `_body, _clock, _config, _conversation, _halt_status, _maintenance_paused, _navigation, _pending, _permissions, _platform_inbox, _reading, _reply_outbox, _sticker_followups, _stop_requested, _thought, _unanswered` | — | `_batch_wait_remaining, _debounce_remaining, _peek_reply_batch, _residence_waiting_for_delivery` | `surface` |
| `_debounce_remaining` | `heartbeat_rounds:320,522` | `_clock, _config, _debouncers` | — | — | `fixture (test_busy_group_debounce)` |
| `_current_strategy` | `associative_thoughts:127,137 · boredom_drive:323 · focus_runtime:206,233 · heartbeat_channels:231 · heartbeat_idle_tasks:97,247,406,428,440,459,467,625,630,650,659 · heartbeat_learning:136,205,272,292,308 · heartbeat_navigation:771 · heartbeat_rounds:739 · heartbeat_social:339 · impulse_runtime:171 · lobby_motives:272 · main_loop:558,703 · navigation_pages:133 · navigation_refresh:169 · reflection_runtime:95,170 · thought_runtime:105` | `_config, _reading, _stress_lowering` | — | — | `fixture (test_agenda_flow)` |
| `_reply_job` | `heartbeat_inbox:805 · heartbeat_rounds:393 · navigation_enter:156 · subagent_callbacks:154` | `_clock, _conversation, _focus_memory, _identity, _live_identity_changes, _memo_runtime, _navigation, _platform_inbox, _serial_organ_calls, _thought_runtime, _timezone, _unanswered` | `_live_identity_changes` | `_cancel_background_images, _conversation_job` | `fixture (test_callback_priority)` |
| `_conversation_job` | `heartbeat_idle_tasks:82 · heartbeat_rounds:579` | `_body, _conversation, _findings, _identity, _identity_changes, _interests, _live_identity_changes, _navigation, _reading` | — | `_affinity_for_context, _agenda_for_context, _async_prepare_mood, _can_quote_reply, _current_strategy, _downtime_for_context, _inbox_attention_enabled` | `fixture (test_draft_recall)` |
| `_agenda_for_context` | `heartbeat_rounds:778` | `_agenda, _agenda_hooks, _timeline` | — | — | `local` |
| `_downtime_for_context` | `heartbeat_lifecycle:217 · heartbeat_rounds:761` | `_body, _config, _downtime` | — | — | `shared` |

## heartbeat_social

| Host method | Production references | Direct reads | Host assignments and collection mutations | Calls or callbacks | Review |
|---|---|---|---|---|---|
| `on_social_notice` | `core/runtime:687` | `_platform_inbox, _timeline` | — | `_deliver_reply, allows_emoji_delivery, submit` | `surface` |
| `_schedule_chat_write (static)` | `heartbeat_channels:461,479` | — | — | — | `shared` |
| `_cancel_chat_rechecks` | `heartbeat_channels:479` | — | — | — | `shared` |
| `_observe_qq_social` | `heartbeat_channels:477` | `_clock, _config, _conversation, _pending_social, _permissions, _random_images_in_flight, _random_reactions_in_flight, _social_random, _social_receipts` | — | `_choose_duel, _choose_reaction, _start_social_task, allows_emoji_delivery` | `shared` |
| `_start_social_task` | `heartbeat_social:164,178` | `_pending_social` | `_pending_social` | — | `local` |
| `_social_observation_allowed` | `heartbeat_inbox:527,537,598 · main_loop:706` | `_conversation, _halt_status, _maintenance_paused, _stop_requested` | — | `_session_enabled` | `shared` |
| `_cancel_social_tasks` | `heartbeat_controls:99,149,194 · heartbeat_lifecycle:141` | `_pending_social, _social_observer` | `_social_observer` | — | `shared` |
| `_cancel_social_conversation` | `heartbeat_channels:475` | `_pending_social` | `_pending_social` | — | `shared` |
| `_cancel_random_actions` | `heartbeat_controls:100,150 · heartbeat_lifecycle:142` | `_config, _random_images_in_flight, _random_reactions_in_flight` | `_random_images_in_flight, _random_reactions_in_flight, _social_receipts` | — | `shared` |
| `_social_route_current` | `heartbeat_social:255,302` | `_platform_inbox` | — | `allows_emoji_delivery` | `local` |
| `_social_original_current (static)` | `heartbeat_social:261,311` | — | — | — | `local` |
| `_choose_reaction` | `heartbeat_social:164` | `_available_organs, _call_organ, _clock, _config, _conversation, _social_receipts` | — | `_deliver_random_social, _social_original_current, _social_route_current` | `local` |
| `_choose_duel` | `heartbeat_social:178` | `_clock, _config, _conversation, _identity, _social_random, _social_receipts` | — | `_current_strategy, _deliver_random_social, _social_original_current, _social_route_current` | `local` |
| `_deliver_random_social` | `heartbeat_social:284,344` | `_clock, _random_images_in_flight, _random_reactions_in_flight, _social_receipts, _timeline` | — | `_after_sticker_receipt, _deliver_reply, _record_discarded_reply` | `local` |

## heartbeat_trace

| Host method | Production references | Direct reads | Host assignments and collection mutations | Calls or callbacks | Review |
|---|---|---|---|---|---|
| `_read_background_image` | `main_loop:306` | `_conversation` | — | — | `shared` |
| `_describe_background_image` | `main_loop:307` | `_call_organ, _conversation` | — | — | `shared` |
| `_index_background_image` | `main_loop:308` | `_available_organs, _conversation` | — | — | `shared` |
| `_cancel_background_images` | `heartbeat_channels:88,329 · heartbeat_controls:143,190 · heartbeat_inbox:220 · heartbeat_lifecycle:132,338 · heartbeat_navigation:768 · heartbeat_rounds:570 · heartbeat_trace:121 · memory_clear:77` | `_background_image_worker` | `_background_image_scope, _background_image_worker` | — | `shared` |
| `_wait_for_background_images` | — | `_background_image_worker` | — | — | `fixture (test_background_image_runtime)` |
| `_schedule_background_images` | `heartbeat_rounds:440` | `_available_organs, _background_image_scope, _background_image_worker, _conversation` | `_background_image_scope` | `_cancel_background_images` | `shared` |
| `_round_metadata (static)` | `heartbeat_delivery:592 · heartbeat_lifecycle:515 · heartbeat_outcomes:566 · heartbeat_trace:268,302,315` | — | — | — | `shared` |
| `live_round_snapshot` | `web/timeline_api:853` | `_thought` | — | `_thought_conversation` | `surface` |
| `_record_background_images` | `main_loop:309` | `_background_images, _phase` | `_background_images` | `_append_background_image_trace, _defer_record` | `fixture (test_round_trace)` |
| `_append_background_image_trace` | `heartbeat_trace:220` | `_timeline` | — | — | `local` |
| `live_background_image_snapshot` | `web/timeline_api:620,691,856` | `_background_images` | — | — | `surface` |
| `_record_interrupted_round` | `heartbeat_controls:170 · heartbeat_lifecycle:496,506 · heartbeat_outcomes:212,222,285,293,372,382,398,401,408,413,418` | — | — | `_defer_timeline, _invalidate_judgments, _round_metadata` | `shared` |
| `_record_round_delivery_block` | `heartbeat_outcomes:509,530,626` | `_timeline` | — | `_round_metadata` | `shared` |
| `_record_declined` | `heartbeat_outcomes:488` | `_timeline` | — | `_round_metadata` | `shared` |
| `_defer_record` | `heartbeat_delivery:191,332,514,682,711 · heartbeat_outcomes:155,649,765,817,822,842 · heartbeat_trace:220,350 · initiative_receipts:54,72 · native_contact:70,101` | `_deferred_records, _wake` | `_deferred_records, _wake` | — | `fixture (test_initiative_inbox_recovery)` |
| `_defer_timeline` | `heartbeat_inbox:269 · heartbeat_trace:281` | `_timeline` | — | `_defer_record` | `shared` |
| `_flush_deferred_records` | `heartbeat_controls:210 · heartbeat_inbox:429 · heartbeat_lifecycle:372,507 · heartbeat_outcomes:469 · heartbeat_trace:361 · main_loop:628,657,661` | `_deferred_records` | `_deferred_records` | — | `fixture (test_draft_recall)` |
| `flush_channel_records` | — | `_beat_lock` | — | `_flush_deferred_records` | `harness (test_adopted_recall)` |

## heartbeat_typo_delivery

| Host method | Production references | Direct reads | Host assignments and collection mutations | Calls or callbacks | Review |
|---|---|---|---|---|---|
| `_typo_receipt` | `heartbeat_outcomes:731` | `_clock, _typo_due, _typos, _wake` | `_typo_due, _wake` | `_deliver_typo_correction` | `fixture (test_typo_generator)` |
| `_deliver_due_typo_corrections` | `main_loop:656` | `_clock, _typo_due` | `_typo_due` | — | `fixture (test_typo_generator)` |
| `_deliver_typo_correction` | `heartbeat_typo_delivery:45` | `_clock, _permissions, _timeline, _typo_due, _wake` | `_typo_due, _wake` | `_can_quote_reply, _deliver_reply` | `local` |

## subagent_callbacks

| Host method | Production references | Direct reads | Host assignments and collection mutations | Calls or callbacks | Review |
|---|---|---|---|---|---|
| `subagents_snapshot` | `web/timeline_api:694` | `_subagent_manager` | — | — | `surface` |
