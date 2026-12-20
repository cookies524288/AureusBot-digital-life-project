# Heartbeat Timeline Events

This page is generated from declarations. Run `uv run python scripts/export_handbook.py` to update it. [Handbook index](README.md)

`TimelineRecord.event_type` records the event kind. Heartbeat producers and consumers share the [event constants](../../aureus/heartbeat/events.py). Only events with [effective activity completion evidence](behavior.md) reset global boredom.

| Persisted label | Python constant |
|---|---|
| `agenda_added` | `EVENT_AGENDA_ADDED` |
| `agenda_closed` | `EVENT_AGENDA_CLOSED` |
| `agenda_due` | `EVENT_AGENDA_DUE` |
| `background_images` | `EVENT_BACKGROUND_IMAGES` |
| `boredom_relieved` | `EVENT_BOREDOM_RELIEVED` |
| `boredom_triggered` | `EVENT_BOREDOM_TRIGGERED` |
| `cognitive_state` | `EVENT_COGNITIVE_STATE` |
| `context_trimmed` | `EVENT_CONTEXT_TRIMMED` |
| `daytime_consolidation` | `EVENT_DAYTIME_CONSOLIDATION` |
| `diary_failed` | `EVENT_DIARY_FAILED` |
| `diary_written` | `EVENT_DIARY_WRITTEN` |
| `emergency_resume` | `EVENT_EMERGENCY_RESUME` |
| `emergency_stop` | `EVENT_EMERGENCY_STOP` |
| `empathy` | `EVENT_EMPATHY` |
| `exploration_result` | `EVENT_EXPLORATION_RESULT` |
| `exploration_started` | `EVENT_EXPLORATION_STARTED` |
| `hormone_triggered` | `EVENT_HORMONE_TRIGGERED` |
| `identity_changed` | `EVENT_IDENTITY_CHANGED` |
| `initiative_considered` | `EVENT_INITIATIVE_CONSIDERED` |
| `initiative_result` | `EVENT_INITIATIVE_RESULT` |
| `inner_monologue` | `EVENT_INNER_MONOLOGUE` |
| `interest_changed` | `EVENT_INTEREST_CHANGED` |
| `judgment` | `EVENT_JUDGMENT` |
| `message` | `EVENT_MESSAGE` |
| `mood_caution_changed` | `EVENT_MOOD_CAUTION_CHANGED` |
| `nightly_reflection` | `EVENT_NIGHTLY_REFLECTION` |
| `organ_call_abandoned` | `EVENT_ORGAN_CALL_ABANDONED` |
| `persona_changed` | `EVENT_PERSONA_CHANGED` |
| `persona_review_failed` | `EVENT_PERSONA_REVIEW_FAILED` |
| `persona_unchanged` | `EVENT_PERSONA_UNCHANGED` |
| `planning_interrupted` | `EVENT_PLANNING_INTERRUPTED` |
| `proactive_shared` | `EVENT_PROACTIVE_SHARED` |
| `qq_profile_like` | `EVENT_QQ_PROFILE_LIKE` |
| `qzone_action` | `EVENT_QZONE_ACTION` |
| `qzone_feed_read` | `EVENT_QZONE_FEED_READ` |
| `recall_feedback` | `EVENT_RECALL_FEEDBACK` |
| `recall_reply_delivered` | `EVENT_RECALL_REPLY_DELIVERED` |
| `reflection_attempt` | `EVENT_REFLECTION_ATTEMPT` |
| `reply_declined` | `EVENT_REPLY_DECLINED` |
| `reply_delivered` | `EVENT_REPLY_DELIVERED` |
| `reply_delivery_failed` | `EVENT_REPLY_DELIVERY_FAILED` |
| `reply_reference` | `EVENT_REPLY_REFERENCE` |
| `self_check` | `EVENT_SELF_CHECK` |
| `session_note_changed` | `EVENT_SESSION_NOTE_CHANGED` |
| `shut_down` | `EVENT_SHUT_DOWN` |
| `tool_called` | `EVENT_TOOL_CALLED` |
| `woke_up` | `EVENT_WOKE_UP` |
