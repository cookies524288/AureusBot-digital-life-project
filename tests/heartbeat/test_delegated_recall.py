"""Check late withdrawals after asynchronous memory work has already finished."""

import asyncio

import pytest

from aureus.common import HeartbeatConfig
from aureus.heartbeat.subagent_tools import SubagentToolResult
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from tests.heartbeat.test_jargon_delivery import _enable
from tests.heartbeat.test_jargon_delivery import learned as learned
from tests.heartbeat.test_jargon_evidence import GROUP, LearningReplay
from tests.heartbeat.test_recall_continuation import _PROFILE, _QUERY, _STOP, _history, _provide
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
    evidence = learned.meaning if source == "jargon" else _PROFILE.text
    conclusion = f"delegated conclusion from {evidence}"
    independent = "independent result"
    task = "explain the term" if source == "jargon" else "find the profile"
    arguments = {"task": task}
    if source == "jargon":
        arguments["context_hint"] = evidence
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
            assert task in dialogue_text(request)
            if profiles and not request.tool_history:
                return OrganResponse(request.organ_id, "", tool_calls=(_QUERY,))
            assert evidence in (dialogue_text(request) if source == "jargon" else _history(request))
            await release.wait()
            return OrganResponse(request.organ_id, conclusion)
        requests.append(request)
        if phase == "initial" and not request.tool_history:
            if source == "jargon":
                assert evidence in dialogue_text(request)
            action = ToolCall("subagent", "work", arguments)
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
    # D432 keeps the instruction before the background task has returned any result.
    unrelated = dialogue_text(requests[-1])
    assert f"subagent(task={task}" in unrelated
    if source == "jargon":
        assert f"context_hint={evidence}" in unrelated
        assert unrelated.count(evidence) == 1
    else:
        assert evidence not in unrelated
    assert conclusion not in unrelated
    manager = heart._subagent_manager
    assert manager is not None
    [pending] = manager._tasks.values()
    release.set()
    await asyncio.wait_for(pending, timeout=3)
    [callback] = heart._subagent_callbacks
    assert callback.status == "completed" and callback.result_summary == conclusion
    overview = heart.subagents_snapshot()
    assert overview is not None and overview["active_count"] == 0
    [finished] = overview["recent"]
    assert finished["task_id"] == callback.task_id and finished["status"] == "completed"
    assert all(text not in str(overview) for text in (task, evidence, conclusion))
    if stage == "mixed":

        async def other_task() -> SubagentToolResult[None]:
            return SubagentToolResult("completed", independent, 0, 1, 10)

        other = manager.spawn(
            callback.session_scope,
            callback.conversation_key,
            callback.destination,
            "other",
            other_task,
        )
        await asyncio.wait_for(manager._tasks[other.task_id], timeout=3)
        assert len(heart._subagent_callbacks) == 2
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
        assert len(requests) == 1 and conclusion not in dialogue_text(requests[0])
        return
    assert len(requests) == 1
    if stage == "mixed":
        assert conclusion not in dialogue_text(requests[0])
        assert independent in dialogue_text(requests[0])
    else:
        assert conclusion in dialogue_text(requests[0])
    if stage == "callback":
        return
    if stage == "status":
        withdraw()
    requests.clear()
    phase = "status"
    await env.exchange(heart, content="check task status")
    assert len(requests) == (1 if stage == "status" else 2)
    if stage == "mixed":
        assert independent in _history(requests[-1])
        assert conclusion not in _history(requests[-1])
    elif stage != "status":
        assert conclusion in _history(requests[-1])
