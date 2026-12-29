"""D454, D443 and D433 at the final Planner request boundary."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta, tzinfo
from unittest.mock import AsyncMock

import pytest
from alembic import command

from aureus.common import HeartbeatConfig, MemoryConfig, PeopleConfig
from aureus.common.write_queue import DatabaseWriteQueue
from aureus.core.migrations import _alembic_config
from aureus.heartbeat import Heartbeat, Perception, TrustLevel
from aureus.heartbeat.conversation_round import _ReplyJob, _RoundRecall
from aureus.heartbeat.events import EVENT_PLANNING_INTERRUPTED
from aureus.heartbeat.inbox_store import InboxMessage, InboxStore
from aureus.heartbeat.memory_clear import clear_working_memory
from aureus.heartbeat.perception import MessageRoute
from aureus.heartbeat.planner_budget import PlannerBudget, _sections
from aureus.memory import HistoricalMemory, MemoryHit, MemorySource
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.people import HistoricalKind, HistoricalRecord
from aureus.people.social_ledger import SocialLedger
from aureus.safety import CallRejectedError
from aureus.timeline import VisibilityScope
from tests.heartbeat.test_jargon_delivery import _enable
from tests.heartbeat.test_jargon_delivery import learned as learned
from tests.heartbeat.test_jargon_evidence import GROUP, LearningReplay
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.planner_fixtures import plan_response
from tests.prompt_assertions import dialogue_text

pytestmark = pytest.mark.asyncio
_BRIEF = "合成简报测试资料"
_FACT = "喜欢桂花冰糕"


def _profile(env: MemoryEnv, text: str) -> None:
    env.people.publish_history(
        [
            HistoricalRecord(
                instance="profile",
                kind=HistoricalKind.PROFILE,
                source_key=text,
                subject_key="bob",
                account=("qq", "bob"),
                impression=text,
            )
        ]
    )


def _group(
    env: MemoryEnv, target: int, *, delegated: bool = False, limit: int | None = None
) -> tuple[Heartbeat, InboxMessage]:
    alice = env.people.meet("qq", "alice")
    env.people.meet("qq", "bob")
    _profile(env, _BRIEF)
    env.index.publish(
        [
            HistoricalMemory(
                MemorySource("fixture", "memory", "fact_claims", (1,)),
                _FACT,
                person_key=f"aureus:{alice.id}",
            )
        ]
    )
    store = InboxStore(env.database, env.clock)
    rig = env.build(
        MemoryConfig(knowledge_vector_enabled=False),
        HeartbeatConfig(
            message_debounce_mode="off",
            planner_context_max_tokens=target,
            planner_input_limit_tokens=limit,
            planner_subagent_async_enabled=delegated,
            typing_delay_enabled=True,
            typing_jitter_min_seconds=0,
            typing_jitter_max_seconds=0,
        ),
        inbox_store=store,
        subagent=delegated,
    )
    rig.attach_channel("qq", env.sent.append, confirms_delivery=True)
    rig.set_inbox_route_filter(lambda _: True)
    rows = []
    for sender in ("alice", "bob"):
        row = store.add(
            Perception(
                "qq",
                sender,
                "还记得我喜欢什么吗？",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "room", sender),
                mentioned=True,
            )
        )
        assert row
        rows.append(row)
        rig.on_inbox_message(row)
    return rig, rows[0]


async def test_context_grouping_preserves_same_text_distinct_sources(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    limit = 12000
    rig, row = _group(env, 2000, limit=limit)
    service = rig._conversation.recall
    plan_material, brief_profiles = service.plan_material, service.brief_profiles
    reinforce = AsyncMock(wraps=env.index.reinforce_recall)
    monkeypatch.setattr(env.index, "reinforce_recall", reinforce)
    fact = brief = ""

    async def capture_fact(
        job: _ReplyJob, recall: _RoundRecall, timezone: tzinfo | None
    ) -> tuple[str, Sequence[MemoryHit]]:
        nonlocal fact
        fact, hits = await plan_material(job, recall, timezone)
        return fact, hits

    async def identical_brief(job: _ReplyJob, recall: _RoundRecall, used: int) -> str:
        nonlocal brief
        # Keep the real profile dependency but make its display identical to the fact.
        assert _BRIEF in await brief_profiles(job, recall, used)
        brief = fact.encode().decode()
        return brief

    monkeypatch.setattr(service, "plan_material", capture_fact)
    monkeypatch.setattr(service, "brief_profiles", identical_brief)

    async def call(request: OrganRequest) -> OrganResponse:
        env.organs.requests.append(request)
        if request.context["task"] != "plan":
            return OrganResponse(request.organ_id, "收到。")
        _profile(env, "已改动的简报")
        return plan_response(request, {"reply": True, "target_record_id": row.id, "intent": "回应"})

    env.organs.call = call
    await rig.beat()
    await rig.wait_for_thought()
    [plan] = [r for r in env.organs.requests if r.context["task"] == "plan"]
    assert _FACT in fact and fact == brief and fact is not brief
    actual = [id(leaf) for leaf in _sections(plan.prompt)]
    assert id(brief) not in actual
    assert all(actual.count(id(leaf)) == 1 for leaf in _sections(fact))
    assert plan.prompt.count(fact) == 1
    assert f"候选记录 {row.id} " in plan.prompt
    assert "reply" in {tool.name for tool in plan.tools}
    assert PlannerBudget().estimate(plan) <= limit
    assert service.status.selected == service.status.facts == 1
    assert service.status.eligible_profiles == 1 and service.status.profiles == 0
    reinforce.assert_awaited_once_with(
        {MemorySource("fixture", "memory", "fact_claims", (1,)).encode()}
    )
    await rig.beat()
    assert env.sent and not env.records(EVENT_PLANNING_INTERRUPTED)


@pytest.mark.parametrize("change", ["trimmed", "kept", "fact", "trimmed_loop"])
async def test_trimmed_brief_unused(
    env: MemoryEnv, change: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    reinforce = AsyncMock(wraps=env.index.reinforce_recall)
    monkeypatch.setattr(env.index, "reinforce_recall", reinforce)
    rig, row = _group(env, 12000 if change == "kept" else 2000)

    async def call(request: OrganRequest) -> OrganResponse:
        env.organs.requests.append(request)
        if request.context["task"] != "plan":
            return OrganResponse(request.organ_id, "收到。")
        if not request.tool_history:
            if change == "fact":
                assert env.index.update_resource("history", 1, "喜欢抹茶", None)
            else:
                _profile(env, "已改动的简报")
            if change == "trimmed_loop":
                return OrganResponse(
                    request.organ_id,
                    "",
                    tool_calls=(ToolCall("tool_search", "find", {"query": "memory"}),),
                )
        return plan_response(request, {"reply": True, "target_record_id": row.id, "intent": "回应"})

    env.organs.call = call
    await rig.beat()
    await rig.wait_for_thought()
    plans = [r for r in env.organs.requests if r.context["task"] == "plan"]
    assert plans
    for request in plans:
        text = dialogue_text(request)
        assert (_BRIEF in text) is (change == "kept")
        assert _FACT in text and f"候选记录 {row.id} " in text
    assert rig._conversation.recall.status.profiles == int(change == "kept")
    reinforce.assert_awaited_once_with(
        {MemorySource("fixture", "memory", "fact_claims", (1,)).encode()}
    )
    if change.startswith("trimmed"):
        description = rig._conversation.recall.describe_recall()
        assert "已送入规划器 1 条" in description and "简略画像 0 条" in description
        assert "空间不足" in description
    assert len(plans) == 1 + (change == "trimmed_loop")
    await rig.beat()
    assert bool(env.sent) is change.startswith("trimmed")
    assert bool(env.records(EVENT_PLANNING_INTERRUPTED)) is (not change.startswith("trimmed"))
    if not change.startswith("trimmed"):
        [record] = env.records(EVENT_PLANNING_INTERRUPTED)
        assert record.content == (
            "人物简略画像来源已变化" if change == "kept" else "已选记忆来源已变化或不可用"
        )
        assert all(
            item["action"] != "query_memory" and item["status"] != "failed"
            for item in record.metadata["actions"]
        )


@pytest.mark.parametrize("when", ["before", "after", "clear"])
async def test_earlier_brief_still_used(env: MemoryEnv, when: str) -> None:
    # 首轮能容纳简报，第二轮加入工具历史后才超出同一规划目标（D454）。
    target = 5400
    rig, row = _group(env, target)

    async def call(request: OrganRequest) -> OrganResponse:
        env.organs.requests.append(request)
        if request.context["task"] != "plan":
            return OrganResponse(request.organ_id, "收到。///我会记住的。")
        if not request.tool_history:
            return OrganResponse(
                request.organ_id,
                "",
                tool_calls=(ToolCall("tool_search", "find" * 500, {"query": "memory"}),),
            )
        return plan_response(request, {"reply": True, "target_record_id": row.id, "intent": "回应"})

    env.organs.call = call
    await rig.beat()
    await rig.wait_for_thought()
    first, second, reply = env.organs.requests
    budget = PlannerBudget(target)
    assert budget.estimate(first) <= target < budget.estimate(second)
    assert _BRIEF in dialogue_text(first)
    assert _BRIEF not in dialogue_text(second) and _BRIEF not in dialogue_text(reply)
    assert _FACT in dialogue_text(second) and _FACT in dialogue_text(reply)
    assert rig._conversation.recall.status.profiles == 0
    if when == "before":
        _profile(env, "已改动的简报")
    await rig.beat()
    if when == "before":
        assert not env.sent and env.records(EVENT_PLANNING_INTERRUPTED)
        return
    assert len(env.sent) == 1 and rig._reply_outbox.pending
    confirm = env.sent[0].confirm_platform_delivery
    assert confirm
    confirm("sent-1")
    await rig.flush_channel_records()
    _profile(env, "已改动的简报")
    if when == "clear":
        command = replace(
            row.perception,
            content="/clear_hard",
            route=MessageRoute("bot", "group", "room", "clear"),
        )
        await clear_working_memory(rig, command, before_id=row.id + 2, hard=True)
    env.clock.advance(timedelta(minutes=1))
    rig._reply_outbox.deliver_due()
    assert len(env.sent) == (1 if when == "clear" else 2)
    if when == "after":
        confirm = env.sent[1].confirm_platform_delivery
        assert confirm
        confirm("sent-2")
        await rig.flush_channel_records()
    assert not rig._reply_outbox.pending


@pytest.mark.parametrize("trimmed", [True, False])
async def test_jargon_at_dispatch(env: MemoryEnv, learned: LearningReplay, trimmed: bool) -> None:
    env.organs.keywords = None
    rig = env.build(
        heartbeat=HeartbeatConfig(planner_context_max_tokens=2000 if trimmed else 12000)
    )
    _enable(rig, learned)
    call = env.organs.call

    async def respond(request: OrganRequest) -> OrganResponse:
        response = await call(request)
        if request.context["task"] == "plan":
            learned.inbox.mark_recalled(GROUP, "1")
        return response

    env.organs.call = respond
    await env.exchange(rig, content="GG")
    assert (learned.meaning in dialogue_text(env.organs.requests[0])) is (not trimmed)
    assert bool(env.sent) is trimmed


@pytest.mark.parametrize("trimmed", [True, False])
async def test_social_at_dispatch(
    env: MemoryEnv, trimmed: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AUREUS_DB_PATH", str(env.database))
    migration = _alembic_config()
    command.stamp(migration, "0004_hybrid_memory")
    command.upgrade(migration, "0005_people_social_ledger")
    rig, row = _group(env, 2000 if trimmed else 12000)
    queue = DatabaseWriteQueue(env.database)
    try:
        ledger = SocialLedger(env.database, env.clock, PeopleConfig(), env.people, queue)
        bob = env.people.find("qq", "bob")
        assert bob
        scope = row.conversation.language_scope_key()
        marker = "合成待续话题"
        thread = await ledger.add_thread(bob.id, marker, "m1", scope, 1)
        rig._conversation.context._social_ledger = ledger

        async def call(request: OrganRequest) -> OrganResponse:
            env.organs.requests.append(request)
            if request.context["task"] == "plan":
                assert await ledger.close_thread(bob.id, thread, fulfilled=True)
                return plan_response(
                    request, {"reply": True, "target_record_id": row.id, "intent": "回应"}
                )
            return OrganResponse(request.organ_id, "收到。")

        env.organs.call = call
        await rig.beat()
        await rig.wait_for_thought()
        assert (marker in dialogue_text(env.organs.requests[0])) is (not trimmed)
        await rig.beat()
        assert bool(env.sent) is trimmed
    finally:
        queue.close()


@pytest.mark.parametrize("sent", [False, True])
async def test_rejected_recall_dispatch(
    env: MemoryEnv, sent: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig, _ = _group(env, 12000)
    reinforce = AsyncMock(wraps=env.index.reinforce_recall)
    monkeypatch.setattr(env.index, "reinforce_recall", reinforce)

    async def reject(request: OrganRequest) -> OrganResponse:
        env.organs.requests.append(request)
        raise CallRejectedError(request.organ_id, "synthetic", sent=sent)

    env.organs.call = reject
    await rig.beat()
    await rig.wait_for_thought()
    [request] = env.organs.requests
    assert _BRIEF in dialogue_text(request) and _FACT in dialogue_text(request)
    status = rig._conversation.recall.status
    assert status.selected == status.facts == status.profiles == int(sent)
    assert reinforce.await_count == int(sent)
    if sent:
        reinforce.assert_awaited_once_with(
            {MemorySource("fixture", "memory", "fact_claims", (1,)).encode()}
        )
    else:
        assert "未发出" in status.describe()
    await rig.beat()
    assert not env.sent


async def test_trimmed_jargon_still_used_by_replyer(
    env: MemoryEnv, learned: LearningReplay
) -> None:
    env.organs.keywords = None
    rig = env.build(heartbeat=HeartbeatConfig(planner_context_max_tokens=2000))
    _enable(rig, learned)
    assert rig.submit(
        Perception("terminal", "local", "GG", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER)
    )
    await rig.beat()
    await rig.wait_for_thought()
    plan, reply = env.organs.requests
    assert learned.meaning not in dialogue_text(plan)
    assert learned.meaning in dialogue_text(reply)
    learned.inbox.mark_recalled(GROUP, "1")
    await rig.beat()
    assert not env.sent and env.records(EVENT_PLANNING_INTERRUPTED)
