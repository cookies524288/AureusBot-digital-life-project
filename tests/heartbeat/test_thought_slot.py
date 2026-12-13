"""思考槽按任务身份更新与收集，不以任务名称或旧快照替代。"""

import asyncio
from pathlib import Path
from unittest.mock import Mock

import pytest

from aureus.heartbeat import thought_slot
from aureus.heartbeat.conversation_round import _RoundTrace
from aureus.heartbeat.planner_continuation import PlannerContinuation
from tests.heartbeat.test_judging_flow import make_rig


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
