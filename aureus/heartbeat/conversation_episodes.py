"""Use one optional summarizer admission to segment a bounded group (D518)."""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import closing
from datetime import datetime, timedelta
from sqlite3 import Connection

from aureus.common import Clock, MemoryConfig
from aureus.common.sqlite import open_connection
from aureus.heartbeat.summary_jobs import SummaryJobs, check_idle
from aureus.memory import MemoryIndex
from aureus.memory.conversation_episodes import EpisodeBatch, project_groups
from aureus.memory.episode_sources import EpisodeAccess, Position, ready_batch
from aureus.memory.episode_store import charge_dispatch, fail_batch, publish_plan
from aureus.memory.image_links import publish_episode_links
from aureus.memory.image_targets import LinkAccess
from aureus.organs import (
    CallPurpose,
    ModelPreference,
    OrganCallCancelled,
    OrganCallError,
    OrganRequest,
    OrganResponse,
)
from aureus.safety import CallRejectedError
from aureus.timeline import TimelineDatabase

_IDLE_POLL = timedelta(minutes=1)


class ConversationEpisodes:
    """The gateway controls routing and budget. The Memory writer owns all projections."""

    def __init__(
        self, index: MemoryIndex, config: MemoryConfig, clock: Clock, timeline: TimelineDatabase
    ) -> None:
        self.index = index
        self.config = config
        self.clock = clock
        self._jobs = SummaryJobs(timeline, clock)
        self._after: Position = (0.0, 0)
        self.next_check: datetime | None = None

    def _access(self) -> EpisodeAccess | None:
        if (
            self.config.enabled
            and self.config.consolidation_enabled
            and self.config.consolidation_extract_enabled
            and self.config.conversation_episodes_enabled
            and self.index.summary_scope_allowed
            and self.index.summary_evidence
        ):
            return self.index.summary_scope_allowed, self.index.summary_evidence
        return None

    def _ready(self, access: EpisodeAccess) -> tuple[EpisodeBatch | None, Position]:
        with closing(open_connection(self.index.database_path, read_only=True)) as conn:
            conn.execute("BEGIN")
            return ready_batch(conn, access, self.clock.now(), self._after)

    async def prepare(self) -> EpisodeBatch | None:
        """Skip empty idle polls, and never verify evidence on the heartbeat loop."""
        if self._jobs.writing or (self.next_check and self.clock.now() < self.next_check):
            return None
        access = self._access()
        if not access:
            return None
        batch, self._after = await asyncio.to_thread(self._ready, access)
        self.next_check = None if batch else self.clock.now() + _IDLE_POLL
        return batch

    async def _failed(self, batch: EpisodeBatch, reason: str, sent: bool) -> None:
        await self._jobs.update(
            lambda conn: fail_batch(conn, batch, reason, self.clock.now(), dispatched=sent)
        )

    async def run(
        self,
        call: Callable[[OrganRequest], Awaitable[OrganResponse]],
        preference: ModelPreference,
        *,
        prepared: EpisodeBatch,
        available: Callable[[], bool],
    ) -> bool:
        """Require a fresh source check before dispatch and inside the final publication."""
        if not available() or not self._access() or self._jobs.writing:
            return False
        prompt = await asyncio.to_thread(prepared.prompt)

        def admit(conn: Connection) -> bool:
            access = self._access()
            return bool(
                access
                and charge_dispatch(
                    conn,
                    prepared,
                    access,
                    self.clock.now(),
                    self.config.consolidation_attempt_limit,
                )
            )

        check_idle(available)
        receipt = self._jobs.submit(lambda conn: (admit(conn), []))
        try:
            admitted, _ = await asyncio.wrap_future(receipt)
        except asyncio.CancelledError:
            if not receipt.cancel() and (await asyncio.wrap_future(receipt))[0]:
                await self._failed(prepared, "cancelled", False)
            raise
        if not admitted:
            return False
        sent = False
        try:
            check_idle(available)
            access = self._access()
            if not access or not access[0](prepared.sources[0].scope):
                await self._failed(prepared, "source_changed", False)
                return False
            response = await call(
                OrganRequest(
                    "summarizer",
                    prompt,
                    purpose=CallPurpose.OPTIONAL,
                    model_preference=preference,
                    context={"task": "conversation_episodes"},
                )
            )
            sent = True
            check_idle(available)
            if response.tool_calls:
                raise ValueError("unexpected tools")
            plan = await asyncio.to_thread(
                project_groups, prepared.sources, response.suggestion, prepared.signature
            )
            check_idle(available)
        except asyncio.CancelledError as error:
            sent = sent or (isinstance(error, OrganCallCancelled) and bool(error.attempts))
            await self._failed(prepared, "cancelled", sent)
            raise
        except (
            OrganCallError,
            CallRejectedError,
            ValueError,
            TimeoutError,
            PermissionError,
        ) as error:
            sent = (
                sent
                or isinstance(error, TimeoutError)
                or (isinstance(error, CallRejectedError) and error.sent)
                or (isinstance(error, OrganCallError) and bool(error.attempts))
            )
            await self._failed(prepared, type(error).__name__, sent)
            return False

        def publish(conn: Connection) -> bool:
            access = self._access()
            now = self.clock.now()
            if access and available() and publish_plan(conn, plan, access, now):
                if learning := self.index.image_learning:
                    publish_episode_links(conn, plan, LinkAccess(*access, learning, now))
                return True
            fail_batch(conn, prepared, "source_changed", self.clock.now())
            return False

        return await self._jobs.update(publish)
