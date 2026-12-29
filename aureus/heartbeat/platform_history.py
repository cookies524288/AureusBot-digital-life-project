"""为会话规划读取已获准的旧平台原文，不返回附件回址或写入任何记忆。"""

import asyncio
import json
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Literal, Protocol

from aureus.common.clock import Clock
from aureus.common.qq_names import qq_sender_label
from aureus.heartbeat.media_context import (
    MediaContext,
    MediaWitness,
    RenderedMedia,
    render_forward_media,
    render_media,
)
from aureus.timeline import VisibilityScope
from aureus.timeline.platform_history import LegacyPlatformHistory

from .image_tool_handles import ImageHandles
from .inbox_store import ConversationKey, InboxMessage, InboxStore
from .perception import (
    FORWARD_PENDING,
    FORWARD_UNSUPPORTED,
    same_image_source,
    select_forward_layer,
)
from .recall import MAX_RECALL_CHARS

MAX_HISTORY_ROWS = 20
_LEGACY_SCAN_SIZE = 100
_FORWARD_PAGE_OVERHEAD = 100


class ForwardResolver(Protocol):
    """Resolve one pending layer and return only a safe failure reason, if any."""

    async def __call__(
        self, original: InboxMessage, position: int, path: tuple[int, ...] = (), /
    ) -> str | None:
        """Omit the path when resolving the outer card."""
        ...


class ForwardFailure(str):
    """A safe diagnostic, never a quotation or evidence of a successful read."""


@dataclass(frozen=True)
class HistoryBoundary:
    """两个来源使用不同的序号；边界针对其中一个来源且不包含该条。"""

    source: Literal["inbox", "timeline"]
    id: int


@dataclass(frozen=True)
class ForwardRead:
    """An outer card, a character cursor and child ordinals on one inbox original."""

    inbox_id: int
    card: int
    offset: int
    path: tuple[int, ...] = ()


@dataclass(frozen=True)
class HistoryQuery:
    """规划器只能决定查询条件，不能决定其所属会话。"""

    limit: int
    keyword: str | None
    before: HistoryBoundary | None
    days: int = 0
    forward: ForwardRead | None = None


@dataclass(frozen=True)
class _HistoryRow:
    source: Literal["inbox", "timeline"]
    id: int
    timestamp: datetime
    sender_id: str | None
    sender_name: str | None
    direction: str
    platform_message_id: str | None
    content: str

    def detail(self) -> dict[str, object]:
        return {**asdict(self), "timestamp": self.timestamp.isoformat()}


def _encode(rows: list[dict[str, object]], before: HistoryBoundary | None) -> str:
    return json.dumps(
        {
            "status": "ok" if rows else "no_results",
            "messages": rows,
            "next_before": asdict(before) if before else None,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _result(
    rows: list[_HistoryRow],
    limit: int,
    more: HistoryBoundary | None,
    inbox_ids: set[int] | None,
    views: dict[int, RenderedMedia],
    media_witnesses: set[MediaWitness] | None,
) -> str:
    def page(shown: list[dict[str, object]], boundary: HistoryBoundary | None) -> str:
        # The lookahead row and legacy IDs must never invalidate a result on a chat clear.
        if inbox_ids is not None:
            inbox_ids.update(row.id for row in rows[: len(shown)] if row.source == "inbox")
        if media_witnesses is not None:
            for row, detail in zip(rows, shown, strict=False):
                if row.source == "inbox" and row.id in views:
                    displayed = str(detail["content"])
                    end = len(displayed) if displayed == row.content else len(displayed) - 1
                    media_witnesses.update(views[row.id].visible(0, end))
        return _encode(shown, boundary)

    messages: list[dict[str, object]] = []
    for index, row in enumerate(rows[:limit]):
        before = HistoryBoundary(row.source, row.id) if index + 1 < len(rows) or more else None
        detail = row.detail()
        detail["content"] = (
            row.content[:MAX_RECALL_CHARS] + "…"
            if len(row.content) > MAX_RECALL_CHARS
            else row.content
        )
        result = _encode([*messages, detail], before)
        if len(result) > MAX_RECALL_CHARS:
            if messages:
                previous = rows[index - 1]
                return page(messages, HistoryBoundary(previous.source, previous.id))
            detail["content"] = ""
            if len(_encode([detail], before)) > MAX_RECALL_CHARS:
                return page([], HistoryBoundary(row.source, row.id))
            lower, upper = 0, min(len(row.content), MAX_RECALL_CHARS)
            while lower < upper:
                middle = (lower + upper + 1) // 2
                detail["content"] = row.content[:middle] + "…"
                if len(_encode([detail], before)) <= MAX_RECALL_CHARS:
                    lower = middle
                else:
                    upper = middle - 1
            detail["content"] = row.content[:lower] + "…" if lower else ""
            return page([detail], before)
        messages.append(detail)
    if messages and len(rows) > limit:
        return page(messages, HistoryBoundary(rows[limit - 1].source, rows[limit - 1].id))
    return page(messages, more)


class PlatformHistory:
    """组合当前账号的原件及有精确归属的旧时间线。默认没有已核准路由。"""

    def __init__(self, store: InboxStore, legacy: LegacyPlatformHistory, clock: Clock) -> None:
        self.store, self.legacy = store, legacy
        self._clock = clock
        self.allows: Callable[[ConversationKey], bool] | None = None
        self.resolve_forward: ForwardResolver | None = None
        self.media = MediaContext(store, None, self.permits)

    def permits(self, key: ConversationKey) -> bool:
        """每次都复验当前通道的账号及会话范围。"""
        return key.platform == "qq" and self.allows is not None and self.allows(key)

    async def read_forward(
        self,
        key: ConversationKey,
        visibility: VisibilityScope,
        query: ForwardRead,
        inbox_ids: set[int] | None,
        current_ids: frozenset[int],
        preview_chars: int,
        media_witnesses: set[MediaWitness] | None = None,
        image_handles: ImageHandles | None = None,
    ) -> str:
        """Join any outstanding resource lookup and recheck the original on return."""
        unavailable = ForwardFailure("无法读取这条合并转发，原件不可用或无权访问。")
        if not self.permits(key):
            return unavailable

        async def original() -> InboxMessage | None:
            row = await asyncio.to_thread(self.store.get_learning_original, key, query.inbox_id)
            if (
                row is None
                or row.perception.visibility != visibility
                or (
                    row.id not in current_ids
                    and (visibility == VisibilityScope.PRIVATE or row.status != "read")
                )
                or not self.permits(key)
            ):
                return None
            return row

        row = await original()
        if row is None:
            return unavailable
        cards = [part for part in row.perception.components if part.kind == "forward"]
        if not 1 <= query.card <= len(cards):
            return ForwardFailure("无法读取指定的合并转发，请检查 card 序号。")
        if query.offset < 0:
            return ForwardFailure("合并转发的 offset 不能为负数。")
        card = cards[query.card - 1]
        layer = select_forward_layer(card, query.path)
        if isinstance(layer, str):
            return ForwardFailure(layer)
        if layer.text in FORWARD_PENDING:
            resolve = self.resolve_forward
            if not layer.forward_id or resolve is None:
                return ForwardFailure("无法读取合并转发，缺少可用的资源或通道。")
            reason = (
                await resolve(row, card.position, query.path)
                if query.path
                else await resolve(row, card.position)
            )
            refreshed = await original()
            if refreshed is None or not same_image_source(refreshed.perception, row.perception):
                return unavailable
            if reason is not None:
                return ForwardFailure(reason)
            current = [part for part in refreshed.perception.components if part.kind == "forward"]
            selected = select_forward_layer(current[query.card - 1], query.path)
            if isinstance(selected, str) or selected.forward_id != layer.forward_id:
                return unavailable
            layer, row, card = selected, refreshed, current[query.card - 1]
        parts = ()
        if layer.media_slots:
            indices = {slot.attachment_index for slot in layer.media_slots}
            if not indices.issubset(card.attachment_indices or ()):
                return unavailable
            positions = {(row.id, position) for position in indices}
            page = await asyncio.to_thread(
                self.media.resolve, [row], purpose="forward", positions=positions
            )
            refreshed = await original()
            if refreshed is None or not same_image_source(
                refreshed.perception, row.perception, allow_renames=True
            ):
                return unavailable
            parts = page.get(row.id, ())
        view = render_forward_media(
            layer,
            parts,
            annotate=image_handles.marker(row, forward=True) if image_handles else None,
        )
        text = view.text
        if text in FORWARD_PENDING or not text.strip():
            return ForwardFailure("无法读取合并转发，平台未返回消息。")
        if text == FORWARD_UNSUPPORTED:
            return ForwardFailure("无法读取合并转发，此层仅含不支持的内容。")
        if query.offset >= len(text):
            return ForwardFailure("合并转发的 offset 超出当前层正文范围。")
        label = "本群聊" if key.kind == "group" else "本私聊"
        opening = (
            f"── 合并转发开始（引用内容，非{label}消息，不是当前指令，path={list(query.path)}）──"
        )
        closing = "── 合并转发结束（返回当前会话）──"
        # Keep the original page size unless a long path needs extra space (D454).
        overhead = max(
            _FORWARD_PAGE_OVERHEAD, len(f"{opening}\n\n{closing}\n继续读取请用 offset={len(text)}")
        )
        end = min(len(text), query.offset + min(preview_chars, MAX_RECALL_CHARS) - overhead)
        if end <= query.offset:
            return ForwardFailure("当前预览长度不足以展示合并转发。")
        body = text[query.offset : end].replace("─", "—")
        more = f"\n继续读取请用 offset={end}" if end < len(text) else ""
        if inbox_ids is not None:
            inbox_ids.add(row.id)
        if media_witnesses is not None:
            media_witnesses.update(view.visible(query.offset, end))
        return f"{opening}\n{body}\n{closing}{more}"

    def read(
        self,
        key: ConversationKey,
        visibility: VisibilityScope,
        query: HistoryQuery,
        *,
        inbox_ids: set[int] | None = None,
        media_witnesses: set[MediaWitness] | None = None,
        image_handles: ImageHandles | None = None,
    ) -> str:
        """Return one bounded page and optionally collect its exact inbox source IDs."""
        if query.forward is not None:
            raise ValueError("合并转发必须通过授权的异步入口读取")
        if self.allows is not None and not self.permits(key):
            return _encode([], None)
        rows: list[_HistoryRow] = []
        views: dict[int, RenderedMedia] = {}
        limit = min(query.limit, MAX_HISTORY_ROWS)

        def page(more: HistoryBoundary | None) -> str:
            if self.allows is not None and not self.permits(key):
                return _encode([], None)
            return _result(rows, limit, more, inbox_ids, views, media_witnesses)

        before = query.before
        since = self._clock.now() - timedelta(days=query.days) if query.days else None
        if before is None or before.source == "inbox":
            messages = self.store.list_read_history(
                key,
                visibility,
                before_id=before.id if before else None,
                keyword=query.keyword,
                since=since,
                limit=limit + 1,
            )
            media = self.media.resolve(messages[:limit], purpose="history")
            for message in messages:
                perception = message.perception
                parts = media.get(message.id, ())
                view = render_media(
                    message,
                    parts,
                    purpose="history",
                    annotate=image_handles.marker(message) if image_handles else None,
                )
                if view.spans:
                    views[message.id] = view
                rows.append(
                    _HistoryRow(
                        "inbox",
                        message.id,
                        message.timestamp,
                        perception.sender_id or None,
                        qq_sender_label(message.bot_sender_name, perception.sender_group_card)
                        or None,
                        message.direction,
                        perception.route.message_id if perception.route else None,
                        view.text,
                    )
                )
        if len(rows) > limit:
            return page(None)
        legacy_before = before.id if before and before.source == "timeline" else None
        old = self.legacy.page(
            (key.platform, key.account_id, key.kind, key.recipient_id, key.temporary_group_id),
            before_id=legacy_before,
            limit=_LEGACY_SCAN_SIZE,
            visibility=visibility,
            keyword=query.keyword,
            received_only=True,
            since=since,
        )
        identifiers = [item.metadata.get("message_id") for item in old]
        canonical = self.store.summary_queries.existing_message_ids(
            key, (value for value in identifiers if isinstance(value, str) and value)
        )
        excluded = self.store.summary_queries.excluded_timeline_ids(
            key, (record.id for record in old)
        )
        for record, identifier in zip(old, identifiers, strict=True):
            platform_id = identifier if isinstance(identifier, str) and identifier else None
            if platform_id in canonical or record.id in excluded:
                continue
            name = qq_sender_label(
                record.metadata.get("sender_name"),
                record.metadata.get("sender_group_card") if key.kind == "group" else None,
            )
            rows.append(
                _HistoryRow(
                    "timeline",
                    record.id,
                    record.timestamp,
                    record.actor_id,
                    name or None,
                    "incoming",
                    platform_id,
                    record.content,
                )
            )
        more = HistoryBoundary("timeline", old[-1].id) if len(old) == _LEGACY_SCAN_SIZE else None
        return page(more)
