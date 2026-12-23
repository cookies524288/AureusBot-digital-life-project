"""Selected evidence stays current until the heartbeat adopts the conversation draft."""

import asyncio
import sqlite3
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager, closing
from dataclasses import replace
from datetime import timedelta
from unittest.mock import AsyncMock

import pytest

from aureus.common import HeartbeatConfig, InitiativeConfig, MemoryConfig
from aureus.heartbeat import Heartbeat, Perception, TrustLevel
from aureus.heartbeat.conversation_round import (
    _carry_recall,
    _PendingJudgment,
    _RoundRecall,
    _SummaryRecallChangedError,
)
from aureus.heartbeat.events import EVENT_PLANNING_INTERRUPTED, EVENT_REPLY_REFERENCE
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.memory_clear import clear_working_memory
from aureus.heartbeat.perception import MessageRoute
from aureus.heartbeat.planner_continuation import PlannerContinuation
from aureus.heartbeat.planning import Plan
from aureus.memory import (
    HistoricalMemory,
    MemoryGraphEvidence,
    MemoryGraphSource,
    MemoryHit,
    MemorySource,
)
from aureus.memory.edits import MemoryKind
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.people import HistoricalKind, HistoricalRecord
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_chat_window_clear import _clear
from tests.heartbeat.test_expression_delivery import _extract
from tests.heartbeat.test_jargon_delivery import _enable
from tests.heartbeat.test_jargon_evidence import GROUP, LearningReplay
from tests.heartbeat.test_platform_history_tools import KEY, perception
from tests.heartbeat.test_recall_continuation import _ENTER, _LEAVE, _QUERY, _STOP, _history
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.heartbeat.test_recall_integrity import _enable_vectors
from tests.planner_fixtures import plan_response
from tests.prompt_assertions import dialogue_text

pytestmark = pytest.mark.asyncio


def _graph(env: MemoryEnv) -> None:
    a, b, edge, evidence, link = [
        MemorySource("fixture", "memory", table, (n,))
        for n, table in enumerate(
            ("entities", "entities", "relations", "paragraphs", "paragraph_relations")
        )
    ]
    env.index.publish(
        [
            HistoricalMemory(
                source,
                "Grounded passage" if source == evidence else "Fixture",
                valid_to=env.clock.now() + timedelta(days=1) if source == edge else None,
            )
            for source in (a, b, edge, evidence, link)
        ],
        snapshot=("fixture", "synthetic"),
        graph_sources=[
            MemoryGraphSource(a, "entity", "active", name="Salt"),
            MemoryGraphSource(b, "entity", "active", name="Harbor"),
            MemoryGraphSource(
                edge,
                "relation",
                "active",
                predicate="visited",
                subject_source=a,
                object_source=b,
                evidence=(MemoryGraphEvidence("support", evidence, link),),
            ),
        ],
    )


def _suppress(env: MemoryEnv, kind: str, entry_id: int) -> None:
    with closing(sqlite3.connect(env.database)) as conn, conn:
        conn.execute(
            "INSERT INTO memory_edits(kind,entry_id,is_removed) VALUES (?,?,1)",
            (kind, entry_id),
        )


@pytest.mark.parametrize("path", ["delegated", "automatic", "explicit"])
async def test_first_person_constraints_across_navigation(env: MemoryEnv, path: str) -> None:
    alice = env.people.meet("qq", "a")
    bob = env.people.meet("qq", "b")
    assert env.people.link_person_account(alice.id, "qq", "b")
    env.index.publish(
        [
            HistoricalMemory(
                MemorySource("test", "memory", "paragraphs", (1,)),
                "喜欢滑雪",
                person_key=f"aureus:{bob.id}",
            )
        ]
    )
    heart = env.build()
    target = replace(
        perception(KEY, "now", "你记得我喜欢什么吗？"),
        sender_id="a",
        trust=TrustLevel.VERIFIED_CONTACT,
    )
    record = env.timeline.append("message", target.content, ActorType.PERSON)
    job = await heart._conversation_job(target, [record], alice.id, viewer_is_user=False)
    service = heart._conversation.recall
    [plain] = env.index.search(("喜欢",), (), 1)
    personal = await service._retrieve(job, ("喜欢",), 1)
    assert personal and personal[0].first_person is not None
    assert replace(personal[0], first_person=None) == plain
    recall = _RoundRecall()
    queries = None
    if path == "delegated":
        for hits in ([plain], personal, personal):
            child, evidence = _RoundRecall().delegate(job)
            child.track(hits)
            recall.include(evidence)
        assert len(recall.retained) == 2
    elif path == "automatic":
        recall.track(personal)
    else:
        queries = ((("喜欢",), personal),)
    plan = _carry_recall(
        Plan(False, "", None, "", continuation=PlannerContinuation()), None, job, queries, recall
    )
    assert plan and plan.continuation
    await service.require_continuation(plan.continuation)
    adopted = _RoundRecall().for_adoption(replace(job, planner_continuation=plan.continuation))
    assert env.people.unlink_person_account(alice.id, "qq", "b")
    assert await service._verified_memory(job.summary_scope, [plain]) == [plain]
    with pytest.raises(_SummaryRecallChangedError):
        await service.require_continuation(plan.continuation)
    with pytest.raises(_SummaryRecallChangedError):
        await service.require_continuation(None, adopted)


@pytest.mark.parametrize("change", ["none", "profile", "identity", "planner"])
async def test_mixed_group_rechecks_selected_reply_and_planner(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    alice = env.people.meet("qq", "alice")
    linked = env.people.meet("wechat", "linked")
    assert env.people.link_person_account(alice.id, "wechat", "linked")
    env.index.publish(
        [
            HistoricalMemory(
                MemorySource("test", "memory", "paragraphs", (1,)),
                "喜欢滑雪",
                person_key=f"aureus:{linked.id}",
            )
        ]
    )

    def publish(key: str) -> None:
        env.people.publish_history(
            [
                HistoricalRecord(
                    instance="profile",
                    kind=HistoricalKind.PROFILE,
                    source_key=key,
                    subject_key="alice",
                    account=("qq", "alice"),
                    impression=key,
                )
            ]
        )

    publish("仅回复可见")
    note = env.timeline.append("diary_written", "远航计划原件", ActorType.ME)
    env.index_more()
    rig = env.build(
        MemoryConfig(heuristic_profile_max_results=0, knowledge_vector_enabled=False),
        HeartbeatConfig(message_debounce_mode="off", split_reply_enabled=False),
    )
    rig.attach_channel("qq", env.sent.append)

    async def call(request: OrganRequest) -> OrganResponse:
        env.organs.requests.append(request)
        if request.context["task"] == "plan":
            selected = next(r.id for r in env.records("message") if "我喜欢" in r.content)
            return plan_response(
                request, {"reply": True, "intent": "回答", "target_record_id": selected}
            )
        return OrganResponse(request.organ_id, "收到。")

    monkeypatch.setattr(env.organs, "call", call)
    for sender, text in (("alice", "你记得我喜欢什么吗？"), ("other", "还记得远航计划吗？")):
        assert rig.submit(
            Perception(
                "qq",
                sender,
                text,
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "room", sender),
                mentioned=True,
            )
        )
    await rig.beat()
    await rig.wait_for_thought()
    planner, replyer = env.organs.requests
    assert note.content in dialogue_text(planner)
    assert "仅回复可见" not in dialogue_text(planner)
    assert "仅回复可见" in dialogue_text(replyer) and "喜欢滑雪" in dialogue_text(replyer)
    assert not env.sent
    if change == "profile":
        publish("更新画像")
    elif change == "identity":
        assert env.people.unlink_person_account(alice.id, "wechat", "linked")
    elif change == "planner":
        _suppress(env, "live", note.id)
    await rig.beat()
    assert bool(env.sent) is (change == "none")
    assert bool(env.records(EVENT_PLANNING_INTERRUPTED)) is (change != "none")


@pytest.mark.parametrize("stage", ["plan", "reply", "adopt", "other"])
@pytest.mark.parametrize("route", ["graph", "legacy", "vector"])
async def test_derived_hit_revision(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, route: str, stage: str
) -> None:
    _enable_vectors(env, monkeypatch)
    env.organs.keywords = ["Salt"]
    if route == "graph":
        _graph(env)
        expected = "Grounded passage"

        def invalidate() -> None:
            assert env.index.update_resource("history", 4, "Revised passage", None)
    else:
        msg = env.timeline.append(
            "message", "合成原件", ActorType.USER, visibility=VisibilityScope.USER_ONLY
        )
        expected = "Salt preference" if route == "legacy" else "Ocean preference"
        env.seed_legacy_fact(msg, "preference", expected)

        def invalidate() -> None:
            _suppress(env, "live", msg.id)

    answer = env.organs.call

    async def call(request: OrganRequest) -> OrganResponse:
        if request.organ_id == "text_embedding":
            return OrganResponse(
                request.organ_id, "", metadata={"embedding_space": "fake"}, embeddings=((1.0, 0.0),)
            )
        if request.context.get("task") == stage and (stage != "plan" or request.tool_history):
            assert expected in dialogue_text(request) or expected in _history(request)
            invalidate()
        return await answer(request)

    monkeypatch.setattr(env.organs, "call", call)
    rig = env.build()
    if route == "vector":
        [candidate] = env.index.knowledge_missing("fake")
        await env.index.publish_knowledge_vectors("fake", [candidate], [(1.0, 0.0)])
        rig.update_available_organs(
            frozenset({"planner", "replyer", "text_embedding"}), text_spaces=((0, "fake"),)
        )
    await _finish_draft(rig, "Salt")
    assert any(expected in _history(req) for req in env.organs.requests)
    if stage in {"plan", "reply"}:
        assert "来源已变化" in rig._conversation.recall.status.phase
        assert any(req.organ_id == "replyer" for req in env.organs.requests) == (stage == "reply")
    if stage == "adopt":
        invalidate()
    elif stage == "other":
        _suppress(env, "live", 99999)
    await rig.beat()
    assert len(env.sent) == int(stage == "other")
    if stage == "adopt":
        assert env.records(EVENT_PLANNING_INTERRUPTED)


@pytest.mark.parametrize("change", ["expire", "edge", "endpoint", "link", "paragraph"])
async def test_graph_evidence_closure(env: MemoryEnv, change: str) -> None:
    _graph(env)
    hits = env.index.search_graph_recall(["Salt"], 2)
    assert len(hits) == 1 and "Grounded passage" in hits[0].text
    assert env.index.recheck_resource_hits(hits) == hits
    if change == "expire":
        env.clock.advance(timedelta(days=1))
    else:
        _suppress(env, "history", {"edge": 3, "endpoint": 2, "link": 5, "paragraph": 4}[change])
    assert env.index.recheck_resource_hits(hits) == []


async def _finish_draft(rig: Heartbeat, term: str) -> Perception:
    incoming = Perception(
        "terminal",
        "local",
        f"还记得{term}吗？",
        VisibilityScope.USER_ONLY,
        TrustLevel.VERIFIED_USER,
    )
    assert rig.submit(incoming)
    await rig.beat()
    await rig.wait_for_thought()
    assert rig._thought is not None and rig._thought.task.done()
    return incoming


@pytest.mark.parametrize("natural", [True, False])
@pytest.mark.parametrize("kind", ["live", "history"])
@pytest.mark.parametrize("change", ["none", "other", "remove", "edit"])
async def test_selected_memory_after_generation_before_adoption(
    env: MemoryEnv,
    monkeypatch: pytest.MonkeyPatch,
    natural: bool,
    kind: MemoryKind,
    change: str,
) -> None:
    local = env.timeline.append("diary_written", "Cobalt diary", ActorType.ME)
    item = HistoricalMemory(MemorySource("fixture", "memory", "episodes", (1,)), "Amber note")
    env.index.publish([item])
    env.index_more()
    term, target = ("Cobalt", local.content) if kind == "live" else ("Amber", item.text)
    env.organs.keywords = None if natural else [term]
    rig = env.build(
        MemoryConfig(heuristic_recall_enabled=natural),
        inbox_store=InboxStore(env.database, env.clock),
    )
    inbox = rig._platform_inbox
    assert inbox is not None
    apply = AsyncMock(wraps=inbox.apply_plan)
    monkeypatch.setattr(inbox, "apply_plan", apply)
    await _finish_draft(rig, term)
    assert not env.sent and not apply.await_count
    assert target in dialogue_text(env.organs.requests[-1])
    calls = len(env.organs.requests)
    if change == "other":
        other: MemoryKind = "live" if kind == "history" else "history"
        assert env.index.set_resources_removed([(other, 1)], True)
    elif change == "remove":
        assert env.index.set_resources_removed([(kind, 1)], True)
        assert not env.index.search([term], (), 1)
    elif change == "edit":
        assert env.index.update_resource(kind, 1, target + " revised", None)
        assert env.index.search([term], (), 1)[0].text == target + " revised"
    await rig.beat()
    assert len(env.organs.requests) == calls
    assert not rig.is_thinking
    if change in {"none", "other"}:
        assert len(env.sent) == apply.await_count == 1
        assert len(env.records(EVENT_REPLY_REFERENCE)) == 1
        assert not env.records(EVENT_PLANNING_INTERRUPTED)
        return
    assert not env.sent and not apply.await_count
    assert not env.records(EVENT_REPLY_REFERENCE) and not env.records("reply_delivered")
    [interrupted] = env.records(EVENT_PLANNING_INTERRUPTED)
    assert "来源已变化" in interrupted.content
    assert rig._navigation.current is None
    env.organs.keywords = None
    await env.exchange(rig, content="你好")
    assert len(env.sent) == apply.await_count == 1


async def test_plain_draft_needs_no_recall_reads(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    env.organs.keywords = None
    rig = env.build()
    await _finish_draft(rig, "nothing")
    recall = rig._conversation.recall
    check = AsyncMock(wraps=recall.require_continuation)
    monkeypatch.setattr(recall, "require_continuation", check)
    await rig.beat()
    check.assert_not_awaited()
    assert len(env.sent) == 1


async def test_source_read_error_releases_draft_and_keeps_original_error(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    env.timeline.append("diary_written", "Cobalt note", ActorType.ME)
    env.index_more()
    env.organs.keywords = ["Cobalt"]
    rig = env.build()
    await _finish_draft(rig, "Cobalt")
    failure = sqlite3.OperationalError("synthetic read error")

    def fail(hits: Sequence[MemoryHit]) -> list[MemoryHit]:
        raise failure

    monkeypatch.setattr(env.index, "recheck_resource_hits", fail)
    with pytest.raises(sqlite3.OperationalError) as caught:
        await rig._collect_finished_thought()
    assert caught.value is failure
    assert not rig.is_thinking and rig._navigation.current is None
    await rig._flush_deferred_records()
    [interruption] = env.records(EVENT_PLANNING_INTERRUPTED)
    assert "核验失败" in interruption.content
    assert not env.sent
    env.organs.keywords = None
    await env.exchange(rig, content="新一轮")
    assert len(env.sent) == 1


@pytest.mark.parametrize("expression", [False, True])
@pytest.mark.parametrize("withdraw", [False, True])
async def test_learned_language_stays_current_until_adoption(
    env: MemoryEnv, expression: bool, withdraw: bool
) -> None:
    replay = LearningReplay(env.database)
    try:
        if expression:
            _extract(replay, 1)
        else:
            await replay.learn(4)
        env.organs.keywords = None
        rig = env.build()
        _enable(rig, replay)
        await _finish_draft(rig, "congratulations" if expression else "GG")
        assert ("GG" if expression else replay.meaning) in dialogue_text(env.organs.requests[-1])
        if withdraw:
            replay.inbox.mark_recalled(GROUP, "1")
        await rig.beat()
        assert len(env.sent) == int(not withdraw)
        assert len(env.records(EVENT_PLANNING_INTERRUPTED)) == int(withdraw)
    finally:
        replay.timeline.close()


async def test_language_read_failure_preserves_cause_and_releases_draft(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    replay = LearningReplay(env.database)
    try:
        await replay.learn(4)
        env.organs.keywords = None
        rig = env.build()
        _enable(rig, replay)
        await _finish_draft(rig, "GG")
        failure = sqlite3.OperationalError("synthetic language read error")

        def fail(entries: object) -> bool:
            raise failure

        monkeypatch.setattr(replay.store, "jargon_current", fail)
        with pytest.raises(_SummaryRecallChangedError) as caught:
            await rig._collect_finished_thought()
        assert caught.value.__cause__ is failure
        assert not env.sent and not rig.is_thinking
        await rig._flush_deferred_records()
        [interruption] = env.records(EVENT_PLANNING_INTERRUPTED)
        assert interruption.content == "习得语言来源核验失败，本轮未投递。"
    finally:
        replay.timeline.close()


@asynccontextmanager
async def _pause_adoption(rig: Heartbeat, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    started, release = asyncio.Event(), asyncio.Event()
    recall = rig._conversation.recall
    verify = recall._verified_memory
    expected = rig._thought
    assert expected is not None and expected.task.done()

    async def hold(scope: tuple[str, str] | None, hits: Sequence[MemoryHit]) -> Sequence[MemoryHit]:
        result = await verify(scope, hits)
        if not started.is_set():
            started.set()
            await release.wait()
        return result

    monkeypatch.setattr(recall, "_verified_memory", hold)
    task = asyncio.create_task(rig._collect_finished_thought())
    try:
        await asyncio.wait_for(started.wait(), timeout=3)
        assert rig._thought is expected
        yield
    finally:
        release.set()
        await task
        await rig._flush_deferred_records()


@pytest.mark.parametrize("change", ["clear", "handoff_clear", "other_clear", "maintenance"])
async def test_adoption_keeps_slot_owned_during_recheck(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    env.timeline.append("diary_written", "Cobalt note", ActorType.ME)
    env.index_more()
    env.organs.keywords = ["Cobalt"]
    rig = env.build()
    incoming = await _finish_draft(rig, "Cobalt")
    expected = rig._thought
    assert expected is not None and expected.round_trace is not None
    pending = _PendingJudgment(None, (), None, expected.round_trace, None, None)
    rig._register_judgment(pending)
    async with _pause_adoption(rig, monkeypatch):
        if change == "maintenance":
            rig.set_maintenance_paused(True)
        else:
            if change in {"handoff_clear", "other_clear"}:
                await clear_working_memory(
                    rig, replace(incoming, channel="web"), before_id=None, hard=False
                )
                assert rig._thought is not None and rig._thought.preserve_inbox_batch
            if change != "other_clear":
                await clear_working_memory(rig, incoming, before_id=None, hard=True)
    assert pending.invalidated and not rig.is_thinking
    assert not env.sent and not env.records(EVENT_REPLY_REFERENCE)
    [interruption] = env.records(EVENT_PLANNING_INTERRUPTED)
    if change == "maintenance":
        assert rig._maintenance_task is expected.task
        assert "维护" in interruption.content
        rig.set_maintenance_paused(False)
    else:
        assert "工作记忆已清除" in interruption.content
    if change in {"maintenance", "other_clear"}:
        assert len(rig._unanswered) == 1
        await rig.beat()
        await rig.wait_for_thought()
        await rig.beat()
        assert len(env.sent) == 1
    else:
        assert not rig._unanswered
        await env.exchange(rig, content="新一轮")
        assert len(env.sent) == 1


async def test_recheck_does_not_claim_same_named_successor_after_maintenance(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    env.timeline.append("diary_written", "Cobalt note", ActorType.ME)
    env.index_more()
    env.organs.keywords = ["Cobalt"]
    rig = env.build()
    await _finish_draft(rig, "Cobalt")
    original = rig._thought
    assert original is not None and original.round_trace is not None

    async def pending_selection() -> None:
        await asyncio.Event().wait()

    selector = asyncio.create_task(pending_selection())
    original.round_trace.sticker_selection = selector
    try:
        async with _pause_adoption(rig, monkeypatch):
            rig.set_maintenance_paused(True)
            assert rig._maintenance_task is original.task
            assert selector.cancelling() == 1 and original.round_trace.sticker_selection is None
            rig.set_maintenance_paused(False)
            env.organs.keywords = None
            await rig.beat()
            await asyncio.wait_for(rig.wait_for_thought(), timeout=3)
            successor = rig._thought
            assert successor is not None and successor.task.done()
            assert successor.task is not original.task
            assert successor.task.get_name() == original.task.get_name()
        assert rig._thought is successor and rig._maintenance_task is None
        assert selector.cancelling() == 1
        assert not env.sent and not env.records(EVENT_REPLY_REFERENCE)
        assert len(env.records(EVENT_PLANNING_INTERRUPTED)) == 1
        await rig.beat()
        assert len(env.sent) == 1 and len(env.records(EVENT_REPLY_REFERENCE)) == 1
    finally:
        if not selector.cancelling():
            selector.cancel()
        await asyncio.gather(selector, return_exceptions=True)


async def test_inbox_permission_revoked_during_recheck(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    env.timeline.append("diary_written", "Cobalt note", ActorType.ME)
    env.index_more()
    env.organs.keywords = ["Cobalt"]
    store = InboxStore(env.database, env.clock)
    rig = env.build(heartbeat=HeartbeatConfig(message_debounce_mode="off"), inbox_store=store)
    rig.attach_channel("qq", env.sent.append)
    rig.set_inbox_route_filter(lambda key: key.recipient_id == "room")
    incoming = store.add(
        Perception(
            "qq",
            "alice",
            "还记得Cobalt吗？",
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("bot", "group", "room", "incoming"),
            mentioned=True,
        )
    )
    assert incoming is not None
    rig.on_inbox_message(incoming)
    await rig.beat()
    await rig.wait_for_thought()
    inbox = rig._platform_inbox
    assert inbox is not None
    apply = AsyncMock(wraps=inbox.apply_plan)
    monkeypatch.setattr(inbox, "apply_plan", apply)
    async with _pause_adoption(rig, monkeypatch):
        rig.set_inbox_route_filter(lambda key: False)
    apply.assert_not_awaited()
    assert not env.sent and not rig.is_thinking
    assert not env.records(EVENT_REPLY_REFERENCE)
    assert len(env.records(EVENT_PLANNING_INTERRUPTED)) == 1


@pytest.mark.parametrize("withdraw", [False, True])
async def test_callback_draft_rechecks_inherited_result(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, withdraw: bool
) -> None:
    local = env.timeline.append("diary_written", "Salt observation", ActorType.ME)
    env.index_more()
    rig = env.build(heartbeat=HeartbeatConfig(planner_subagent_async_enabled=True), subagent=True)
    release = asyncio.Event()
    actions = iter(
        [
            ToolCall("subagent", "delegate", {"task": "Look up Salt"}),
            _STOP,
            ToolCall("reply", "report", {"monologue": "回答"}),
        ]
    )

    async def call(request: OrganRequest) -> OrganResponse:
        if request.context["task"] == "subagent":
            if not request.tool_history:
                return OrganResponse(request.organ_id, "", tool_calls=(_QUERY,))
            assert local.content in _history(request)
            await release.wait()
            return OrganResponse(request.organ_id, "Synthetic conclusion")
        env.organs.requests.append(request)
        if request.context["task"] == "reply":
            return OrganResponse(request.organ_id, "完成。")
        return OrganResponse(request.organ_id, "", tool_calls=(next(actions),))

    monkeypatch.setattr(env.organs, "call", call)
    await env.exchange(rig)
    manager = rig._subagent_manager
    assert manager is not None
    [pending] = manager._tasks.values()
    release.set()
    await asyncio.wait_for(pending, timeout=3)
    await rig.beat()
    await rig.wait_for_thought()
    assert "Synthetic conclusion" in dialogue_text(env.organs.requests[-2])
    assert not env.sent
    if withdraw:
        assert env.index.set_resources_removed([("live", local.id)], True)
    await rig.beat()
    assert not rig.is_thinking and not rig._subagent_callbacks
    assert len(env.sent) == int(not withdraw)


@pytest.mark.parametrize("graph", [False, True])
@pytest.mark.parametrize("withdraw", [False, True])
async def test_entered_draft_rechecks_results_shown_in_previous_window(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, withdraw: bool, graph: bool
) -> None:
    if graph:
        _graph(env)
        target = "Grounded passage"
        key = 3
    else:
        local = env.timeline.append("diary_written", "Salt observation", ActorType.ME)
        env.index_more()
        target = local.content
        key = local.id
    rig = env.build(heartbeat=HeartbeatConfig(planner_max_rounds=8))
    rig._initiative.config = InitiativeConfig(enabled=True)
    rig.attach_channel("web", env.sent.append)
    actions = iter(
        [
            ToolCall("enter_conversation", "first", _ENTER),
            _QUERY,
            _LEAVE,
            ToolCall("enter_conversation", "second", _ENTER),
            ToolCall("reply", "report", {"monologue": "回答"}),
        ]
    )

    async def call(request: OrganRequest) -> OrganResponse:
        env.organs.requests.append(request)
        if request.context["task"] == "reply":
            return OrganResponse(request.organ_id, "完成。")
        return OrganResponse(request.organ_id, "", tool_calls=(next(actions),))

    monkeypatch.setattr(env.organs, "call", call)
    rig._navigation.open_lobby("Synthetic navigation")
    for _ in range(4):
        await rig.beat()
        await rig.wait_for_thought()
    assert target in _history(env.organs.requests[-2])
    assert not env.sent
    if withdraw:
        _suppress(env, "history" if graph else "live", key)
    await rig.beat()
    assert len(env.sent) == int(not withdraw)
    if withdraw:
        assert rig._navigation.current is None


@pytest.mark.parametrize("delegated", [False, True])
@pytest.mark.parametrize("hide_selected", [False, True])
async def test_draft_uses_only_selected_history_rows_before_adoption(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, delegated: bool, hide_selected: bool
) -> None:
    store = InboxStore(env.database, env.clock)
    rig = env.build(
        heartbeat=HeartbeatConfig(
            message_debounce_mode="off",
            viewport_page_size=10,
            planner_subagent_async_enabled=True,
        ),
        subagent=delegated,
        inbox_store=store,
    )
    rig.attach_channel("qq", env.sent.append)
    rig.set_inbox_route_filter(lambda key: key == KEY)
    selected = store.add(perception(KEY, "source", "Cobalt original"))
    unrelated = store.add(perception(KEY, "other", "unrelated row"))
    assert selected is not None and unrelated is not None
    store.mark_read([selected.id, unrelated.id])
    # Both comparison rows must stay off the parent's visible page (CL06).
    for i in range(10):
        recent = store.add(perception(KEY, f"filler-{i}", f"latest {i}"))
        assert recent is not None
        store.mark_read([recent.id])
    incoming = store.add(
        replace(
            perception(KEY, "now", "查阅之前的消息"),
            trust=TrustLevel.VERIFIED_CONTACT,
            mentioned=True,
        )
    )
    assert incoming is not None
    read = ToolCall("read_platform_history", "read", {"keyword": "Cobalt"})
    actions = iter(
        [
            *(
                [ToolCall("subagent", "delegate", {"task": "inspect the earlier exchange"}), _STOP]
                if delegated
                else [read]
            ),
            ToolCall("reply", "report", {"monologue": "回答"}),
        ]
    )
    release = asyncio.Event()

    async def call(request: OrganRequest) -> OrganResponse:
        if request.context["task"] == "subagent":
            if not request.tool_history:
                return OrganResponse(request.organ_id, "", tool_calls=(read,))
            assert "Cobalt original" in _history(request)
            await release.wait()
            return OrganResponse(request.organ_id, "Synthetic conclusion")
        env.organs.requests.append(request)
        if request.context["task"] == "reply":
            return OrganResponse(request.organ_id, "完成。")
        return OrganResponse(request.organ_id, "", tool_calls=(next(actions),))

    monkeypatch.setattr(env.organs, "call", call)
    rig.on_inbox_message(incoming)
    await rig.beat()
    await rig.wait_for_thought()
    assert "unrelated row" not in dialogue_text(env.organs.requests[0])
    assert "Cobalt original" not in dialogue_text(env.organs.requests[0])
    if delegated:
        await rig.beat()
        manager = rig._subagent_manager
        assert manager is not None
        [pending] = manager._tasks.values()
        release.set()
        await asyncio.wait_for(pending, timeout=3)
        await rig.beat()
        await rig.wait_for_thought()
        assert "Synthetic conclusion" in dialogue_text(env.organs.requests[-2])
    else:
        assert "Cobalt original" in _history(env.organs.requests[-2])
    assert rig._thought is not None and rig._thought.task.done() and not env.sent
    # Exercise the committed archive independently of the clear command's slot cancellation.
    row = selected if hide_selected else unrelated
    revision = store.global_history_revision()
    assert await _clear(env.timeline, row.perception, 1, row.id + 1) == {row.id}
    assert store.global_history_revision() == revision
    assert rig._thought.inbox_discard_reason is None
    await rig.beat()
    assert len(env.sent) == int(not hide_selected)
