"""从已知、获准的会话筛选主动发言对象（D338）。"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Literal

from aureus.common import InitiativeConfig
from aureus.heartbeat.inbox_store import ConversationKey, InboxConversation, InboxMessage
from aureus.heartbeat.initiative import USER_TARGET
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel
from aureus.heartbeat.social_observer import social_scope
from aureus.people import PeopleDirectory
from aureus.timeline import VisibilityScope

TargetKind = Literal["user", "friend", "group"]


@dataclass(frozen=True)
class ProactiveCandidate:
    """以真实的回投地址和事实材料为候选打分。"""

    target_kind: TargetKind
    destination: Perception
    person_id: int | None
    display_name: str
    reasons: tuple[str, ...] = ()
    conversation_affinity: int = 0
    personal_affinity: float = 0.0
    finding_id: int | None = None
    reflection_id: int | None = None

    @property
    def score(self) -> tuple[int, int, float]:
        """Use affinity only to break ties between equally motivated contacts."""
        return len(self.reasons), self.conversation_affinity, self.personal_affinity

    @property
    def channel(self) -> str:
        """返回用于投递的渠道。"""
        return self.destination.channel

    @property
    def route(self) -> MessageRoute | None:
        """返回平台会话的原回投路线。"""
        return self.destination.route

    @property
    def target_key(self) -> str:
        """按绑定用户、好友或群聊隔离退避。"""
        if self.target_kind == "user":
            return USER_TARGET
        if self.target_kind == "friend":
            return f"friend:{self.person_id}"
        return group_target(social_scope(self.destination))


def group_target(scope: ConversationKey) -> str:
    """群聊按完整平台路线隔离，免受个人退避影响。"""
    return f"group:{scope.language_scope_key()}"


def platform_candidates(
    now: datetime,
    config: InitiativeConfig,
    conversations: Iterable[InboxConversation],
    allowed: Callable[[ConversationKey], bool],
    people: PeopleDirectory | None,
    last_incoming: Callable[[ConversationKey], InboxMessage | None],
) -> list[ProactiveCandidate]:
    """只考虑已有真实收件箱记录且授权的普通私聊和群聊。"""
    result = []
    silent = timedelta(minutes=config.group_silent_minutes)
    for conversation in conversations:
        key = conversation.key
        if not allowed(key) or key.temporary_group_id is not None:
            continue
        original = last_incoming(key)
        if original is None:
            continue
        if key.kind == "group" and config.allow_groups:
            if now - original.timestamp < silent:
                continue
            kind, person_id = "group", None
        elif key.kind == "private" and config.allow_friends and people is not None:
            person = people.find(key.platform, key.recipient_id)
            if person is None or person.is_user or people.is_robot(person.id):
                continue
            kind, person_id = "friend", person.id
        else:
            continue
        result.append(
            ProactiveCandidate(
                kind,
                replace(
                    original.perception,
                    sender_id=key.recipient_id,
                    visibility=(
                        VisibilityScope.GROUP if kind == "group" else VisibilityScope.PRIVATE
                    ),
                    trust=TrustLevel.VERIFIED_CONTACT,
                    route=MessageRoute(key.account_id, key.kind, key.recipient_id, ""),
                ),
                person_id,
                conversation.name,
            )
        )
    return result
