"""从已有来信恢复绑定用户的主动联系通道（D338）。"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime
from functools import cached_property

from aureus.heartbeat.chat_history import record_route
from aureus.heartbeat.events import EVENT_MESSAGE
from aureus.heartbeat.inbox_projection import effective_message_time
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore
from aureus.heartbeat.initiative import USER_TARGET
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel
from aureus.heartbeat.proactive_candidates import group_target
from aureus.heartbeat.social_observer import social_scope
from aureus.people import PeopleDirectory
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery, TimelineRecord


@dataclass(frozen=True)
class InitiativeContacts:
    """Resolve target identity and current route access from original sources."""

    people: PeopleDirectory
    inbox: InboxStore | None
    allows: Callable[[ConversationKey], bool]

    @cached_property
    def accounts(self) -> frozenset[tuple[str, str]]:
        """Use one current owner binding set for a single wake-up."""
        return frozenset(self.people.user_accounts())

    def _routes(self, target: str, message: TimelineRecord | None) -> Iterator[ConversationKey]:
        if self.inbox is None:
            return
        if target == USER_TARGET:
            for channel, sender in self.accounts:
                if channel == "qq":
                    yield from self.inbox.private_routes(channel, sender)
            return
        key = record_route(message) if message else None
        if key is None or key.platform != "qq" or key.temporary_group_id is not None:
            return
        if key.kind == "group" and group_target(key) == target:
            yield key
        elif key.kind == "private":
            person = self.people.find(key.platform, key.recipient_id)
            if person and not person.is_user and target == f"friend:{person.id}":
                yield key

    def inbox_contact(
        self,
        now: datetime,
        target: str = USER_TARGET,
        message: TimelineRecord | None = None,
        *,
        latest: bool,
    ) -> InboxMessage | None:
        """Choose by original time across eligible routes, never by cross-store ID."""
        if self.inbox is None:
            return None
        trust = TrustLevel.VERIFIED_USER if target == USER_TARGET else TrustLevel.VERIFIED_CONTACT
        candidates = []
        for key in self._routes(target, message):
            if not self.allows(key):
                continue
            row = self.inbox.initiative_contact(
                key,
                trust,
                now,
                since=message.timestamp if message else None,
                after_id=message.metadata.get("inbox_water") if message else None,
                latest=latest,
            )
            if row:
                candidates.append(row)
        return (max if latest else min)(candidates, key=lambda row: row.timestamp, default=None)

    def local_contact(self, record: TimelineRecord) -> Perception | None:
        """Require the current binding and reject retired QQ timeline projections."""
        metadata, sender = record.metadata, record.actor_id
        channel = metadata.get("channel")
        if (
            record.actor_type is not ActorType.USER
            or not isinstance(channel, str)
            or (channel, sender) not in self.accounts
            or not record.content.strip()
            or metadata.get("trust") != TrustLevel.VERIFIED_USER
            or metadata.get("direction", "in") != "in"
            or metadata.get("qq_social_notice")
            or (channel == "qq" and self.inbox is not None)
        ):
            return None
        route = None
        if metadata.get("message_type") is not None or channel == "qq":
            key = record_route(record)
            message = metadata.get("message_id")
            if (
                key is None
                or key.kind != "private"
                or key.temporary_group_id is not None
                or key.recipient_id != sender
                or not isinstance(message, str)
            ):
                return None
            route = MessageRoute(key.account_id, "private", sender, message)
        contact = Perception(
            channel, sender, record.content, record.visibility, TrustLevel.VERIFIED_USER, route
        )
        return contact if self.allows(social_scope(contact)) else None


def restore_last_user_contact(
    timeline: TimelineDatabase,
    contacts: InitiativeContacts,
    now: datetime,
    *,
    limit: int = 200,
) -> tuple[Perception | None, datetime | None]:
    """恢复仍绑定、已挂载通道上的最近一次用户私聊。"""
    latest = contacts.inbox_contact(now, latest=True)
    records = timeline.query(
        TimelineQuery(event_type=EVENT_MESSAGE, actor_type=ActorType.USER, limit=limit, latest=True)
    )
    for record in reversed(records):
        if not (contact := contacts.local_contact(record)):
            continue
        at = effective_message_time(record)
        if at > now or record.timestamp > now:
            continue
        if latest is None or at >= latest.timestamp:
            return contact, at
        break
    return (latest.perception, latest.timestamp) if latest else (None, None)
