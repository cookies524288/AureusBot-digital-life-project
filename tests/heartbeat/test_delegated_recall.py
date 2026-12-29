"""Check late withdrawals after asynchronous memory work has already finished."""

import asyncio
import json

import pytest

from aureus.common import HeartbeatConfig, MemoryConfig
from aureus.heartbeat import TrustLevel
from aureus.heartbeat.events import EVENT_TOOL_CALLED
from aureus.heartbeat.memory_clear import clear_working_memory
from aureus.heartbeat.subagent_tools import SubagentToolResult
from aureus.memory import HistoricalMemory, MemorySource
from aureus.organs import CallPurpose, OrganRequest, OrganResponse, ToolCall
from aureus.timeline import VisibilityScope
from tests.heartbeat.test_jargon_delivery import _enable
from tests.heartbeat.test_jargon_delivery import learned as learned
from tests.heartbeat.test_jargon_evidence import GROUP, LearningReplay
from tests.heartbeat.test_recall_continuation import _PROFILE, _QUERY, _STOP, _history, _provide
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.prompt_assertions import dialogue_text

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("source", ["jargon", "profile"])
@pytest.mark.parametrize(
    "stage", ["valid", "queued", "callback", "status", "history", "mixed", "both"]
)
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
    multiple = stage in {"mixed", "both"}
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
            action = ToolCall("subagent_status", "status", {} if multiple else {"task_id": "sa-1"})
            if stage == "status":
                later = ToolCall("subagent", "later", {"task": "must never start"})
                return OrganResponse(request.organ_id, "", tool_calls=(action, later))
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
    # D440 retains the action. The child and the private audit keep its full arguments.
    unrelated = dialogue_text(requests[-1])
    assert "subagent -> 成功：已派发 sa-1，派发时状态为运行中。" in unrelated
    assert task not in unrelated and evidence not in unrelated
    [event] = [row for row in env.records(EVENT_TOOL_CALLED) if row.metadata["tool"] == "subagent"]
    assert f"subagent(task={task}" in event.content
    if source == "jargon":
        assert f"context_hint={evidence}" in event.content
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
    if multiple:

        async def other_task() -> SubagentToolResult[None]:
            return SubagentToolResult("completed", independent, 0, 1, 10)

        other = manager.spawn(
            callback.session_scope,
            callback.conversation_key,
            callback.destination,
            "other",
            other_task,
            purpose=callback.purpose,
        )
        assert other.purpose == callback.purpose == CallPurpose.USER_REPLY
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
    if multiple:
        assert (conclusion in dialogue_text(requests[0])) == (stage == "both")
        assert independent in dialogue_text(requests[0])
        assert requests[0].purpose == callback.purpose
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
    if multiple:
        assert independent in _history(requests[-1])
        assert (conclusion in _history(requests[-1])) == (stage == "both")
    elif stage != "status":
        assert conclusion in _history(requests[-1])
    else:
        assert len(manager.snapshot()["recent"]) == 1

    [status] = [
        row for row in env.records(EVENT_TOOL_CALLED) if row.metadata["tool"] == "subagent_status"
    ]
    assert status.visibility == VisibilityScope.PRIVATE
    assert status.metadata["status"] == ("rejected" if stage == "status" else "completed")
    assert conclusion not in status.content
    if stage == "mixed":
        assert independent in status.content
    elif not multiple:
        assert "task_id=sa-1" in status.content
    if stage in {"valid", "both"}:
        withdraw()
    phase = "other"
    requests.clear()
    await env.exchange(heart, content="a new unrelated question")
    [fresh] = requests
    assert not fresh.tool_history and conclusion not in dialogue_text(fresh)
    projected = "subagent_status" if multiple else "subagent_status(task_id=sa-1)"
    label = "已拒绝" if stage == "status" else "已查询：详情未知"
    assert f"{projected} -> {label}" in dialogue_text(fresh)
    assert independent not in dialogue_text(fresh)


@pytest.mark.parametrize("background", [False, True])
@pytest.mark.parametrize("source", ["profile", "jargon", "empty", "plain"])
async def test_delegated_audit_retains_only_independent_results(
    env: MemoryEnv,
    learned: LearningReplay,
    monkeypatch: pytest.MonkeyPatch,
    background: bool,
    source: str,
) -> None:
    heart = env.build(
        heartbeat=HeartbeatConfig(
            planner_subagent_async_enabled=background,
            tool_result_preview_chars=300,
            recent_message_limit=1,
        ),
        subagent=True,
    )
    _enable(heart, learned)
    profiles = [_PROFILE] if source == "profile" else []
    _provide(env, heart, monkeypatch, profiles)
    sourced = source in {"profile", "jargon"}
    start, end = "result beginning", "result ending"
    conclusion = start + "x" * 360 + end
    phase = "dispatch"
    parents: list[OrganRequest] = []
    release = asyncio.Event()
    if not background:
        release.set()

    async def call(request: OrganRequest) -> OrganResponse:
        if request.context.get("task") == "subagent":
            if source in {"profile", "empty"}:
                if not request.tool_history:
                    return OrganResponse(request.organ_id, "", tool_calls=(_QUERY,))
                assert (_PROFILE.text in _history(request)) == (source == "profile")
            if source == "jargon":
                assert learned.meaning in dialogue_text(request)
            await release.wait()
            return OrganResponse(request.organ_id, conclusion)
        parents.append(request)
        if phase == "dispatch" and not request.tool_history:
            args = {"task": "investigate"}
            if source == "jargon":
                assert learned.meaning in dialogue_text(request)
                args["context_hint"] = learned.meaning
            action = ToolCall("subagent", "delegate", args)
        elif phase == "status" and not request.tool_history:
            action = ToolCall("subagent_status", "check", {"task_id": "sa-1"})
        elif phase == "status" and len(request.tool_history) == 1:
            preview = json.loads(_history(request))
            assert start in preview["preview"] and end not in preview["preview"]
            action = ToolCall(
                "read_tool_result",
                "page",
                {"result_id": preview["result_id"], "offset": 300, "limit": 500},
            )
        else:
            action = _STOP
        return OrganResponse(request.organ_id, "", tool_calls=(action,))

    monkeypatch.setattr(env.organs, "call", call)
    await env.exchange(heart, content="GG" if source == "jargon" else "please investigate")
    assert len(parents) == 2
    callback = None
    if background:
        manager = heart._subagent_manager
        assert manager is not None
        [pending] = manager._tasks.values()
        release.set()
        await asyncio.wait_for(pending, timeout=3)
        [callback] = heart._subagent_callbacks
        phase = "callback"
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        assert conclusion in dialogue_text(parents[-1])
        parents.clear()
        phase = "status"
        await env.exchange(heart, content="check the task")
        assert len(parents) == 3
        assert end in parents[-1].tool_history[-1].results[0].content
    else:
        assert conclusion in _history(parents[-1])
    if source == "jargon":
        learned.inbox.mark_recalled(GROUP, "1")
    profiles.clear()
    phase = "fresh"
    parents.clear()
    await env.exchange(heart, content="new topic")
    [fresh] = parents
    assert not fresh.tool_history
    active = dialogue_text(fresh)
    assert "subagent -> 成功" in active and "subagent(task=" not in active
    assert "请勿将私聊" in fresh.system_context
    assert start not in active and end not in active
    store = heart.focus_memory_store
    assert store is not None
    activity = [row["summary"] for row in store.activities()]
    tools = ("subagent_status", "read_tool_result") if background else ("subagent",)
    audits = []
    for tool in tools:
        [event] = [row for row in env.records(EVENT_TOOL_CALLED) if row.metadata["tool"] == tool]
        assert (
            event.visibility == VisibilityScope.PRIVATE and event.metadata["status"] == "completed"
        )
        outcome = (
            "成功：子代理状态 completed，详情未知" if tool == "subagent" else "已查询：详情未知"
        )
        assert any(item.startswith(tool) and item.endswith(f" -> {outcome}") for item in activity)
        assert all(start not in item and end not in item for item in activity)
        audits.append(event)
        assert (end in event.content) == (not sourced)
        if sourced:
            assert start not in event.content

    if background and not sourced:
        assert callback is not None
        original = callback.destination
        ids = await clear_working_memory(heart, original, before_id=None, hard=False)
        assert callback.sources and not ids.isdisjoint(callback.sources.local_ids)
        phase = "status"
        parents.clear()
        await env.exchange(heart, content="check after clear")
        [current] = parents
        assert start not in dialogue_text(current) and end not in dialogue_text(current)
        assert not current.tool_history and not heart._subagent_callbacks
        assert audits and all(
            env.timeline.get(row.id) == row and end in row.content for row in audits
        )


async def test_background_queries_keep_separate_budgets_and_original_destination(
    env: MemoryEnv,
) -> None:
    terms = ("Parent", "Silver", "Copper")
    texts = {term: term + " " + "x" * 160 for term in terms}
    # The 3.276 heading and provenance bring a single complete result to 308 characters.
    budget = 320
    assert budget < 2 * min(map(len, texts.values()))
    env.index.publish(
        [
            HistoricalMemory(MemorySource("fixture", "memory", "paragraphs", (i,)), text)
            for i, text in enumerate(texts.values())
        ]
    )
    heart = env.build(
        MemoryConfig(heuristic_recall_enabled=False, max_recall_chars=budget),
        HeartbeatConfig(planner_subagent_async_enabled=True),
        subagent=True,
    )
    release = asyncio.Event()
    phase = "initial"

    def check_only(request: OrganRequest, term: str) -> None:
        history = _history(request)
        assert len(history) <= budget
        assert {key for key, text in texts.items() if text in history} == {term}

    async def call(request: OrganRequest) -> OrganResponse:
        if request.context["task"] == "reply":
            return OrganResponse(request.organ_id, "Confirmed")
        if request.context["task"] == "subagent":
            await release.wait()
            term = json.loads(request.prompt)["task"]
            if request.tool_history:
                check_only(request, term)
                return OrganResponse(request.organ_id, f"Result for {term}")
            action = ToolCall("query_memory", "lookup", {"keywords": [term]})
        elif phase == "initial":
            if request.tool_history:
                check_only(request, "Parent")
                children = tuple(ToolCall("subagent", t, {"task": t}) for t in terms[1:])
                return OrganResponse(request.organ_id, "", tool_calls=(*children, _STOP))
            action = ToolCall("query_memory", "parent", {"keywords": ["Parent"]})
        elif phase == "other":
            env.organs.requests.append(request)
            action = _STOP
        else:
            assert "Result for Copper" in request.prompt
            assert "Result for Silver" not in request.prompt
            action = ToolCall("reply", "reply", {"monologue": "Report back"})
        return OrganResponse(request.organ_id, "", tool_calls=(action,))

    env.organs.call = call
    await env.exchange(heart, content="Original conversation")
    manager = heart._subagent_manager
    assert manager is not None and len(manager._tasks) == 2
    phase = "other"
    await env.exchange(
        heart,
        content="Other conversation",
        trust=TrustLevel.VERIFIED_CONTACT,
        visibility=VisibilityScope.PRIVATE,
    )
    [other] = env.organs.requests
    assert "Other conversation" in other.prompt
    release.set()
    async with asyncio.timeout(3):
        await asyncio.gather(*manager._tasks.values())
    assert {item.result_summary for item in heart._subagent_callbacks} == {
        "Result for Silver",
        "Result for Copper",
    }
    assert env.index.set_resources_removed([("history", 2)], True)
    phase = "callback"
    await heart.beat()
    await heart.wait_for_thought()
    await heart.beat()
    assert not heart._subagent_callbacks
    [message] = env.sent
    assert (message.recipient_id, message.content) == ("local", "Confirmed")
