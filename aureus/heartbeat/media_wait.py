"""Wait at most once for independent recognition on an incoming turn.

Adapted from MaiBot 1.4.8, src/maisaka/reasoning_engine.py and
src/maisaka/visual/chat_history_refresher.py (GPL-3.0). See THIRD_PARTY.md.
"""

import asyncio
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass, field
from typing import Literal

from .image_recognition import Position, RecognitionTicket
from .round_timing import timing_now
from .round_trace import begin_media_wait, record_media_wait


@dataclass(frozen=True, slots=True)
class WaitResult:
    """Timing for one actual route. Only one attempt may consume time."""

    outcome: Literal["skipped", "ready", "timed_out", "cancelled", "invalidated"]
    elapsed_ms: int = 0
    reason: str = ""


async def _wait_for_change(changed: asyncio.Event, remaining: float) -> bool:
    try:
        async with asyncio.timeout(remaining):
            await changed.wait()
    except TimeoutError:
        return False
    return True


@dataclass
class MediaWaitBudget:
    """Shared by tools, retries, role changes, navigation and steering (D519, D523)."""

    seconds: float = 0
    serial: bool = False
    vlm: bool = True
    clock: Callable[[], float] = timing_now
    wait_for_change: Callable[[asyncio.Event, float], Awaitable[bool]] = _wait_for_change
    restarted: bool = False
    claimed: bool = field(default=False, init=False)
    _deadline: float | None = field(default=None, init=False)

    def bound(self, seconds: float) -> None:
        """Intersect the original turn with any shorter enclosing deadline."""
        if seconds > 0:
            end = self.clock() + seconds
            if self._deadline is None or end < self._deadline:
                self._deadline = end

    async def wait(
        self,
        ticket: RecognitionTicket | None,
        positions: Collection[Position],
        *,
        visual: bool,
        resolved: bool = False,
    ) -> WaitResult:
        """Sample all eligible positions together. Queued work can never start a timer."""
        if visual:
            return WaitResult("skipped", reason="visual")
        if not positions:
            return WaitResult("skipped", reason="resolved" if resolved else "unrelated")
        if self.restarted:
            return WaitResult("skipped", reason="restart")
        if self.claimed:
            return WaitResult("skipped", reason="used")
        if not self.seconds:
            return WaitResult("skipped", reason="disabled")
        if self.serial:
            return WaitResult("skipped", reason="serial")
        if not self.vlm:
            return WaitResult("skipped", reason="unavailable")
        if ticket is None:
            return WaitResult("skipped", reason="not_admitted")
        if ticket.detached:
            return WaitResult("invalidated")
        active = ticket.admitted.intersection(positions)
        if not active:
            return _settled(ticket, positions, 0)
        start = self.clock()
        deadline = start + self.seconds
        if self._deadline is not None:
            deadline = min(self._deadline, deadline)
        if deadline <= start:
            return WaitResult("skipped", reason="deadline")
        # No suspension between observing admission and claiming this turn's only wait.
        self.claimed = True
        begin_media_wait()

        def elapsed() -> int:
            return round((self.clock() - start) * 1000)

        while True:
            ticket.changed.clear()
            if ticket.detached:
                return WaitResult("invalidated", elapsed())
            if not active.intersection(ticket.admitted):
                return _settled(ticket, active, elapsed())
            remaining = deadline - self.clock()
            try:
                if remaining <= 0 or not await self.wait_for_change(ticket.changed, remaining):
                    return WaitResult("timed_out", elapsed())
            except asyncio.CancelledError:
                record_media_wait("cancelled", elapsed())
                raise


def _settled(
    ticket: RecognitionTicket, positions: Collection[Position], elapsed_ms: int
) -> WaitResult:
    outcomes = ticket.outcomes
    states = {outcomes.get(key) for key in positions}
    if "invalidated" in states:
        return WaitResult("invalidated", elapsed_ms)
    if "cancelled" in states:
        return WaitResult("cancelled", elapsed_ms)
    if states == {"ready"}:
        return WaitResult("ready", elapsed_ms)
    return WaitResult("skipped", elapsed_ms, "failed" if "failed" in states else "not_admitted")
