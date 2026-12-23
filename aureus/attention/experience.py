"""Frozen projections shared by recent memory, the rolling summary and inspection (D499)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, NamedTuple

from aureus.attention.working_memory import speaker_fields
from aureus.common.qq_names import normalize_qq_name
from aureus.timeline import ActorType, TimelineRecord
from aureus.timeline.focus_memory import FocusActivityRow, FocusMemoryItemRow, focus_item_key

OBSERVATIONS_PER_GROUP = 5
type Selected = tuple[FocusMemoryItemRow, TimelineRecord]
type ExperienceKey = tuple[str, int]
type GroupKey = tuple[str, str, str, int]
type SummaryState = Literal["empty", "pending", "ready", "stale", "cleared", "error"]


_SQLITE_CURSOR_RANGE = 1 << 63


class WorkingRevision(NamedTuple):
    """Keep the old integer ordering for continuations that use the oldest exclusion cursor."""

    generation: int
    cursor: int

    def encode(self) -> int:
        """Order clear and visibility generations first, then positive SQLite row IDs."""
        return self.generation * _SQLITE_CURSOR_RANGE + self.cursor

    @classmethod
    def decode(cls, revision: int) -> WorkingRevision:
        """Recover the independent cursors before validating a frozen draft."""
        return cls(*divmod(revision, _SQLITE_CURSOR_RANGE))


class FocusChangedError(Exception):
    """The owner or a contributing source changed while taking a snapshot."""


class SummaryText(str):
    """Keep the typed fields of a display string without parsing a heading."""

    rolling: str
    reflection: str
    state: SummaryState
    updated_at: datetime | None
    identifier: int | None
    source_count: int

    def __new__(
        cls,
        rolling: str,
        reflection: str,
        state: SummaryState,
        identifier: int | None,
        updated_at: datetime | None,
        source_count: int,
    ) -> SummaryText:
        """Keep the typed components on this legacy view."""
        result = super().__new__(cls, combined_summary(rolling, reflection))
        result.rolling, result.reflection = rolling, reflection
        result.state, result.identifier = state, identifier
        result.updated_at, result.source_count = updated_at, source_count
        return result


class FocusRow(dict[str, object]):
    """Keep exact source identity on complete prompt rows, never in the JSON body."""

    def __init__(self, member: Experience, data: dict[str, object]) -> None:
        super().__init__(data)
        self.member = member


@dataclass(frozen=True, slots=True)
class Experience:
    """A displayable observation with stable source links held outside its prose."""

    key: ExperienceKey
    kind: str
    admitted_at: datetime
    observed_at: datetime
    actor: str
    attribution: str
    status: str
    source_label: str
    text: str
    occurred_at: datetime | None = None
    parent_key: ExperienceKey | None = None
    subject_key: ExperienceKey | None = None
    reason: str = ""
    selection_source: str = ""
    activity_position: int = 0
    actor_type: ActorType | None = None
    verified_inbox_id: int | None = None
    evidence_keys: tuple[ExperienceKey, ...] = ()
    group: GroupKey | None = None
    speaker: str = ""
    card: str = ""
    observer: str = ""
    recipient: str = ""
    thread: str = ""
    message_id: str = ""

    def as_row(self, *, summary: bool = False) -> dict[str, object]:
        """Render the same speaker, observation time, result and body in both prompts."""
        time = self.occurred_at or self.observed_at
        row: dict[str, object] = {
            "id" if summary else "record_id": self.key[1],
            "source_kind": self.key[0],
            "time": time.isoformat(),
            "speaker": self.speaker,
            "content": self.text,
            "why": self.reason,
            "source": self.source_label,
        }
        if self.actor:
            row["sender_id"] = self.actor
        if self.card:
            row["sender_group_card"] = self.card
        if self.kind.startswith("qzone_"):
            del row["time"]
            row.update(
                type=self.kind,
                account_id=self.observer,
                feed_id=self.thread,
                published_at=self.occurred_at.isoformat() if self.occurred_at else None,
                viewed_at=self.observed_at.isoformat(),
            )
            if self.recipient:
                row["recipient_id"] = self.recipient
            if self.parent_key:
                row["branch_id"] = self.parent_key[1]
            if self.subject_key:
                row["post_id"] = self.subject_key[1]
        elif self.status != "observed":
            row.update(type=self.kind, status=self.status)
            if self.observer:
                row["account_id"] = self.observer
            if self.thread:
                row["feed_id"] = self.thread
            if self.subject_key:
                row["observation_id"] = self.subject_key[1]
        elif summary:
            row["type"] = self.kind
        if self.message_id and not summary:
            row["message_id"] = self.message_id
        return row if summary else FocusRow(self, row)

    def activity_row(self) -> dict[str, object]:
        """Never expose an internal join key or the versioned activity payload."""
        return {
            "timestamp": self.observed_at.isoformat(),
            "kind": self.kind,
            "summary": self.text,
            "scope_label": self.source_label,
        }


@dataclass(frozen=True, slots=True)
class ExperienceGroup:
    """A capacity unit. New Qzone visits use their immutable observation ordinal."""

    members: tuple[Experience, ...]
    protected: bool


@dataclass(frozen=True, slots=True)
class FocusSnapshot:
    """One read, including the independent source revision and clear generation."""

    groups: tuple[ExperienceGroup, ...]
    activities: tuple[Experience, ...]
    capacity: int
    retain: int
    revision: int | None
    generation: int
    state: SummaryState
    rolling_text: str
    reflection_text: str
    summary_id: int | None
    updated_at: datetime | None
    source_count: int

    @property
    def summary(self) -> SummaryText:
        """Preserve the labelled historical adapter. Only rolling_text recurs."""
        return SummaryText(
            self.rolling_text,
            self.reflection_text,
            self.state,
            self.summary_id,
            self.updated_at,
            self.source_count,
        )

    @property
    def rows(self) -> tuple[dict[str, object], ...]:
        """Project all complete groups in admission order."""
        return tuple(member.as_row() for group in self.groups for member in group.members)

    @property
    def protected_count(self) -> int:
        """Expand the protected suffix to count original bodies for fitting."""
        return sum(len(group.members) for group in self.groups if group.protected)


def combined_summary(rolling: str, reflection: str) -> str:
    """Only a display operation, never an input for automatic acquisition."""
    if not reflection:
        return rolling
    return "\n\n".join(part for part in (f"【自主反思】\n{reflection}", rolling) if part)


def _reference(record: TimelineRecord, role: str) -> ExperienceKey | None:
    data = record.metadata
    offset = data.get(f"{role}_observation_offset")
    identifier = data.get(f"{role}_observation_id")
    if data.get("observation_batch") and type(offset) is int and 0 < offset < record.id:
        identifier = record.id - offset
    if type(identifier) is int and 0 < identifier < record.id:
        return "timeline", identifier
    return None


def observation_group(record: TimelineRecord) -> GroupKey | None:
    """Legacy and unrelated observations each keep a separate slot."""
    data = record.metadata
    batch, chunk = data.get("observation_batch"), data.get("observation_chunk")
    if record.event_type == "qzone_feed_read" and batch and type(chunk) is int and chunk >= 0:
        return data["account_id"], data["id"], batch, chunk
    return None


def grouped(rows: Sequence[Selected]) -> list[list[Selected]]:
    """Keep the persisted chunk ordinal when earlier members disappear (D499)."""
    result: list[list[Selected]] = []
    previous: GroupKey | None = None
    for row in rows:
        group = observation_group(row[1])
        if group is None or group != previous:
            result.append([])
        result[-1].append(row)
        previous = group
    return result


@dataclass(slots=True)
class FocusWindow:
    """Share the page boundary and complete group rule across sync and async readers."""

    capacity: int
    groups: list[list[Selected]]
    before: FocusMemoryItemRow | None = None

    @property
    def limit(self) -> int:
        """Read at most five members per slot when another page is required."""
        if self.before is None or self.capacity < 0:
            return self.capacity
        return self.capacity * OBSERVATIONS_PER_GROUP

    def add(
        self, items: list[FocusMemoryItemRow], records: Sequence[TimelineRecord | None]
    ) -> bool:
        """Prepend one older page. Return true when the retained suffix is complete."""
        page = grouped(
            [
                (item, record)
                for item, record in zip(items, records, strict=True)
                if record is not None
            ]
        )
        if (
            page
            and self.groups
            and (key := observation_group(page[-1][-1][1])) is not None
            and key == observation_group(self.groups[0][0][1])
        ):
            self.groups[0][:0] = page.pop()
        self.groups[:0] = page
        if self.capacity < 0:
            return True
        if (
            len(items) < self.limit
            or len(self.groups) > self.capacity
            or (
                len(self.groups) == self.capacity
                and observation_group(self.groups[0][0][1]) is None
            )
        ):
            self.groups = self.groups[-self.capacity :]
            return True
        self.before = items[0]
        return False


def experience(item: FocusMemoryItemRow, record: TimelineRecord) -> Experience:
    """Project a selected original. Never copy text from the current mutable Qzone page."""
    data = record.metadata
    source = item["scope_label"]
    if data.get("channel") == "qq" and data.get("message_type") == "group":
        source = normalize_qq_name(data.get("conversation_name")) or source
    fields = speaker_fields(record)
    actor, speaker = fields.get("sender_id", ""), fields["speaker"]
    subject = parent = group = None
    occurred: datetime | None = record.timestamp
    observed = record.timestamp
    kind = record.event_type
    status = "observed"
    text = record.content
    observer = recipient = thread = ""
    if record.event_type == "qzone_feed_read":
        kind = "qzone_comment" if data.get("message_id") else "qzone_post"
        if data.get("nested"):
            kind = "qzone_reply"
        if data.get("observed_at"):
            observed = datetime.fromisoformat(data["observed_at"])
        published = data.get("published_at")
        occurred = datetime.fromisoformat(published) if published else None
        subject = _reference(record, "root")
        parent = _reference(record, "parent")
        group = observation_group(record)
        observer = data.get("account_id", "")
        thread = data.get("id", "")
        recipient = data.get("recipient_id", "")
        text = text or "〔无文字正文〕"
    elif action := data.get("action_memory"):
        if not isinstance(action, dict) or action.get("version") != 1:
            raise ValueError(f"无法识别的行动记忆版本，记录 {record.id}")
        kind, status, text = action["action"], action["status"], action["text"]
        if kind in {"like", "unlike", "post", "comment", "delete"}:
            observer, thread = action.get("account_id", ""), action.get("target", "")
        if type(identifier := action.get("observation_id")) is int:
            subject = ("timeline", identifier)
    elif data.get("received_at"):
        observed = datetime.fromisoformat(data["received_at"])
    key = focus_item_key(item)
    return Experience(
        key=key,
        kind=kind,
        admitted_at=datetime.fromisoformat(item["created_at"]) if item["created_at"] else observed,
        occurred_at=occurred,
        observed_at=observed,
        actor=actor,
        attribution=f"{speaker}（{actor}）" if actor and actor != speaker else speaker,
        status=status,
        source_label=source,
        text=text,
        parent_key=parent,
        subject_key=subject,
        reason=item["why"],
        selection_source=item["source"],
        actor_type=record.actor_type,
        verified_inbox_id=data.get("verified_inbox_id"),
        evidence_keys=tuple(k for k in (key, subject, parent) if k),
        group=group,
        speaker=speaker,
        card=fields.get("sender_group_card", ""),
        observer=observer,
        recipient=recipient,
        thread=thread,
        message_id=data.get("message_id", "") if thread else "",
    )


def recent_activities(
    items: Sequence[FocusActivityRow], selected: set[ExperienceKey]
) -> tuple[Experience, ...]:
    """Activities are safe continuations. They never supply independent outcome evidence."""
    return tuple(
        Experience(
            key=("activity", row["id"]),
            kind=row["kind"],
            admitted_at=datetime.fromisoformat(row["timestamp"]),
            observed_at=datetime.fromisoformat(row["timestamp"]),
            actor="me",
            attribution="我",
            status="transient",
            source_label=row["scope_label"] or "",
            text=row["summary"],
            activity_position=len(items) - index,
            evidence_keys=(("timeline", row["receipt_id"]),) if "receipt_id" in row else (),
        )
        for index, row in enumerate(items)
        if ("timeline", row.get("receipt_id", 0)) not in selected
    )
