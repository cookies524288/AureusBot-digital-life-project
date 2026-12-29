"""Read bounded, independently recheckable experience for D442."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256

from aureus.agenda import AgendaStore, FindingStore
from aureus.common.web_identity import WEB_CHANNEL_NAME, WEB_USER_ID
from aureus.heartbeat import events
from aureus.heartbeat.inbox_projection import record_source_kind
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.nightly_material import NightlySources
from aureus.heartbeat.perception import TrustLevel
from aureus.heartbeat.recall import memory_entry
from aureus.heartbeat.reply_records import INTERNAL_REPLY_RECORD
from aureus.memory import HistoricalMemory, MemoryIndex
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineQuery,
    TimelineRecord,
    VisibilityScope,
)

# Limit recent messages separately so a busy conversation cannot obscure the diary.
_MAX_PER_SOURCE = 16
_MAX_ENTRY_CHARS = 320
_EXPERIENCES = (
    events.EVENT_EXPLORATION_RESULT,
    events.EVENT_AGENDA_CLOSED,
    events.EVENT_INITIATIVE_RESULT,
    events.EVENT_DIARY_WRITTEN,
)


@dataclass(frozen=True)
class Experience:
    """Keep the prompt excerpt separate from the full source fingerprint."""

    key: str
    text: str
    version: str
    diary: bool = False


def _version(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def _indexed_version(entry: HistoricalMemory) -> str:
    return _version(f"{entry.recorded_at} {entry.person_key} {entry.evidence} {entry.text}")


@dataclass(frozen=True)
class ReflectionMaterial:
    """Resolve and authorize typed references in their owning stores."""

    timeline: TimelineDatabase
    index: MemoryIndex | None
    findings: FindingStore | None
    sources: NightlySources
    allows: Callable[[ConversationKey], bool]
    agenda: AgendaStore | None

    def _experience(self, row: TimelineRecord) -> Experience | None:
        kind = row.event_type
        text = row.content
        key = f"timeline:{row.id}"
        if kind == events.EVENT_MESSAGE:
            if row.actor_type not in (ActorType.USER, ActorType.PERSON) or row.metadata.get(
                INTERNAL_REPLY_RECORD
            ):
                return None
            if record_source_kind(row) == "inbox":
                key = f"inbox:{row.id}"
            else:
                channel = row.metadata.get("channel")
                if (
                    channel not in (WEB_CHANNEL_NAME, "terminal")
                    or row.actor_type is not ActorType.USER
                    or row.actor_id != WEB_USER_ID
                    or row.visibility is not VisibilityScope.USER_ONLY
                    or row.metadata.get("trust") != TrustLevel.VERIFIED_USER.value
                    or row.metadata.get("account_id") is not None
                    or not self.allows(ConversationKey(channel, "", "local", row.actor_id))
                ):
                    return None
                people = self.sources.history.people
                if people is not None:
                    owner = people.find(channel, row.actor_id)
                    if (
                        not owner
                        or not owner.is_user
                        or row.metadata.get("person_id", owner.id) != owner.id
                    ):
                        return None
        elif kind not in _EXPERIENCES or row.actor_type is not ActorType.ME:
            return None
        elif kind == events.EVENT_INITIATIVE_RESULT:
            # The receipt for sharing a note must not become the next reason to reflect.
            # An actual reply is eligible through its own incoming original.
            identifier = row.metadata.get("message_id")
            if type(identifier) is int and any(
                receipt.metadata.get("reflection_id") is not None
                for receipt in self.timeline.query(
                    TimelineQuery(
                        event_type=events.EVENT_PROACTIVE_SHARED,
                        actor_type=ActorType.ME,
                        metadata={"message_id": identifier},
                    )
                )
            ):
                return None
        elif kind == events.EVENT_EXPLORATION_RESULT:
            if row.metadata.get("outcome") == "found":
                entry = memory_entry(row, people=None, findings=self.findings)
                if entry is None:
                    return None
                text = entry.text
            elif row.metadata.get("outcome") not in ("boring", "no_results"):
                return None
        if not text.strip():
            return None
        # Include the full original and attribution, even where the prompt clips a long passage.
        stamp = row.timestamp.isoformat()
        identity = (
            row.actor_type,
            row.actor_id,
            row.visibility,
            row.metadata.get("person_id"),
            row.metadata.get("account_id"),
            row.metadata.get("recipient_id"),
            row.metadata.get("message_id"),
            row.metadata.get("message_type"),
        )
        return Experience(
            key,
            f"[{stamp}] {kind} {text[:_MAX_ENTRY_CHARS]}",
            _version(f"{stamp} {identity} {text}"),
            kind == events.EVENT_DIARY_WRITTEN,
        )

    def select(self, now: datetime, hours: int) -> tuple[Experience, ...]:
        """Select unused recent evidence and supplementary open commitments."""
        start = now - timedelta(hours=hours)
        attempts = self.timeline.query(
            TimelineQuery(event_type=events.EVENT_REFLECTION_ATTEMPT, since_time=start, limit=-1)
        )
        used = {key for row in attempts for key in row.metadata["sources"]}
        records = self.timeline.query(
            TimelineQuery(
                event_types=_EXPERIENCES,
                actor_type=ActorType.ME,
                since_time=start,
                latest=True,
                limit=_MAX_PER_SOURCE,
            )
        )
        messages = self.timeline.query(
            TimelineQuery(
                event_type=events.EVENT_MESSAGE,
                actor_type=ActorType.USER,
                without_metadata=(INTERNAL_REPLY_RECORD,),
                since_time=start,
                latest=True,
                limit=_MAX_PER_SOURCE,
            )
        )
        hidden = self.timeline.cleared_chat_ids(messages[0].id) if messages else frozenset()
        records.extend(
            row for row in messages if row.id not in hidden and row.metadata.get("channel") != "qq"
        )
        # Only heard QQ originals and explicitly linked historical messages qualify.
        records.extend(self.sources.project(messages, start, now, _MAX_PER_SOURCE))
        candidates = [
            item
            for row in records
            if start <= row.timestamp <= now
            and (item := self._experience(row))
            and item.key not in used
        ]
        if self.index is not None:
            recent = self.index.recent_reflection_material(hours=hours)
            for entry in recent[-_MAX_PER_SOURCE:]:
                key = "memory:" + entry.source.encode()
                if key not in used and entry.text.strip():
                    candidates.append(
                        Experience(
                            key,
                            f"[{entry.recorded_at}] {entry.text[:_MAX_ENTRY_CHARS]}",
                            _indexed_version(entry),
                        )
                    )
        # Open commitments can contextualize an experience but never initiate a call.
        if candidates and self.agenda is not None:
            for todo in self.agenda.open_items()[:8]:
                key = f"agenda:{todo.id}"
                if key not in used:
                    candidates.append(Experience(key, todo.content, _version(todo.content)))
        return tuple(candidates)

    def current(self, evidence: Mapping[str, str]) -> bool:
        """Reopen only the selected originals, including after restart and later edits."""
        if not evidence:
            return False
        local = [int(k.removeprefix("timeline:")) for k in evidence if k.startswith("timeline:")]
        inbox = [int(k.removeprefix("inbox:")) for k in evidence if k.startswith("inbox:")]
        indexed = [k.removeprefix("memory:") for k in evidence if k.startswith("memory:")]
        current: dict[str, str] = {}
        if local:
            hidden = self.timeline.cleared_chat_ids(min(local))
            for row in self.timeline.get_many(local):
                if row.id not in hidden and (item := self._experience(row)):
                    current[item.key] = item.version
        store = self.sources.history.store
        if store is not None and inbox:
            for original in store.get_messages_by_ids(inbox).values():
                if (view := self.sources.incoming(original)) and (item := self._experience(view)):
                    current[item.key] = item.version
        if self.index is not None and indexed:
            for entry in self.index.recent_reflection_material(encoded=indexed):
                current["memory:" + entry.source.encode()] = _indexed_version(entry)
        if self.agenda is not None and any(k.startswith("agenda:") for k in evidence):
            for todo in self.agenda.open_items():
                current[f"agenda:{todo.id}"] = _version(todo.content)
        return all(current.get(key) == version for key, version in evidence.items())
