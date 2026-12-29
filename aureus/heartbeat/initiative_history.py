"""从主动消息和回应结果还原次数、退避和等待，不合并残缺记录（D76、D78）。"""

from dataclasses import dataclass
from datetime import datetime

from aureus.common import BudgetCalendar, InitiativeConfig
from aureus.heartbeat import events
from aureus.heartbeat.inbox_contact import InitiativeContacts
from aureus.heartbeat.inbox_projection import effective_message_time
from aureus.heartbeat.initiative import USER_TARGET, InitiativeState
from aureus.heartbeat.reply_records import INTERNAL_REPLY_RECORD
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineQuery,
    TimelineRecord,
    VisibilityScope,
)

_RESTORE_LIMIT = 50


@dataclass(frozen=True)
class PendingInitiative:
    """Original outreach and its first eligible response, if any."""

    message: TimelineRecord
    answer_at: datetime | None
    inbox_id: int | None = None


@dataclass(frozen=True)
class InitiativeHistory:
    """Restored policy state and individual outstanding contacts for the target."""

    state: InitiativeState
    pending: tuple[PendingInitiative, ...] = ()
    last_send: datetime | None = None

    @property
    def message(self) -> TimelineRecord | None:
        """Most recent outstanding contact for single-window readers."""
        return self.pending[-1].message if self.pending else None

    @property
    def answer_at(self) -> datetime | None:
        """First eligible answer to the most recent outstanding contact."""
        return self.pending[-1].answer_at if self.pending else None


def read_initiative_history(
    timeline: TimelineDatabase,
    calendar: BudgetCalendar,
    now: datetime,
    config: InitiativeConfig,
    target_key: str = USER_TARGET,
) -> InitiativeHistory:
    """Recover pre-outbox contacts and confirmed deliveries under D437."""
    histories = read_initiative_histories(timeline, calendar, now, config)
    return histories.get(target_key, InitiativeHistory(InitiativeState()))


def _confirmed_messages(timeline: TimelineDatabase) -> list[TimelineRecord]:
    """Skip failed drafts without letting them evict earlier successful contacts."""
    confirmed: list[TimelineRecord] = []
    before: int | None = None
    receipts: dict[int, TimelineRecord] = {}
    while len(confirmed) < _RESTORE_LIMIT:
        drafts = timeline.query(
            TimelineQuery(
                event_type=events.EVENT_MESSAGE,
                actor_type=ActorType.ME,
                metadata={"initiative": True},
                latest=True,
                before_id=before,
                limit=_RESTORE_LIMIT,
            )
        )
        if not drafts:
            break
        for receipt in reversed(
            timeline.query(
                TimelineQuery(
                    event_type=events.EVENT_REPLY_DELIVERED,
                    metadata={"initiative": True},
                    since_id=drafts[0].id,
                    before_id=before,
                    limit=-1,
                )
            )
        ):
            receipts[receipt.metadata["reply_id"]] = receipt
        for draft in reversed(drafts):
            receipt = receipts.get(draft.id)
            if receipt is None:
                # Pre-outbox records were direct sends. Their original evidence remains valid.
                if not draft.metadata.get(INTERNAL_REPLY_RECORD):
                    confirmed.append(draft)
                continue
            stamp = receipt.metadata.get("confirmed_at")
            confirmed.append(
                draft.model_copy(
                    update={
                        "timestamp": datetime.fromisoformat(stamp) if stamp else receipt.timestamp,
                        "metadata": {
                            **draft.metadata,
                            "inbox_water": receipt.metadata.get("inbox_water"),
                            "receipt_id": receipt.id,
                        },
                    }
                )
            )
        if len(drafts) < _RESTORE_LIMIT:
            break
        before = drafts[0].id
    return list(reversed(confirmed[:_RESTORE_LIMIT]))


def read_initiative_histories(
    timeline: TimelineDatabase,
    calendar: BudgetCalendar,
    now: datetime,
    config: InitiativeConfig,
    contacts: InitiativeContacts | None = None,
) -> dict[str, InitiativeHistory]:
    """Restore the same bounded window for all targets, including quiet conversations."""
    messages = _confirmed_messages(timeline)
    results = timeline.query(
        TimelineQuery(event_type=events.EVENT_INITIATIVE_RESULT, latest=True, limit=_RESTORE_LIMIT)
    )
    considered = timeline.query(
        TimelineQuery(
            event_type=events.EVENT_INITIATIVE_CONSIDERED, latest=True, limit=_RESTORE_LIMIT
        )
    )
    last_send = messages[-1].timestamp if messages else None
    day = calendar.day_of(now)
    count = sum(calendar.day_of(message.timestamp) == day for message in messages)
    if len(messages) == _RESTORE_LIMIT and calendar.day_of(messages[0].timestamp) == day:
        count = max(count, config.max_per_day)
    keys = dict.fromkeys([USER_TARGET, *map(_target_key, messages + considered + results)])
    return {
        key: _history_for(
            timeline,
            now,
            key,
            contacts,
            [message for message in messages if _target_key(message) == key],
            [result for result in results if _target_key(result) == key],
            [entry for entry in considered if _target_key(entry) == key],
            count,
            last_send,
        )
        for key in keys
    }


def _owner_reply(record: TimelineRecord, contacts: InitiativeContacts) -> bool:
    # D285 recorded some owner replies without transport fields. They settle the
    # pending outcome but provide no destination for a subsequent message.
    if not record.metadata:
        return (
            record.actor_type is ActorType.USER
            and record.visibility is VisibilityScope.USER_ONLY
            and not record.actor_id
            and bool(record.content.strip())
        )
    return contacts.local_contact(record) is not None


def _history_for(
    timeline: TimelineDatabase,
    now: datetime,
    target_key: str,
    contacts: InitiativeContacts | None,
    targets: list[TimelineRecord],
    target_results: list[TimelineRecord],
    considered: list[TimelineRecord],
    count: int,
    last_send: datetime | None,
) -> InitiativeHistory:
    settled = {result.metadata["message_id"] for result in target_results}
    # Only groups can send again before the previous response window closes.
    candidates = targets if target_key.startswith("group:") else targets[-1:]
    pending = [message for message in candidates if message.id not in settled]
    by_id = {message.id: message for message in targets}
    answers: list[TimelineRecord] = []
    if targets and (target_key == USER_TARGET or contacts is None or contacts.inbox is None):
        query = TimelineQuery(
            event_type=events.EVENT_MESSAGE,
            actor_type=ActorType.USER if target_key == USER_TARGET else ActorType.PERSON,
            metadata={} if target_key == USER_TARGET else {"initiative_target": target_key},
            since_id=targets[0].id,
            without_metadata=("initiative", "qq_social_notice"),
            latest=True,
        )
        answers = timeline.query(query)
        if len(answers) == query.limit:
            first_known_id = answers[0].id
            for message in pending:
                if message.id < first_known_id:
                    answers.extend(
                        timeline.query(
                            query.model_copy(update={"since_id": message.id, "latest": False})
                        )
                    )
        answers = [
            answer
            for answer in answers
            if answer.timestamp <= now
            and effective_message_time(answer) <= now
            and (contacts is None or target_key != USER_TARGET or _owner_reply(answer, contacts))
        ]
    # Group outcomes never create personal backoff, as in the live settlement path.
    if target_key.startswith("group:"):
        target_results = []
    latest = (
        contacts.inbox_contact(now, target_key, targets[0], latest=True)
        if contacts and targets and target_results and not target_results[-1].metadata["answered"]
        else None
    )
    streak = 0
    for result in reversed(target_results):
        sent = by_id.get(result.metadata["message_id"])
        if result.metadata["answered"] or (
            sent
            and (
                (latest and latest.timestamp > sent.timestamp)
                or any(
                    a.id > sent.metadata.get("receipt_id", sent.id)
                    and effective_message_time(a) >= sent.timestamp
                    for a in answers
                )
            )
        ):
            break
        streak += 1
    outstanding: list[PendingInitiative] = []
    for message in pending:
        response_times = [
            effective_message_time(a)
            for a in answers
            if a.id > message.metadata.get("receipt_id", message.id)
            and effective_message_time(a) >= message.timestamp
        ]
        answer_at = min(response_times, default=None)
        inbox_id = None
        if contacts and (first := contacts.inbox_contact(now, target_key, message, latest=False)):
            received = max(first.timestamp, message.timestamp)
            if answer_at is None or received < answer_at:
                answer_at, inbox_id = received, first.id
        outstanding.append(PendingInitiative(message, answer_at, inbox_id))
    return InitiativeHistory(
        InitiativeState(
            contacts_today=count,
            last_considered_at=considered[-1].timestamp if considered else None,
            unanswered_streak=streak,
            pending_since=pending[-1].timestamp if pending else None,
            last_sent_at=targets[-1].timestamp if targets else None,
            last_skipped_at=(
                considered[-1].timestamp
                if considered and considered[-1].metadata.get("decided") in ("skip", "failed")
                else None
            ),
        ),
        tuple(outstanding),
        last_send,
    )


def _target_key(record: TimelineRecord) -> str:
    value = record.metadata.get("initiative_target")
    return value if isinstance(value, str) else USER_TARGET
