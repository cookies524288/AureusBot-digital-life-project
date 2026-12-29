"""T7. Auxiliary memory work through the same idle admission and cancellation path."""

import asyncio
from datetime import timedelta

import pytest

from aureus.heartbeat import Perception, TrustLevel
from aureus.heartbeat.idle_memory import EPISODE_TASK, Activity, IdleRotation
from aureus.heartbeat.live import RESOURCE_MEMORY, TOPIC_RESOURCES, LiveEvent
from aureus.organs import CallPurpose, OrganRequest, OrganResponse
from aureus.timeline import VisibilityScope
from tests.heartbeat.test_daytime_consolidation import DayRig, cycle
from tests.heartbeat.test_daytime_consolidation import day as day
from tests.heartbeat.test_memory_summary import _proposal


def test_busy_class_yields_to_oldest_lower_class() -> None:
    rotation = IdleRotation()
    seen: list[Activity] = []
    for _ in range(20):
        activity = rotation.priorities()[0]
        rotation.admit(activity)
        seen.append(activity)
    assert seen[3::4] == ["summary", "profile", "episode", "history", "routine"]
    rotation = IdleRotation()
    seen.clear()
    for _ in range(8):
        ready = rotation.priorities()[2]
        seen.append(ready)
        rotation.admit(ready)
    assert seen == [
        "profile",
        "episode",
        "profile",
        "history",
        "episode",
        "profile",
        "episode",
        "routine",
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("interrupt", [False, True])
async def test_episode_admission_and_preemption(
    day: DayRig, monkeypatch: pytest.MonkeyPatch, interrupt: bool
) -> None:
    heart = day.wake()
    consolidator = heart._memory_consolidator
    assert consolidator is not None
    day.add("我住在白岩路。")
    started = asyncio.Event()
    tasks: list[str] = []

    async def call(request: OrganRequest) -> OrganResponse:
        assert request.purpose is CallPurpose.OPTIONAL
        task = str(request.context["task"])
        tasks.append(task)
        if task == "memory_consolidation":
            return OrganResponse(request.organ_id, _proposal("白岩路"))
        if task == "profile_refresh":
            return OrganResponse(request.organ_id, '{"summary":"住在白岩路"}')
        assert task == "conversation_episodes" and "白岩路" in request.prompt
        started.set()
        if interrupt:
            await asyncio.Event().wait()
        return OrganResponse(request.organ_id, '{"episodes":[{"paragraph_indices":[1]}]}')

    monkeypatch.setattr(day.organs, "call", call)
    await cycle(heart)
    assert tasks == ["memory_consolidation"]
    day.clock.advance(timedelta(hours=1))
    with monkeypatch.context() as changes:
        changes.setattr(
            consolidator.episodes,
            "config",
            consolidator.config.model_copy(update={"conversation_episodes_enabled": False}),
        )
        await cycle(heart)
    assert "conversation_episodes" not in tasks
    day.clock.advance(timedelta(minutes=1))
    events: list[LiveEvent] = []
    unsubscribe = heart.live_events.subscribe(events.append)
    try:
        async with asyncio.timeout(5):
            await heart.beat()
            assert heart._thought and heart._thought.task.get_name() == EPISODE_TASK
            await started.wait()
            if interrupt:
                assert heart.submit(
                    Perception(
                        "terminal",
                        "local",
                        "foreground",
                        VisibilityScope.USER_ONLY,
                        TrustLevel.VERIFIED_USER,
                    )
                )
            await heart.wait_for_thought()
            assert heart._thought.task.cancelled() is interrupt
            await heart._collect_finished_thought()
        assert (
            LiveEvent(TOPIC_RESOURCES, {"resource": RESOURCE_MEMORY}) in events
        ) is not interrupt
        with day.index.read_connection() as conn:
            assert conn.execute("SELECT count(*) FROM memory_conversation_episodes").fetchone()[
                0
            ] == int(not interrupt)
    finally:
        unsubscribe()
