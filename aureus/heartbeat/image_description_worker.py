"""One bounded scheduler for scoped background recognition (D185, D522).

Pending-key registration and completion adapted from MaiBot 1.4.8 (GPL-3.0),
src/chat/image_system/image_manager.py and src/emoji_system/emoji_manager.py.
Aureus checks task identity, scopes and every occurrence before publishing.
"""

import asyncio
import logging
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace
from functools import partial
from itertools import count

from aureus.common import VisionConfig
from aureus.organs import ModelPreference
from aureus.timeline import TimelineRecord, VisibilityScope

from .deferred_image import Current, DeferredImage
from .image_recognition import (
    RECOGNITION_ADMISSION,
    RECOGNITION_ATTEMPTS,
    RECOGNITION_CURRENT,
    Candidate,
    Flight,
    Grant,
    InferenceKey,
    Recognition,
    RecognitionTicket,
    Submission,
)
from .inbox_captions import OriginalDigest
from .inbox_images import InboxImageIndex
from .inbox_media import AttachmentReader, ImageIndexer, exact_emoji_match
from .inbox_queries import matches_attachment_snapshot
from .inbox_store import ConversationKey, InboxImageNote, InboxStore
from .perception import MediaReference, Perception
from .round_trace import CURRENT_TRACE, BackgroundImageTrace
from .vision_image import _MAX_IMAGE_BYTES

logger = logging.getLogger(__name__)

type ImageDescriber = Callable[[Perception, MediaReference, bytes, str], Awaitable[str]]
type CheckedDescriber = Callable[
    [Perception, MediaReference, bytes, str, ModelPreference, Current], Awaitable[str]
]
type TraceUpdate = Callable[[BackgroundImageTrace], None]
type Allows = Callable[[ConversationKey], bool]
type BatchIdentity = tuple[
    ConversationKey, VisibilityScope, int, int, ModelPreference, bool, tuple[int, ...]
]


class ImageDescriptionWorker:
    """Own the queue on the event loop. Only the active flight can invoke an organ."""

    def __init__(
        self,
        store: InboxStore,
        read: AttachmentReader,
        *,
        describe: ImageDescriber | None,
        allows: Allows | None = None,
        index_image: ImageIndexer | None = None,
        on_update: TraceUpdate | None = None,
        max_images: int = 8,
        history_limit: int = 20,
        describe_current: CheckedDescriber | None = None,
        generation: Callable[[], int] | None = None,
        vision: VisionConfig | None = None,
    ) -> None:
        if not 1 <= max_images <= 20:
            raise ValueError("后台描述图片上限必须是 1–20")
        if not 1 <= history_limit <= 50:
            raise ValueError("后台描述历史范围必须是 1–50")
        self._store = store
        self._allows = allows or (lambda _: True)
        self._read = read
        self._describe = describe
        self._describe_current = describe_current
        self._index_image = index_image
        self._generation = generation or (lambda: 0)
        self._vision = vision or VisionConfig()
        self.caption_index: InboxImageIndex | None = None
        self._on_update = on_update
        self._max_images = max_images
        self._history_limit = history_limit
        self._batch_limit = max_images + history_limit
        self._queue_limit = 2 * self._batch_limit
        self._order = count(1)
        self._trace: BackgroundImageTrace | None = None
        self._live: dict[Candidate, None] = {}
        self._batches: dict[BatchIdentity, Submission] = {}
        self._flight: Flight | None = None
        self._inference: asyncio.Task[None] | None = None
        self._loading: Candidate | None = None
        self._reader: asyncio.Task[None] | None = None
        self._tasks: set[asyncio.Task[None]] = set()
        self._idle = asyncio.Event()
        self._idle.set()
        self._write_lock = asyncio.Lock()
        # Retain no pixels in completed keys. A concurrent submission may still be
        # checking its digest when a fast model returns.
        self._completed: OrderedDict[tuple[InferenceKey, Grant], Recognition] = OrderedDict()
        self._failed: OrderedDict[tuple[InferenceKey, Grant], None] = OrderedDict()

    @property
    def trace(self) -> BackgroundImageTrace | None:
        """Expose the newest recorded submission regardless of completion order."""
        return self._trace

    def start(
        self,
        conversation: ConversationKey,
        visibility: VisibilityScope,
        round_id: int,
        history: Sequence[TimelineRecord],
        messages: Sequence[TimelineRecord],
        sources: Sequence[Perception],
        *,
        vlm_enabled: bool = True,
        deferred: Sequence[DeferredImage] = (),
        preference: ModelPreference = ModelPreference.PREFERRED,
        declined_count: int = 0,
    ) -> RecognitionTicket:
        """Submit a bounded D480 window without cancelling other authorized work."""
        describe = vlm_enabled and (
            self._describe_current is not None or self._describe is not None
        )
        window = (*history[-self._history_limit :], *messages[-self._history_limit :])[
            -self._history_limit :
        ]
        generation = self._generation()
        identity: BatchIdentity = (
            conversation,
            visibility,
            round_id,
            generation,
            preference,
            describe,
            tuple(
                i for record in window if type(i := record.metadata.get("inbox_message_id")) is int
            ),
        )
        if not deferred and not declined_count and (previous := self._batches.get(identity)):
            return previous.ticket.observe()
        batch = Submission(
            conversation,
            visibility,
            round_id,
            generation,
            preference,
            describe,
            RecognitionTicket(next(self._order)),
            declined=declined_count,
        )
        if not deferred:
            self._batches[identity] = batch
        if declined_count:
            batch.ticket.decline(declined_count)
        seen: set[tuple[int, int]] = set()
        for index, item in enumerate(deferred):
            if (
                item.identifier is None
                or item.source.visibility is not visibility
                or not 0 <= item.position < len(item.source.attachments)
                or item.source.attachments[item.position].forward_sender
                or (item.identifier, item.position) in seen
            ):
                continue
            seen.add((item.identifier, item.position))
            candidate = Candidate(
                batch,
                item.identifier,
                item.source,
                item.position,
                False,
                replace(item, data=b""),
                item.data,
            )
            self._enqueue(candidate, decline=index >= self._max_images)
        if describe or self._index_image is not None:
            current = {
                identifier: sources[i] if i < len(sources) else None
                for i in range(max(0, len(messages) - self._history_limit), len(messages))
                if type(identifier := messages[i].metadata.get("inbox_message_id")) is int
            }
            scanned: set[int] = set()
            for record in reversed(window):
                identifier = record.metadata.get("inbox_message_id")
                if (
                    type(identifier) is not int
                    or identifier in scanned
                    or record.visibility is not visibility
                ):
                    continue
                scanned.add(identifier)
                source = current.get(identifier)
                if source is None:
                    self._enqueue(Candidate(batch, identifier, None, -1, identifier not in current))
                elif source.visibility is visibility:
                    self._add_images(batch, identifier, source, False, seen)
        batch.sealed = True
        self._complete(batch)
        self._schedule()
        return batch.ticket.observe()

    def _add_images(
        self,
        batch: Submission,
        identifier: int,
        source: Perception,
        historical: bool,
        seen: set[tuple[int, int]],
    ) -> None:
        for position in reversed(range(len(source.attachments))):
            attachment = source.attachments[position]
            if (
                attachment.kind == "image"
                and not attachment.is_emoji
                and not attachment.forward_sender
                and (identifier, position) not in seen
            ):
                self._enqueue(Candidate(batch, identifier, source, position, historical))

    def _buffers(self) -> int:
        # Reserve a slot before the reader yields to prevent synchronous submissions
        # from filling its buffer. The active flight owns one separate buffer.
        return sum(
            bool(item.data) or item is self._loading
            for item in self._live
            if item.phase in {"waiting", "loading", "prepared"}
        )

    def _enqueue(self, item: Candidate, *, decline: bool = False) -> None:
        batch = item.batch
        if item.waiting_position:
            batch.ticket.track(item.address)
        if item.deferred and (not item.data or len(item.data) > _MAX_IMAGE_BYTES):
            self._live[item] = None
            batch.outstanding += 1
            self._finish(item, "unavailable")
            return
        if item.data and self._buffers() >= self._max_images:
            reference = item.deferred
            if reference and (
                reference.source_digest or reference.registration or reference.scene_target
            ):
                item.data = b""
            else:
                decline = True
        if not decline and self._live:
            active = self._flight.owner.batch if self._flight else next(iter(self._live)).batch
            reserved = min(sum(sub.batch is active for sub in self._live), self._batch_limit)
            queued = len(self._live) - reserved
            if queued >= self._queue_limit and not (
                batch is active and reserved < self._batch_limit
            ):
                oldest = next(
                    (
                        sub
                        for sub in self._live
                        if sub.historical
                        and sub.batch is not active
                        and sub.phase in {"waiting", "prepared", "loading"}
                    ),
                    None,
                )
                if oldest:
                    self._finish(oldest, "capacity")
                    if oldest is self._loading and self._reader and not self._reader.cancelling():
                        self._reader.cancel()
                else:
                    decline = True
        batch.outstanding += 1
        self._live[item] = None
        if decline:
            self._finish(item, "capacity")

    def cancel_scope(self, key: ConversationKey, visibility: VisibilityScope | None = None) -> None:
        """Invalidate only the selected grant, including queued writes."""
        self._cancel(
            lambda batch: (
                batch.conversation == key and (visibility is None or batch.visibility is visibility)
            )
        )

    def cancel_disallowed(self, allows: Allows) -> None:
        """Drop pending and active work for revoked grants."""
        self._cancel(lambda batch: not allows(batch.conversation))

    def cancel(self) -> None:
        """Preempt recognition and prevent uncommitted writes on shutdown."""
        self._cancel(lambda _: True)

    def _cancel(self, matches: Callable[[Grant], bool]) -> None:
        for item in tuple(self._live):
            if matches(item.batch.grant):
                item.batch.cancelled = True
                self._finish(item, "cancelled")
        if (
            self._reader
            and not self._reader.cancelling()
            and self._loading
            and self._loading.batch.cancelled
        ):
            self._reader.cancel()
        if self._inference and self._flight:
            for item in tuple(self._flight.subscribers):
                if matches(item.batch.grant):
                    item.batch.cancelled = True
                    self._flight.subscribers.remove(item)
            if not any(
                self._allowed(sub.batch, sub.batch.conversation) for sub in self._flight.subscribers
            ):
                self._flight.accepting = False
                if not self._inference.cancelling():
                    self._inference.cancel()
        for cache in (self._completed, self._failed):
            for key in tuple(cache):
                if matches(key[1]):
                    del cache[key]

    async def wait(self) -> None:
        """Drain current and subsequently admitted work, including shielded writers."""
        await self._idle.wait()

    def _allowed(self, batch: Submission, key: ConversationKey) -> bool:
        return not batch.cancelled and batch.generation == self._generation() and self._allows(key)

    def _active(self, item: Candidate) -> bool:
        return item in self._live and self._allowed(item.batch, item.batch.conversation)

    def _publish(self, trace: BackgroundImageTrace) -> None:
        if self._trace is None or trace.submission_sequence >= self._trace.submission_sequence:
            self._trace = trace
        if self._on_update:
            self._on_update(trace)

    def _complete(self, batch: Submission) -> None:
        if batch.outstanding or not batch.sealed or batch.ticket.done.is_set():
            return
        batch.ticket.complete()
        for key, value in tuple(self._batches.items()):
            if value is batch:
                del self._batches[key]
        if not batch.awaiting_receipt:
            self._terminal(batch)

    def _terminal(self, batch: Submission) -> None:
        if batch.processed or batch.declined or batch.reason:
            status = "failed" if batch.reason or batch.declined else "completed"
            self._publish(
                batch.trace("cancelled" if batch.cancelled or batch.withdrawn else status)
            )

    def _finish(self, item: Candidate, outcome: str, reason: str = "") -> None:
        if item not in self._live:
            return
        del self._live[item]
        item.phase = "done"
        item.data = b""
        batch = item.batch
        batch.outstanding -= 1
        if outcome == "capacity":
            batch.declined += 1
            batch.ticket.decline()
        if reason:
            batch.reason = batch.reason or reason
            logger.warning("后台图片任务失败，原因类型：%s", reason)
        if item.waiting_position:
            batch.ticket.settle(item.address, outcome)
        self._complete(batch)

    async def _current(self, item: Candidate, *, indexing: bool = False) -> bool:
        def allowed() -> bool:
            return (indexing or item in self._live) and self._allowed(
                item.batch, item.batch.conversation
            )

        if not allowed() or item.source is None:
            return False
        stored = await asyncio.to_thread(
            self._store.get_visible_attachment,
            item.batch.conversation,
            item.identifier,
            item.position,
        )
        return (
            allowed()
            and matches_attachment_snapshot(stored, item.source, item.attachment)
            and (stored[2] == item.expected or (indexing and stored[2] == item.writing))
        )

    def _launch(self, task: asyncio.Task[None]) -> None:
        self._idle.clear()
        self._tasks.add(task)
        task.add_done_callback(self._finished)

    def _finished(self, task: asyncio.Task[None]) -> None:
        self._tasks.discard(task)
        if task is self._reader:
            self._reader = self._loading = None
        if task is self._inference:
            self._inference = self._flight = None
        try:
            if not task.cancelled():
                task.result()
        finally:
            self._schedule()
            if not self._tasks:
                self._idle.set()

    def _schedule(self) -> None:
        """Register tasks before yielding. Completion owns cleanup only for its own slot."""
        if not self._live:
            self._completed.clear()
            return
        queue = sorted(
            (item for item in self._live if item.phase in {"waiting", "loading", "prepared"}),
            key=lambda item: item.priority,
        )
        if not queue:
            return
        token = CURRENT_TRACE.set(None)
        try:
            if not self._inference and queue[0].phase == "prepared":
                item = queue.pop(0)
                assert item.key is not None
                work = Flight(item, item.key, item.data, [item])
                item.phase = "running"
                item.data = b""
                self._flight = work
                self._inference = asyncio.create_task(
                    self._execute(work), name="aureus-background-image-description"
                )
                self._launch(self._inference)
            if self._reader:
                return
            reader = next((item for item in queue if item.phase == "waiting"), None)
            if not reader:
                return
            if not reader.data and self._buffers() >= self._max_images:
                # A verified reference can relinquish its pixels to let a new digest
                # join the active inference. Re-read and compare it before use.
                spare = next(
                    (item for item in reversed(queue) if item.phase == "prepared" and item.data),
                    None,
                )
                if spare:
                    spare.data = b""
                else:
                    # Hash a queued payload first. Its verified reference then
                    # releases a slot without changing inference priority.
                    reader = next(item for item in queue if item.phase == "waiting" and item.data)
            self._loading = reader
            reader.phase = "loading"
            self._reader = asyncio.create_task(self._prepare(reader), name="aureus-image-read")
            self._launch(self._reader)
        finally:
            CURRENT_TRACE.reset(token)

    async def _read_data(self, item: Candidate) -> tuple[bytes, str] | None:
        assert item.source is not None
        if item.data and item.deferred:
            return item.data, item.deferred.mime
        return await self._read(item.source, item.attachment)

    async def _identify(self, item: Candidate, data: bytes, mime: str) -> InferenceKey | None:
        if not data or len(data) > _MAX_IMAGE_BYTES:
            return None
        digest = await asyncio.to_thread(OriginalDigest, data)
        deferred = item.deferred
        if deferred:
            target = deferred.scene_target or deferred.registration
            if (
                (target and target[1] != digest)
                or (deferred.source_digest and deferred.source_digest != digest)
                or mime != deferred.mime
            ):
                return None
        transform = deferred or self._vision
        return InferenceKey(
            "sticker" if item.attachment.is_emoji else "gif" if mime == "image/gif" else "static",
            digest,
            mime,
            transform.image_max_side,
            transform.image_compression_threshold_mb,
            deferred.preference if deferred else item.batch.preference,
            item.batch.generation,
        )

    async def _prepare(self, item: Candidate) -> None:
        batch = item.batch
        try:
            if not self._active(item):
                self._finish(item, "invalidated")
                return
            if not item.deferred and len(batch.ordinary) >= self._max_images:
                self._finish(item, "limit")
                return
            if item.source is None:
                row = await asyncio.to_thread(
                    self._store.get_visible_message, batch.conversation, item.identifier
                )
                if (
                    self._active(item)
                    and row
                    and row.direction == "incoming"
                    and row.perception.visibility is batch.visibility
                ):
                    self._add_images(batch, item.identifier, row.perception, item.historical, set())
                self._finish(item, "scanned")
                return
            if not await self._current(item):
                self._finish(item, "invalidated")
                return
            media = await self._read_data(item)
            if not media or not self._active(item):
                self._finish(item, "unavailable")
                return
            item.data, mime = media
            key = await self._identify(item, item.data, mime)
            if not key or not self._active(item):
                self._finish(item, "invalidated")
                return
            item.key = key
            if not item.deferred:
                batch.ordinary.add(key)
            if item.describe:
                await self._lookup(item, key)
            if not self._active(item):
                self._finish(item, "invalidated")
                return
            if item.deferred and not item.cached and not await item.deferred.eligible():
                self._finish(item, "invalidated")
                return
            if not self._active(item):
                self._finish(item, "invalidated")
                return
            flight = self._flight
            if (
                item.describe
                and not item.cached
                and flight
                and flight.data
                and flight.accepting
                and flight.owner.describe
                and not flight.owner.cached
                and flight.key == key
                and batch.grant.compatible(flight.owner.batch.grant)
            ):
                item.data = b""
                item.phase = "running"
                flight.subscribers.append(item)
                if flight.admitted and item.waiting_position:
                    batch.ticket.admit(item.address)
                self._record(item, "join")
            else:
                item.phase = "prepared"
        except Exception as error:
            self._finish(item, "failed", type(error).__name__)

    async def _lookup(self, item: Candidate, key: InferenceKey) -> None:
        registration = item.deferred.registration if item.deferred else None
        if registration and await asyncio.to_thread(exact_emoji_match, *registration):
            item.cached = InboxImageNote("emoji_catalog", key.digest, exact_emoji=True)
        elif self.caption_index and key.kind != "sticker" and item.attachment.kind == "image":
            exact = await self.caption_index.recall_exact_caption(
                item.batch.conversation,
                item.batch.visibility,
                key.digest,
                exclude_message_id=item.identifier,
            )
            if exact and exact.kind == "exact":
                item.exact = exact
                item.cached = InboxImageNote("vlm_exact", exact.text)

    def _record(self, item: Candidate, action: str) -> None:
        assert item.key
        batch = item.batch
        batch.processed.add(item.key)
        batch.joins += int(action == "join")
        batch.hits += int(action == "hit")
        self._publish(batch.trace("running"))

    async def _permitted(self, flight: Flight) -> bool:
        # A new subscriber can arrive during the asynchronous source check.
        # Drop only stale occurrences and keep unrelated work in their batches alive.
        while flight.subscribers:
            item = flight.subscribers[0]
            if (
                await self._current(item)
                and (not item.deferred or await item.deferred.eligible())
                and self._active(item)
            ):
                return True
            if flight.subscribers and flight.subscribers[0] is item:
                flight.subscribers.pop(0)
                item.batch.withdrawn = True
                self._finish(item, "invalidated")
        flight.accepting = False
        return False

    async def _infer(self, flight: Flight) -> Recognition:
        item, key = flight.owner, flight.key
        current = partial(self._permitted, flight)
        assert item.source

        def attempts(count: int) -> None:
            item.batch.attempts += count

        item.batch.awaiting_receipt = True
        if not item.deferred and self._describe_current is None:
            attempts(1)
        self._record(item, "infer")
        token = RECOGNITION_ADMISSION.set(flight.admit)
        check = RECOGNITION_CURRENT.set(current)
        counter = RECOGNITION_ATTEMPTS.set(attempts)
        try:
            if item.deferred:
                result = await replace(item.deferred, data=flight.data).infer(current)
            elif self._describe_current:
                result = (
                    await self._describe_current(
                        item.source, item.attachment, flight.data, key.mime, key.preference, current
                    )
                ).strip()
            else:
                assert self._describe
                result = (
                    await self._describe(item.source, item.attachment, flight.data, key.mime)
                ).strip()
            return Recognition(result or None, reason="" if result else "空图片说明")
        except Exception as error:
            return Recognition(None, reason=type(error).__name__)
        finally:
            RECOGNITION_ADMISSION.reset(token)
            RECOGNITION_CURRENT.reset(check)
            RECOGNITION_ATTEMPTS.reset(counter)
            item.batch.awaiting_receipt = False
            if item.batch.ticket.done.is_set():
                self._terminal(item.batch)

    async def _recognize(self, flight: Flight) -> Recognition | None:
        item = flight.owner
        if not item.describe or item.cached:
            if item.cached:
                self._record(item, "hit")
            flight.accepting = False
            return None
        if not await self._permitted(flight):
            flight.accepting = False
            return None
        if not self._active(item):
            # A scope may have been revoked while checking the other subscribers.
            # Attribute a fresh attempt only to a surviving, authorized owner.
            item = next(sub for sub in flight.subscribers if self._active(sub))
            flight.owner = item
        for (key, grant), value in self._completed.items():
            if (
                flight.key == key
                and item.batch.grant.compatible(grant)
                and self._allows(grant.conversation)
            ):
                self._record(item, "join")
                flight.accepting = False
                return value
        for key, grant in self._failed:
            if key == flight.key and item.batch.grant.compatible(grant):
                flight.accepting = False
                return Recognition(None, reason="此前识别失败")
        recognition = await self._infer(flight)
        flight.accepting = False
        holder = next((sub for sub in flight.subscribers if self._active(sub)), None)
        if holder:
            identity = flight.key, holder.batch.grant
            self._completed[identity] = recognition
            if len(self._completed) > self._queue_limit + self._batch_limit:
                self._completed.popitem(last=False)
            if not recognition.result:
                self._failed[identity] = None
                if len(self._failed) > self._queue_limit:
                    self._failed.popitem(last=False)
        return recognition

    async def _execute(self, flight: Flight) -> None:
        item = flight.owner
        try:
            if not flight.data:
                if not await self._current(item):
                    return
                media = await self._read_data(item)
                if not media or await self._identify(item, *media) != flight.key:
                    return
                flight.data = media[0]
            recognition = await self._recognize(flight)
            for target in tuple(flight.subscribers):
                if self._active(target):
                    try:
                        await self._deliver(target, recognition)
                    except Exception as error:
                        self._finish(target, "failed", type(error).__name__)
            # Embeddings may need a gateway permit. Every subscriber's independent
            # write can finish before a foreground text attempt releases its permit.
            if self._index_image:
                for target in tuple(flight.subscribers):
                    if not target.deferred and not target.exact:
                        await self._index(target, flight.data)
        except Exception as error:
            for target in flight.subscribers:
                if target.phase == "running":
                    self._finish(target, "failed", type(error).__name__)
        finally:
            flight.accepting = False
            flight.data = b""
            for target in flight.subscribers:
                if target.phase == "running":
                    self._finish(target, "invalidated")

    async def _index(self, item: Candidate, data: bytes) -> None:
        assert self._index_image and item.source
        try:
            if await self._current(item, indexing=True):
                await self._index_image(item.source, item.attachment, data)
        except Exception as error:
            logger.warning("后台图片索引失败，原因类型：%s", type(error).__name__)
        if not item.describe:
            self._finish(item, "indexed")

    async def _deliver(self, item: Candidate, recognition: Recognition | None) -> None:
        assert item.source is not None
        if not await self._current(item):
            self._finish(item, "invalidated")
            return
        if not item.describe:
            return
        if not self._active(item):
            self._finish(item, "invalidated")
            return
        note = item.cached
        if (
            note
            and item.deferred
            and item.deferred.registration
            and not await asyncio.to_thread(exact_emoji_match, *item.deferred.registration)
        ):
            self._finish(item, "invalidated")
            return
        if not note and recognition and recognition.result:
            if item.deferred:
                note = await item.deferred.apply(
                    recognition.result, partial(self._current, item), recognition.mutations
                )
            elif isinstance(recognition.result, str):
                note = InboxImageNote("vlm_direct", recognition.result)
        if not note:
            self._finish(item, "failed", recognition.reason if recognition else "")
        elif item.deferred and item.deferred.scene_target:
            self._finish(item, "ready")
        elif self._active(item):
            item.phase = "writing"
            item.writing = note
            self._launch(asyncio.create_task(self._write(item, note), name="aureus-image-note"))

    async def _write(self, item: Candidate, note: InboxImageNote) -> None:
        """A begun transaction drains independently. Never compensate or reissue it."""
        assert item.source and item.key
        try:
            async with self._write_lock:
                if not self._active(item):
                    self._finish(item, "invalidated")
                    return
                saved = await asyncio.to_thread(
                    self._store.save_image_note,
                    item.identifier,
                    item.source,
                    item.position,
                    note,
                    expected_note=item.expected,
                    match=item.exact,
                    digest=item.key.digest if note.source in {"vlm_direct", "vlm_exact"} else None,
                    allows=partial(self._allowed, item.batch),
                )
            if saved:
                self._finish(item, "ready")
            else:
                self._finish(item, "failed", "说明未保存")
        except Exception as error:
            self._finish(item, "failed", type(error).__name__)
