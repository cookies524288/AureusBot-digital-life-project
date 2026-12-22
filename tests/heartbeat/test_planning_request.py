"""Live authorization at the last await before the Planner call."""

import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from aureus.heartbeat.conversation_round import _ReplyJob, _RoundRecall
from aureus.heartbeat.planner_continuation import PlannerContinuation
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.organs.context_window import ContextAllowance
from tests.heartbeat.test_recall_dispatch import _BRIEF, _FACT, _group, _profile
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("change", ["none", "route", "restart", "trimmed", "retained"])
async def test_replanned_request_tracks_only_dispatched_fragments(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    heart, _ = _group(env, 0)
    windows = {"planner": ContextAllowance(target=12000)}
    monkeypatch.setattr(heart._conversation.planning, "_context_allowances", windows)
    recall = heart._conversation.recall
    brief = recall.brief_profiles
    entered, resume = asyncio.Event(), asyncio.Event()
    prepared: list[_ReplyJob] = []
    reinforce = AsyncMock(wraps=env.index.reinforce_recall)
    monkeypatch.setattr(env.index, "reinforce_recall", reinforce)

    async def delay(job: _ReplyJob, state: _RoundRecall, used: int) -> str:
        result = await brief(job, state, used)
        prepared.append(job)
        entered.set()
        await resume.wait()
        return result

    async def call(request: OrganRequest) -> OrganResponse:
        env.organs.requests.append(request)
        return OrganResponse(request.organ_id, "", tool_calls=(ToolCall("stop", "rest", {}),))

    monkeypatch.setattr(recall, "brief_profiles", delay)
    monkeypatch.setattr(env.organs, "call", call)
    await heart.beat()
    await asyncio.wait_for(entered.wait(), timeout=3)
    [job] = prepared
    run = job.planner_run
    assert run and run.is_planning
    if change == "route":
        heart.set_inbox_route_filter(lambda _: False)
    elif change == "restart":
        run.restart_requested = True
    elif change in ("trimmed", "retained"):
        if change == "trimmed":
            windows["planner"] = ContextAllowance(target=2000)
        _profile(env, "已改动的简报")
    resume.set()
    await heart.wait_for_thought()
    assert not run.is_planning
    expected = int(change in ("none", "trimmed"))
    plans = [r for r in env.organs.requests if r.context["task"] == "plan"]
    assert len(plans) == expected
    assert recall.status.selected == expected
    assert recall.status.profiles == int(change == "none")
    assert reinforce.await_count == expected
    screen = heart.pseudo_cli_snapshot()
    assert screen is not None and bool(screen.request) == bool(expected)
    if expected:
        assert (_BRIEF in plans[0].prompt) == (change == "none")
        assert _FACT in plans[0].prompt
    else:
        assert job.round_trace is not None
        [denial] = [a for a in job.round_trace.actions if a.action == "planner"]
        assert denial.status == "rejected" and denial.reason
        assert "查询失败" not in denial.reason
        if change == "restart":
            assert denial.reason == "会话已被抢占或失去读取权限"
    assert not env.sent


@pytest.mark.parametrize("revoke", [False, True])
async def test_lobby_authorization_after_continuation_check(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, revoke: bool
) -> None:
    heart = env.build()
    flow = heart._conversation
    check = flow.recall.require_continuation
    entered, resume = asyncio.Event(), asyncio.Event()
    allowed = True
    record = Mock()

    async def delay(continuation: PlannerContinuation) -> None:
        await check(continuation)
        entered.set()
        await resume.wait()

    async def call(request: OrganRequest) -> OrganResponse:
        env.organs.requests.append(request)
        return OrganResponse(request.organ_id, "", tool_calls=(ToolCall("stop", "rest", {}),))

    monkeypatch.setattr(flow.recall, "require_continuation", delay)
    monkeypatch.setattr(env.organs, "call", call)
    task = asyncio.create_task(
        flow.planning.plan_lobby(
            "大厅",
            ("web",),
            heart._current_strategy(),
            AsyncMock(),
            lambda: allowed,
            system_context="",
            open_loop_operation=AsyncMock(),
            record_context=record,
        )
    )
    await asyncio.wait_for(entered.wait(), timeout=3)
    allowed = not revoke
    resume.set()
    await task
    assert len(env.organs.requests) == int(allowed)
    assert record.call_count == record.return_value.call_count == int(allowed)
