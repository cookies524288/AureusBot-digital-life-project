"""投递请求的可选操作与回执（D312）。"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from aureus.heartbeat.inbox_store import InboxMessage
from aureus.heartbeat.perception import QQChatAction
from aureus.heartbeat.quote_distance import QuoteMode
from aureus.heartbeat.reply_outbox import EmojiReplyPart, PartReceipt, PlatformPartReceipt
from aureus.heartbeat.round_timing import RoundTiming


@dataclass(frozen=True, slots=True, kw_only=True)
class ReplyDeliveryOptions:
    """一次投递的可选参数。"""

    emoji: EmojiReplyPart | None = None
    qq_action: QQChatAction | None = None
    quote_source: bool = False
    quote_mode: QuoteMode = "auto"
    inbox_message_id: int | None = None
    can_deliver: Callable[[], bool] | None = None
    on_receipt: PartReceipt | None = None
    timing: RoundTiming | None = None
    on_platform_receipt: PlatformPartReceipt | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class MessageDeliveryOptions:
    """一次投递的可选参数。"""

    emoji_digest: str | None = None
    repeat_source: InboxMessage | None = field(default=None, repr=False)
    qq_action: QQChatAction | None = None
    quote_source: bool = False
    confirm_delivery: Callable[[], None] | None = None
    confirm_platform_delivery: Callable[[str], None] | None = None
    confirm_after_archive: bool = False
    report_delivery_failure: Callable[[str], None] | None = None
    reply_segment: int | None = None
    can_deliver: Callable[[], bool] | None = None
    check_qq_source: Callable[[], Awaitable[bool]] | None = None
    capture_confirmation: Callable[[], None] | None = None
