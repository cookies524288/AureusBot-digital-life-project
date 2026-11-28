"""当前会话普通图片的后台描述与索引任务（D185）。"""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from hashlib import sha256
from typing import Literal

from aureus.heartbeat.inbox_media import AttachmentReader, ImageIndexer
from aureus.heartbeat.inbox_store import ConversationKey, InboxImageNote, InboxStore
from aureus.heartbeat.perception import MediaReference, Perception
from aureus.heartbeat.round_timing import timing_now
from aureus.heartbeat.round_trace import CURRENT_TRACE, BackgroundImageTrace
from aureus.timeline import TimelineRecord, VisibilityScope

logger = logging.getLogger(__name__)

ImageDescriber = Callable[[Perception, MediaReference, bytes, str], Awaitable[str]]
TraceUpdate = Callable[[BackgroundImageTrace], None]


class ImageDescriptionWorker:
    """每个实例只维护一个当前会话的后台任务。"""

    def __init__(
        self,
        store: InboxStore,
        read: AttachmentReader,
        *,
        describe: ImageDescriber | None,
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
        self._read = read
        self._describe = describe
        self._index_image = index_image
        self._on_update = on_update
        self._max_images = max_images
        self._history_limit = history_limit
        self._task: asyncio.Task[None] | None = None
        self._tasks: set[asyncio.Task[None] | asyncio.Task[bool]] = set()
        self._trace: BackgroundImageTrace | None = None
        self._last_started: tuple[ConversationKey, int] | None = None
        self._digest_conversation: ConversationKey | None = None
        self._started_at = 0.0
        self._failed_digests: set[str] = set()
        self._write_lock = asyncio.Lock()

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
    ) -> None:
        """排入当前会话最新缺说明普通图片；不等待后台器官。"""
        if (
            self._last_started is not None
            and self._last_started[0] == conversation
            and (
                (self._task is not None and not self._task.done())
                or round_id <= self._last_started[1]
            )
        ):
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
        recent_records = (*history[-self._history_limit :], *messages)[-self._history_limit :]
        if not recent_records:
            return
        describe = self._describe if vlm_enabled else None
        if describe is None and self._index_image is None:
            return
        self._last_started = conversation, round_id
        self._started_at = timing_now()
        task = asyncio.create_task(
            self._run(
                conversation,
                visibility,
                round_id,
                recent_records,
                source_by_id,
                describe,
            ),
            name="aureus-background-image-description",
        )
        self._task = task
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def cancel(self) -> None:
        """切换会话或停机时阻止新写入，不阻塞已开始的存储事务。"""
        task = self._task
        self._task = None
        if task is None or task.done():
            return
        task.cancel()
        trace = self._trace
        if (
            trace is not None
            and (trace.conversation, trace.round_id) == self._last_started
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
        description: str,
    ) -> bool:
        if self._task is not task:
            return False
        return self._store.save_image_note(
            identifier, source, position, InboxImageNote("vlm", description)
        )

    async def _write_note(
        self,
        task: asyncio.Task[None],
        identifier: int,
        source: Perception,
        position: int,
        description: str,
    ) -> bool:
        async with self._write_lock:
            if not self._active(task):
                return False
            try:
                return await asyncio.to_thread(
                    self._save_note, task, identifier, source, position, description
                )
            except Exception as error:
                logger.warning("后台图片说明写入失败，原因类型：%s", type(error).__name__)
                return False

    async def _run(
        self,
        conversation: ConversationKey,
        visibility: VisibilityScope,
        round_id: int,
        records: Sequence[TimelineRecord],
        source_by_id: dict[int, Perception],
        describe: ImageDescriber | None,
    ) -> None:
        task = asyncio.current_task()
        assert task is not None
        processed = 0
        attempts = 0
        reason = ""
        trace_started = False
        seen_digests: set[str] = set()
        token = CURRENT_TRACE.set(None)
        try:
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
                digest = sha256(data).hexdigest()
                if digest in seen_digests:
                    continue
                if digest in self._failed_digests and describe is not None:
                    continue
                seen_digests.add(digest)
                processed += 1
                if describe is not None:
                    attempts += 1
                    self._publish(
                        BackgroundImageTrace(
                            conversation,
                            round_id,
                            visibility,
                            attempts,
                            "running",
                            self._elapsed_ms(),
                        )
                    )
                    trace_started = True
                    try:
                        description = (await describe(source, attachment, data, mime)).strip()
                        if description and self._active(task):
                            write = asyncio.create_task(
                                self._write_note(task, identifier, source, position, description)
                            )
                            self._tasks.add(write)
                            write.add_done_callback(self._tasks.discard)
                            saved = await asyncio.shield(write)
                            if not saved and self._active(task):
                                self._failed_digests.add(digest)
                                if not reason:
                                    reason = "说明未保存"
                                logger.warning("后台图片说明写入失败，原因类型：说明未保存")
                        elif not description and self._active(task):
                            self._failed_digests.add(digest)
                            if not reason:
                                reason = "空图片说明"
                            logger.warning("后台图片描述失败，原因类型：空图片说明")
                    except Exception as error:
                        if self._active(task):
                            self._failed_digests.add(digest)
                        if not reason:
                            reason = type(error).__name__
                        logger.warning("后台图片描述失败，原因类型：%s", type(error).__name__)
                if self._index_image is not None and self._active(task):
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
            if self._active(task) and trace_started:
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
                if attachment.kind != "image" or attachment.is_emoji:
                    continue
                stored = await asyncio.to_thread(
                    self._store.get_visible_image, conversation, identifier, position
                )
                if stored is None:
                    continue
                perception, stored_attachment, note = stored
                if perception.visibility is not visibility or stored_attachment.is_emoji:
                    continue
                if note is not None and note.source in {"vlm", "emoji_catalog"} and note.value:
                    continue
                yield identifier, perception, stored_attachment, position
