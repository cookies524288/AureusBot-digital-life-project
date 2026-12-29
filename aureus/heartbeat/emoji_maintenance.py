"""心跳定期重查表情发送候选；参考 MaiBot 1.3.15 周期完整性检查，见 THIRD_PARTY.md。"""

import asyncio
import logging
import sqlite3
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta

from aureus.memory import EmojiStore
from aureus.memory.emoji import emoji_media_type
from aureus.organs import ModelPreference, OrganCallError, OrganRequest, OrganResponse
from aureus.safety import CallRejectedError

from .emoji_recognition import (
    build_emoji_analysis_request,
    parse_emoji_recognition,
    prepare_emoji_image,
)

logger = logging.getLogger(__name__)
_CHECK_INTERVAL = timedelta(minutes=10)
_LABEL_INTERVAL = timedelta(hours=3)
_LABEL_SPACING = timedelta(minutes=1)
_LABEL_BATCH_LIMIT = 30


class EmojiMaintenance:
    """按心跳时钟调度单个后台原件检查，检查不占用思考任务。"""

    def __init__(
        self,
        store: EmojiStore,
        call: Callable[[OrganRequest], Awaitable[OrganResponse]],
        can_label: Callable[[], bool],
    ) -> None:
        self._store = store
        self._call = call
        self._can_label = can_label
        self._next_check: datetime | None = None
        self._task: asyncio.Task[None] | None = None
        self._next_batch: datetime | None = None
        self._next_label: datetime | None = None
        self._remaining = 0
        self._after_digest = ""
        self._label_task: asyncio.Task[None] | None = None

    def maybe_start(self, now: datetime) -> None:
        """首拍开始计时；到期时只开一个文件检查任务。"""
        if self._next_check is None:
            self._next_check = now + _CHECK_INTERVAL
        elif now >= self._next_check and (self._task is None or self._task.done()):
            self._next_check = now + _CHECK_INTERVAL
            self._task = asyncio.create_task(self._refresh(), name="aureus-emoji-maintenance")
        self._maybe_label(now)

    def _maybe_label(self, now: datetime) -> None:
        task = self._label_task
        if task is not None and task.done():
            self._label_task = None
            if not task.cancelled():
                task.result()
        if self._next_batch is None:
            self._next_batch = now + _LABEL_INTERVAL
        if not self._can_label():
            self.cancel_label()
            return
        if self._label_task is not None:
            return
        if now >= self._next_batch:
            self._next_batch = now + _LABEL_INTERVAL
            self._remaining = _LABEL_BATCH_LIMIT
        if self._remaining and (self._next_label is None or now >= self._next_label):
            self._next_label = now + _LABEL_SPACING
            self._label_task = asyncio.create_task(self._label_one(), name="aureus-emoji-label")

    def cancel_label(self) -> None:
        """把在途视觉调用让给来信，或响应维护暂停、急停与关机。"""
        task = self._label_task
        if task is not None and not task.done() and not task.cancelling():
            task.cancel()

    async def _label_one(self) -> None:
        try:
            entries = await asyncio.to_thread(
                self._store.iter_incomplete_recognition, 1, self._after_digest
            )
            if not entries:
                self._after_digest = ""
                self._remaining = 0
                return
            digest = entries[0].digest
            assert digest is not None
            data = await asyncio.to_thread(self._store.read_label_media, digest)
            if data is None:
                self._after_digest = digest
                self._remaining -= 1
                return
            mime = emoji_media_type(data)
            if mime is None:
                self._after_digest = digest
                self._remaining -= 1
                return
            try:
                kind, payload, mime = await asyncio.to_thread(prepare_emoji_image, data, mime)
            except ValueError:
                self._after_digest = digest
                self._remaining -= 1
                logger.warning("表情原件不支持分组识别，本张未整理")
                return
            if not self._can_label():
                return
            request = build_emoji_analysis_request(
                kind, ModelPreference.CHEAPEST, data=payload, mime=mime
            )
            result = await self._call(request)
            recognition = parse_emoji_recognition(result.suggestion)
            if recognition and not result.tool_calls and self._can_label():
                await asyncio.to_thread(
                    self._store.fill_missing_tags,
                    digest,
                    recognition.tags,
                    description=recognition.description,
                )
            if self._can_label():
                self._after_digest = digest
                self._remaining -= 1
        except (OrganCallError, CallRejectedError, OSError, sqlite3.Error) as error:
            self._remaining = 0
            logger.warning("表情分组整理本批停止（%s）", type(error).__name__)

    async def wait(self) -> None:
        """关闭核心前等待已经开始的检查完成。"""
        if self._task is not None:
            await self._task
        if self._label_task is not None:
            await asyncio.wait({self._label_task})
            if not self._label_task.cancelled():
                self._label_task.result()

    async def _refresh(self) -> None:
        try:
            await asyncio.to_thread(self._store.refresh_sendable_pool)
        except (OSError, sqlite3.Error):
            logger.warning("表情发送候选检查未完成，保留上次结果")
