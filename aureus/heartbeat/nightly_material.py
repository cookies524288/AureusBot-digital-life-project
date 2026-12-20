"""Project the day's real experiences without treating internal drafts as speech."""

from collections.abc import Callable, Iterable
from datetime import datetime

from aureus.common import BudgetCalendar
from aureus.heartbeat import events
from aureus.heartbeat.chat_history import ChatHistory, record_route
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_queries import ConversationKey, InboxMessage, authored_text
from aureus.heartbeat.perception import TrustLevel
from aureus.heartbeat.reply_records import INTERNAL_REPLY_RECORD
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery, TimelineRecord


def _reference(row: InboxMessage, owner: int | None) -> tuple[object, ...]:
    source = row.perception
    return (
        row.direction,
        source.route,
        source.sender_id,
        source.trust,
        source.visibility,
        owner,
        authored_text(source),
    )


class NightlySources:
    """Keep only source references for checking the material actually shown to an organ."""

    def __init__(self, history: ChatHistory, allowed: Callable[[ConversationKey], bool]) -> None:
        self.history = history
        self.allowed = allowed
        self._expected: dict[int, tuple[object, ...]] = {}
        self.friend_allowed: Callable[[int], bool] | None = None
        self.diary_allowed: Callable[[], bool] | None = None
        self._friends: set[int] = set()
        self._uses_diary = False
        self.reflection_current: Callable[[TimelineRecord], bool] | None = None
        self._reflections: list[TimelineRecord] = []
        self._local_messages: set[int] = set()

    def _owner(self, row: InboxMessage) -> int | None:
        key, perception = row.conversation, row.perception
        people = self.history.people
        if people is None:
            return None
        if row.direction == "outgoing":
            if key.kind != "private" or perception.sender_id != key.account_id:
                return None
            person = people.find("qq", key.recipient_id)
            return person.id if person and person.is_user else None
        if key.kind == "private" and key.recipient_id != perception.sender_id:
            return None
        person = people.find("qq", perception.sender_id)
        if person is None or perception.sender_id == key.account_id:
            return None
        if perception.trust is TrustLevel.VERIFIED_USER:
            if key.kind != "private" or key.temporary_group_id or not person.is_user:
                return None
        elif perception.trust is not TrustLevel.VERIFIED_CONTACT:
            return None
        return person.id

    def _permitted(self, row: InboxMessage) -> bool:
        return (
            row.conversation.platform == "qq"
            and self.allowed(row.conversation)
            and self.history.allows(row.conversation)
        )

    def incoming(self, row: InboxMessage) -> TimelineRecord | None:
        """Validate the account and current authored original for a previously heard item."""
        if row.direction != "incoming" or not self._permitted(row):
            return None
        owner = self._owner(row)
        if owner is None or not (text := authored_text(row.perception)):
            return None
        view = inbox_message_to_record(row)
        view.metadata["person_id"] = owner
        self._expected[row.id] = _reference(row, owner)
        return view.model_copy(update={"content": text})

    def project(
        self, records: list[TimelineRecord], since: datetime, through: datetime, limit: int
    ) -> list[TimelineRecord]:
        """Read heard originals and match delivered QQ parts to their platform receipts."""
        store = self.history.store
        if store is None:
            return []
        heard = {row.id: row for row in store.heard_messages(since, through, limit)}
        # Older installations have no dedicated receipts. Never infer attention from
        # the read-through cursor: it also advances when muted or skipping a busy backlog.
        linked: set[int] = set()
        historical: dict[int, TimelineRecord] = {}
        deliveries: dict[tuple[ConversationKey, str], TimelineRecord] = {}
        for record in records:
            metadata = record.metadata
            refs = metadata.get("in_reply_to_inbox_ids")
            if isinstance(refs, list) and record.actor_type in (ActorType.ME, ActorType.SYSTEM):
                linked.update(item for item in refs if type(item) is int)
            if metadata.get("channel") != "qq":
                continue
            key = record_route(record)
            if key is None:
                continue
            if (
                record.event_type == events.EVENT_REPLY_DELIVERED
                and record.actor_type is ActorType.ME
            ):
                if message_id := metadata.get("message_id"):
                    deliveries.setdefault((key, message_id), record)
            elif (
                record.event_type == events.EVENT_MESSAGE
                and record.actor_type in (ActorType.USER, ActorType.PERSON)
                and type(identifier := metadata.get("inbox_message_id")) is int
            ):
                historical[identifier] = record
        missing = linked.union(historical) - heard.keys()
        for identifier, row in store.get_messages_by_ids(sorted(missing)[-limit:]).items():
            prior = historical.get(identifier)
            if identifier in linked or (
                prior is not None
                and record_route(prior) == row.conversation
                and prior.visibility is row.perception.visibility
                and prior.actor_id == row.perception.sender_id
                and row.perception.route is not None
                and prior.metadata.get("message_id") == row.perception.route.message_id
            ):
                heard[identifier] = row
        result = []
        for row in heard.values():
            if row.direction != "incoming" or not since <= row.timestamp <= through:
                continue
            if view := self.incoming(row):
                result.append(view)
        originals = store.find_platform_messages(deliveries)
        for key, record in deliveries.items():
            row = originals.get(key)
            if (
                row is None
                or row.direction != "outgoing"
                or not self._permitted(row)
                or row.perception.sender_id != row.conversation.account_id
                or row.perception.visibility is not record.visibility
            ):
                continue
            owner = self._owner(row)
            meta = {**record.metadata, "inbox_message_id": row.id}
            if owner is None or row.conversation.temporary_group_id:
                meta.pop("to_user", None)
            result.append(
                record.model_copy(update={"event_type": events.EVENT_MESSAGE, "metadata": meta})
            )
            self._expected[row.id] = _reference(row, owner)
        return result

    def retain(self, records: Iterable[TimelineRecord]) -> None:
        """Ignore records removed by eligibility checks and the prompt length budget."""
        ids = set()
        for row in records:
            ids.add(row.metadata.get("inbox_message_id"))
            if row.event_type == events.EVENT_MESSAGE and row.metadata.get("channel") != "qq":
                self._local_messages.add(row.id)
            if row.event_type == events.EVENT_DIARY_WRITTEN:
                self._uses_diary = True
            if row.event_type == events.EVENT_NIGHTLY_REFLECTION:
                self._reflections.append(row)
            if (
                row.actor_type is ActorType.PERSON
                and type(pid := row.metadata.get("person_id")) is int
            ):
                self._friends.add(pid)
        self._expected = {key: value for key, value in self._expected.items() if key in ids}

    def current(self) -> bool:
        """Recheck selected originals, account assignments, route and friend permissions."""
        if any(
            not self.reflection_current or not self.reflection_current(row)
            for row in self._reflections
        ):
            return False
        if self._uses_diary and self.diary_allowed and not self.diary_allowed():
            return False
        if self.friend_allowed and any(not self.friend_allowed(pid) for pid in self._friends):
            return False
        if self._local_messages:
            hidden = self.history.timeline.cleared_chat_ids(min(self._local_messages))
            if self._local_messages.intersection(hidden):
                return False
        if not self._expected:
            return True
        store = self.history.store
        if store is None:
            return False
        originals = store.get_messages_by_ids(self._expected)
        for key, expected in self._expected.items():
            row = originals.get(key)
            if row is None or not self._permitted(row):
                return False
            person = self._owner(row)
            if _reference(row, person) != expected:
                return False
        return True


def day_records(
    timeline: TimelineDatabase,
    calendar: BudgetCalendar,
    now: datetime,
    limit: int,
    sources: NightlySources | None,
) -> list[TimelineRecord]:
    """Merge the two stores by actual time under the pre-existing daily limit."""
    start, _ = calendar.day_bounds(now)
    records = [
        row
        for row in timeline.query(TimelineQuery(latest=True, since_time=start, limit=limit))
        if start <= row.timestamp <= now
    ]
    # D433 exclusions apply only to Timeline IDs. Keep hidden receipts in the settlement
    # set so a clear cannot turn an older unmarked draft into a message.
    hidden = timeline.cleared_chat_ids(records[0].id) if records else frozenset()
    result = sources.project(records, start, now, limit) if sources is not None else []
    delivered = set()
    settled = {
        row.metadata.get("reply_id")
        for row in records
        if row.event_type in (events.EVENT_REPLY_DELIVERED, events.EVENT_REPLY_DELIVERY_FAILED)
    }
    for row in records:
        if row.id in hidden:
            continue
        meta = row.metadata
        if meta.get(INTERNAL_REPLY_RECORD) or row.event_type == events.EVENT_REPLY_DELIVERY_FAILED:
            continue
        if (
            row.event_type == events.EVENT_MESSAGE
            and row.actor_type is ActorType.ME
            and row.id in settled
        ):
            continue
        if meta.get("channel") == "qq" and row.event_type in (
            events.EVENT_REPLY_DELIVERED,
            events.EVENT_MESSAGE,
        ):
            continue
        if row.event_type == events.EVENT_REPLY_DELIVERED:
            key = (meta.get("reply_id", row.id), meta.get("segment"))
            if row.actor_type is not ActorType.ME or key in delivered:
                continue
            delivered.add(key)
            row = row.model_copy(update={"event_type": events.EVENT_MESSAGE})
        result.append(row)
    return sorted(result, key=lambda row: row.timestamp)[-limit:]
