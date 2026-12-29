"""D401 recall budgets and profile freshness through the heartbeat."""

import re
from collections.abc import Sequence
from contextlib import closing
from dataclasses import replace
from datetime import timedelta

import pytest
from alembic import command

from aureus.common import HeartbeatConfig, MemoryConfig
from aureus.common.sqlite import open_connection
from aureus.core.migrations import _alembic_config
from aureus.heartbeat import Perception, TrustLevel
from aureus.heartbeat.conversation_round import _ReplyJob
from aureus.heartbeat.heuristic_recall import HeuristicRecallResult
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.perception import MessageRoute
from aureus.memory import HistoricalMemory, MemoryHit, MemorySource
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.people import HistoricalKind, HistoricalRecord
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.prompt_assertions import dialogue_text


def _enable_vectors(env: MemoryEnv, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUREUS_DB_PATH", str(env.database))
    migration = _alembic_config()
    command.stamp(migration, "0003_expression_runtime_versions")
    command.upgrade(migration, "0004_hybrid_memory")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("activities", "query", "retain"),
    [(1, False, None), (9, False, None), (15, False, None), (15, True, None), (15, True, 15)],
)
async def test_busy_turn_preserves_natural_recall(
    env: MemoryEnv,
    monkeypatch: pytest.MonkeyPatch,
    activities: int,
    query: bool,
    retain: int | None,
) -> None:
    _enable_vectors(env, monkeypatch)
    paragraph = MemorySource("fixture", "memory", "paragraphs", (1,))
    fact = MemorySource("fixture", "memory", "fact_claims", (2,))
    passage, fact_text = "木卫二的冰层探测计划", "木卫二的轨道数据"
    env.index.publish([HistoricalMemory(paragraph, passage), HistoricalMemory(fact, fact_text)])
    if not query:
        env.organs.keywords = None
    heartbeat = HeartbeatConfig(focus_activity_retain=retain) if retain is not None else None
    rig = env.build(MemoryConfig(heuristic_max_results=2), heartbeat=heartbeat)
    store = rig.focus_memory_store
    assert store is not None
    markers = [f"activity-{index}" for index in range(activities)]
    for marker in markers:
        store.add_activity("tool_v1", marker, scope_label=None, now=env.clock.now())
    assert [row["summary"] for row in store.activities(limit=activities)] == markers
    assert [row["summary"] for row in store.activities()] == markers[-10:]
    await env.exchange(rig)
    first, *continued, reply = env.organs.requests
    for request in env.organs.requests:
        assert re.findall(r"activity-\d+", dialogue_text(request)) == markers[-(retain or 10) :]
    assert passage in dialogue_text(first) and fact_text in dialogue_text(first)
    assert passage in dialogue_text(reply)
    assert (fact_text in dialogue_text(reply)) is query
    assert len(continued) == int(query)
    status = rig._conversation.recall.describe_recall()
    if query:
        assert "自动召回候选 2 条，已送入规划器 0 条" in status
        assert "另有 2 条与已显示内容重复" in status and "空间不足" not in status
        result = continued[0].tool_history[0].results[0].content
        for body in (passage, fact_text):
            assert dialogue_text(first).count(body) == 1
            assert body not in dialogue_text(continued[0]) and result.count(body) == 1
    else:
        assert "自动召回候选 2 条，已送入规划器 2 条" in status
        assert "事实 1 条" in status
    assert ("主动查询 1 次，候选 2 条，可见 2 条" in status) is query
    assert "木卫二" not in status and paragraph.encode() not in status
    with closing(open_connection(env.database)) as conn:
        assert dict(conn.execute("SELECT item_key, reinforce_count FROM memory_reinforcement")) == {
            paragraph.encode(): 1,
            fact.encode(): 1,
        }


@pytest.mark.asyncio
@pytest.mark.parametrize("unkeyed", [False, True])
@pytest.mark.parametrize("fact_first", [False, True])
async def test_live_facts_compete_with_memories_for_the_last_slot(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, unkeyed: bool, fact_first: bool
) -> None:
    env.organs.keywords = None
    rig = env.build(MemoryConfig(heuristic_max_results=1))
    fact, memory = "木卫二兴趣记录", "木卫二日记记录"
    events = [("diary_written", memory), ("interest_changed", fact)]
    for kind, text in events if fact_first else reversed(events):
        env.timeline.append(kind, text, ActorType.ME)
        env.clock.advance(timedelta(days=1))
    env.index_more()
    if unkeyed:
        recall = rig._conversation.recall
        lookup = recall._heuristic_for_plan

        async def direct(
            job: _ReplyJob, records: Sequence[TimelineRecord]
        ) -> HeuristicRecallResult | None:
            return await lookup(replace(job, recall_key=None), records)

        monkeypatch.setattr(recall, "_heuristic_for_plan", direct)

    await env.exchange(rig)
    plan, reply = map(dialogue_text, env.organs.requests)
    assert (fact in plan) is fact_first
    assert (memory in plan) is not fact_first
    assert fact not in reply and (memory in reply) is not fact_first


@pytest.mark.asyncio
@pytest.mark.parametrize("budget", [100, 4000])
async def test_natural_recall_budget_charges_only_complete_entries(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, budget: int
) -> None:
    async def jargon(job: _ReplyJob, selected_keys: list[str] | None = None) -> str:
        return "合成黑话" * 300

    env.organs.keywords = None
    rig = env.build(MemoryConfig(max_recall_chars=budget, heuristic_max_results=10))
    monkeypatch.setattr(rig._conversation.recall, "_jargon_reference", jargon)
    texts = [f"木卫二{i}" + "甲" * 174 + f"尾{i}" for i in range(10)]
    env.index.publish(
        [
            HistoricalMemory(MemorySource("fixture", "memory", "paragraphs", (i,)), text)
            for i, text in enumerate(texts)
        ]
    )
    await env.exchange(rig)
    plan, reply = env.organs.requests
    status = rig._conversation.recall.describe_recall()
    assert "候选 10 条" in status and "空间不足" in status
    assert ("已送入规划器 0 条" if budget == 100 else "已送入规划器 3 条") in status
    assert "合成黑话" not in status and "甲" not in status
    for request in (plan, reply):
        prompt = dialogue_text(request)
        assert "合成黑话" in prompt
        shown = [text for text in texts if text in prompt]
        assert len(shown) == (0 if budget == 100 else 3)
        assert prompt.count("甲" * 174) == len(shown)


@pytest.mark.asyncio
@pytest.mark.parametrize(("budget", "failure"), [(142, False), (900, False), (900, True)])
async def test_brief_profile_shares_only_the_natural_recall_budget(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, budget: int, failure: bool
) -> None:
    def broken(*args: object, **kwargs: object) -> None:
        raise OSError("synthetic private detail")

    if failure:
        monkeypatch.setattr(env.index, "search", broken)
    env.people.meet("qq", "alice", "小青")
    profile = "人物简报中的小提琴手"
    env.people.publish_history(
        [
            HistoricalRecord(
                instance="sample",
                kind=HistoricalKind.PROFILE,
                source_key="alice",
                subject_key="alice",
                account=("qq", "alice"),
            ),
            HistoricalRecord(
                instance="sample",
                kind=HistoricalKind.PROFILE_SNAPSHOT,
                source_key="alice",
                subject_key="alice",
                summary=profile,
                occurred_at=env.clock.now().timestamp(),
            ),
        ]
    )
    text = "木卫二观测计划"
    env.index.publish(
        [HistoricalMemory(MemorySource("fixture", "memory", "paragraphs", (1,)), text)]
    )
    env.organs.keywords = None
    inbox = InboxStore(env.database, env.clock)
    rig = env.build(
        MemoryConfig(max_recall_chars=budget),
        HeartbeatConfig(message_debounce_mode="off"),
        inbox_store=inbox,
    )
    rig.attach_channel("qq", env.sent.append)
    rig.set_inbox_route_filter(lambda key: key.recipient_id == "room")
    store = rig.focus_memory_store
    assert store is not None
    for _ in range(15):
        store.add_activity("tool_v1", "reply", scope_label=None, now=env.clock.now())
    incoming = inbox.add(
        Perception(
            "qq",
            "alice",
            "还记得木卫二吗？",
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
    plan = dialogue_text(env.organs.requests[0])
    assert (text in plan) is not failure
    assert (profile in plan) is (budget == 900)
    status = rig._conversation.recall.describe_recall()
    assert ("简略画像 1 条" in status) is (budget == 900)
    assert ("空间不足" in status) is (budget == 142)
    assert ("部分查询失败" in status) is failure
    assert "synthetic" not in status
    assert "小青" not in status and "alice" not in status and profile not in status


async def _profile_hit(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, profiles: list[tuple[int, str, str]]
) -> MemoryHit:
    _enable_vectors(env, monkeypatch)

    def provider(ids: Sequence[int] | None) -> list[tuple[int, str, str]]:
        return [profile for profile in profiles if ids is None or profile[0] in ids]

    env.index._profile_summaries = provider
    batch = env.index.knowledge_missing("test")
    await env.index.publish_knowledge_vectors("test", batch, [(1.0,)] * len(batch))
    [hit] = env.index.search_knowledge_vectors("test", (1.0,), 1)
    return hit


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["none", "tail", "withdraw", "owner", "late"])
async def test_explicit_profile_verified_through_delivery(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    summary = "甲" * 180 + ("末" if change in ("none", "tail") else "")
    profiles = [(2, "朋友", summary)]
    hit = await _profile_hit(env, monkeypatch, profiles)
    assert hit.text == summary[:180]
    rig = env.build()
    rig.update_available_organs(
        frozenset({"planner", "replyer", "text_embedding"}), text_spaces=((0, "test"),)
    )
    answer = env.organs.call

    async def call(request: OrganRequest) -> OrganResponse:
        if request.organ_id == "text_embedding":
            return OrganResponse(
                "text_embedding", "", metadata={"embedding_space": "test"}, embeddings=((1.0,),)
            )
        response = await answer(request)
        if request.tool_history:
            if change == "withdraw":
                profiles.clear()
            elif change == "tail":
                profiles[:] = [(2, "朋友", summary[:180] + "变")]
            elif change == "owner":
                profiles[:] = [(3, "朋友", summary)]
        return response

    async def vision(job: _ReplyJob, request: OrganRequest) -> OrganRequest:
        if request.context.get("task") == "reply" and change == "late":
            profiles.clear()
        return request

    monkeypatch.setattr(env.organs, "call", call)
    monkeypatch.setattr(rig._conversation.context, "_with_vision", vision)
    await env.exchange(rig, content="请查一下资料")
    _, continued, *remaining = env.organs.requests
    preview = continued.tool_history[0].results[0].content
    assert hit.text in preview and "末" not in preview
    if change == "none":
        [reply] = remaining
        assert hit.text in dialogue_text(reply) and summary not in dialogue_text(reply)
        assert "主动查询 1 次，候选 1 条，可见 1 条" in rig._conversation.recall.describe_recall()
    else:
        assert not remaining
        assert not env.sent
        assert "来源已变化" in rig._conversation.recall.describe_recall()


@pytest.mark.asyncio
@pytest.mark.parametrize("revoke", ["before", "during"])
async def test_prefetched_profile_is_rechecked_before_reuse(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, revoke: str
) -> None:
    profiles = [(2, "朋友", "仅限有效画像")]
    hit = await _profile_hit(env, monkeypatch, profiles)
    env.organs.keywords = None
    rig = env.build(MemoryConfig())
    answer = env.organs.call

    async def prefetch(job: _ReplyJob, records: Sequence[TimelineRecord]) -> HeuristicRecallResult:
        if revoke == "before":
            profiles.clear()
        return HeuristicRecallResult(("朋友",), (hit,), (), (records[-1].id,), env.clock.now())

    async def call(request: OrganRequest) -> OrganResponse:
        if request.context.get("task") == "plan" and revoke == "during":
            profiles.clear()
        return await answer(request)

    monkeypatch.setattr(rig._conversation.recall, "_heuristic_for_plan", prefetch)
    monkeypatch.setattr(env.organs, "call", call)
    await env.exchange(rig)
    plan, *remaining = env.organs.requests
    assert (hit.text in dialogue_text(plan)) is (revoke == "during")
    assert all(hit.text not in dialogue_text(request) for request in remaining)


@pytest.mark.asyncio
@pytest.mark.parametrize("withdraw", [False, True])
async def test_mixed_sender_target_checks_automatic_profile(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, withdraw: bool
) -> None:
    alice = env.people.meet("qq", "alice", "小青")
    profiles = [(alice.id, alice.name, "合成目标画像")]
    hit = await _profile_hit(env, monkeypatch, profiles)
    store = InboxStore(env.database, env.clock)
    rig = env.build(
        MemoryConfig(heuristic_max_results=2, query_default_limit=8),
        HeartbeatConfig(message_debounce_mode="off"),
        inbox_store=store,
    )
    rig.attach_channel("qq", env.sent.append)
    rig.set_inbox_route_filter(lambda key: key.recipient_id == "room")
    for sender, content in (("alice", "还记得木卫二吗？"), ("bob", "在吗？")):
        message = store.add(
            Perception(
                "qq",
                sender,
                content,
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "room", sender),
                mentioned=True,
            )
        )
        assert message is not None
        rig.on_inbox_message(message)
    targets: list[tuple[int | None, int]] = []
    fact = MemoryHit(
        None, None, "", "仅规划器可见事实", MemorySource("demo", "memory", "fact_claims", (1,))
    )
    extra = MemoryHit(None, None, "", "超出自动配额")

    async def retrieve(job: _ReplyJob, words: tuple[str, ...], limit: int) -> list[MemoryHit]:
        targets.append((job.person_id, limit))
        if withdraw:
            profiles.clear()
        return [fact, hit, extra][:limit]

    async def call(request: OrganRequest) -> OrganResponse:
        env.organs.requests.append(request)
        if request.context.get("task") == "plan":
            first = request.context["in_reply_to_inbox_ids"][0]
            args = {"target_record_id": first, "monologue": "回应第一位"}
            return OrganResponse("planner", "", tool_calls=(ToolCall("reply", "target", args),))
        return OrganResponse(request.organ_id, "记得")

    monkeypatch.setattr(env.organs, "call", call)
    monkeypatch.setattr(rig._conversation.recall, "_retrieve", retrieve)
    await rig.beat()
    await rig.wait_for_thought()
    assert targets == [(alice.id, 2)]
    replies = [r for r in env.organs.requests if r.context.get("task") == "reply"]
    assert any(hit.text in dialogue_text(reply) for reply in replies) is not withdraw
    assert all(
        fact.text not in dialogue_text(reply) and extra.text not in dialogue_text(reply)
        for reply in replies
    )
