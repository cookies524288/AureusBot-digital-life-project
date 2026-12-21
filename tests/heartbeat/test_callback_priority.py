"""R70: foreground ownership while a subagent callback is ready."""

import asyncio
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from aureus.heartbeat import subagent_callbacks
from aureus.heartbeat.heartbeat_navigation import WEB_KEY
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from tests.heartbeat.test_residence import Organs, immediate_config, running_heart, save
from tests.heartbeat.test_subagent_manager import SECRET, TARGET, _finished


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "phase", ["debounce", "wait", "results", "preparation", "incoming", "newer"]
)
async def test_foreground_before_callback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, phase: str
) -> None:
    class WaitingOrgans(Organs):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if phase == "wait" and request.organ_id == "planner" and not self.plans:
                self.plans.append(request)
                wait = ToolCall("wait", "pause", {"seconds": 5})
                return OrganResponse("planner", "", tool_calls=(wait,))
            return await super().call(request)

    organs = WaitingOrgans()
    organs.stay = None
    organs.reply = False
    config = immediate_config(
        message_debounce_mode="fast" if phase == "debounce" else "off",
        planner_subagent_enabled=True,
        planner_subagent_async_enabled=True,
    )
    async with running_heart(tmp_path, config, organs) as (heart, store, clock, sent):
        heart.attach_channel("web", sent.append)
        target = replace(TARGET, channel="web")
        if phase == "wait":
            assert heart.submit(target)
            await heart.beat()
            await heart.wait_for_thought()
        manager = heart._subagent_manager
        assert manager
        manager.spawn(WEB_KEY.parameters(), None, target, "查询", _finished)
        await asyncio.sleep(0)
        [queued] = heart._subagent_callbacks
        if phase == "debounce":
            heart.on_inbox_message(save(store, "A", "正在输入", sender="owner"))
        elif phase == "results":
            current = subagent_callbacks.current_task_results

            async def inject_on_results(*args: Any) -> Any:
                records = await current(*args)
                assert heart.submit(target)
                return records

            monkeypatch.setattr(subagent_callbacks, "current_task_results", inject_on_results)
        elif phase in ("preparation", "incoming", "newer"):
            build = heart._reply_job

            async def inject_while_preparing(batch: Any) -> Any:
                if phase == "incoming":
                    heart.on_inbox_message(save(store, "B", "外群点名", mentioned=True))
                job = await build(batch)
                if phase == "preparation":
                    assert heart.submit(target)
                elif phase == "newer":
                    navigation = heart._navigation
                    assert navigation.current and navigation.current.key == WEB_KEY
                    navigation.current = navigation.current
                return job

            monkeypatch.setattr(heart, "_reply_job", inject_while_preparing)
        await heart.beat()
        monkeypatch.undo()
        assert not heart.is_thinking
        assert heart._subagent_callbacks[0] is queued
        if phase == "wait":
            wait = heart._navigation.conversation_wait
            assert wait and wait[0] == clock.now() + timedelta(seconds=5)
            clock.advance(timedelta(seconds=4))
            await heart.beat()
            assert heart._navigation.conversation_wait is wait
            assert heart._subagent_callbacks[0] is queued
            clock.advance(timedelta(seconds=1))
        elif phase == "debounce":
            clock.advance(timedelta(seconds=5))
        elif phase in ("results", "incoming", "preparation"):
            assert heart._navigation.current is None
        elif phase == "newer":
            assert heart._navigation.current and heart._navigation.current.key == WEB_KEY
            assert heart.submit(target)
        await heart.beat()
        await heart.wait_for_thought()
        assert heart._subagent_callbacks[0] is queued
        assert organs.plans and all(SECRET not in plan.prompt for plan in organs.plans)
        assert heart._navigation.conversation_wait is None
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        assert not heart._subagent_callbacks
        assert sum(SECRET in plan.prompt for plan in organs.plans) == 1
        assert SECRET in organs.plans[-1].prompt
        assert not sent


@pytest.mark.asyncio
async def test_arrival_does_not_cancel_started_callback(tmp_path: Path) -> None:
    organs = Organs()
    organs.stay = None
    organs.reply = False
    organs.wait = asyncio.Event()
    config = immediate_config(planner_subagent_async_enabled=True)
    async with running_heart(tmp_path, config, organs) as (heart, store, _, sent):
        heart.attach_channel("web", sent.append)
        target = replace(TARGET, channel="web")
        manager = heart._subagent_manager
        assert manager
        manager.spawn(WEB_KEY.parameters(), None, target, "查询", _finished)
        await asyncio.sleep(0)
        await heart.beat()
        await asyncio.wait_for(organs.entered.wait(), timeout=3)
        callback = heart._thought
        assert callback and SECRET in organs.plans[0].prompt
        heart.on_inbox_message(save(store, "A", "来信", sender="owner"))
        await heart.beat()
        assert heart._thought is callback and not callback.task.cancelling()
        organs.wait.set()
        await heart.wait_for_thought()
        await heart.beat()
        await heart.wait_for_thought()
        assert not heart._subagent_callbacks and not sent
        assert len(organs.plans) == 2 and SECRET not in organs.plans[1].prompt
