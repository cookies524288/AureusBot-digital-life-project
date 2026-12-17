"""Check late withdrawals after asynchronous memory work has already finished."""

import asyncio

import pytest

from aureus.common import HeartbeatConfig
from aureus.heartbeat.subagent_tools import SubagentToolResult
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from tests.heartbeat.test_jargon_delivery import _enable
from tests.heartbeat.test_jargon_delivery import learned as learned
from tests.heartbeat.test_jargon_evidence import GROUP, LearningReplay
from tests.heartbeat.test_recall_continuation import _PROFILE, _QUERY, _STOP, _provide
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.prompt_assertions import dialogue_text

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("source", ["jargon", "profile"])
@pytest.mark.parametrize("stage", ["valid", "queued", "callback", "status", "history", "mixed"])
async def test_completed_task_keeps_its_sources(
    env: MemoryEnv,
    learned: LearningReplay,
    monkeypatch: pytest.MonkeyPatch,
    source: str,
    stage: str,
) -> None:
    heart = env.build(
        heartbeat=HeartbeatConfig(planner_subagent_async_enabled=True, recent_message_limit=1),
        subagent=True,
    )
    _enable(heart, learned)
    profiles = [_PROFILE] if source == "profile" else []
    _provide(env, heart, monkeypatch, profiles)
    secret = learned.meaning if source == "jargon" else _PROFILE.text
    independent = "independent result"
    task = secret if source == "jargon" else "find the profile"
    release = asyncio.Event()
    phase = "initial"
    requests: list[OrganRequest] = []

    def withdraw() -> None:
        if source == "profile":
            profiles.clear()
        else:
            learned.inbox.mark_recalled(GROUP, "1")

    async def call(request: OrganRequest) -> OrganResponse:
        if request.context.get("task") == "subagent":
            if profiles and not request.tool_history:
                return OrganResponse(request.organ_id, "", tool_calls=(_QUERY,))
            assert secret in dialogue_text(request) or secret in str(request.tool_history)
            await release.wait()
            return OrganResponse(request.organ_id, secret)
        requests.append(request)
        if phase == "initial" and not request.tool_history:
            action = ToolCall("subagent", "work", {"task": task})
        elif phase == "status" and not request.tool_history:
            action = ToolCall(
                "subagent_status", "status", {} if stage == "mixed" else {"task_id": "sa-1"}
            )
        elif (phase == "callback" and stage == "callback") or (
            phase == "status" and stage == "history"
        ):
            withdraw()
            action = ToolCall("tool_search", "search", {"query": "memory"})
        else:
            action = _STOP
        return OrganResponse(request.organ_id, "", tool_calls=(action,))

    monkeypatch.setattr(env.organs, "call", call)
    await env.exchange(heart, content="GG" if source == "jargon" else "investigate")
    assert len(requests) == 2
    phase = "other"
    await env.exchange(heart, content="a separate topic")
    await env.exchange(heart, content="another topic")
    assert secret not in dialogue_text(requests[-1])
    release.set()
    async with asyncio.timeout(3):
        while not heart._subagent_callbacks:
            await asyncio.sleep(0)
    [callback] = heart._subagent_callbacks
    assert callback.result_summary == secret
    assert secret not in str(heart.subagents_snapshot())
    if stage == "mixed":
        manager = heart._subagent_manager
        assert manager is not None

        async def other_task() -> SubagentToolResult[None]:
            return SubagentToolResult("completed", independent, 0, 1, 10)

        manager.spawn(
            callback.session_scope,
            callback.conversation_key,
            callback.destination,
            "other",
            other_task,
        )
        async with asyncio.timeout(3):
            while len(heart._subagent_callbacks) != 2:
                await asyncio.sleep(0)
    if stage in ("queued", "mixed"):
        withdraw()
    requests.clear()
    phase = "callback"
    await heart.beat()
    await heart.wait_for_thought()
    await heart.beat()
    assert not heart._subagent_callbacks
    if stage == "queued":
        assert not requests
        phase = "other"
        await env.exchange(heart, content="still here")
        assert len(requests) == 1 and secret not in dialogue_text(requests[0])
        return
    assert len(requests) == 1
    if stage == "mixed":
        assert secret not in dialogue_text(requests[0])
        assert independent in dialogue_text(requests[0])
    else:
        assert secret in dialogue_text(requests[0])
    if stage == "callback":
        return
    if stage == "status":
        withdraw()
    requests.clear()
    phase = "status"
    await env.exchange(heart, content="check task status")
    assert len(requests) == (1 if stage == "status" else 2)
    if stage == "mixed":
        assert independent in str(requests[-1].tool_history)
        assert secret not in str(requests[-1].tool_history)
    elif stage != "status":
        assert secret in str(requests[-1].tool_history)
