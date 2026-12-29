"""Read attributed image history alongside conversation recall (D524).

Adapted from MaiBot 1.4.8, maisaka/memory/image_injector.py,
ImageMemoryInjector.build_injection_message and maisaka/reasoning_engine.py
(GPL-3.0). Keep recent position order and parallel retrieval, but use only
current typed originals, local representations and the existing fit deadline.
See THIRD_PARTY.md.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections import OrderedDict
from collections.abc import Callable, Sequence
from contextlib import closing
from dataclasses import dataclass, replace
from sqlite3 import Connection
from threading import Event
from traceback import walk_tb
from typing import TYPE_CHECKING, Literal

from aureus.common import Clock, MemoryConfig
from aureus.common.sqlite import open_connection
from aureus.memory import MemoryHit, MemoryIndex
from aureus.memory.image_occurrences import ImageWitness
from aureus.memory.image_search import (
    ImageHit,
    ImageQuery,
    ImageSearchContext,
    ImageSearchLimits,
    ImageSearchResult,
    current_hit,
    search_images,
)
from aureus.memory.image_targets import LinkAccess
from aureus.memory.recall_constraints import RecallConstraints
from aureus.memory.summary_protocol import SummaryScope, _clause_path
from aureus.timeline import TimelineRecord

from .image_memory_source import ImageMemorySource
from .inbox_captions import caption_scope
from .inbox_projection import record_source_kind
from .inbox_queries import ConversationKey, authored_text
from .memory_summary_source import WEB_PRIVATE_SCOPE, summary_scope_for
from .perception import Perception, VisibilityScope, same_image_source
from .round_timing import timing_now

if TYPE_CHECKING:
    from .conversation_round import _Heard, _ReplyJob
    from .inbox_images import InboxImageIndex

logger = logging.getLogger(__name__)
_SENT = re.compile(
    r"([你我])(?:自己)?(?:之前|以前|刚才|刚刚|上次|曾经|当时|最近|还|有|给[你我]){0,3}发(?:送|过|的|了|出|来|给)"
)
_PICTURE = re.compile(r"这张|那张|图片|照片|表情|截图|[张幅]图|动图|贴图")
_MARKER = re.compile(r"\[(?:图片|表情包?|图像|照片)\]")
_MAX_PENDING = 8  # Four conversation windows plus one pending interruption per window.

type ReadyVector = tuple[str, tuple[float, ...]]


@dataclass(frozen=True)
class ImageHints:
    """Input-bound V2 material. No image request may start or await embedding."""

    hits: tuple[MemoryHit, ...]
    vector: ReadyVector | None
    constraints: RecallConstraints


def from_config(config: MemoryConfig) -> ImageSearchLimits:
    """Compile read policy independently from live processing or learning grants."""
    return ImageSearchLimits(
        enabled=config.enabled and config.recall_enabled and config.image_recall_enabled,
        automatic=config.heuristic_recall_enabled and config.image_auto_recall_enabled,
        tool=config.image_query_tool_enabled,
        exact=config.image_exact_recall_enabled,
        similar=config.image_similar_recall_enabled,
        text=config.image_text_recall_enabled,
        sticker_auto=config.image_sticker_auto_enabled,
        queries=config.image_query_count,
        candidates=config.image_candidate_limit,
        results=min(config.image_result_limit, config.heuristic_max_results),
        explicit=config.image_similarity_explicit,
        context=config.image_similarity_context,
        high=config.image_similarity_high,
        reinforcement=config.reinforcement_enabled,
        half_life=config.consolidation_half_life_days,
        max_half_life=config.reinforcement_max_half_life_days,
    )


@dataclass(frozen=True)
class _Input:
    row_id: int
    source: Perception


@dataclass(frozen=True)
class _Turn:
    scope: SummaryScope
    inputs: tuple[_Input, ...]
    limits: ImageSearchLimits

    @property
    def ids(self) -> frozenset[int]:
        return frozenset(item.row_id for item in self.inputs)


@dataclass
class _Window:
    turn: _Turn
    task: asyncio.Task[ImageSearchResult]
    cancel: Event
    remembered: set[str]
    started: float
    replayed: bool = False
    claimed: bool = False
    waiting: bool = False
    enriched: asyncio.Task[ImageSearchResult] | None = None

    def stop(self) -> None:
        self.cancel.set()
        self.task.cancel()
        if self.enriched:
            self.enriched.cancel()


def _inputs(batch: Sequence[_Heard]) -> tuple[_Input, ...]:
    return tuple(
        _Input(item.record.id, item.perception)
        for item in batch
        if record_source_kind(item.record) == "inbox"
    )


def _originals(job: _ReplyJob) -> tuple[_Input, ...]:
    if job.target_candidates:
        return _inputs(job.target_candidates)
    if len(job.messages) != len(job.media_sources):
        return ()
    return tuple(
        _Input(row.id, source)
        for row, source in zip(job.messages, job.media_sources, strict=True)
        if record_source_kind(row) == "inbox"
    )


def _signals(query: ImageQuery, actor: str | None) -> ImageQuery:
    """A verified sender can qualify their own history, never all photos by default."""
    action = _SENT.search(query.text)
    if action and action[1] == "我" and actor:
        query = replace(query, speaker_id=actor, origin="received")
    elif action and action[1] == "你":
        query = replace(query, origin="sent")
    return replace(query, actor_id=actor, direct=query.direct or bool(_PICTURE.search(query.text)))


def _automatic(inputs: tuple[_Input, ...], pictures: tuple[ImageWitness, ...]) -> ImageQuery:
    text = ""
    actor = None
    for item in reversed(inputs):
        text = _MARKER.sub("", authored_text(item.source)).strip()
        if text:
            actor = item.source.sender_id
            break
    if not actor and len({item.source.sender_id for item in inputs}) == 1:
        actor = inputs[-1].source.sender_id
    preferred = None
    for item in reversed(inputs):
        positions = [w.location for w in pictures if w.location.row_id == str(item.row_id)]
        if positions:
            path = _clause_path(text, tuple(p.path for p in positions), False)
            preferred = next((p for p in positions if p.path == path), None)
            break
    return _signals(
        ImageQuery(pictures=pictures, incoming=pictures, preferred=preferred, text=text), actor
    )


class ImageRecall:
    """One QQ reader per runtime. No writer, model, attachment fetch or timer."""

    def __init__(
        self,
        source: ImageMemorySource,
        config: MemoryConfig,
        index: MemoryIndex,
        clock: Clock,
        visual: InboxImageIndex | None = None,
    ) -> None:
        self.source = source
        self.config = config
        self._index = index
        self._clock = clock
        self._visual = visual
        self._pending: OrderedDict[tuple[SummaryScope, frozenset[int]], _Window] = OrderedDict()

    def _context(
        self, conn: Connection, scope: SummaryScope | None, cancelled: Callable[[], bool]
    ) -> ImageSearchContext | None:
        allowed = self._index.summary_scope_allowed
        check = self._index.summary_evidence
        if not scope or not allowed or not check or not allowed(scope):
            return None
        route = None if scope == WEB_PRIVATE_SCOPE else ConversationKey.from_scope_key(scope[0])
        visibility = VisibilityScope(scope[1])

        def visible(key: str, value: str) -> bool:
            if key.startswith(("package:", "maibot:")):
                # A legacy private conversation has no verified binding to a different QQ room.
                return value == "public" or (
                    value == "user_only" and visibility is VisibilityScope.USER_ONLY
                )
            if not allowed((key, value)):
                return False
            if route is None:
                return value in (VisibilityScope.GROUP, VisibilityScope.USER_ONLY)
            return caption_scope(
                route, visibility, ConversationKey.from_scope_key(key), VisibilityScope(value)
            )

        now = self._clock.now()
        visual = self._visual
        return ImageSearchContext(
            conn,
            LinkAccess(
                allowed,
                check,
                lambda db, item: self.source.current(item, "recall", connection=db),
                now,
                RecallConstraints(when=now),
                self._index.summary_person_for_claim,
                self.config.graph_recall_enabled,
            ),
            visible,
            self.source.caption_current,
            lambda item: self.source.current(item, "original"),
            visual.visual_candidates if visual else None,
            cancelled,
            index=self._index,
            ready_digest=visual.ready_digest if visual else None,
            visual_current=visual.visual_current if visual else None,
        )

    def current_scope(self, scope: SummaryScope | None, hits: Sequence[ImageHit]) -> bool:
        """Recheck adoption witnesses without re-running ranking or opening image files."""
        limits = from_config(self.config)
        if not limits.enabled:
            return False
        with closing(open_connection(self._index.db_path, read_only=True)) as conn:
            conn.execute("BEGIN")
            context = self._context(conn, scope, lambda: False)
            return bool(context and all(current_hit(hit, context) for hit in hits))

    def current(self, job: _ReplyJob, hits: Sequence[ImageHit]) -> bool:
        """Revalidate a request before dispatch using the original conversation scope."""
        return self.current_scope(job.summary_scope, hits)

    def _positions(self, conn: Connection, turn: _Turn) -> tuple[ImageWitness, ...] | None:
        if not turn.inputs:
            return ()
        rows = self.source.store.get_messages_by_ids(
            turn.ids, connection=conn, include_catalog_notes=True
        )
        selected = []
        for item in reversed(turn.inputs):
            row = rows.get(item.row_id)
            if (
                row is None
                or row.direction != "incoming"
                or (row.conversation.language_scope_key(), row.perception.visibility) != turn.scope
                or not same_image_source(row.perception, item.source, allow_renames=True)
            ):
                return None
            selected.append(row)
        return self.source.capture_many(selected, purpose="recall", connection=conn)

    def search(
        self, job: _ReplyJob, query: ImageQuery, *, limit: int | None = None
    ) -> ImageSearchResult:
        """Resolve a validated tool request or an incoming turn on the caller's worker."""
        if not job.summary_scope:
            return ImageSearchResult("unavailable")
        limits = from_config(self.config)
        if limit is not None:
            limits = replace(limits, results=limit, candidates=min(limit, limits.candidates))
        return self._search(_Turn(job.summary_scope, _originals(job), limits), query)

    def for_message(
        self,
        job: _ReplyJob,
        row_id: int,
        position: int | None,
        include_similar: bool | None,
        limit: int,
        position_kind: Literal["attachment", "segment"] = "attachment",
        expected: Perception | None = None,
    ) -> ImageSearchResult:
        """Resolve a precise original. A notebook path or raw hash cannot identify it."""
        if not job.summary_scope or position is None:
            return ImageSearchResult("unavailable")
        limits = from_config(self.config)
        if not limits.enabled or not limits.tool:
            return ImageSearchResult("disabled")
        with closing(open_connection(self._index.db_path, read_only=True)) as conn:
            conn.execute("BEGIN")
            if expected:
                row = self.source.store.get_messages_by_ids((row_id,), connection=conn).get(row_id)
                if (
                    row is None
                    or not same_image_source(row.perception, expected, allow_renames=True)
                    or (position_kind == "attachment" and position >= len(expected.attachments))
                ):
                    return ImageSearchResult("unavailable")
            pictures = tuple(
                item
                for item in self.source.recall_positions(conn, (row_id,))
                if item.location.path == str(position)
                and item.location.position_kind == position_kind
                and item.location.owner_key == job.summary_scope[0]
            )
        if len(pictures) != 1:
            return ImageSearchResult("unavailable")
        return self.search(
            job, ImageQuery("by_message", pictures, include_similar=include_similar), limit=limit
        )

    def _search(
        self,
        turn: _Turn,
        query: ImageQuery,
        cancelled: Callable[[], bool] = lambda: False,
        previous: tuple[_Turn, ImageSearchResult] | None = None,
        hints: ImageHints | None = None,
    ) -> ImageSearchResult:
        started = timing_now()
        limits = turn.limits
        if not limits.enabled or not (limits.automatic if query.mode == "auto" else limits.tool):
            return ImageSearchResult("disabled")
        # The Memory and original-availability readers borrow their own connections.
        # Never hold a pool permit while entering either one.
        with closing(open_connection(self._index.db_path, read_only=True)) as conn:
            conn.execute("BEGIN")
            context = self._context(conn, turn.scope, cancelled)
            if not context:
                return ImageSearchResult("unavailable")
            if hints:
                context = replace(
                    context,
                    recalled=hints.hits,
                    vector=hints.vector,
                    access=replace(
                        context.access,
                        constraints=replace(hints.constraints, when=context.access.now),
                    ),
                )
            pictures = self._positions(conn, turn)
            if pictures is None:
                return ImageSearchResult("stale")
            if query.mode == "auto":
                if not turn.inputs:
                    return ImageSearchResult("unavailable")
                query = _automatic(turn.inputs, pictures)
                if previous:
                    old, result = previous
                    old_query = _automatic(old.inputs, ())
                    if old_query == replace(query, pictures=(), incoming=(), preferred=None):
                        context = replace(context, reuse=result.hits)
            else:
                actor = turn.inputs[-1].source.sender_id if turn.inputs else None
                query = _signals(replace(query, incoming=pictures), actor)
            result = search_images(query, context, limits)
        return replace(result, elapsed_ms=round((timing_now() - started) * 1000))

    async def _load(
        self,
        turn: _Turn,
        cancel: Event,
        previous: tuple[_Turn, ImageSearchResult] | None,
        hints: ImageHints | None = None,
    ) -> ImageSearchResult:
        try:
            return await asyncio.to_thread(
                self._search, turn, ImageQuery(), cancel.is_set, previous, hints
            )
        except Exception as error:
            trace = " > ".join(
                f"{frame.f_code.co_name}:{line}" for frame, line in walk_tb(error.__traceback__)
            )
            logger.warning("图片记忆预取失败，类型 %s，调用位置 %s", type(error).__name__, trace)
            return ImageSearchResult("failed")

    def hints(
        self, scope: SummaryScope | None, records: tuple[TimelineRecord, ...]
    ) -> Callable[[ImageHints], None] | None:
        """Hand off already paid-for representations from the same authored query only."""
        if not scope or not records or any(record_source_kind(r) != "inbox" for r in records):
            return None
        key = scope, frozenset(row.id for row in records)
        window = self._pending.get(key)
        if not window or not window.turn.limits.text:
            return None
        sources = {item.row_id: item.source for item in window.turn.inputs}
        if any(
            row.content != authored_text(sources[row.id]) or sources[row.id].attachments
            for row in records
        ):
            return None

        def deliver(hints: ImageHints) -> None:
            if (
                self._pending.get(key) is window
                and not window.enriched
                and window.turn.limits == from_config(self.config)
                and (hints.vector or any(hit.source for hit in hints.hits))
            ):
                window.enriched = asyncio.create_task(
                    self._load(window.turn, window.cancel, None, hints)
                )

        return deliver

    def _begin(self, turn: _Turn, *, claim: bool) -> None:
        if not turn.inputs or not turn.limits.enabled or not turn.limits.automatic:
            return
        key = turn.scope, turn.ids
        window = self._pending.get(key)
        if window and window.turn == turn:
            self._pending.move_to_end(key)
            window.replayed |= claim and window.claimed
            window.claimed |= claim
            return
        previous = None
        remembered: set[str] | None = None
        for prior_key, old in tuple(self._pending.items()):
            scope, ids = prior_key
            if scope != turn.scope or not ids.intersection(key[1]):
                continue
            old.stop()
            self._pending.pop(prior_key)
            if remembered is None:
                remembered = old.remembered
            else:
                remembered.update(old.remembered)
            if (
                ids < key[1]
                and old.turn.limits == turn.limits
                and old.task.done()
                and not old.task.cancelled()
            ):
                result = old.task.result()
                if result.hits:
                    previous = old.turn, result
        cancel = Event()
        self._pending[key] = _Window(
            turn,
            asyncio.create_task(self._load(turn, cancel, previous)),
            cancel,
            remembered if remembered is not None else set(),
            timing_now(),
            claimed=claim,
        )
        while len(self._pending) > _MAX_PENDING:
            self._pending.popitem(last=False)[1].stop()

    def prefetch(self, batch: Sequence[_Heard]) -> None:
        """Begin at admission, even on an image-only turn without heuristic words."""
        target = batch[-1].perception
        if target.channel != "qq" or not target.route:
            return
        scope = summary_scope_for(
            target.channel,
            target.sender_id,
            target.trust,
            target.visibility,
            batch[-1].recall_key()[0].language_scope_key(),
        )
        if scope:
            self._begin(_Turn(scope, _inputs(batch), from_config(self.config)), claim=False)

    def start(self, job: _ReplyJob) -> None:
        """Join unchanged work before the existing media and heuristic phases."""
        if job.summary_scope:
            self._begin(
                _Turn(job.summary_scope, _originals(job), from_config(self.config)), claim=True
            )

    def _window(self, job: _ReplyJob) -> _Window | None:
        if not job.summary_scope:
            return None
        turn = _Turn(job.summary_scope, _originals(job), from_config(self.config))
        window = self._pending.get((turn.scope, turn.ids))
        return window if window and window.turn == turn else None

    def remembered(self, job: _ReplyJob) -> set[str]:
        """Share reinforcement identities across Planner restarts of a single turn."""
        window = self._window(job)
        return window.remembered if window else set()

    def ready(self, job: _ReplyJob) -> ImageSearchResult | None:
        """Observe readiness synchronously. A later fit may take a late result."""
        limits = from_config(self.config)
        if not limits.enabled or not limits.automatic:
            return ImageSearchResult("disabled")
        window = self._window(job)
        if not window or window.cancel.is_set():
            return ImageSearchResult("cancelled") if job.summary_scope and _originals(job) else None
        task = window.enriched if window.enriched and window.enriched.done() else window.task
        if not task.done():
            window.waiting = True
            return ImageSearchResult(
                "waiting", elapsed_ms=round((timing_now() - window.started) * 1000)
            )
        result = task.result()
        return replace(
            result,
            late=window.waiting,
            reused=result.queries if window.replayed else result.reused,
        )

    def cancel_disallowed(self, allows: Callable[[ConversationKey], bool]) -> None:
        """Drop pending and completed reads when a route or runtime loses access."""
        for key in tuple(self._pending):
            if not allows(ConversationKey.from_scope_key(key[0][0])):
                self._pending.pop(key).stop()
