# Aureus Developer Handbook

Start from the task you want to accomplish, then follow the source links to inspect signatures and callers. Mechanism pages explain who owns state and who may write it; reference tables can be searched by code name.

| Task | Where to look | Searchable names |
|---|---|---|
| Inspect old session messages, adjust chat pacing, or extend planner tools | [Backend · Behavior and Activity](behavior.md) | `EffectiveActivity`, `stimulus_action`, `relieve` |
| Trace emotional judgment from a Planner action to private state changes | [Backend · Planner Tools](behavior.md#planner-tools) · [Settings](config.md#judge) | `judgment`, `others`, `toward_me`, `judge_allowed` |
| Check reply arguments and guidance on who is being addressed | [Backend · Planner Tools](behavior.md#planner-tools) | `reply`, `plan_task`, `monologue` |
| Follow a QQ Zone visit from entry through reading, selected messages and a public reply | [Backend · QQ Zone](behavior.md#qq-zone) · [Settings](config.md#qzone) | `visit_qzone`, `qzone_browse_feeds`, `include_read`, `message_id`, `qzone_post`, `qzone_comment` |
| Verify incoming-message evidence and execution permissions for session notes | [Backend · Behavior and Activity](behavior.md) | `PlannerSessionNotes`, `note_evidence_ref`, `SessionSettingsStore.bot_change` |
| Adjust cross-session handoff for high-priority messages | [Backend · Incoming Messages and Delivery](behavior.md#incoming-messages-and-delivery) | `priority_handoff_enabled`, `is_priority` |
| Check when a QQ typo correction is sent | [Incoming Messages and Delivery](behavior.md#incoming-messages-and-delivery), [Chinese typo settings](config.md#chinese_typo) | `_typo_receipt`, `recall_delay_seconds` |
| Trace incoming QQ emoji matches and background image recognition | [Incoming Messages and Delivery](behavior.md#incoming-messages-and-delivery) · [Vision settings](config.md#vision) | `InboxMedia.enrich`, `qq_emoji_inbound_match_enabled`, `exact_emoji_match`, `DeferredImage`, `ImageDescriptionWorker`, `InboxStore.get_visible_attachment` |
| Verify suspended-residence recovery and original time limits after a temporary cross-session handoff | [Backend · Incoming Messages and Delivery](behavior.md#incoming-messages-and-delivery) | `InboxAttention.has_suspended`, `resume_suspended` |
| Read QQ merged forwards, or work with channels, models, plugins, or background jobs | [Backend · Runtime and Extensions](backend.md#runtime-and-extensions) | `open_core`, `SafetyGateway`, `PluginContext`, `register_handler` |
| Diagnose slow text, graph or vector recall | [Backend](backend.md#state-and-source-records) · [Summary evidence](../../aureus/memory/summary_store.py) · [Vector search](../../aureus/memory/knowledge_vectors.py) | `search_summary_paragraphs`, `knowledge_summaries`, `runtime_graph_facts`, `find_vectors` |
| Check memory sources after a window change or delegated query | [Incoming Messages and Delivery](behavior.md#incoming-messages-and-delivery) · [Planner continuation](../../aureus/heartbeat/planner_continuation.py) | `RecallEvidence`, `require_continuation`, `check_recall` |
| Trace a blocked learning batch or a group review | [Backend](backend.md#state-and-source-records) · [Queue selection](../../aureus/heartbeat/language_runner.py) | `TrimmedLearner.batch`, `partition_learning_samples`, `PendingLearningBuffer.retire`, `curation_sources`, `jargon_candidates`, `jargon_support` |
| Check caption reuse in chat and summaries | [Backend](backend.md#state-and-source-records) · [Chat history](../../aureus/heartbeat/chat_history.py) | `attachment_notes`, `attachment_placeholders`, `RENDERED_ATTACHMENTS`, `SummaryMessage.image_context` |
| Trace saved images, caption search and index availability | [Backend](backend.md#state-and-source-records) · [Image Memory](frontend.md) · [Picture catalog](../../aureus/web/picture_catalog.py) | `prepare_picture_queries`, `browse_pictures`, `embedding_spaces.image`, `index_status`, `pictureIdentity`, `pictureIndexStatus` |
| Diagnose missing recall, summary delays, withdrawn learning evidence or unindexed pictures | [Backend · State and Source Records](backend.md#state-and-source-records) · [D401](../tasks/memory-learning-reliability.md) | `ConversationRecall.plan_material`, `natural_recall_chars`, `MemoryConsolidator`, `PlatformSummarySource`, `async_commit_summary_count`, `language_jargon_support`, `jargon_inference_current`, `JargonFilters`, `InboxImageIndex`, `read_attachment_note` |
| Find write and query entry points for messages, people, and long-term memory | [Backend · State and Source Records](backend.md#state-and-source-records) | `ConversationKey`, `TimelineQuery`, `PeopleDirectory`, `MemoryIndex` |
| Read timeline batches; revalidate platform originals in selected memories and rolling summaries | [Backend · State and Source Records](backend.md#state-and-source-records) | `TimelineDatabase.get_many`, `ChatHistory.project_many`, `FocusMemory`, `global_history_revision` |
| Inspect current-turn QQ notices and planner interruption after recall | [Backend · Incoming Messages and Delivery](behavior.md#incoming-messages-and-delivery) | `viewport_messages`, `sync_viewport_page`, `qq_recall` |
| Settle real dialogue feedback against original QQ inbox messages | [Backend · Incoming Messages and Delivery](behavior.md#incoming-messages-and-delivery) | `DialogueFeedback`, `message_high_water`, `has_dialogue_response` |
| Diagnose automatic indexing not starting, cancellation, and failures; maintain people overviews | [Backend · Runtime and Extensions](backend.md#runtime-and-extensions) | `IndexLifecycle`, `IndexSupervisor`, `PeopleDirectory.overview` |
| Diagnose thought-slot contention, cancellation, maintenance handoff, and result collection | [Backend · Runtime and Extensions](backend.md#runtime-and-extensions) | `thought_slot.start`, `Heartbeat.is_thinking`, `thought_slot.cancel`, `thought_slot.take_finished`, `cancel_maintenance_task` |
| Adjust pending Monitor to-do retention | [Backend · Effective Activity](behavior.md#effective-activity), [Runtime Configuration](config.md#heartbeat) | `thought_todo_retention_days`, `thought_todo_max_pending`, `OpenLoopStore` |
| Add monitoring metrics, show associative-thought to-dos, or refresh pages on notifications | [Backend · Web and Observability](backend.md#web-and-observability), [Frontend Handbook](frontend.md) | `WebAppContext`, `thought_todos`, `LiveEvent`, `useConsoleLive` |
| Find pages, code splitting, shared components, icons, theme packs, and motion | [Frontend · Console Development](frontend.md) | `consoleDestinations`, `monitorKeys`, `src/ui`, `tokens.css` |
| Add the shared top blur below fixed page controls | [Frontend · Components](frontend.md#components) | `ScrollEdge`, `ui-scroll-edge`, `ConsoleShell` |
| Compare current source with pending console assets | [Frontend · Console Development](frontend.md) | `build_console.py --check`, `--verify-only` |
| Build a release package with source and verify third-party notices | [Verification and Release](frontend.md#verification-and-release) | `release_source.py --wheel`, `console_notices.py`, `/console/source.zip` |
| Diagnose write-limit issues, check candidate environments and benchmark data, or run layered checks | [Backend · Web and Observability](backend.md#web-and-observability), [Development Guide](../11-dev-guide.md) | `WriteTiming`, `max_held_sample`, `bench-state.json`, `check_aureus_source`, `scripts.check_soak`, `max_window`, `peak_requests`, `loop_delay` |
| Find runtime option names, defaults, ranges, and effects | [Runtime Configuration Reference](config.md) | Configuration sections such as `body`, `heartbeat`, `qzone` |
| Find HTTP methods, paths, inputs, and outputs | [HTTP API Reference](http.md) | Methods, paths, request parameters, and response models |
| Find existing timeline event types and persisted strings | [Timeline Event Labels](events.md) | `EVENT_REPLY_DELIVERED`, `EVENT_BOREDOM_RELIEVED` |

## Integration Examples

- **Add an activity that relieves boredom:** First check existing labels and completion evidence on the behavior page, then find the execution entry point that actually produces a receipt. A success is settled only once. Compare with existing paths for browsing groups, Qzone, or delivered replies.
- **Add an adjustable console option:** Find its section in the configuration table, then declare the field's type, default, constraints, and UI metadata. Check how existing settings pages consume it. Verify at the mechanism's execution point that the switch or value actually changes behavior, then update the handbook.
- **Display a background-state change:** Find the read endpoint in the HTTP table and the change notification in the backend live topics, then reuse query keys and live subscriptions in the frontend. When data is fetched again, the read endpoint must still verify session permissions.

## Maintenance

1. Update affected mechanism descriptions, source links, and the index in the same change. When a feature spans frontend and backend, document each side's responsibility and link to the other side.
2. For HTTP contract changes, first run `uv run python scripts/export_openapi.py`, then run `uv run python scripts/export_handbook.py` to update reference pages. Verify with `uv run python scripts/export_openapi.py --check`, `uv run python scripts/export_handbook.py --check`, and `uv run python scripts/check_docs_hygiene.py`.
3. See the [decision topic index](../10-decisions.md) for architectural rationale, the [development guide](../11-dev-guide.md) for implementation conventions, and the [roadmap](../08-roadmap.md) for milestones and planned capabilities. Model routing, persona files, and runtime configuration are separate entry points; see [model management](../15-model-management.md), the [identity example](../../config/identity.example.toml), and [runtime configuration](config.md), respectively.
