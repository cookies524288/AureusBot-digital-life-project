"""心跳分派前的消息地址和基本优先级（D312）。"""

from aureus.attention import (
    Priority,
)
from aureus.heartbeat.conversation import (
    _Heard,
)
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.perception import (
    Perception,
    TrustLevel,
)
from aureus.people import (
    Person,
)
from aureus.timeline import (
    ActorType,
)


def _actor_type_of(perception: Perception) -> ActorType:
    """确认是用户本人的记成用户，其余记成某个联系人（具体是谁看 metadata 里的 person_id）。"""
    if perception.trust is TrustLevel.VERIFIED_USER:
        return ActorType.USER
    return ActorType.PERSON


def _conversation_of(perception: Perception) -> tuple[str, str]:
    """一个对话 = 一个通道里的一个账号；收件箱按它把同一个人的几句话合成一次回复。"""
    return (perception.channel, perception.sender_id)


def _reply_address(
    perception: Perception, *, browsed: bool = False
) -> tuple[tuple[str, str] | None, ConversationKey | None]:
    route = _reply_route(perception)
    return (None if browsed and route is not None else _conversation_of(perception)), route


def _reply_route(perception: Perception) -> ConversationKey | None:
    return ConversationKey.from_perception(perception) if perception.route is not None else None


def _platform_key(heard: _Heard) -> ConversationKey | None:
    if "inbox_message_id" in heard.record.metadata or heard.handle < 0:
        return _reply_route(heard.perception)
    return None


def _debounce_shape(perception: Perception) -> tuple[bool, bool]:
    """按消息形状返回（裸图, 纯表情）：没有文字才算（D142）。

    通道会给纯媒体消息写入「[图片]」「[表情]」这类兼容正文，所以有结构化段时只看 text 段；
    同时有图和表情按图片处理。
    """
    if perception.components:
        has_text = any(
            item.kind == "text" and (item.text or "").strip() for item in perception.components
        )
    else:
        has_text = bool(perception.content.strip())
    images = [item for item in perception.attachments if item.kind == "image"]
    if has_text or not images:
        return False, False
    is_bare_image = any(not item.is_emoji for item in images)
    is_pure_emoji = all(item.is_emoji for item in images)
    return is_bare_image, is_pure_emoji


def _priority_of(perception: Perception, person: Person | None) -> Priority | None:
    """这条消息按什么优先级排队；不该回复的返回 None（只记录）。

    通道说是别人、档案却说这个账号是用户，两边对不上：宁可不回，也不当成用户或别人处理。
    """
    if perception.trust is TrustLevel.VERIFIED_USER:
        return Priority.USER
    if perception.trust is TrustLevel.VERIFIED_CONTACT:
        if person is not None and person.is_user and perception.route is None:
            return None
        return Priority.CONTACT
    return None
