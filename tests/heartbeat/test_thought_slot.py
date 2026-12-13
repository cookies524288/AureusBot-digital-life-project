"""思考槽按任务身份更新与收集，不以任务名称或旧快照替代。"""

import asyncio
from pathlib import Path
from unittest.mock import Mock

import pytest

from aureus.heartbeat import heartbeat_lifecycle, thought_slot
from aureus.heartbeat.conversation_round import _RoundTrace
from aureus.heartbeat.events import EVENT_SHUT_DOWN
from aureus.heartbeat.perception import Perception, TrustLevel
from aureus.heartbeat.planner_continuation import PlannerContinuation
from aureus.timeline import VisibilityScope
from tests.heartbeat.test_judging_flow import make_rig
from tests.heartbeat.test_main_loop import Factory


@pytest.fixture
def shutdown_factory(tmp_path: Path) -> Factory:
    return Factory(tmp_path / "thought-slot-shutdown.db")


@pytest.mark.asyncio
async def test_only_matching_task_can_update_cancel_and_take_latest_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = make_rig([], tmp_path, None)
    heart = rig.heartbeat
    started = asyncio.Event()
    invalidate = Mock()
    monkeypatch.setattr(heart, "_invalidate_judgments", invalidate)

    async def work() -> None:
        started.set()
        await asyncio.Event().wait()

    try:
        strategy = heart._current_strategy()
        thought_slot.start(heart, work(), name="same-name", strategy=strategy)
        await started.wait()
        first = heart._thought
        assert first is not None
        assert thought_slot.take_finished(heart, first) is None
        assert thought_slot.cancel(heart, first, "首轮中断")
        assert heart._thought is first
        with pytest.raises(asyncio.CancelledError, match="首轮中断"):
            await first.task
        assert not thought_slot.cancel(heart, first)
        assert thought_slot.take_finished(heart, first) is first
        assert not heart.is_thinking

        started.clear()
        trace = _RoundTrace(2)
        thought_slot.start(heart, work(), name="same-name", strategy=strategy, round_trace=trace)
        await started.wait()
        second = heart._thought
        assert second is not None and second.task is not first.task
        continuation = PlannerContinuation(rounds=1)
        thought_slot.set_lobby_continuation(heart, first, continuation)
        heart._discard_inbox_thought(first, "过期请求")
        assert not thought_slot.cancel(heart, first)
        assert thought_slot.take_finished(heart, first) is None
        assert heart._thought is second and second.task.cancelling() == 0
        invalidate.assert_not_called()

        thought_slot.set_lobby_continuation(heart, second, continuation)
        heart._discard_inbox_thought(second, "首次丢弃", preserve_batch=True)
        heart._discard_inbox_thought(second, "重复丢弃")
        invalidate.assert_called_once_with(round_trace=trace)
        assert second.task.cancelling() == 1
        await heart.wait_for_thought()
        assert second.task.cancelled() and heart.is_thinking
        assert thought_slot.take_finished(heart, first) is None
        latest = thought_slot.take_finished(heart, second)
        assert latest is not None and latest.task is second.task
        assert latest.lobby_action_continuation is continuation and latest.round_trace is trace
        assert latest.inbox_discard_reason == "首次丢弃" and latest.preserve_inbox_batch
        assert thought_slot.take_finished(heart, second) is None
        assert not heart.is_thinking
    finally:
        await heart.shut_down()
        rig.ledger.close()
        rig.timeline.close()


@pytest.mark.asyncio
async def test_shutdown_records_abandoned_when_cancelled_task_stays_running(
    shutdown_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = shutdown_factory.make(shutdown_grace_seconds=0)
    heart = harness.heartbeat
    heart.wake_up()
    monkeypatch.setattr(heartbeat_lifecycle, "_CANCEL_WAIT_SECONDS", 0.01)
    started, cancelled, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
    abandoned = []

    async def record_abandoned(thought: object, *, halted: bool) -> None:
        abandoned.append((thought, halted))

    monkeypatch.setattr(heart, "_record_abandoned", record_abandoned)

    async def work() -> None:
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            await release.wait()

    perception = Perception(
        channel="qq",
        sender_id="100",
        content="合成来信",
        visibility=VisibilityScope.PRIVATE,
        trust=TrustLevel.VERIFIED_CONTACT,
    )
    heard = Mock(perception=perception, record=Mock())
    thought_slot.start(
        heart,
        work(),
        name="aureus-thought",
        strategy=heart._current_strategy(),
        replying_to=(heard,),
    )
    thought = heart._thought
    assert thought is not None
    task = thought.task
    try:
        await asyncio.wait_for(started.wait(), timeout=2)
        await asyncio.wait_for(heart.shut_down(), timeout=2)
        await asyncio.wait_for(cancelled.wait(), timeout=2)
        assert heart._thought is None and not task.done()
        assert abandoned == [(thought, False)]
        assert harness.records(EVENT_SHUT_DOWN)
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)
    assert heart._thought is None


@pytest.mark.asyncio
@pytest.mark.parametrize("timeout", [False, True], ids=["finishes", "late"])
async def test_shutdown_drains_already_transferred_task_without_recancelling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, timeout: bool
) -> None:
    rig = make_rig([], tmp_path, None)
    heart = rig.heartbeat
    started = asyncio.Event()
    cleaning = asyncio.Event()
    release = asyncio.Event()

    async def work() -> None:
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cleaning.set()
            await release.wait()

    thought_slot.start(heart, work(), name="maintenance", strategy=heart._current_strategy())
    thought = heart._thought
    assert thought is not None
    task = thought.task
    try:
        await asyncio.wait_for(started.wait(), timeout=2)
        heart.set_maintenance_paused(True)
        await asyncio.wait_for(cleaning.wait(), timeout=2)
        assert heart._maintenance_task is task
        if timeout:
            monkeypatch.setattr(heartbeat_lifecycle, "_CANCEL_WAIT_SECONDS", 0.0)
        else:
            settle = heart._settle_thought_before_shutdown

            async def release_on_shutdown() -> None:
                release.set()
                await settle()

            monkeypatch.setattr(heart, "_settle_thought_before_shutdown", release_on_shutdown)
        await asyncio.wait_for(heart.shut_down(), timeout=2)
        if timeout:
            assert not task.done() and "不再等它" in caplog.text
            release.set()
            await asyncio.wait_for(task, timeout=2)
            await asyncio.sleep(0)
        assert task.done() and not task.cancelled() and task.cancelling() == 1
        assert heart._maintenance_task is None
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)
        rig.ledger.close()
        rig.timeline.close()
