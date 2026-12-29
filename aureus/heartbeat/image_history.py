"""Separate image preview, consent and bounded background execution (D528).

Adapted from MaiBot 1.4.8, src/webui/routers/memory.py,
backfill_image_memories (GPL-3.0). See THIRD_PARTY.md.
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import Callable, Sequence
from sqlite3 import Connection
from threading import Event, Lock
from typing import TYPE_CHECKING
from uuid import uuid4

from aureus.common import Clock
from aureus.common.async_cleanup import wait_for_cleanup
from aureus.common.sqlite_store import SqliteStoreBase
from aureus.common.write_queue import WritePriority
from aureus.memory import image_history as history
from aureus.memory import image_work_review
from aureus.memory.fact_supports import ScopeCheck
from aureus.memory.history_jobs import HistoryAction
from aureus.memory.image_history import (
    ImageHistoryJob,
    ImageHistoryPreview,
    ImageHistoryRequest,
    ImageLimits,
    ImagePlan,
    ImageTier,
    Position,
)
from aureus.memory.image_work import WorkRef
from aureus.memory.image_work_review import ImageWorkEntry, ImageWorkPage, Purpose
from aureus.memory.summary_work import StaleWorkError

from .image_history_media import HistoryMedia
from .image_history_review import HistoryReview
from .image_memory_work import ImageMemoryWork

if TYPE_CHECKING:
    from .main_loop import Heartbeat


class ImageHistory:
    """The preview cache is private to one runtime. Only confirmed jobs survive restart."""

    def __init__(
        self,
        worker: ImageMemoryWork,
        media: HistoryMedia,
        *,
        idle: Callable[[], bool] = lambda: True,
    ) -> None:
        self.worker = worker
        self.media = media
        self.idle = idle
        self.review = HistoryReview(worker, media)
        self.clock = worker.clock
        self.store = worker.source.store
        self._lock = Lock()
        self._plans: OrderedDict[str, ImagePlan] = OrderedDict()
        self._pending = Event()

    @classmethod
    def for_heartbeat(cls, heartbeat: Heartbeat, worker: ImageMemoryWork) -> ImageHistory:
        """Use the live gateway, processor generation and idle admission gates."""

        def routes(organ: str) -> bool:
            if organ == "summarizer":
                return bool(
                    heartbeat._memory_consolidator and heartbeat._memory_consolidator.has_organ
                )
            if organ not in heartbeat._available_organs:
                return False
            if organ == "image_embedding":
                return heartbeat._indexing_allowed() and bool(
                    heartbeat._inbox_image_index and heartbeat._inbox_image_index.enabled
                )
            if organ == "vlm":
                return heartbeat._conversation.vision.background_descriptions
            return False

        media = HistoryMedia(
            worker.source,
            heartbeat._conversation.vision,
            heartbeat._inbox_image_index,
            heartbeat._call_organ,
            routes,
            lambda: str(
                (heartbeat._image_history_processors[0], heartbeat._indexing.auto_build_enabled)
            ),
            lambda: heartbeat._image_history_processors[1],
        )
        return cls(
            worker,
            media,
            idle=lambda: (
                not (
                    heartbeat._pending
                    or heartbeat._unanswered
                    or heartbeat._thought is not None
                    or heartbeat._stop_requested
                    or heartbeat._maintenance_paused
                    or heartbeat._halt_status.halted
                )
            ),
        )

    @staticmethod
    def recover_interrupted(store: SqliteStoreBase, clock: Clock) -> None:
        """No background work or writes at startup unless an open receipt exists."""
        with store.read_connection() as conn:
            if not conn.execute(
                "SELECT 1 FROM memory_image_history_jobs "
                "WHERE state IN ('preparing','running') LIMIT 1"
            ).fetchone():
                return
        store.run_queued_write(
            "memory.image_history_recover",
            lambda conn: history.recover_interrupted(conn, clock.now()),
        )

    def preview_image_history(
        self, request: ImageHistoryRequest, allows: ScopeCheck
    ) -> ImageHistoryPreview:
        """Inspect eligible fixed bounds and retain only a short-lived review receipt."""
        plan = self.review.review(request, allows)
        with self._lock:
            self._plans[plan.preview.reference] = plan
            if len(self._plans) > 32:
                self._plans.popitem(last=False)
        return plan.preview

    def image_history_jobs(
        self, allows: ScopeCheck, limit: int = 20
    ) -> tuple[ImageHistoryJob, ...]:
        """Return visible progress for activated image jobs."""
        with self.store.read_connection() as conn:
            conn.execute("BEGIN")
            return tuple(history.jobs(conn, allows, limit))

    def work_page(
        self,
        allows: ScopeCheck,
        *,
        purpose: Purpose | None = None,
        state: str | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> ImageWorkPage:
        """Apply owner permissions before filtering and paging live or historical work."""
        with self.store.read_connection() as conn:
            conn.execute("BEGIN")
            return image_work_review.page(
                conn,
                allows,
                self.media.routes,
                generation=self.review.generation,
                purpose=purpose,
                state=state,
                offset=offset,
                limit=limit,
            )

    def _write[T](self, callback: Callable[[Connection], T]) -> T:
        return self.store.run_queued_write(
            "memory.image_history", callback, priority=WritePriority.BACKGROUND
        )

    async def update[T](self, callback: Callable[[Connection], T]) -> T:
        """Wait for the shared writer receipt even after caller cancellation."""
        return await wait_for_cleanup(asyncio.create_task(asyncio.to_thread(self._write, callback)))

    def _start(
        self,
        reference: str,
        confirmed_count: int,
        allows: ScopeCheck,
        tier: ImageTier,
        limits: ImageLimits,
        intent: str,
    ) -> ImageHistoryJob:
        with self._lock:
            plan = self._plans.get(reference)
        if (
            not plan
            or plan.expires <= self.clock.now()
            or type(tier) is not int
            or tier != plan.request.tier
            or limits != plan.request.limits
            or type(confirmed_count) is not int
            or confirmed_count <= 0
            or confirmed_count != plan.preview.eligible
            or intent != "start_image_history"
            or self.review.review(plan.request, allows, previous=plan) != plan
        ):
            raise StaleWorkError("请重新预览并确认图片历史处理范围和上限")
        key = uuid4().hex
        self._write(lambda conn: history.begin(conn, key, plan, self.clock.now()))

        def stage(offset: int, page: Sequence[Position]) -> None:
            """Bind a bounded, ordered page to the reviewed job."""

            def submit(conn: Connection) -> None:
                if any(
                    not allows((item.witness.location.owner_key, item.witness.visibility))
                    or not self.worker.source.current(item.witness, "learning", connection=conn)
                    for item in page
                ):
                    raise StaleWorkError("图片历史位置已变化")
                history.stage(conn, key, offset, page, self.clock.now())

            self._write(submit)

        try:
            if self.review.review(plan.request, allows, previous=plan, stage=stage) != plan:
                raise StaleWorkError("请重新预览图片历史处理范围")
            job = self._write(
                lambda conn: history.activate(conn, key, plan, allows, self.clock.now())
            )
        except BaseException:
            self._write(lambda conn: history.abandon(conn, key))
            raise
        with self._lock:
            self._plans.pop(reference, None)
        self._pending.set()
        return job

    async def start_image_history(
        self,
        reference: str,
        confirmed_count: int,
        allows: ScopeCheck,
        *,
        tier: ImageTier,
        limits: ImageLimits,
        intent: str,
    ) -> ImageHistoryJob:
        """Revalidate the exact reviewed scope before making staged pages runnable."""
        return await wait_for_cleanup(
            asyncio.create_task(
                asyncio.to_thread(
                    self._start, reference, confirmed_count, allows, tier, limits, intent
                )
            )
        )

    async def control_image_history(
        self, key: str, action: HistoryAction, revision: int, allows: ScopeCheck
    ) -> ImageHistoryJob:
        """Pause, cancel or resume an observed job revision."""
        result = await self.update(
            lambda conn: history.control(
                conn, key, action, revision, allows, self.review.generation, self.clock.now()
            )
        )
        if action == "resume":
            self._pending.set()
        return result

    async def resume_work(
        self, key: str, revision: int, remaining: int, allows: ScopeCheck
    ) -> ImageWorkEntry:
        """Retry only the reviewed remaining allowance on the current generation."""

        def current(conn: Connection, item: WorkRef) -> bool:
            if item.job_key:
                return self.worker._accepts(item.witness) and self.worker.source.current(
                    item.witness, "learning", connection=conn
                )
            return self.worker.learning(conn, item.witness)

        entry = await self.update(
            lambda conn: image_work_review.resume(
                conn,
                key,
                revision,
                remaining,
                allows,
                self.media.routes,
                self.review.generation,
                current,
                self.clock.now(),
            )
        )
        if entry.job_key:
            self._pending.set()
        else:
            self.worker._pending.set()
        return entry

    def due(self) -> bool:
        """Let foreground activity win even if the operator has just confirmed work."""
        return self._pending.is_set() and self.idle()

    async def run_slice(self) -> int:
        """Advance a bounded local page or one explicitly authorized remote stage."""
        from .image_history_execution import run_slice

        self._pending.clear()
        count, more = await run_slice(self)
        if more:
            self._pending.set()
        return count
