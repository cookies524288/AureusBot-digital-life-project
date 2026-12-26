"""当前会话普通图片的后台描述与索引任务（D185）。"""

import asyncio
import logging
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from functools import partial
from hashlib import sha256
from itertools import count
from typing import Literal

from aureus.heartbeat.inbox_captions import CaptionMatch
from aureus.heartbeat.inbox_images import InboxImageIndex
from aureus.heartbeat.inbox_media import (
    AttachmentReader,
    DeferredImage,
    ImageIndexer,
    exact_emoji_match,
)
from aureus.heartbeat.inbox_store import ConversationKey, InboxImageNote, InboxStore
from aureus.heartbeat.perception import MediaReference, Perception
from aureus.heartbeat.round_timing import timing_now
from aureus.heartbeat.round_trace import CURRENT_TRACE, BackgroundImageTrace
from aureus.timeline import TimelineRecord, VisibilityScope

logger = logging.getLogger(__name__)

ImageDescriber = Callable[[Perception, MediaReference, bytes, str], Awaitable[str]]
TraceUpdate = Callable[[BackgroundImageTrace], None]


@dataclass(frozen=True)
class _ImageBatch:
    """Timeline and inbox IDs overlap. Only submission order can merge the two queues."""

    conversation: ConversationKey
    round_id: int
    visibility: VisibilityScope
    inbox_ids: tuple[int, ...]
    order: int = field(compare=False)


class ImageDescriptionWorker:
    """每个实例只维护一个当前会话的后台任务。"""

    def __init__(
        self,
        store: InboxStore,
        read: AttachmentReader,
        *,
        describe: ImageDescriber | None,
        allows: Callable[[ConversationKey], bool] | None = None,
        index_image: ImageIndexer | None = None,
        on_update: TraceUpdate | None = None,
        max_images: int = 8,
        history_limit: int = 20,
    ) -> None:
        if not 1 <= max_images <= 20:
            raise ValueError("后台描述图片上限必须是 1–20")
        if not 1 <= history_limit <= 50:
            raise ValueError("后台描述历史范围必须是 1–50")
        self._store = store
        self._allows = allows
        self._read = read
        self._describe = describe
        self._index_image = index_image
        self.caption_index: InboxImageIndex | None = None
        self._on_update = on_update
        self._max_images = max_images
        self._history_limit = history_limit
        self._task: asyncio.Task[None] | None = None
        self._tasks: set[asyncio.Task[None] | asyncio.Task[bool]] = set()
        self._trace: BackgroundImageTrace | None = None
        self._last_started: _ImageBatch | None = None
        self._order = count()
        self._digest_conversation: ConversationKey | None = None
        self._started_at = 0.0
        self._failed_digests: set[str] = set()
        self._write_lock = asyncio.Lock()
        self._pending: deque[tuple[_ImageBatch, DeferredImage]] = deque(maxlen=max_images)
        self._window: deque[tuple[_ImageBatch, TimelineRecord, ImageDescriber | None]] = deque(
            maxlen=history_limit
        )

    @property
    def trace(self) -> BackgroundImageTrace | None:
        """返回当前或最近一次任务的独立轨迹。"""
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
    ) -> None:
        """Serialize all image calls so a second worker never takes the reply permit."""
        deferred = deferred[-self._max_images :]
        recent_records = (*history[-self._history_limit :], *messages)[-self._history_limit :]
        describe = self._describe if vlm_enabled else None
        if describe is None and self._index_image is None:
            recent_records = ()
        batch = _ImageBatch(
            conversation,
            round_id,
            visibility,
            tuple(
                identifier
                for record in messages
                if type(identifier := record.metadata.get("inbox_message_id")) is int
            )
            or tuple(item.identifier for item in deferred if item.identifier is not None),
            next(self._order),
        )
        if self._last_started is not None and self._last_started.conversation == conversation:
            if (
                batch == self._last_started
                or any(batch == item[0] for item in self._window)
                or any(batch == item[0] for item in self._pending)
            ):
                return
            if self._task is not None and not self._task.done():
                self._pending.extend((batch, item) for item in deferred)
                self._window.extend((batch, record, describe) for record in recent_records)
                return
        self.cancel()
        if self._digest_conversation != conversation:
            self._failed_digests.clear()
            self._digest_conversation = conversation
        source_by_id = {
            record.metadata["inbox_message_id"]: source
            for record, source in zip(messages, sources, strict=False)
            if type(record.metadata.get("inbox_message_id")) is int
        }
        if not recent_records and not deferred:
            return
        self._last_started = batch
        self._started_at = timing_now()
        task = asyncio.create_task(
            self._run_batches(
                conversation,
                visibility,
                round_id,
                recent_records,
                source_by_id,
                describe,
                deferred,
            ),
            name="aureus-background-image-description",
        )
        self._task = task
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def cancel(self) -> None:
        """切换会话或停机时阻止新写入，不阻塞已开始的存储事务。"""
        self._pending.clear()
        self._window.clear()
        task = self._task
        self._task = None
        if task is None or task.done():
            return
        task.cancel()
        trace = self._trace
        if (
            trace is not None
            and self._last_started is not None
            and trace.conversation == self._last_started.conversation
            and trace.round_id == self._last_started.round_id
            and trace.status == "running"
        ):
            self._publish(
                BackgroundImageTrace(
                    trace.conversation,
                    trace.round_id,
                    trace.visibility,
                    trace.image_count,
                    "cancelled",
                    self._elapsed_ms(),
                    "后台任务已取消",
                )
            )

    async def wait(self) -> None:
        """等待当前任务及已发起的说明事务结束，用于停机与测试。"""
        tasks = tuple(self._tasks)
        if tasks:
            await asyncio.wait(tasks)

    def _publish(self, trace: BackgroundImageTrace) -> None:
        self._trace = trace
        if self._on_update is not None:
            self._on_update(trace)

    def _active(self, task: asyncio.Task[None]) -> bool:
        return self._task is task and not task.cancelling()

    def _elapsed_ms(self) -> int:
        return max(0, round((timing_now() - self._started_at) * 1000))

    def _save_note(
        self,
        task: asyncio.Task[None],
        identifier: int,
        source: Perception,
        position: int,
        note: InboxImageNote,
        match: CaptionMatch | None = None,
        digest: str | None = None,
    ) -> bool:
        if self._task is not task:
            return False
        return self._store.save_image_note(
            identifier,
            source,
            position,
            note,
            expected_note=None,
            match=match,
            digest=digest,
            allows=self._allows,
        )

    async def _write_note(
        self,
        task: asyncio.Task[None],
        identifier: int,
        source: Perception,
        position: int,
        note: InboxImageNote,
        match: CaptionMatch | None = None,
        digest: str | None = None,
    ) -> bool:
        async with self._write_lock:
            if not self._active(task):
                return False
            try:
                return await asyncio.to_thread(
                    self._save_note, task, identifier, source, position, note, match, digest
                )
            except Exception as error:
                logger.warning("后台图片说明写入失败，原因类型：%s", type(error).__name__)
                return False

    async def _run_batches(
        self,
        conversation: ConversationKey,
        visibility: VisibilityScope,
        round_id: int,
        records: Sequence[TimelineRecord],
        source_by_id: dict[int, Perception],
        describe: ImageDescriber | None,
        deferred: Sequence[DeferredImage],
    ) -> None:
        attempted_scenes: set[str] = set()
        await self._run(
            conversation,
            visibility,
            round_id,
            records,
            source_by_id,
            describe,
            deferred,
            attempted_scenes,
        )
        while self._task is asyncio.current_task() and (self._pending or self._window):
            current = min(
                (queue[0][0] for queue in (self._pending, self._window) if queue),
                key=lambda queued: queued.order,
            )
            batch: list[DeferredImage] = []
            window: list[TimelineRecord] = []
            while self._pending and self._pending[0][0] is current:
                _, item = self._pending.popleft()
                batch.append(item)
            while self._window and self._window[0][0] is current:
                _, record, describe = self._window.popleft()
                window.append(record)
            self._last_started = current
            self._started_at = timing_now()
            # Reload queued sources from the inbox so withdrawal and note checks still apply.
            await self._run(
                conversation,
                current.visibility,
                current.round_id,
                window,
                {},
                describe,
                batch,
                attempted_scenes,
            )

    async def _current(
        self, task: asyncio.Task[None], conversation: ConversationKey, item: DeferredImage
    ) -> bool:
        if not self._active(task) or item.identifier is None:
            return False
        stored = await asyncio.to_thread(
            self._store.get_visible_attachment, conversation, item.identifier, item.position
        )
        if not self._active(task) or stored is None:
            return False
        original, attachment, note = stored
        if (
            item.scene_target
            and item.robot_sender
            and item.robot_sender(original.channel, original.sender_id)
        ):
            return False
        return (
            original.route == item.source.route
            and original.sender_id == item.source.sender_id
            and original.visibility is item.source.visibility
            and attachment == item.source.attachments[item.position]
            and note == item.existing_note
        )

    async def _persist(
        self,
        task: asyncio.Task[None],
        identifier: int,
        source: Perception,
        position: int,
        note: InboxImageNote,
        match: CaptionMatch | None = None,
        digest: str | None = None,
    ) -> bool:
        write = asyncio.create_task(
            self._write_note(task, identifier, source, position, note, match, digest)
        )
        self._tasks.add(write)
        write.add_done_callback(self._tasks.discard)
        return await asyncio.shield(write)

    async def _run(
        self,
        conversation: ConversationKey,
        visibility: VisibilityScope,
        round_id: int,
        records: Sequence[TimelineRecord],
        source_by_id: dict[int, Perception],
        describe: ImageDescriber | None,
        deferred: Sequence[DeferredImage],
        attempted_scenes: set[str],
    ) -> None:
        task = asyncio.current_task()
        assert task is not None
        processed = 0
        attempts = 0
        reason = ""
        seen_digests: set[str] = set()

        async def ordinary(
            source: Perception, attachment: MediaReference, data: bytes, mime: str
        ) -> InboxImageNote | None:
            assert describe is not None
            text = (await describe(source, attachment, data, mime)).strip()
            return InboxImageNote("vlm_direct", text) if text else None

        async def process(
            identifier: int,
            source: Perception,
            position: int,
            recognize: Callable[[], Awaitable[InboxImageNote | None]],
            digest: str | None = None,
            *,
            persist: bool = True,
        ) -> None:
            nonlocal attempts, reason
            attempts += 1
            self._publish(
                BackgroundImageTrace(
                    conversation, round_id, visibility, attempts, "running", self._elapsed_ms()
                )
            )
            try:
                note = await recognize()
                if not self._active(task):
                    return
                if note is not None:
                    if not persist:
                        return
                    saved = await self._persist(
                        task, identifier, source, position, note, digest=digest
                    )
                    if saved or not self._active(task):
                        return
                    reason = reason or "说明未保存"
                    logger.warning("后台图片说明写入失败，原因类型：说明未保存")
                else:
                    reason = reason or "空图片说明"
                    logger.warning("后台图片描述失败，原因类型：空图片说明")
            except Exception as error:
                reason = reason or type(error).__name__
                logger.warning("后台图片描述任务失败，原因类型：%s", type(error).__name__)
            if digest is not None and self._active(task):
                self._failed_digests.add(digest)

        token = CURRENT_TRACE.set(None)
        try:
            for item in deferred:
                if item.identifier is None or item.source.visibility is not visibility:
                    continue
                current = partial(self._current, task, conversation, item)
                if not await current():
                    continue
                if item.scene_target:
                    _, digest = item.scene_target
                    if digest in attempted_scenes or sha256(item.data).hexdigest() != digest:
                        continue
                    attempted_scenes.add(digest)
                # An earlier item may have recognized these bytes while this turn was queued.
                if item.registration:
                    catalog, digest = item.registration
                    if await asyncio.to_thread(exact_emoji_match, catalog, digest):
                        saved = await self._persist(
                            task,
                            item.identifier,
                            item.source,
                            item.position,
                            InboxImageNote("emoji_catalog", digest, exact_emoji=True),
                        )
                        if not saved and self._active(task):
                            logger.warning("后台图片说明写入失败，原因类型：说明未保存")
                        continue
                if self._active(task):
                    await process(
                        item.identifier,
                        item.source,
                        item.position,
                        partial(item.recognize, current),
                        persist=item.scene_target is None,
                    )
            async for identifier, source, attachment, position in self._candidates(
                conversation, visibility, records, source_by_id
            ):
                if not self._active(task):
                    return
                try:
                    media = await self._read(source, attachment)
                except Exception as error:
                    logger.warning("后台图片读取失败，原因类型：%s", type(error).__name__)
                    continue
                if not self._active(task):
                    return
                if media is None:
                    continue
                data, mime = media
                digest = (await asyncio.to_thread(sha256, data)).hexdigest()
                if digest in seen_digests:
                    continue
                if digest in self._failed_digests and describe is not None:
                    continue
                seen_digests.add(digest)
                processed += 1
                # Direct vision skips foreground caption recall. An exact hit costs no model call.
                caption = None
                if describe is not None and self.caption_index is not None:
                    caption = await self.caption_index.recall_exact_caption(
                        conversation, visibility, digest, exclude_message_id=identifier
                    )
                    if not self._active(task):
                        return
                if caption and caption.kind == "exact":
                    saved = await self._persist(
                        task,
                        identifier,
                        source,
                        position,
                        InboxImageNote("vlm_exact", caption.text),
                        match=caption,
                        digest=digest,
                    )
                    if not saved and self._active(task):
                        logger.warning("后台图片说明写入失败，原因类型：说明未保存")
                elif describe is not None:
                    await process(
                        identifier,
                        source,
                        position,
                        partial(ordinary, source, attachment, data, mime),
                        digest,
                    )
                if caption is None and self._index_image is not None and self._active(task):
                    try:
                        await self._index_image(source, attachment, data)
                    except Exception as error:
                        logger.warning("后台图片索引失败，原因类型：%s", type(error).__name__)
                if processed >= self._max_images:
                    break
        except Exception as error:
            reason = type(error).__name__
            logger.warning("后台图片描述任务失败，原因类型：%s", reason)
        finally:
            CURRENT_TRACE.reset(token)
            if self._active(task) and attempts:
                status: Literal["completed", "failed"] = "failed" if reason else "completed"
                self._publish(
                    BackgroundImageTrace(
                        conversation,
                        round_id,
                        visibility,
                        attempts,
                        status,
                        self._elapsed_ms(),
                        reason,
                    )
                )

    async def _candidates(
        self,
        conversation: ConversationKey,
        visibility: VisibilityScope,
        records: Sequence[TimelineRecord],
        source_by_id: dict[int, Perception],
    ) -> AsyncIterator[tuple[int, Perception, MediaReference, int]]:
        seen_records: set[int] = set()
        for record in reversed(records):
            identifier = record.metadata.get("inbox_message_id")
            if (
                type(identifier) is not int
                or identifier in seen_records
                or record.visibility is not visibility
            ):
                continue
            seen_records.add(identifier)
            source = source_by_id.get(identifier)
            if source is None:
                original = await asyncio.to_thread(
                    self._store.get_visible_message, conversation, identifier
                )
                if original is None or original.direction != "incoming":
                    continue
                source = original.perception
            if source.visibility is not visibility:
                continue
            for position, attachment in reversed(tuple(enumerate(source.attachments))):
                if attachment.kind != "image" or attachment.is_emoji or attachment.forward_sender:
                    continue
                stored = await asyncio.to_thread(
                    self._store.get_visible_image, conversation, identifier, position
                )
                if stored is None:
                    continue
                perception, stored_attachment, note = stored
                if perception.visibility is not visibility or stored_attachment != attachment:
                    continue
                if (
                    note is not None
                    and note.source in {"vlm", "vlm_direct", "vlm_exact", "emoji_catalog"}
                    and note.value
                ):
                    continue
                yield identifier, perception, stored_attachment, position
