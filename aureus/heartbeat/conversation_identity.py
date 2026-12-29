"""Match authenticated speakers and synthetic proactive destinations."""

from aureus.heartbeat.chat_history import record_route
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.perception import TrustLevel
from aureus.people import Person
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope

PROACTIVE_ENTRY_EVENTS = frozenset({"conversation_opened", "conversation_recheck"})


def _is_proactive_entry(record: TimelineRecord) -> bool:
    """Return True for synthetic id=0 proactive entry markers (never inbound events)."""
    return (
        record.id == 0
        and record.actor_type is ActorType.SYSTEM
        and record.event_type in PROACTIVE_ENTRY_EVENTS
    )


def _profile_account_of(record: TimelineRecord) -> str | None:
    """Return the verified account key for profile lookup on inbound or proactive entry records."""
    if _is_proactive_entry(record):
        account = record.metadata.get("destination_account_id")
        return account if isinstance(account, str) and account else None
    return record.actor_id or None


def _profile_proactive_target(
    record: TimelineRecord, route: ConversationKey | None, person: Person
) -> bool:
    """Match an authorized private proactive destination without treating it as an inbound event."""
    if not _is_proactive_entry(record) or person.id != _person_id_of(record):
        return False
    account = _profile_account_of(record)
    if account is None:
        return False
    trust = record.metadata.get("trust")
    if route is None or route.kind == "local":
        return (
            person.is_user
            and trust == TrustLevel.VERIFIED_USER
            and record.visibility is VisibilityScope.USER_ONLY
            and record.metadata.get("channel") == "web"
            and account == "local"
        )
    if record_route(record) != route:
        return False
    if route.kind != "private" or route.temporary_group_id is not None:
        return False
    if route.recipient_id != account:
        return False
    if person.is_user:
        return trust == TrustLevel.VERIFIED_USER and record.visibility is VisibilityScope.USER_ONLY
    return trust == TrustLevel.VERIFIED_CONTACT and record.visibility is VisibilityScope.PRIVATE


def _person_id_of(record: TimelineRecord) -> int | None:
    """Return the recorded person ID, excluding boolean values."""
    person_id = record.metadata.get("person_id")
    if isinstance(person_id, int) and not isinstance(person_id, bool):
        return person_id
    return None


def _profile_speaker(record: TimelineRecord, route: ConversationKey | None, person: Person) -> bool:
    """Match the registered speaker without promoting group chat to owner authority."""
    if person.id != _person_id_of(record) or record.metadata.get("qq_social_notice"):
        return False
    if route is not None and route.kind != "local" and record_route(record) != route:
        return False
    trust = record.metadata.get("trust")
    # QQ authenticates the sender, but grants owner commands only in private chat.
    if not person.is_user or (route and route.platform == "qq" and route.kind == "group"):
        return record.actor_type is ActorType.PERSON and trust == TrustLevel.VERIFIED_CONTACT
    return (
        record.actor_type is ActorType.USER
        and trust == TrustLevel.VERIFIED_USER
        and (
            route is None
            or (
                route.kind in ("private", "local")
                and route.temporary_group_id is None
                and route.recipient_id == record.actor_id
            )
        )
    )


def _self_recall(text: str) -> bool:
    return "我说过" in text or (
        (
            any(
                word in text
                for word in (
                    "记得",
                    "记不记得",
                    "记住",
                    "还记着",
                    "什么",
                    "哪种",
                    "哪个",
                    "哪款",
                    "如何",
                )
            )
            or text.rstrip().endswith(("?", "？", "吗", "呢"))
        )
        and any(
            word in text
            for word in (
                "我的",
                "我喜欢",
                "我爱",
                "我讨厌",
                "我以前",
                "我之前",
                "我叫",
                "我最近",
                "我前几天",
                "我这几天",
                "我这段时间",
                "我在练",
                "我在学",
                "我平时",
                "我用",
                "我练",
            )
        )
    )
