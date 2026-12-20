"""单轮超时只结束该轮生成；用假器官和隔离时间线逐拍验证。"""

import asyncio
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest

from aureus.heartbeat import (
    EVENT_MESSAGE,
    EVENT_ORGAN_CALL_ABANDONED,
    EVENT_REPLY_REFERENCE,
    EVENT_SHUT_DOWN,
    MessageKind,
    heartbeat_lifecycle,
    thought_slot,
)
from aureus.heartbeat.conversation import _Thought
from aureus.heartbeat.events import (
    EVENT_PLANNING_INTERRUPTED,
    EVENT_REPLY_DELIVERED,
    EVENT_TOOL_CALLED,
)
from aureus.organs import OrganRequest, OrganResponse
from tests.heartbeat.test_main_loop import Factory, ScriptedOrgans, said


@pytest.fixture
def factory(tmp_path: Path) -> Iterator[Factory]:
    made = Factory(tmp_path / "timeline.db")
    yield made
    made.close()


def shorten_deadline(monkeypatch: pytest.MonkeyPatch, *, from_seconds: float = 180) -> None:
    timeout = asyncio.timeout
    shorten_next = True

    def bounded_timeout(delay: float) -> object:
        nonlocal shorten_next
        if shorten_next and delay == from_seconds:
            shorten_next = False
            delay = 0.02
        return timeout(delay)

    monkeypatch.setattr(asyncio, "timeout", bounded_timeout)


@pytest.mark.asyncio
async def test_deadline_cancels_generation_without_fake_reply(
    factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    shorten_deadline(monkeypatch)
    harness = factory.make()
    harness.heartbeat.wake_up()
    harness.organs.gate = asyncio.Event()
    assert harness.heartbeat.submit(said("本轮不会等到模型"))
    await harness.heartbeat.beat()
    await asyncio.wait_for(harness.heartbeat.wait_for_thought(), 1)
    await harness.heartbeat.beat()
    await harness.heartbeat.beat()

    [incoming] = harness.records(EVENT_MESSAGE)
    [interrupted] = harness.records(EVENT_PLANNING_INTERRUPTED)
    assert harness.organs.cancelled
    assert harness.sent == []
    assert harness.records(EVENT_REPLY_REFERENCE) == harness.records(EVENT_REPLY_DELIVERED) == []
    assert interrupted.content == "思考超时，本轮未完成。"
    assert interrupted.metadata["reason"] == "deadline"
    assert interrupted.metadata["round_id"] == incoming.id
    assert interrupted.visibility is incoming.visibility
    assert "planner_ms" in interrupted.metadata["stage_timings"]

    harness.organs.gate.set()
    await harness.exchange("下一轮恢复")
    assert [item.kind for item in harness.sent] == [MessageKind.REPLY]


@pytest.mark.asyncio
async def test_queued_segments_still_deliver(
    factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    organs = ScriptedOrgans("第一段。///第二段。")
    harness = factory.make(organs, split_reply_enabled=True)
    harness.heartbeat.wake_up()
    await harness.exchange("第一轮能得到两段")
    assert [item.content for item in harness.sent] == ["第一段。"]

    shorten_deadline(monkeypatch)
    organs.gate = asyncio.Event()
    await harness.exchange("第二轮等不到结果")
    assert len(harness.records(EVENT_PLANNING_INTERRUPTED)) == 1
    assert len(harness.records(EVENT_REPLY_DELIVERED)) == 1
    harness.clock.advance(timedelta(seconds=60))
    await harness.heartbeat.beat()
    assert [item.content for item in harness.sent] == ["第一段。", "第二段。"]
    assert len(harness.records(EVENT_REPLY_DELIVERED)) == 2


@pytest.mark.asyncio
async def test_deadline_disabled_by_zero(factory: Factory, monkeypatch: pytest.MonkeyPatch) -> None:
    shorten_deadline(monkeypatch)
    harness = factory.make(thought_deadline_seconds=0)
    harness.heartbeat.wake_up()
    gate = asyncio.Event()
    harness.organs.gate = gate
    assert harness.heartbeat.submit(said("单轮不设时限"))
    await harness.heartbeat.beat()
    await asyncio.sleep(0.04)
    await harness.heartbeat.beat()
    assert harness.sent == [] and not harness.organs.cancelled
    gate.set()
    await asyncio.wait_for(harness.heartbeat.wait_for_thought(), 1)
    await harness.heartbeat.beat()
    assert harness.records(EVENT_PLANNING_INTERRUPTED) == []
    assert len(harness.records(EVENT_REPLY_DELIVERED)) == 1


@pytest.mark.asyncio
async def test_provider_timeout_is_not_the_round_deadline(factory: Factory) -> None:
    class WrongTiming(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            raise TimeoutError("假调用自身故障")

    harness = factory.make(WrongTiming())
    harness.heartbeat.wake_up()
    await harness.exchange("服务商自己的超时")
    assert harness.records(EVENT_PLANNING_INTERRUPTED) == []
    assert harness.records(EVENT_REPLY_DELIVERED) == []


@pytest.mark.asyncio
async def test_tool_activity_can_finish_during_shutdown_grace(
    factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = factory.make(shutdown_grace_seconds=5)
    heart = harness.heartbeat
    heart.wake_up()
    entered, release = asyncio.Event(), asyncio.Event()
    settle = heart._settle_thought_before_shutdown

    async def wait_for_grace(*_args: object) -> None:
        entered.set()
        await release.wait()

    async def release_on_shutdown() -> None:
        release.set()
        await settle()

    monkeypatch.setattr(heart._conversation.feedback, "_record_monologue", wait_for_grace)
    monkeypatch.setattr(heart, "_settle_thought_before_shutdown", release_on_shutdown)
    assert heart.submit(said("关机前的回复"))
    await heart.beat()
    await asyncio.wait_for(entered.wait(), timeout=2)
    await asyncio.wait_for(heart.shut_down(), timeout=2)
    [event] = harness.records(EVENT_TOOL_CALLED)
    [shutdown] = harness.records(EVENT_SHUT_DOWN)
    assert event.id < shutdown.id and event.metadata["status"] == "completed"
    assert heart.focus_memory_store is not None
    [activity] = heart.focus_memory_store.activities()
    assert activity["summary"] == f"{event.metadata['tool']} -> 成功"


@pytest.mark.asyncio
@pytest.mark.parametrize("maintenance", [False, True])
@pytest.mark.parametrize("finalize", [False, True])
async def test_late_tool_cancellation_cannot_write_after_shutdown_wait(
    factory: Factory, monkeypatch: pytest.MonkeyPatch, maintenance: bool, finalize: bool
) -> None:
    harness = factory.make(shutdown_grace_seconds=0)
    heart = harness.heartbeat
    heart.wake_up()
    entered, release = asyncio.Event(), asyncio.Event()

    async def delay_cancellation(*_args: object) -> None:
        entered.set()
        try:
            await asyncio.Future()
        except asyncio.CancelledError:
            await release.wait()
            raise

    monkeypatch.setattr(heartbeat_lifecycle, "_CANCEL_WAIT_SECONDS", 0)
    monkeypatch.setattr(heart._conversation.feedback, "_record_monologue", delay_cancellation)
    assert heart.submit(said("超过取消等待的操作"))
    await heart.beat()
    await asyncio.wait_for(entered.wait(), timeout=2)
    thought = heart._thought
    assert thought is not None
    try:
        if maintenance:
            heart.set_maintenance_paused(True)
        await asyncio.wait_for(heart.shut_down(finalize=finalize), timeout=2)
        assert not thought.task.done() and thought.task.cancelling() == 1
        assert len(harness.records(EVENT_SHUT_DOWN)) == int(finalize)
    finally:
        release.set()
        await asyncio.wait_for(asyncio.wait({thought.task}), timeout=2)
    assert thought.task.cancelled()
    assert heart.focus_memory_store is not None
    assert not heart.focus_memory_store.activities()
    assert not harness.records(EVENT_TOOL_CALLED)
    await heart.finalize_shutdown()
    [interrupted] = harness.records(EVENT_PLANNING_INTERRUPTED)
    [shutdown] = harness.records(EVENT_SHUT_DOWN)
    assert interrupted.id < shutdown.id
    assert interrupted.metadata["planner_tools"][-1]["status"] == "cancelled"


@pytest.mark.asyncio
async def test_interrupted_activity_does_not_start_a_second_write_after_shutdown(
    factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = factory.make(shutdown_grace_seconds=0)
    heart = harness.heartbeat
    heart.wake_up()
    entered, saved, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
    write = heart._focus_memory.record_activity

    async def block_monologue(*_args: object) -> None:
        entered.set()
        await asyncio.Future()

    async def hold_after_write(*args: Any, **kwargs: Any) -> None:
        await write(*args, **kwargs)
        saved.set()
        await release.wait()

    monkeypatch.setattr(heartbeat_lifecycle, "_CANCEL_WAIT_SECONDS", 0)
    monkeypatch.setattr(heart._conversation.feedback, "_record_monologue", block_monologue)
    monkeypatch.setattr(heart._focus_memory, "record_activity", hold_after_write)
    assert heart.submit(said("保存轨迹时关机"))
    await heart.beat()
    await asyncio.wait_for(entered.wait(), timeout=2)
    thought = heart._thought
    assert thought is not None
    try:
        heart.set_maintenance_paused(True)
        await asyncio.wait_for(saved.wait(), timeout=2)
        await asyncio.wait_for(heart.shut_down(), timeout=2)
        assert not thought.task.done() and harness.records(EVENT_SHUT_DOWN)
    finally:
        release.set()
        await asyncio.wait_for(asyncio.wait({thought.task}), timeout=2)
    assert thought.task.cancelled()
    assert heart.focus_memory_store is not None
    [activity] = heart.focus_memory_store.activities()
    assert activity["kind"] == "tool" and "已取消" in activity["summary"]
    assert not harness.records(EVENT_TOOL_CALLED)


@pytest.mark.asyncio
async def test_maintenance_takes_over_thought_during_shutdown_grace(
    factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    replying = asyncio.Event()
    grace = asyncio.Event()
    release = asyncio.Event()

    class WaitingOrgans(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") == "reply":
                self.gate = release
                replying.set()
            return await super().call(request)

    harness = factory.make(WaitingOrgans(), shutdown_grace_seconds=5)
    heartbeat = harness.heartbeat
    heartbeat.wake_up()
    assert heartbeat.submit(said("维护暂停时仍在回复"))
    await heartbeat.beat()
    thought = heartbeat._thought
    assert thought is not None
    task = thought.task
    settle = heartbeat._settle_thought_before_shutdown

    async def observe_grace() -> None:
        grace.set()
        await settle()

    monkeypatch.setattr(heartbeat, "_settle_thought_before_shutdown", observe_grace)
    try:
        await asyncio.wait_for(replying.wait(), timeout=2)
        stopping = asyncio.create_task(heartbeat.shut_down())
        try:
            await asyncio.wait_for(grace.wait(), timeout=2)
            assert not task.done() and not task.cancelling()
            heartbeat.set_maintenance_paused(True)
            assert heartbeat._thought is None and heartbeat._maintenance_task is task
        finally:
            release.set()
            await asyncio.wait_for(stopping, timeout=2)
    finally:
        release.set()
        async with asyncio.timeout(2):
            await asyncio.gather(task, return_exceptions=True)

    assert harness.organs.cancelled and task.cancelled() and task.cancelling() == 1
    [interrupted] = harness.records(EVENT_PLANNING_INTERRUPTED)
    [shutdown] = harness.records(EVENT_SHUT_DOWN)
    assert interrupted.content == "维护暂停时取消本轮回复，未投递。"
    assert interrupted.id < shutdown.id
    assert shutdown.metadata["unanswered_messages"] == 1
    assert harness.records(EVENT_ORGAN_CALL_ABANDONED) == []
    assert harness.records(EVENT_REPLY_DELIVERED) == []
    assert harness.sent == []
    assert heartbeat._thought is None and heartbeat._maintenance_task is None


@pytest.mark.asyncio
async def test_maintenance_takes_over_during_shutdown_cancellation_wait(
    factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = factory.make(shutdown_grace_seconds=0)
    heart = harness.heartbeat
    heart.wake_up()
    started = asyncio.Event()
    cleaning = asyncio.Event()
    waiting = asyncio.Event()
    transferred = asyncio.Event()
    release = asyncio.Event()

    async def blocked_reply(*args: object, **kwargs: object) -> None:
        started.set()
        while not release.is_set():
            try:
                await release.wait()
            except asyncio.CancelledError:
                cleaning.set()

    monkeypatch.setattr(heart._conversation, "_think", blocked_reply)
    assert heart.submit(said("维护接管正在取消的回复"))
    await heart.beat()
    thought = heart._thought
    assert thought is not None
    task = thought.task
    cancel_wait = 0.02
    monkeypatch.setattr(heartbeat_lifecycle, "_CANCEL_WAIT_SECONDS", cancel_wait)
    wait = asyncio.wait
    waits: list[float | None] = []

    async def observe_wait(
        tasks: set[asyncio.Task[object]],
        *,
        timeout: float | None = None,
        return_when: str = asyncio.ALL_COMPLETED,
    ) -> tuple[set[asyncio.Task[object]], set[asyncio.Task[object]]]:
        if tasks == {task}:
            waits.append(timeout)
            if len(waits) == 2:
                await cleaning.wait()
                waiting.set()
                await transferred.wait()
                return set(), tasks
        return await wait(tasks, timeout=timeout, return_when=return_when)

    monkeypatch.setattr(asyncio, "wait", observe_wait)
    try:
        await asyncio.wait_for(started.wait(), timeout=2)
        stopping = asyncio.create_task(heart.shut_down())
        try:
            await asyncio.wait_for(waiting.wait(), timeout=2)
            assert task.cancelling() == 1 and not task.done()
            heart.set_maintenance_paused(True)
            assert heart._thought is None and heart._maintenance_task is task
        finally:
            transferred.set()
            await asyncio.wait_for(stopping, timeout=2)
        assert not task.done() and heart._maintenance_task is task
        [interrupted] = harness.records(EVENT_PLANNING_INTERRUPTED)
        [shutdown] = harness.records(EVENT_SHUT_DOWN)
        assert interrupted.id < shutdown.id and shutdown.metadata["unanswered_messages"] == 1
        assert not harness.records(EVENT_ORGAN_CALL_ABANDONED)
        assert not harness.records(EVENT_REPLY_DELIVERED) and not harness.sent
        assert (task.cancelling(), waits) == (1, [0, cancel_wait])
        assert not thought_slot.cancel(heart, thought)
        assert not thought_slot.take_maintenance_task(heart, task)
        assert heart._maintenance_task is task and task.cancelling() == 1
    finally:
        release.set()
        async with asyncio.timeout(2):
            await asyncio.gather(task, return_exceptions=True)
    assert heart._maintenance_task is None and heart._thought is None


@pytest.mark.asyncio
@pytest.mark.parametrize("finish_fails", [False, True], ids=["reply", "finish_error"])
async def test_shutdown_collects_thought_after_cancellation_request(
    factory: Factory, finish_fails: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = asyncio.Event()
    release = asyncio.Event()

    class CancellationOutcomeOrgans(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") == "reply":
                started.set()
                try:
                    await asyncio.wait_for(release.wait(), timeout=2)
                except asyncio.CancelledError:
                    self.cancelled = True
            return await super().call(request)

    organs = CancellationOutcomeOrgans("关机前完成。")
    harness = factory.make(organs, shutdown_grace_seconds=0)
    heartbeat = harness.heartbeat
    heartbeat.wake_up()
    assert heartbeat.submit(said("关机时仍在思考"))
    await asyncio.wait_for(heartbeat.beat(), timeout=2)
    thought = heartbeat._thought
    assert thought is not None
    task = thought.task

    collect_outcome = heartbeat._collect_outcome
    collected: list[_Thought] = []

    async def observe_collection(completed: _Thought) -> None:
        assert heartbeat._thought is None
        assert completed is thought and completed.task is task
        assert task.done() and not task.cancelled()
        collected.append(completed)
        await collect_outcome(completed)

    try:
        monkeypatch.setattr(heartbeat, "_collect_outcome", observe_collection)
        await asyncio.wait_for(started.wait(), timeout=2)
        if finish_fails:
            error = RuntimeError("取消后回复收尾失败")
            monkeypatch.setattr(
                heartbeat._conversation, "_finish_reply", AsyncMock(side_effect=error)
            )
            with pytest.raises(RuntimeError) as failure:
                await asyncio.wait_for(heartbeat.shut_down(), timeout=2)
            assert failure.value is task.exception() is error
            assert harness.records(EVENT_SHUT_DOWN) == []
            assert harness.records(EVENT_REPLY_DELIVERED) == []
            assert harness.sent == []
        else:
            await asyncio.wait_for(heartbeat.shut_down(), timeout=2)
            [delivered] = harness.records(EVENT_REPLY_DELIVERED)
            [shutdown] = harness.records(EVENT_SHUT_DOWN)
            assert delivered.id < shutdown.id
            [reply] = harness.sent
            assert reply.kind is MessageKind.REPLY and reply.content == "关机前完成。"
        assert organs.cancelled
        assert collected == [thought]
        assert heartbeat._thought is None
        assert harness.records(EVENT_ORGAN_CALL_ABANDONED) == []
    finally:
        release.set()
        async with asyncio.timeout(2):
            await asyncio.gather(task, return_exceptions=True)
