"""A single manual deadline for already admitted, independently running recognition."""

import asyncio
from dataclasses import dataclass, field

import pytest

from aureus.heartbeat.image_recognition import Position, RecognitionTicket
from aureus.heartbeat.media_wait import MediaWaitBudget, WaitResult

pytestmark = pytest.mark.asyncio

CURRENT = ((1, 0), (2, 0))


@dataclass
class Timer:
    ticket: RecognitionTicket
    events: list[tuple[float, Position, str]] = field(default_factory=list)
    now: float = 0
    deadlines: list[float] = field(default_factory=list)

    async def wake(self, changed: asyncio.Event, remaining: float) -> bool:
        assert not changed.is_set()
        deadline = self.now + remaining
        self.deadlines.append(deadline)
        if not self.events or self.events[0][0] > deadline:
            self.now = deadline
            return False
        self.now, key, outcome = self.events.pop(0)
        self.ticket.settle(key, outcome)
        await changed.wait()
        return True

    def budget(self, seconds: float) -> MediaWaitBudget:
        return MediaWaitBudget(seconds, clock=lambda: self.now, wait_for_change=self.wake)


def admitted() -> RecognitionTicket:
    ticket = RecognitionTicket(1)
    for key in CURRENT:
        ticket.track(key)
        ticket.admit(key)
    return ticket


@pytest.mark.parametrize(
    "seconds,last,outer,expected",
    [
        (0, 1.3, 0, WaitResult("skipped", reason="disabled")),
        (2, 1.3, 0, WaitResult("ready", 1300)),
        (5, 1.3, 0, WaitResult("ready", 1300)),
        (2, 2.5, 0, WaitResult("timed_out", 2000)),
        (5, 2.5, 0, WaitResult("ready", 2500)),
        (5, 2.5, 0.7, WaitResult("timed_out", 700)),
    ],
)
async def test_one_deadline_per_turn(
    seconds: int, last: float, outer: float, expected: WaitResult
) -> None:
    ticket = admitted()
    timer = Timer(ticket, [(0.4, CURRENT[0], "ready"), (last, CURRENT[1], "ready")])
    budget = timer.budget(seconds)
    budget.bound(outer)
    assert (await budget.wait(ticket, CURRENT, visual=True)).reason == "visual"
    assert not budget.claimed
    assert await budget.wait(ticket, CURRENT, visual=False) == expected
    assert timer.now == pytest.approx(expected.elapsed_ms / 1000)
    assert timer.deadlines == ([outer or seconds] * 2 if seconds else [])
    if seconds:
        assert (await budget.wait(ticket, CURRENT, visual=False)).reason == "used"
    if expected.outcome == "timed_out":
        assert ticket.pending == {CURRENT[1]}
        ticket.settle(CURRENT[1], "ready")
        assert ticket.ready == set(CURRENT)
        assert (await budget.wait(ticket, CURRENT, visual=False)).reason == "used"


@pytest.mark.parametrize("reason", ["serial", "unavailable", "not_admitted", "restart", "resolved"])
async def test_no_permit_is_held_for_queued_work_or_history(reason: str) -> None:
    ticket = RecognitionTicket(1)
    ticket.track((8, 0))
    ticket.admit((8, 0))
    for position in CURRENT:
        ticket.track(position)
    budget = MediaWaitBudget(2, serial=reason == "serial", vlm=reason != "unavailable")
    budget.restarted = reason == "restart"
    resolved = reason == "resolved"
    result = await budget.wait(ticket, () if resolved else CURRENT, visual=False, resolved=resolved)
    assert result == WaitResult("skipped", reason=reason)
    assert not budget.claimed


async def test_cancelled_wait_cannot_reopen_after_steering() -> None:
    ticket = admitted()
    entered = asyncio.Event()
    started = asyncio.Event()
    timer = Timer(ticket)

    async def pause(changed: asyncio.Event, remaining: float) -> bool:
        assert remaining == 2
        entered.set()
        await started.wait()
        return changed.is_set()

    budget = MediaWaitBudget(2, clock=lambda: timer.now, wait_for_change=pause)
    waiting = asyncio.create_task(budget.wait(ticket, CURRENT, visual=False))
    await entered.wait()
    timer.now = 0.4
    waiting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiting
    assert budget.claimed and ticket.admitted == set(CURRENT)
    budget.restarted = True
    assert (await budget.wait(ticket, CURRENT, visual=False)).reason == "restart"
    independent = timer.budget(2)
    timer.events = [(0.5, CURRENT[0], "failed")]
    assert await independent.wait(ticket, CURRENT[:1], visual=False) == WaitResult(
        "skipped", 100, "failed"
    )


@pytest.mark.parametrize("outcome", ["invalidated", "cancelled"])
async def test_terminal_work_retains_its_disposition(outcome: str) -> None:
    ticket = admitted()
    timer = Timer(ticket, [(0.4, CURRENT[0], outcome)])
    result = await timer.budget(2).wait(ticket, CURRENT[:1], visual=False)
    assert result.outcome == outcome and result.elapsed_ms == 400
