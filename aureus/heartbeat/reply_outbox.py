"""心跳的回复外发队列，接收已确定的分段并按会话依次投递。"""

from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from random import uniform
from unicodedata import name

from aureus.common import Clock, HeartbeatConfig
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage
from aureus.heartbeat.perception import Perception, QQChatAction
from aureus.heartbeat.quote_distance import QuoteMode
from aureus.heartbeat.reply_records import PLANNED_REPLY_EMOJI, DeliveryStamp
from aureus.heartbeat.round_timing import RoundTiming
from aureus.timeline import TimelineRecord

type _Address = ConversationKey | tuple[str, str]
type _Part = str | EmojiReplyPart | QQChatAction | AtReplyPart
type _DeliveryGuard = Callable[[], bool]
type ReceiptTail = Callable[[DeliveryStamp], Awaitable[None]]
type PlatformPartReceipt = Callable[[int, str], None]
type PartReceipt = Callable[[int | None, bool], ReceiptTail | None]
type _Send = Callable[
    [
        Perception,
        _Part,
        TimelineRecord,
        bool,
        int | None,
        _DeliveryGuard | None,
        PartReceipt | None,
        RoundTiming | None,
        PlatformPartReceipt | None,
        QuoteMode,
        int | None,
    ],
    bool,
]


@dataclass(frozen=True)
class EmojiReplyPart:
    """回复中的一份表情，按选择结果贴在文字前或后。"""

    digest: str
    before_text: bool = False
    check_qq_source: Callable[[], Awaitable[bool]] | None = field(default=None, compare=False)
    repeat_source: InboxMessage | None = field(default=None, repr=False)


@dataclass(frozen=True)
class AtReplyPart:
    """同一首段的提及和文字，只创建一个平台气泡。"""

    text: str
    action: QQChatAction


@dataclass(frozen=True, slots=True, kw_only=True)
class ReplyQuote:
    """首段文字的引用决定和可供实时重算的原件。"""

    requested: bool = False
    mode: QuoteMode = "auto"
    inbox_message_id: int | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ReplyReceipts:
    """Keep per-reply callbacks and independent tracking and waiting policies together."""

    on_receipt: PartReceipt | None = None
    on_platform_receipt: PlatformPartReceipt | None = None
    track_receipts: bool = False
    await_platform_receipt: bool = False


def valid_reply_parts(
    parts: Sequence[str], emoji: EmojiReplyPart | None, action: QQChatAction | None
) -> bool:
    """An @ requires text, while other QQ actions must stand alone."""
    if action is None:
        return bool(parts) or emoji is not None
    return emoji is None and (action.kind == "at") == bool(parts)


def _address(target: Perception) -> _Address:
    if target.route is not None:
        return ConversationKey.from_perception(target)
    return (target.channel, target.sender_id)


def _is_han(character: str) -> bool:
    return character == "〇" or name(character, "").startswith(
        ("CJK UNIFIED IDEOGRAPH-", "CJK COMPATIBILITY IDEOGRAPH-")
    )


@dataclass(eq=False)
class _Reply:
    target: Perception
    record: TimelineRecord
    parts: deque[tuple[_Part, float]]
    on_delivered: Callable[[], None] | None
    on_failed: Callable[[], None] | None
    can_deliver: _DeliveryGuard | None
    quote: ReplyQuote
    receipts: ReplyReceipts
    delivered: bool = False
    text_parts: int = 0
    segment_confirmed: bool | None = True
    on_activity: Callable[[], None] | None = None
    timing: RoundTiming | None = None

    def fail(self) -> None:
        if not self.delivered and self.on_failed is not None:
            self.on_failed()


@dataclass
class _ConversationOutbox:
    replies: deque[_Reply]
    last_sent_at: datetime

    def seconds_until_due(self, now: datetime) -> float:
        reply = self.replies[0]
        if reply.segment_confirmed is None:
            return float("inf")
        if not reply.segment_confirmed:
            return 0.0
        delay = reply.parts[0][1]
        return max(0.0, delay - (now - self.last_sent_at).total_seconds())


class _PendingReceipts:
    """按会话跟踪在途数量，每份回调只能释放自己的投递（D382）。"""

    def __init__(self, wake: Callable[[], None]) -> None:
        self._wake = wake
        self._counts: dict[_Address, int] = {}

    def __bool__(self) -> bool:
        return bool(self._counts)

    @property
    def addresses(self) -> frozenset[_Address]:
        return frozenset(self._counts)

    def __contains__(self, address: _Address) -> bool:
        return address in self._counts

    def register(
        self, address: _Address, activity: Callable[[], None] | None, notify: PartReceipt | None
    ) -> PartReceipt:
        self._counts[address] = self._counts.get(address, 0) + 1
        settled = False

        def receipt(segment: int | None, accepted: bool) -> ReceiptTail | None:
            nonlocal settled
            if settled:
                raise RuntimeError("投递回执不能重复结算")
            settled = True
            self._counts[address] -= 1
            if not self._counts[address]:
                del self._counts[address]
            if accepted and activity is not None:
                activity()
            self._wake()
            if notify is not None:
                return notify(segment, accepted)
            return None

        return receipt


class ReplyOutbox:
    """在心跳中投递到期的分段，等待期间只保存已记录的回复。"""

    def __init__(
        self,
        clock: Clock,
        config: HeartbeatConfig,
        send: _Send,
        record_discard: Callable[[TimelineRecord, int | None], None],
        wake: Callable[[], None],
        *,
        conversation_pace: Callable[[ConversationKey | None], float] | None = None,
    ) -> None:
        self._clock = clock
        self._config = config
        self._send = send
        self._record_discard = record_discard
        self._wake = wake
        self._conversation_pace = conversation_pace
        self._conversations: dict[_Address, _ConversationOutbox] = {}
        self._awaiting_receipt = _PendingReceipts(wake)
        self._clear_generations: dict[_Address, int] = {}

    def _typing_delay(self, text: str, pace_multiplier: float) -> float:
        config = self._config
        if not config.typing_delay_enabled:
            return 0.0
        han_characters = sum(_is_han(character) for character in text)
        delay = (
            han_characters * config.typing_han_seconds
            + (len(text) - han_characters) * config.typing_other_seconds
            + uniform(config.typing_jitter_min_seconds, config.typing_jitter_max_seconds)
        )
        return round(delay * pace_multiplier / config.typing_speed_multiplier, 6)

    @property
    def pending(self) -> bool:
        """是否还有排队分段或待确认的投递。"""
        return bool(self._conversations or self._awaiting_receipt)

    @property
    def pending_addresses(self) -> frozenset[_Address]:
        """The routes blocked by unsent parts or unconfirmed deliveries."""
        return self._awaiting_receipt.addresses.union(self._conversations)

    def hurry_for(self, target: Perception) -> None:
        """把同一会话内尚未投递的分段间隔压短（D352）。"""
        queue = self._conversations.get(_address(target))
        if queue is None or not self._config.typing_delay_enabled:
            return
        limit = self._config.typing_hurry_seconds
        for reply in queue.replies:
            for index, (part, delay) in enumerate(reply.parts):
                if delay > limit:
                    reply.parts[index] = (part, limit)
        self._wake()

    def has_pending(self, target: Perception) -> bool:
        """查看目标会话是否还在投递之前的回复。"""
        address = _address(target)
        return address in self._conversations or address in self._awaiting_receipt

    def has_pending_conversation(self, key: ConversationKey) -> bool:
        """查看这个平台会话是否还有没发完的分段。"""
        return key in self._conversations or key in self._awaiting_receipt

    def enqueue(
        self,
        target: Perception,
        record: TimelineRecord,
        parts: Sequence[str],
        on_delivered: Callable[[], None] | None,
        on_failed: Callable[[], None] | None,
        *,
        emoji: EmojiReplyPart | None = None,
        qq_action: QQChatAction | None = None,
        quote: ReplyQuote = ReplyQuote(),
        can_deliver: _DeliveryGuard | None = None,
        receipts: ReplyReceipts = ReplyReceipts(),
        on_activity: Callable[[], None] | None = None,
        timing: RoundTiming | None = None,
    ) -> bool:
        """同一次回复的后续段计入打字时间，并立即投递已到期的段。"""
        if not valid_reply_parts(parts, emoji, qq_action):
            on_receipt = receipts.on_receipt
            # Match the draft's receipt slots. A pending send can also return
            # False, so the caller cannot settle rejected receipts itself.
            for segment in range(1, len(parts) + 1):
                self._record_discard(record, segment)
                if on_receipt is not None:
                    on_receipt(segment, False)
            if not parts or emoji is not None:
                self._record_discard(record, None)
                if on_receipt is not None:
                    on_receipt(None, False)
            if on_failed is not None:
                on_failed()
            return False
        address = _address(target)
        pace_multiplier = (
            self._conversation_pace(
                address
                if isinstance(address, ConversationKey)
                else ConversationKey(
                    address[0],
                    "",
                    "local",
                    address[1],
                )
            )
            if self._conversation_pace is not None
            else 1.0
        )
        queue = self._conversations.get(address)
        if queue is None:
            queue = self._conversations[address] = _ConversationOutbox(deque(), self._clock.now())
        timed_parts: deque[tuple[_Part, float]] = deque(
            (part, self._typing_delay(part, pace_multiplier) if index else 0.0)
            for index, part in enumerate(parts)
        )
        if qq_action is not None:
            if qq_action.kind == "at":
                timed_parts[0] = (AtReplyPart(parts[0], qq_action), 0.0)
            else:
                timed_parts.append((qq_action, 0.0))
        if emoji is not None:
            if emoji.before_text:
                timed_parts.appendleft((emoji, 0.0))
            else:
                timed_parts.append((emoji, 0.0))
        reply = _Reply(
            target,
            record,
            timed_parts,
            on_delivered,
            on_failed,
            can_deliver,
            quote,
            receipts=receipts,
            on_activity=on_activity,
            timing=timing,
        )
        queue.replies.append(reply)
        self._deliver_due(address, queue)
        if reply in queue.replies and on_activity is not None:
            on_activity()
        return reply.delivered

    def clear(self) -> None:
        """停机或急停时丢弃待发分段。"""
        conversations = self._conversations
        self._conversations = {}
        for queue in conversations.values():
            for reply in queue.replies:
                self._discard(reply)

    def until_clear(self, target: Perception) -> _DeliveryGuard:
        """Keep handoffs invalidated even after they leave the segment queue."""
        address = _address(target)
        generation = self._clear_generations.get(address, 0)
        return lambda: self._clear_generations.get(address, 0) == generation

    def clear_conversation(self, target: Perception) -> None:
        """Retire queued drafts for the cleared conversation without affecting other routes."""
        address = _address(target)
        self._clear_generations[address] = self._clear_generations.get(address, 0) + 1
        queue = self._conversations.pop(address, None)
        if queue is not None:
            for reply in queue.replies:
                self._discard(reply)

    def _discard(self, reply: _Reply) -> None:
        text_parts = reply.text_parts
        for part, _ in reply.parts:
            segment = None
            if isinstance(part, (str, AtReplyPart)):
                text_parts += 1
                segment = text_parts
            if segment is None and not self._nontext_was_recorded(reply, part):
                if reply.receipts.on_receipt is not None:
                    reply.receipts.on_receipt(None, False)
                continue
            self._record_discard(reply.record, segment)
            if reply.receipts.on_receipt is not None:
                reply.receipts.on_receipt(segment, False)
        reply.fail()

    @staticmethod
    def _nontext_was_recorded(reply: _Reply, part: _Part) -> bool:
        """可选表情/补图只有原稿明确记下时才属于漏发（D162、D285）。"""
        metadata = reply.record.metadata
        if metadata.get("optional_action") is True:
            return False
        if isinstance(part, EmojiReplyPart):
            return (
                metadata.get(PLANNED_REPLY_EMOJI) is True or metadata.get("nontext_reply") is True
            )
        if isinstance(part, QQChatAction):
            return metadata.get("nontext_reply") is True or "qq_action" in metadata
        return False

    def deliver_due(self) -> None:
        """每个会话都可独立发送已到时间的内容。"""
        for address, queue in tuple(self._conversations.items()):
            self._deliver_due(address, queue)

    def seconds_until_due(self) -> float:
        """最早的待发送时间，用于提前叫醒心跳。"""
        now = self._clock.now()
        return min(
            (queue.seconds_until_due(now) for queue in self._conversations.values()),
            default=float("inf"),
        )

    def _segment_receipt(self, reply: _Reply) -> PartReceipt:
        def receipt(segment: int | None, accepted: bool) -> ReceiptTail | None:
            reply.segment_confirmed = accepted
            self._wake()
            if reply.receipts.on_receipt is not None:
                return reply.receipts.on_receipt(segment, accepted)
            return None

        return receipt

    def _deliver_due(self, address: _Address, queue: _ConversationOutbox) -> None:
        while queue.replies:
            reply = queue.replies[0]
            if reply.segment_confirmed is False or (
                reply.can_deliver is not None and not reply.can_deliver()
            ):
                queue.replies.popleft()
                self._discard(reply)
                continue
            if queue.seconds_until_due(self._clock.now()) != 0:
                break
            content, _ = reply.parts.popleft()
            segment = None
            if isinstance(content, (str, AtReplyPart)):
                reply.text_parts += 1
                segment = reply.text_parts
            receipt = reply.receipts.on_receipt
            stop_on_failure = isinstance(content, str) and self._config.stop_segments_on_failure
            if reply.parts and (
                isinstance(content, AtReplyPart)
                or (stop_on_failure and reply.receipts.await_platform_receipt)
            ):
                reply.segment_confirmed = None
                receipt = self._segment_receipt(reply)
            if reply.receipts.track_receipts:
                receipt = self._awaiting_receipt.register(address, reply.on_activity, receipt)
            delivered = self._send(
                reply.target,
                content,
                reply.record,
                reply.quote.requested and segment == 1,
                segment,
                reply.can_deliver,
                receipt,
                reply.timing,
                reply.receipts.on_platform_receipt,
                reply.quote.mode,
                reply.quote.inbox_message_id,
            )
            if delivered and not reply.receipts.track_receipts and reply.on_activity is not None:
                reply.on_activity()
            if not delivered and (stop_on_failure or isinstance(content, AtReplyPart)):
                reply.segment_confirmed = False
            queue.last_sent_at = self._clock.now()
            if not reply.parts:
                queue.replies.popleft()
            if isinstance(content, (str, AtReplyPart)) and delivered and not reply.delivered:
                reply.delivered = True
                if reply.on_delivered is not None:
                    reply.on_delivered()
            if not reply.parts:
                reply.fail()
        if not queue.replies:
            self._conversations.pop(address, None)
