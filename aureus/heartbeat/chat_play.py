"""群聊复读只认不同群友确实重复的短消息；关键词行为参照公开插件，见 THIRD_PARTY.md。"""

from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore
from aureus.heartbeat.perception import MediaReference, Perception, TrustLevel
from aureus.timeline import VisibilityScope

_REACTION_KEYWORDS = (
    "哈哈",
    "笑死",
    "好耶",
    "草",
    "可爱",
    "贴贴",
    "抱抱",
    "哭",
    "难过",
    "谢谢",
    "恭喜",
    "牛",
    "厉害",
    "救命",
    "离谱",
    "绷不住",
    "？",
    "!",
    "！",
    "www",
    "233",
    "orz",
)


def reaction_text(source: Perception) -> str:
    """只用发件人的实际文字；不把图片占位符、转发和分享卡片当成话。"""
    if not source.components or source.has_shared_content:
        return ""
    return "".join(part.text or "" for part in source.components if part.kind == "text").strip()


def has_reaction_keyword(text: str) -> bool:
    """按公开 MaiBot message-react 规则做不区分大小写的关键词匹配。"""
    normalized = text.strip().lower()
    return any(keyword in normalized for keyword in _REACTION_KEYWORDS)


def duel_image(source: Perception) -> MediaReference | None:
    """只跟单张表情图，不把一般图片、附件或带文字的正文当作斗图。"""
    if len(source.attachments) == 1 and len(source.components) == 1:
        image = source.attachments[0]
        if source.components[0].kind == "image" and image.kind == "image" and image.is_emoji:
            return image
    return None


def duel_streak(store: InboxStore, source: InboxMessage, threshold: int, seconds: float) -> bool:
    """只认当前会话中连续且不同群友的图片表情；点名优先走正常回复。"""
    previous = store.recent_before_for_duel(source, threshold - 1)
    if len(previous) != threshold - 1:
        return False
    started = source.received_at or source.timestamp
    participants = {source.perception.sender_id}
    for row in previous:
        perception = row.perception
        if (
            row.direction != "incoming"
            or perception.sender_id in participants
            or perception.sender_id == source.conversation.account_id
            or perception.trust is TrustLevel.UNVERIFIED
            or perception.mentioned
            or duel_image(perception) is None
            or started - (row.received_at or row.timestamp) > timedelta(seconds=seconds)
        ):
            return False
        participants.add(perception.sender_id)
    return True


def followup_emotion(text: str) -> str:
    """Return an optional tone hint. Neutral follow-ups use content alone."""
    for emotion, markers in (
        ("高兴", ("哈哈", "嘿嘿", "开心", "太好了", "太棒了", "好耶", "😂", "🎉")),
        ("感谢", ("谢谢", "多谢", "辛苦啦", "感激")),
        ("拥抱安慰", ("抱抱", "抱一下", "拍拍你")),
    ):
        if any(marker in text for marker in markers):
            return emotion
    return ""


_PLUS_ONE_WINDOW = timedelta(seconds=300)
_PLUS_ONE_SCAN_LIMIT = 10


@dataclass(frozen=True)
class PlusOneTarget:
    """Active streak of 2+ identical incoming QQ messages eligible for +1 repeat."""

    message: InboxMessage
    kind: Literal["text", "face", "image"]
    value: str
    count: int


def repeat_signature(source: Perception) -> tuple[Literal["text", "face", "image"], str] | None:
    """只比较单张原图、原生表情或简短纯文字，不复读指令或混合消息。"""
    parts = source.components
    if source.attachments:
        if len(parts) != 1 or parts[0].kind != "image" or len(source.attachments) != 1:
            return None
        attachment = source.attachments[0]
        return ("image", attachment.file_id) if attachment.kind == "image" else None
    if len(parts) == 1 and parts[0].kind == "face" and parts[0].emoji_id:
        return "face", parts[0].emoji_id
    text = source.content.strip()
    if (
        all(item.kind == "text" for item in parts)
        and 0 < len(text) <= 64
        and "\n" not in text
        and not text.startswith(("/", "!", "["))
    ):
        return "text", text
    return None


def plus_one_target(
    store: InboxStore, key: ConversationKey, visibility: VisibilityScope
) -> PlusOneTarget | None:
    """Detect 2+ consecutive identical incoming QQ messages from the same or different users."""
    if key.platform != "qq" or key.kind not in ("group", "private"):
        return None
    recent = store.recent_non_notice(key, visibility, _PLUS_ONE_SCAN_LIMIT)
    if len(recent) < 2:
        return None
    latest = recent[0]
    if (
        latest.direction != "incoming"
        or latest.perception.sender_id == key.account_id
        or latest.perception.trust is TrustLevel.UNVERIFIED
        or latest.perception.route is None
        or not latest.perception.route.message_id
    ):
        return None
    signature = repeat_signature(latest.perception)
    if signature is None:
        return None
    count = 1
    prev_time = latest.received_at or latest.timestamp
    for row in recent[1:]:
        row_time = row.received_at or row.timestamp
        if (
            row.direction != "incoming"
            or row.perception.sender_id == key.account_id
            or row.perception.trust is TrustLevel.UNVERIFIED
            or prev_time - row_time > _PLUS_ONE_WINDOW
            or repeat_signature(row.perception) != signature
        ):
            break
        count += 1
        prev_time = row_time
    if count < 2:
        return None
    return PlusOneTarget(latest, signature[0], signature[1], count)


def group_repeat(store: InboxStore, source: InboxMessage) -> tuple[str, str] | None:
    """确认相邻原件来自同一群内不同成员，且确实说了同样的话。"""
    key = source.conversation
    if key.kind != "group" or source.perception.sender_id == key.account_id:
        return None
    signature = repeat_signature(source.perception)
    previous = store.nearby_before(source, 1)
    if not previous or previous[0].perception.sender_id in (
        source.perception.sender_id,
        key.account_id,
    ):
        return None
    return signature if repeat_signature(previous[0].perception) == signature else None
