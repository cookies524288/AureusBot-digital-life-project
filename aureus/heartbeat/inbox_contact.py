"""从已有来信恢复绑定用户的主动联系通道（D338）。"""

from collections.abc import Collection

from aureus.heartbeat.events import EVENT_MESSAGE
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel
from aureus.people import PeopleDirectory
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery


def restore_last_user_contact(
    timeline: TimelineDatabase,
    people: PeopleDirectory,
    *,
    channels: Collection[str],
    limit: int = 200,
) -> Perception | None:
    """恢复仍绑定、已挂载通道上的最近一次用户私聊。"""
    accounts = set(people.user_accounts())
    records = timeline.query(
        TimelineQuery(event_type=EVENT_MESSAGE, actor_type=ActorType.USER, limit=limit, latest=True)
    )
    for record in reversed(records):
        metadata, sender = record.metadata, record.actor_id
        channel = metadata.get("channel")
        if (
            not isinstance(channel, str)
            or channel not in channels
            or (channel, sender) not in accounts
        ):
            continue
        if sender is None or metadata.get("trust") != TrustLevel.VERIFIED_USER.value:
            continue
        if metadata.get("direction", "in") != "in" or metadata.get("qq_social_notice"):
            continue
        route = None
        if metadata.get("message_type") is not None or channel == "qq":
            account, recipient, message = (
                metadata.get(key) for key in ("account_id", "recipient_id", "message_id")
            )
            if (
                metadata.get("message_type") != "private"
                or metadata.get("temporary_group_id") is not None
                or not isinstance(account, str)
                or not account
                or not isinstance(recipient, str)
                or recipient != sender
                or not isinstance(message, str)
            ):
                continue
            route = MessageRoute(account, "private", recipient, message)
        if record.content.strip():
            return Perception(
                channel, sender, record.content, record.visibility, TrustLevel.VERIFIED_USER, route
            )
    return None
