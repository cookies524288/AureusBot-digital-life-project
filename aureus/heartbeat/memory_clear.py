"""Reset shared working memory and the requesting conversation's chat window (D433)."""

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from aureus.attention.working_memory import TASK, WorkingMemory
from aureus.heartbeat import thought_slot
from aureus.heartbeat.chat_history import clear_chat_window
from aureus.heartbeat.heartbeat_lifecycle import _cancel_focus_tasks
from aureus.heartbeat.heartbeat_navigation import LOBBY_TASK
from aureus.heartbeat.inbox_projection import record_source_kind
from aureus.heartbeat.perception import Perception
from aureus.heartbeat.social_observer import social_scope
from aureus.memory.summary_work import discard_sources
from aureus.timeline import ActorType
from aureus.timeline.database import PrivateEvent

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat


async def clear_working_memory(
    host: Heartbeat, source: Perception, *, before_id: int | None, hard: bool
) -> frozenset[int]:
    """Clear at intake under the beat lock, keeping chat and memory changes atomic."""
    limit = host._config.working_memory_capacity
    store = host.focus_memory_store
    memory = host._working_memory
    baseline = memory.clear_baseline() if memory is not None else None

    def change(
        connection: sqlite3.Connection,
    ) -> tuple[tuple[frozenset[int], PrivateEvent], list[PrivateEvent]]:
        ids = clear_chat_window(connection, source, before_id=before_id, limit=limit)
        discard_sources(
            connection,
            "timeline" if source.route is None else "inbox",
            ids,
            host._clock.now(),
            "cleared",
            image_owner=social_scope(source).language_scope_key() if source.route else None,
        )
        store.clear_active(connection)
        checkpoint = WorkingMemory.clear_checkpoint(
            connection,
            hard=hard,
            local_ids=ids if source.route is None else None,
            previous=baseline,
        )
        if source.channel == "qq" and ids:
            # A later QQ withdrawal can replace the inbox row's archived direction.
            checkpoint.metadata["cleared_inbox_ids"] = sorted(ids)
        events = [checkpoint]
        if hard:
            events.append(
                PrivateEvent(TASK, "", ActorType.USER, {"source": "focus", "cleared": True})
            )
        return (ids, checkpoint), events

    host._cancel_background_images(social_scope(source))
    host._focus_memory.invalidate_pending()
    _cancel_focus_tasks(host)
    ids, checkpoint = await host._timeline.audited_change(change)
    if memory is not None and memory.is_ready:
        memory.apply_clear(checkpoint)
    _retire_drafts(host, source, ids)
    await host._navigation.refresh_after_clear(social_scope(source))
    return ids


def _retire_drafts(host: Heartbeat, source: Perception, ids: frozenset[int]) -> None:
    """Drop stale material while retaining queued inputs for unrelated sessions."""
    key = social_scope(source)
    kind = "timeline" if source.route is None else "inbox"
    host._unanswered.remove(
        [
            heard
            for heard in host._unanswered
            if record_source_kind(heard.record) == kind and heard.record.id in ids
        ]
    )
    host._conversation.heuristic_prefetch.cancel_route(key)
    host._sticker_followups.cancel(key)
    thought = host._thought
    initiative = thought.initiative if thought else None
    if thought is not None and (
        thought.replying_to
        or thought.task.get_name() == LOBBY_TASK
        or (
            initiative is not None
            and initiative.destination is not None
            and social_scope(initiative.destination) == key
        )
    ):
        preserve = bool(
            thought.replying_to
            and thought.replying_to[-1].record.id > 0
            and social_scope(thought.replying_to[-1].perception) != key
        )
        host._discard_inbox_thought(
            thought, "工作记忆已清除，本轮未投递。", preserve_batch=preserve
        )
        if not preserve:
            thought_slot.cancel_requeue(host, thought)
    host._reply_outbox.clear_conversation(source)
