"""Check the actual Planner and Replyer dispatch intersection through D443 adoption."""

from dataclasses import replace
from datetime import timedelta
from string import Template
from unittest.mock import AsyncMock

import pytest

from aureus.common import MemoryConfig
from aureus.common.prompt_text import render_prompt
from aureus.heartbeat.conversation_recall_status import RecallStatus, source_id
from aureus.heartbeat.conversation_round import _RoundRecall
from aureus.heartbeat.events import EVENT_PLANNING_INTERRUPTED
from aureus.heartbeat.packed_recall import PlannerMaterial
from aureus.heartbeat.planner_budget import PlannerBudget
from aureus.heartbeat.prompt_sources import _sections
from aureus.heartbeat.recall import format_recall_hits
from aureus.heartbeat.tool_result_store import MemoryToolText
from aureus.memory import HistoricalMemory, MemoryHit, MemorySource
from aureus.organs import OrganRequest, OrganResponse
from aureus.safety import CallRejectedError
from tests.heartbeat.test_recall_dispatch import _FACT, _group
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.planner_fixtures import plan_response
from tests.prompt_assertions import dialogue_text

pytestmark = pytest.mark.asyncio


def _facts(env: MemoryEnv, *values: str) -> tuple[MemorySource, ...]:
    user = env.people.find("terminal", "local")
    assert user
    items = [
        HistoricalMemory(
            MemorySource("fixture", "memory", "fact_claims", (i,)),
            value,
            person_key=f"aureus:{user.id}",
            recorded_at=env.clock.now() - timedelta(days=i),
        )
        for i, value in enumerate(values)
    ]
    assert env.index.publish(items) == len(items)
    return tuple(item.source for item in items)


def _keys(request: OrganRequest) -> tuple[str, ...]:
    return tuple(
        span.key
        for text in (request.prompt, *(body for _, body in request.preceding_messages))
        for part in _sections(text)
        if isinstance(part, MemoryToolText)
        for span in part.spans
    )


@pytest.mark.parametrize("mode", ["enabled", "disabled", "reply_trimmed", "clipped_source"])
async def test_actual_dispatch_intersection(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    env.organs.keywords = None
    facts = tuple(
        f"木卫二观测安排{i}" + ("甲" * 200 if mode == "clipped_source" else "") for i in range(4)
    )
    sources = _facts(env, *facts)
    rig = env.build(MemoryConfig(replyer_automatic_facts_enabled=mode != "disabled"))
    if mode == "reply_trimmed":
        monkeypatch.setattr(
            rig._conversation.delivery, "_reply_budget", lambda _: PlannerBudget(target=10)
        )
    await env.exchange(rig)
    plan, reply = env.organs.requests
    expected = tuple(item.encode() for item in sources)
    assert set(_keys(plan)) == set(expected[: len(_keys(plan))])
    assert len(_keys(plan)) >= 2
    assert _keys(reply) == (_keys(plan)[:2] if mode == "enabled" else ())
    planner_call, reply_call = rig._conversation.recall.status.dispatches
    assert (planner_call.task, reply_call.task) == ("plan", "reply")
    assert planner_call.natural == planner_call.sources == tuple(map(source_id, _keys(plan)))
    assert reply_call.natural == reply_call.sources == tuple(map(source_id, _keys(reply)))
    assert not planner_call.explicit and not reply_call.explicit
    assert "还记得木卫二吗" in dialogue_text(reply)
    assert env.sent
    if mode == "enabled":
        manual = {"heuristic_memory_reference": Template("自订回忆标题")}
        text = " ".join(render_prompt(body, manual) for _, body in reply.preceding_messages)
        assert "自订回忆标题" in text and facts[0] in text and "来源 fact_claims/" in text


@pytest.mark.parametrize("sent", [False, True])
async def test_only_complete_dispatched_spans(env: MemoryEnv, sent: bool) -> None:
    service = env.build(MemoryConfig())._conversation.recall
    source, other = _facts(env, "木卫二冰层", "木卫二冰层")
    fact = MemoryHit(None, env.clock.now(), "同名", "木卫二冰层", source)
    pair = (fact, replace(fact, source=other))
    body, _ = format_recall_hits(("木卫二",), pair, track_body=True)
    tracked = next(part for part in _sections(body) if isinstance(part, MemoryToolText))
    first, second = tracked.spans
    partial_body = MemoryToolText(tracked[: second.start + 1], (first, second))
    draft = _RoundRecall()
    material = PlannerMaterial(_RoundRecall(), body, pair, "", "")
    status = RecallStatus()
    for removed in ("紧凑引用", tracked.encode().decode()):
        material.select(removed, draft).commit(status, None)
        assert not draft.planner_facts
    packed = material.select(partial_body, draft)
    assert packed.hits == (fact,)

    async def rejected(request: OrganRequest) -> OrganResponse:
        raise CallRejectedError(request.organ_id, "synthetic", sent=sent)

    with pytest.raises(CallRejectedError):
        await service.call_with_recall(
            OrganRequest("planner", partial_body, context={"task": "plan"}),
            rejected,
            (source.encode(),),
            draft.remembered,
            status=status,
            on_dispatch=lambda: packed.commit(status, None),
        )
    assert draft.planner_facts == ((fact,) if sent else ())
    assert draft.remembered == ({source.encode()} if sent else set())
    # Neither a retry nor a child-only preview confers a second fact.
    if sent:
        packed.commit(status, None)
        assert draft.planner_facts == (fact,)


@pytest.mark.parametrize("mode", ["earlier", "retarget", "before", "after"])
async def test_retarget_and_adoption(env: MemoryEnv, mode: str) -> None:
    rig, first = _group(env, 12000)

    async def answer(request: OrganRequest) -> OrganResponse:
        env.organs.requests.append(request)
        if request.context["task"] == "plan":
            return plan_response(
                request,
                {
                    "reply": True,
                    "intent": "回应",
                    "target_record_id": first.id + int(mode == "retarget"),
                },
            )
        return OrganResponse(request.organ_id, "收到。///再聊聊。")

    env.organs.call = answer
    await rig.beat()
    await rig.wait_for_thought()
    plan, reply = env.organs.requests
    assert _FACT in dialogue_text(plan)
    assert (_FACT in dialogue_text(reply)) is (mode != "retarget")
    if mode == "before":
        assert env.index.set_resources_removed([("history", 1)], True)
    await rig.beat()
    if mode == "before":
        assert not env.sent and env.records(EVENT_PLANNING_INTERRUPTED)
    elif mode == "after":
        assert len(env.sent) == 1 and rig._reply_outbox.pending
        confirm = env.sent[0].confirm_platform_delivery
        assert confirm
        confirm("sent-1")
        await rig.flush_channel_records()
        assert env.index.set_resources_removed([("history", 1)], True)
        env.clock.advance(timedelta(minutes=1))
        rig._reply_outbox.deliver_due()
        assert len(env.sent) == 2
    else:
        assert env.sent


async def test_one_reinforcement(env: MemoryEnv, monkeypatch: pytest.MonkeyPatch) -> None:
    [source] = _facts(env, "木卫二冰层与反照率")
    reinforce = AsyncMock(wraps=env.index.reinforce_recall)
    monkeypatch.setattr(env.index, "reinforce_recall", reinforce)
    rig = env.build(MemoryConfig())
    await env.exchange(rig)
    first, second, reply = env.organs.requests
    assert _keys(first) == _keys(reply) == (source.encode(),)
    assert second.tool_history and dialogue_text(reply).count("木卫二冰层与反照率") == 1
    first_sent, second_sent, reply_sent = rig._conversation.recall.status.dispatches
    assert first_sent.natural == second_sent.sources == reply_sent.explicit
    assert not reply_sent.natural
    reinforce.assert_awaited_once_with({source.encode()})
