"""只按已授权的同会话消息序号和时钟读数判定引用，不接触正文（D156）。"""

from collections import OrderedDict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from aureus.heartbeat.inbox_projection import effective_message_time, inbox_message_to_record
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore
from aureus.heartbeat.perception import MessageRoute
from aureus.timeline import ActorType, TimelineRecord

QuoteMode = Literal["auto", "always", "never"]


class QuoteReceipts:
    """每条 QQ 原件只成功引用一次，群聊和私聊各保留最近的成功记录。"""

    MAX_PER_KIND = 1024

    def __init__(self) -> None:
        self._delivered: dict[str, OrderedDict[MessageRoute, None]] = {}
        self._pending: set[MessageRoute] = set()

    def reserve(self, route: MessageRoute) -> bool:
        """发送前暂占引用机会。"""
        if route in self._pending:
            return False
        history = self._delivered.get(route.kind)
        if history is not None and route in history:
            history.move_to_end(route)
            return False
        self._pending.add(route)
        return True

    def settle(self, route: MessageRoute, *, delivered: bool) -> None:
        """失败后归还机会；确认投递后登记。"""
        if route not in self._pending:
            return
        self._pending.remove(route)
        if delivered:
            history = self._delivered.setdefault(route.kind, OrderedDict())
            history[route] = None
            if len(history) > self.MAX_PER_KIND:
                history.popitem(last=False)


def normalize_quote_mode(value: object) -> QuoteMode:
    """旧布尔值是显式选择；缺失的选择是 auto，不把任意真值当成 always。"""
    if value is True or value == "always":
        return "always"
    if value is False or value == "never":
        return "never"
    if value is None or value == "auto":
        return "auto"
    raise ValueError("quote_source 需要 auto、always 或 never")


@dataclass(frozen=True)
class QuoteDistance:
    """目标之后的普通消息数、目标年龄及窗口内普通消息总数。"""

    distance: int | None
    age_seconds: float | None
    source_count: int


def inbox_quote_distance(store: InboxStore, source: InboxMessage, now: datetime) -> QuoteDistance:
    """实时计算目标之后的原件数和目标的真实年龄。"""
    newer = store.count_newer_messages(source.conversation, after_id=source.id)
    age = (now - effective_message_time(inbox_message_to_record(source))).total_seconds()
    return QuoteDistance(newer, age, newer + 1)


def message_distance_records(
    target: TimelineRecord,
    records: Sequence[TimelineRecord],
    *,
    now: datetime,
) -> QuoteDistance:
    """从冻结的同会话窗口提取普通消息并测量目标距离。"""
    target_route = {
        key: target.metadata.get(key)
        for key in ("channel", "account_id", "message_type", "recipient_id", "temporary_group_id")
    }
    scoped = all(
        isinstance(value, str) and value
        for key, value in target_route.items()
        if key != "temporary_group_id"
    )
    messages = {
        record.id: record
        for record in records
        if record.event_type == "message"
        and record.actor_type in (ActorType.ME, ActorType.USER, ActorType.PERSON)
        and (
            not scoped
            or all(record.metadata.get(key) == value for key, value in target_route.items())
        )
        and not record.metadata.get("delivery_status")
        and not record.metadata.get("qq_social_notice")
        and not record.metadata.get("outbox_internal")
    }
    return measure_quote_distance(
        target.id,
        messages,
        target_time=effective_message_time(target),
        now=now,
    )


def measure_quote_distance(
    target_id: int | None,
    visible_message_ids: Iterable[int],
    *,
    target_time: datetime | None,
    now: datetime,
) -> QuoteDistance:
    """序号取自同一来源的可见普通消息；历史与本批重叠时一条只算一次。"""
    identifiers = set(visible_message_ids)
    distance = (
        sum(identifier > target_id for identifier in identifiers)
        if target_id is not None and target_id in identifiers
        else None
    )
    age = (now - target_time).total_seconds() if target_time is not None else None
    return QuoteDistance(distance, age, len(identifiers))


def should_quote(
    mode: QuoteMode,
    distance: QuoteDistance,
    *,
    can_quote: bool,
    conversation: ConversationKey | None = None,
    enabled: bool = True,
    threshold: int = 8,
    max_age: float = 120.0,
) -> bool:
    """通道能力先于显式选择；时间阈值为零只关闭时间条件。"""
    if not can_quote or mode == "never":
        return False
    if mode == "always":
        return True
    # A slow reply to an adjacent private message needs no visual quote.
    if conversation and conversation.platform == "qq" and conversation.kind == "private":
        max_age = 0
    return enabled and (
        distance.distance is None
        or distance.distance >= threshold
        or (max_age > 0 and distance.age_seconds is not None and distance.age_seconds >= max_age)
    )
