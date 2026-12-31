"""关键词召回从真实索引到回复提示词和留痕的离线流程（D80）。"""

import asyncio
import json
from collections.abc import AsyncIterator, Callable, Collection, Sequence
from contextlib import closing
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

import pytest
import pytest_asyncio
from alembic import command
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from aureus.agenda import FindingStore
from aureus.body import Body, EnergyTier
from aureus.body.energy import EnergyReading
from aureus.body.signals import StressReading
from aureus.common import BodyConfig, BudgetCalendar, HeartbeatConfig, ManualClock, MemoryConfig
from aureus.common.sqlite import open_connection
from aureus.core.migrations import _alembic_config
from aureus.heartbeat import Heartbeat, MessageKind, OutgoingMessage, Perception, TrustLevel
from aureus.heartbeat.context import build_initiative_plan_prompt
from aureus.heartbeat.conversation_round import _ReplyJob
from aureus.heartbeat.events import EVENT_RECALL_REPLY_DELIVERED, EVENT_TOOL_CALLED
from aureus.heartbeat.heuristic_recall import HeuristicRecallPayload, HeuristicRecallResult
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.perception import MessageRoute
from aureus.heartbeat.planning import parse_plan
from aureus.heartbeat.recall import MemoryTracker, format_recall, memory_entry
from aureus.identity import Identity
from aureus.memory import (
    HistoricalMemory,
    MemoryEntry,
    MemoryEvidence,
    MemoryHit,
    MemoryIndex,
    MemorySource,
)
from aureus.memory.summary_store import ScopeCheck
from aureus.organs import (
    CallPurpose,
    ModelPreference,
    OrganCallError,
    OrganRequest,
    OrganResponse,
    PromptStore,
    RerankResponse,
    RerankScore,
    ToolCall,
    assemble_messages,
)
from aureus.people import HistoricalKind, HistoricalRecord, PeopleDirectory
from aureus.safety import EmergencyStop, Ledger, PermissionChecker
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineQuery,
    TimelineRecord,
    VisibilityScope,
)
from aureus.web.recall_feedback_api import register_recall_feedback_routes
from aureus.web.resource_api import ResourceStores, register_resource_routes
from tests.heartbeat.test_judging_flow import NOW
from tests.memory.test_bundle_interop import TEXT as BUNDLE_TEXT
from tests.memory.test_bundle_interop import _make_bundle, _png
from tests.planner_fixtures import is_reply_review, plan_response
from tests.prompt_assertions import dialogue_text


class CountingIndex(MemoryIndex):
    def __init__(
        self,
        path: Path,
        timeline: TimelineDatabase,
        *,
        clock: ManualClock | None = None,
        config: MemoryConfig | None = None,
    ) -> None:
        super().__init__(path, timeline, clock, config=config)
        self.searches: list[tuple[tuple[str, ...], tuple[int, ...], int]] = []

    def search(
        self,
        keywords: Sequence[str],
        exclude_ids: Collection[int],
        limit: int,
        *,
        person_key: str | tuple[str, ...] | None = None,
        window_person_keys: Sequence[str] | None = None,
        since: datetime | None = None,
        before: datetime | None = None,
        include_user_extractions: bool = True,
        summary_scope: tuple[str, str] | ScopeCheck | None = None,
        fact_only: bool | None = None,
        apply_retention: bool = True,
        kind: Literal["lived", "episode"] | None = None,
    ) -> list[MemoryHit]:
        self.searches.append((tuple(keywords), tuple(exclude_ids), limit))
        return super().search(
            keywords,
            exclude_ids,
            limit,
            person_key=person_key,
            window_person_keys=window_person_keys,
            since=since,
            before=before,
            include_user_extractions=include_user_extractions,
            summary_scope=summary_scope,
            fact_only=fact_only,
            apply_retention=apply_retention,
            kind=kind,
        )


class RecallOrgans:
    def __init__(self) -> None:
        self.keywords: list[str] | int | None = ["木卫二"]
        self.limit: int | None = None
        self.requests: list[OrganRequest] = []

    async def call(self, request: OrganRequest) -> OrganResponse:
        self.requests.append(request)
        if request.context.get("task") != "plan":
            return OrganResponse(request.organ_id, "记得。")
        if is_reply_review(request):
            return plan_response(request, {"reply": False})
        if self.keywords is not None and not request.tool_history:
            arguments: dict[str, Any] = {"keywords": self.keywords}
            if self.limit is not None:
                arguments["limit"] = self.limit
            call = ToolCall("query_memory", "synthetic_query", arguments)
        else:
            call = ToolCall(
                "reply",
                "synthetic_reply",
                {"monologue": "我想聊聊以前的约定"},
            )
        return OrganResponse(request.organ_id, "", tool_calls=(call,))


class MemoryEnv:
    """临时真实存储加假器官；不经过任何真实模型。"""

    def __init__(self, path: Path) -> None:
        self.path, self.clock = path, ManualClock(NOW)
        self.calendar = BudgetCalendar(ZoneInfo("Asia/Shanghai"))
        db = path / "aureus.db"
        self.database = db
        self.timeline = TimelineDatabase(db, self.clock)
        self.people = PeopleDirectory(db, self.clock)
        self.findings = FindingStore(db, self.clock)
        self.index = CountingIndex(db, self.timeline, clock=self.clock)
        for store in (self.timeline, self.people, self.findings, self.index):
            store.open()
        self.people.ensure_user("阿明", [("terminal", "local")])
        self.organs = RecallOrgans()
        self.rigs: list[Heartbeat] = []
        self.sent: list[OutgoingMessage] = []

    def build(
        self,
        config: MemoryConfig | None = None,
        heartbeat: HeartbeatConfig | None = None,
        *,
        body: Body | None = None,
        subagent: bool = False,
        inbox_store: InboxStore | None = None,
        prompts: PromptStore | None = None,
    ) -> Heartbeat:
        stop = EmergencyStop(self.path / "halt.json", self.clock)
        rig = Heartbeat(
            clock=self.clock,
            timeline=self.timeline,
            organs=self.organs,
            body=body,
            identity=Identity.model_validate(
                {
                    "facts": {"name": "小测", "birthday": "2008-01-01"},
                    "user": {"name": "阿明"},
                    "persona": {"immutable": "温和。"},
                }
            ),
            config=(
                heartbeat or HeartbeatConfig(recent_message_limit=1, shutdown_grace_seconds=0)
            ).model_copy(update={"planner_subagent_enabled": subagent}),
            permissions=PermissionChecker(stop),
            emergency_stop=stop,
            timezone=self.calendar.timezone,
            calendar=self.calendar,
            people=self.people,
            findings=self.findings,
            memory=self.index,
            memory_config=config or MemoryConfig(heuristic_recall_enabled=False),
            inbox_store=inbox_store,
            prompts=prompts,
        )
        rig.attach_channel("terminal", self.sent.append)
        rig.wake_up()
        self.rigs.append(rig)
        return rig

    def index_more(self) -> None:
        self.index.index_more(
            5000, lambda r: memory_entry(r, people=self.people, findings=self.findings)
        )

    def records(self, kind: str) -> list[TimelineRecord]:
        return list(self.timeline.query(TimelineQuery(event_type=kind, limit=1000)))

    def seed_legacy_fact(self, original: TimelineRecord, kind: str, text: str) -> MemorySource:
        """模拟旧版已提取的稳定事实；现行整理不会从消息原件生成它。"""
        fingerprint = sha256(text.encode()).hexdigest()
        with closing(open_connection(self.database)) as connection, connection:
            connection.execute(
                "INSERT INTO memory_candidates VALUES (?, ?, ?, ?)",
                (fingerprint, kind, text, original.timestamp.timestamp()),
            )
            connection.execute(
                "INSERT INTO memory_candidate_evidence VALUES (?, ?)",
                (fingerprint, f"timeline:{original.id}"),
            )
        return MemorySource("aureus", "memory", "extracted_facts", (fingerprint,))

    async def exchange(
        self,
        rig: Heartbeat,
        *,
        content: str = "还记得木卫二吗？",
        trust: TrustLevel = TrustLevel.VERIFIED_USER,
        visibility: VisibilityScope = VisibilityScope.USER_ONLY,
    ) -> None:
        rig.submit(
            Perception(
                channel="terminal",
                sender_id="local" if trust is TrustLevel.VERIFIED_USER else "friend",
                content=content,
                trust=trust,
                visibility=visibility,
            )
        )
        await rig.beat()
        await rig.wait_for_thought()
        await rig.beat()


@pytest_asyncio.fixture
async def env(tmp_path: Path) -> AsyncIterator[MemoryEnv]:
    opened = MemoryEnv(tmp_path)
    yield opened
    for rig in opened.rigs:
        await rig.shut_down()
    for store in (opened.index, opened.findings, opened.people, opened.timeline):
        store.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled,extract", [(False, True), (True, False), (True, True)])
async def test_sleep_consolidation_keeps_messages_out_of_legacy_sorting(
    env: MemoryEnv, enabled: bool, extract: bool
) -> None:
    config = MemoryConfig(
        consolidation_enabled=enabled,
        consolidation_batch=2,
        consolidation_extract_enabled=extract,
        auto_correction_enabled=False,
    )
    ledger = Ledger(env.path / "aureus.db", env.clock, calendar=env.calendar)
    ledger.open()
    try:
        body = Body(
            BodyConfig(sleep_enabled=True, night_start_hour=23, night_end_hour=7),
            None,
            ledger,
            env.clock,
            env.calendar,
            timeline=env.timeline,
        )
        rig = env.build(config, body=body)
        rig.update_available_organs(frozenset({"summarizer"}))
        env.timeline.append(
            "message", "合成材料", ActorType.USER, visibility=VisibilityScope.USER_ONLY
        )
        await rig.beat()
        assert not rig.is_thinking
        env.clock.advance(timedelta(hours=3))
        await rig.beat()
        await rig.wait_for_thought()
        await rig.beat()
        assert env.index.consolidated_candidates(10) == [] and not env.organs.requests
        env.timeline.append(
            "message", "合成材料", ActorType.USER, visibility=VisibilityScope.USER_ONLY
        )
        env.clock.advance(timedelta(minutes=1))
        await rig.beat()
        await rig.wait_for_thought()
        assert env.index.consolidated_candidates(10) == [] and not env.organs.requests
    finally:
        ledger.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "trust, visibility",
    [
        (TrustLevel.VERIFIED_USER, VisibilityScope.USER_ONLY),
        (TrustLevel.VERIFIED_CONTACT, VisibilityScope.USER_ONLY),
        (TrustLevel.VERIFIED_CONTACT, VisibilityScope.GROUP),
    ],
)
async def test_recall_reaches_reply_prompt_and_metadata(
    env: MemoryEnv,
    trust: TrustLevel,
    visibility: VisibilityScope,
) -> None:
    old = env.timeline.append("diary_written", "约好一起看木卫二的照片", ActorType.ME)
    original = env.timeline.append("message", "聊天原句：木卫二照片别忘了", ActorType.USER)
    env.index_more()
    assert [hit.record_id for hit in env.index.search(["木卫二"], (), 10)] == [old.id]
    rig = env.build()
    await env.exchange(rig, trust=trust, visibility=visibility)
    planner, continued, replyer = env.organs.requests
    [query] = [tool for tool in planner.tools if tool.name == "query_memory"]
    assert query.parameters["required"] == ["monologue"]
    assert {"keywords", "kind", "local_date"} <= query.parameters["properties"].keys()
    assert continued.prompt == planner.prompt
    [exchange] = continued.tool_history
    assert exchange.calls == (
        ToolCall("query_memory", "synthetic_query", {"keywords": ["木卫二"]}),
    )
    assert exchange.results[0].call_id == exchange.calls[0].call_id
    assert "命中：1 条" in exchange.results[0].content
    assert original.content not in exchange.results[0].content
    text = dialogue_text(replyer)
    assert "【长期记忆检索结果·内部参考】" in text
    assert "2026-11-17 20:00 日记：约好一起看木卫二的照片" in text
    assert original.content not in planner.prompt and original.content not in text
    assert "查询：木卫二\n命中：1 条" in text
    reply = env.records("message")[-1]
    assert reply.metadata["recall_keywords"] == ["木卫二"]
    assert reply.metadata["recall_record_ids"] == [old.id]
    assert env.records("message")[-2].id in env.index.searches[-1][1]


@pytest.mark.asyncio
@pytest.mark.parametrize("changed", [False, True])
async def test_planner_revalidates_frozen_speaker_brief_after_query(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, changed: bool
) -> None:
    brief = "近期开始练习手风琴。"
    env.people.publish_history(
        [
            HistoricalRecord(
                instance="fixture",
                kind=HistoricalKind.PROFILE,
                source_key="owner",
                subject_key="owner",
                account=("terminal", "local"),
                impression=brief,
            )
        ]
    )
    env.organs.keywords = ["星图"]
    search = env.index.search

    def search_and_publish(words: Sequence[str], *args: Any, **kwargs: Any) -> list[MemoryHit]:
        hits = search(words, *args, **kwargs)
        if changed and tuple(words) == ("星图",):
            env.people.publish_history(
                [
                    HistoricalRecord(
                        instance="fixture",
                        kind=HistoricalKind.PROFILE_SNAPSHOT,
                        source_key="revision",
                        subject_key="owner",
                        summary="近来正在学小提琴。",
                        occurred_at=env.clock.now().timestamp(),
                    )
                ]
            )
        return hits

    monkeypatch.setattr(env.index, "search", search_and_publish)
    rig = env.build(MemoryConfig(heuristic_recall_enabled=True))
    await env.exchange(rig, content="早啊")
    first, *following = env.organs.requests
    assert first.organ_id == "planner" and not first.tool_history
    assert brief in first.prompt and "人物画像（简略）" in first.prompt
    assert any(words == ("星图",) for words, _, _ in env.index.searches)
    if changed:
        assert not following and not env.sent
        assert rig._conversation.recall.status.phase == "来源已变化，本轮已中止"
    else:
        continued, reply = following
        assert continued.organ_id == "planner" and reply.organ_id == "replyer"
        assert continued.tool_history[0].calls[0].name == "query_memory"
        assert assemble_messages(continued) == assemble_messages(first)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["explicit", "ready", "unfinished", "cancelled"])
async def test_platform_message_id_does_not_exclude_timeline_recall(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    memory = env.timeline.append("diary_written", "约好一起看木卫二的照片", ActorType.ME)
    env.index_more()
    store = InboxStore(env.database, env.clock)
    rig = env.build(
        MemoryConfig(heuristic_recall_enabled=mode != "explicit"),
        heartbeat=HeartbeatConfig(message_debounce_mode="off"),
        inbox_store=store,
    )
    if mode != "explicit":
        env.organs.keywords = None
    if mode == "ready":
        _wait_for_prefetch(rig, monkeypatch)
    cancelled = asyncio.Event()
    if mode in ("unfinished", "cancelled"):
        recall = rig._conversation.recall
        prefetch = recall.heuristic_prefetch
        original_load = recall._load_heuristic
        original_plan = recall._heuristic_for_plan
        started = asyncio.Event()

        async def delay(*args: Any, **kwargs: Any) -> HeuristicRecallPayload:
            if not started.is_set():
                started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelled.set()
            return await original_load(*args, **kwargs)

        async def plan(
            job: _ReplyJob, records: Sequence[TimelineRecord]
        ) -> HeuristicRecallResult | None:
            await asyncio.wait_for(started.wait(), timeout=3)
            assert job.recall_key is not None
            if mode == "cancelled":
                prefetch.cancel(job.recall_key)
            return await original_plan(job, records)

        monkeypatch.setattr(recall, "_load_heuristic", delay)
        monkeypatch.setattr(recall, "_heuristic_for_plan", plan)
    rig.attach_channel("qq", env.sent.append)
    rig.set_inbox_route_filter(lambda key: key.recipient_id == "room")
    incoming = store.add(
        Perception(
            "qq",
            "friend",
            "还记得木卫二吗？",
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("bot", "group", "room", "incoming"),
            mentioned=True,
        )
    )
    assert incoming is not None and incoming.id == memory.id
    rig.on_inbox_message(incoming)
    await rig.beat()
    await rig.wait_for_thought()
    planner, *continued, replyer = env.organs.requests
    if mode == "explicit":
        assert memory.content not in dialogue_text(planner)
        assert memory.content in continued[0].tool_history[0].results[0].content
    else:
        assert memory.content in dialogue_text(planner)
        assert len(env.index.searches) == 1
        assert memory.id not in env.index.searches[0][1]
    if mode in ("unfinished", "cancelled"):
        assert cancelled.is_set()
    assert memory.content in dialogue_text(replyer)


@pytest.mark.asyncio
@pytest.mark.parametrize("budget", [4000, 220])
async def test_multi_round_memory_recall_reaches_replyer_in_query_order(
    env: MemoryEnv, budget: int
) -> None:
    first = env.timeline.append("diary_written", "约好一起看木卫二的照片" + "甲" * 90, ActorType.ME)
    second = env.timeline.append("diary_written", "土卫六偏好橙色天空" + "乙" * 90, ActorType.ME)
    original = env.timeline.append(
        "message",
        "受权原句：木卫二的私人约定",
        ActorType.USER,
        visibility=VisibilityScope.USER_ONLY,
    )
    env.index_more()
    requests: list[OrganRequest] = []
    original_call = env.organs.call

    async def scripted_call(request: OrganRequest) -> OrganResponse:
        if request.context.get("task") != "plan":
            return await original_call(request)
        requests.append(request)
        round_number = len(request.tool_history)
        if round_number == 0:
            tool = ToolCall("query_memory", "query-europa", {"keywords": ["木卫二"]})
        elif round_number == 1:
            tool = ToolCall("query_memory", "query-titan", {"keywords": ["土卫六"]})
        else:
            tool = ToolCall(
                "reply",
                "reply-memories",
                {"monologue": "我想结合检索到的两件事。"},
            )
        return OrganResponse("planner", "", tool_calls=(tool,))

    env.organs.call = scripted_call
    await env.exchange(env.build(MemoryConfig(max_recall_chars=budget)))

    [replyer] = [
        request for request in env.organs.requests if request.context.get("task") == "reply"
    ]
    text = dialogue_text(replyer)
    assert [request.tool_history[-1].calls[0].name for request in requests[1:]] == [
        "query_memory",
        "query_memory",
    ]
    assert first.content in text
    assert (second.content in text) is (budget == 4000)
    assert ("土卫六偏好橙色天空" in text) is (budget == 4000)
    if budget == 4000:
        assert text.index(first.content) < text.index(second.content)
    assert original.content not in text
    assert requests[2].tool_history[0].results[0].call_id == "query-europa"
    assert requests[2].tool_history[1].results[0].call_id == "query-titan"
    reply_record = env.records("message")[-1]
    assert reply_record.metadata["recall_keywords"] == ["木卫二", "土卫六"]
    assert reply_record.metadata["recall_record_ids"] == (
        [first.id, second.id] if budget == 4000 else [first.id]
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("keywords", [None, 42])
async def test_missing_or_invalid_keywords_do_not_query(
    env: MemoryEnv, keywords: int | None
) -> None:
    env.organs.keywords = keywords
    await env.exchange(env.build())
    assert not env.index.searches
    assert len(env.organs.requests) == (2 if keywords is None else 3)
    if keywords is not None:
        assert "keywords" in env.organs.requests[1].tool_history[0].results[0].content
    assert env.sent
    assert "长期记忆检索结果" not in dialogue_text(env.organs.requests[-1])
    assert "recall_keywords" not in env.records("message")[-1].metadata
    assert "recall_record_ids" not in env.records("message")[-1].metadata


@pytest.mark.asyncio
async def test_existing_history_is_excluded_and_empty_result_is_explicit(env: MemoryEnv) -> None:
    old = env.timeline.append(
        "message",
        "已经在本次上下文中的木卫二",
        ActorType.USER,
        visibility=VisibilityScope.USER_ONLY,
    )
    env.index_more()
    rig = env.build(heartbeat=HeartbeatConfig(recent_message_limit=20))
    await env.exchange(rig)
    assert old.id in env.index.searches[-1][1]
    assert "已经在本次上下文中的木卫二" in env.organs.requests[0].prompt
    assert old.content not in env.organs.requests[1].tool_history[0].results[0].content
    assert "命中：0 条\n没有找到相关的记忆。" in dialogue_text(env.organs.requests[-1])
    assert env.records("message")[-1].metadata["recall_record_ids"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("explicit", [True, False])
async def test_imported_summary_reaches_planner_and_replyer(env: MemoryEnv, explicit: bool) -> None:
    source = MemorySource("fixture", "memory", "paragraphs", (1,))
    message_source = MemorySource("fixture", "main", "mai_messages", (1,))
    original_text = "迁入聊天原句：木卫二照片在哪里"
    env.index.publish(
        [
            HistoricalMemory(
                source, "我们约好看木卫二照片", "阿明", recorded_at=NOW - timedelta(days=31)
            ),
            HistoricalMemory(message_source, original_text, "阿明", recorded_at=NOW),
        ]
    )
    if not explicit:
        env.organs.keywords = None
    await env.exchange(env.build(MemoryConfig(heuristic_recall_enabled=True)))
    planner, *_, replyer = env.organs.requests
    assert "启发式记忆" in planner.prompt and "我们约好看木卫二照片" in planner.prompt
    text = dialogue_text(replyer)
    assert ("长期记忆检索结果" if explicit else "启发式记忆") in text
    assert "我们约好看木卫二照片" in text and "来源 paragraphs/" in text
    assert original_text not in planner.prompt and original_text not in text
    if explicit:
        assert original_text not in env.organs.requests[1].tool_history[0].results[0].content
    assert env.records("message")[-1].metadata["recall_source_keys"] == [source.encode()]
    assert len(env.index.searches) == (2 if explicit else 1)


def _assert_query_material(
    env: MemoryEnv, *, shown: Sequence[str] = (), absent: Sequence[str] = ()
) -> None:
    first, continued, reply = env.organs.requests[-3:]
    assert [r.context["task"] for r in (first, continued, reply)] == ["plan", "plan", "reply"]
    [exchange] = continued.tool_history
    assert exchange.calls[0].name == "query_memory"
    [result] = exchange.results
    # Automatic recall is off. A previous query must not prime the next request.
    for text in (*shown, *absent):
        assert text not in dialogue_text(first) and text not in dialogue_text(continued)
        assert (text in result.content) is (text in shown)
        assert (text in dialogue_text(reply)) is (text in shown)


@pytest.mark.asyncio
async def test_installed_bundle_knowledge_uses_local_derived_vectors(
    env: MemoryEnv,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D105 与 D294：只采用本机补建的知识向量，卸载后不再召回。"""
    embedding_inputs: list[tuple[str | bytes, ...]] = []
    answer = env.organs.call
    space = "synthetic-local-space"

    async def call(request: OrganRequest) -> OrganResponse:
        if request.organ_id != "text_embedding":
            return await answer(request)
        assert request.purpose is CallPurpose.OPTIONAL and request.embedding_space == space
        embedding_inputs.append(request.embedding_inputs)
        return OrganResponse(
            request.organ_id,
            "",
            metadata={"embedding_space": space},
            embeddings=tuple((1.0, 0.0) for _ in request.embedding_inputs),
        )

    env.organs.call = call
    env.organs.keywords = ["冰川"]
    local = env.timeline.append("diary_written", "去冰川边散步", ActorType.ME)
    env.index_more()
    installed = env.index.install_bundle(_make_bundle("rerank", _png()), "merge")
    [member] = [
        component
        for component in installed["components"]
        if component["name"] == "vectors/paragraphs.npz"
    ]
    assert member["status"] == "skip"
    with closing(open_connection(env.database)) as connection:
        assert not connection.execute(
            "SELECT 1 FROM sqlite_schema WHERE name LIKE '%vector%'"
        ).fetchall()
    monkeypatch.setenv("AUREUS_DB_PATH", str(env.database))
    config = _alembic_config()
    command.stamp(config, "0003_expression_runtime_versions")
    command.upgrade(config, "0004_hybrid_memory")

    rig = env.build()
    rig.update_available_organs(
        frozenset({"planner", "replyer", "text_embedding"}), text_spaces=((0, space),)
    )
    assert await rig._conversation.build_knowledge_batch() == (False, True)
    assert embedding_inputs == [(BUNDLE_TEXT,)]
    await env.exchange(rig, content="还记得冰川吗？")
    assert embedding_inputs[-1] == ("冰川",)
    text = dialogue_text(env.organs.requests[-1])
    assert text.index(BUNDLE_TEXT) < text.index("去冰川边散步")
    _assert_query_material(env, shown=(BUNDLE_TEXT, local.content))
    before = env.records("message")[-1].metadata
    [bundle_key] = before["recall_source_keys"]
    assert set(before["recall_feedback_refs"]) == {f"timeline:{local.id}", f"source:{bundle_key}"}

    assert env.index.set_bundle_installed(installed["installation_id"], False)
    await rig.wait_for_thought()
    prior_reply_count = sum(
        request.context.get("task") == "reply" for request in env.organs.requests
    )
    await env.exchange(rig, content="冰川还记得吗？")
    reply_requests = [
        request for request in env.organs.requests if request.context.get("task") == "reply"
    ]
    assert len(reply_requests) == prior_reply_count + 1
    text = dialogue_text(reply_requests[-1])
    assert "冰川还记得吗？" in text
    _assert_query_material(env, shown=(local.content,), absent=(BUNDLE_TEXT,))
    after = env.records("message")[-1].metadata
    assert after["recall_record_ids"] == [local.id]
    assert "recall_source_keys" not in after
    assert after["recall_feedback_refs"] == [f"timeline:{local.id}"]


@pytest.mark.asyncio
@pytest.mark.parametrize("explicit", [True, False])
async def test_reply_metadata_only_records_hits_that_fit_the_prompt(
    env: MemoryEnv, explicit: bool
) -> None:
    local = {}
    for number in range(3):
        marker = f"本地木卫二{number}号"
        local[marker] = env.timeline.append("diary_written", marker + "甲" * 170, ActorType.ME).id
    history = {
        f"历史木卫二{number}号": MemorySource("fixture", "memory", "paragraphs", (number,))
        for number in range(3)
    }
    env.index.publish(
        HistoricalMemory(source, marker + "乙" * 170, recorded_at=NOW + timedelta(days=1))
        for marker, source in history.items()
    )
    env.index_more()
    if not explicit:
        env.organs.keywords = None
    await env.exchange(
        env.build(
            MemoryConfig(query_default_limit=8, heuristic_recall_enabled=True, max_recall_chars=900)
        )
    )
    prompt = dialogue_text(env.organs.requests[-1])
    reply = env.records("message")[-1]
    metadata = reply.metadata
    shown_ids = [record_id for marker, record_id in local.items() if marker in prompt]
    shown_keys = [source.encode() for marker, source in history.items() if marker in prompt]
    assert 0 < len(shown_ids) + len(shown_keys) < len(local) + len(history)
    assert sorted(metadata["recall_record_ids"]) == sorted(shown_ids)
    assert sorted(metadata.get("recall_source_keys", [])) == sorted(shown_keys)
    shown = {f"timeline:{record_id}" for record_id in shown_ids} | {
        f"source:{source}" for source in shown_keys
    }
    all_refs = {f"timeline:{record_id}" for record_id in local.values()} | {
        f"source:{source.encode()}" for source in history.values()
    }
    [receipt] = env.records(EVENT_RECALL_REPLY_DELIVERED)
    assert receipt.metadata == {"reply_id": reply.id, "segment": 1}
    assert set(metadata["recall_feedback_refs"]) == shown

    async def operator() -> str:
        return "owner"

    app = FastAPI()
    register_recall_feedback_routes(
        app, env.timeline, operator, lambda _request: True, enabled=True
    )
    with TestClient(app) as client:
        path = f"/api/timeline/{reply.id}/recall-feedback"
        assert {item["key"] for item in client.get(path).json()} == {
            sha256(ref.encode()).hexdigest() for ref in shown
        }
        for ref in all_refs - shown:
            assert (
                client.patch(
                    path,
                    json={"evidence_key": sha256(ref.encode()).hexdigest(), "rating": "useful"},
                ).status_code
                == 404
            )


@pytest.mark.asyncio
async def test_batch_removal_suppresses_real_recall_without_changing_original_states(
    env: MemoryEnv,
) -> None:
    local = env.timeline.append("diary_written", "本地木卫二相片", ActorType.ME)
    source = MemorySource("fixture", "memory", "paragraphs", (1,))
    disabled = MemorySource("fixture", "memory", "paragraphs", (2,))
    expired = MemorySource("fixture", "memory", "fact_claims", (3,))
    env.index.publish(
        [
            HistoricalMemory(source, "迁入木卫二照片"),
            HistoricalMemory(disabled, "停用木卫二文字"),
            HistoricalMemory(expired, "过期木卫二说明", valid_to=NOW - timedelta(days=1)),
        ]
    )
    env.index_more()

    async def require_session(request: Request) -> str:
        if request.cookies.get("session") != "owner":
            raise HTTPException(401)
        return "owner"

    app = FastAPI()
    register_resource_routes(
        app,
        require_session,
        ResourceStores(memory=env.index),
        same_origin=lambda request: request.headers.get("origin") == "http://testserver",
    )
    rig = env.build()
    await env.exchange(rig)
    prompt = dialogue_text(env.organs.requests[-1])
    assert "本地木卫二相片" in prompt and "迁入木卫二照片" in prompt
    endpoint = "/api/resources/memory"
    headers = {"origin": "http://testserver"}
    with TestClient(app) as client:
        assert (
            client.patch(endpoint + "/batch", json={"removed": True, "targets": []}).status_code
            == 401
        )
        client.cookies.set("session", "owner")
        params = {"kind": "all", "q": "木卫二"}
        original = client.get(endpoint, params=params).json()
        entries = {
            item["text"]: {"kind": item["kind"], "entry_id": item["entry_id"]}
            for item in original["items"]
        }
        selected = ("本地木卫二相片", "迁入木卫二照片", "停用木卫二文字", "过期木卫二说明")
        targets = [entries[text] for text in selected]
        assert (
            entries["本地木卫二相片"]["entry_id"]
            == entries["迁入木卫二照片"]["entry_id"]
            == local.id
        )
        assert client.patch(
            endpoint, json={**entries["停用木卫二文字"], "is_enabled": False}
        ).is_success
        body = {"removed": True, "targets": targets}
        assert client.patch(endpoint + "/batch", json=body).status_code == 403
        invalid = {**body, "targets": [*targets, {"kind": "history", "entry_id": 9999}]}
        assert client.patch(endpoint + "/batch", json=invalid, headers=headers).status_code == 409
        assert client.get(endpoint, params=params).json()["total"] == original["total"]
        assert client.patch(endpoint + "/batch", json=body, headers=headers).json() == {
            "changed": 4
        }
        remaining = client.get(endpoint, params=params).json()
        assert remaining["total"] == original["total"] - 4
        assert {item["text"] for item in remaining["items"]} == entries.keys() - set(selected)
        recycle = client.get(endpoint, params={**params, "removed": True}).json()
        assert recycle["total"] == 4
        assert all(not item["is_recallable"] for item in recycle["items"])
        assert {item["text"] for item in recycle["items"]} == set(selected)
        recovery = client.get(
            endpoint, params={**params, "removed": True, "recoverable_only": True}
        ).json()
        assert recovery["total"] == 3 and recovery["has_legacy_removals"]
        assert recovery["counts"] == {"paragraphs": 3}
        assert {item["text"] for item in recovery["items"]} == set(selected[:3])
        await env.exchange(rig)
        _assert_query_material(env, absent=selected)
        metadata = env.records("message")[-1].metadata
        assert metadata["recall_record_ids"] == []
        assert "recall_source_keys" not in metadata and "recall_feedback_refs" not in metadata
        assert env.timeline.get(local.id) == local and env.index.get_history(source) is not None
        restored = {**body, "removed": False}
        assert client.patch(endpoint + "/batch", json=restored, headers=headers).json() == {
            "changed": 4
        }
        assert client.get(endpoint, params={**params, "removed": True}).json()["total"] == 0
    await env.exchange(rig)
    _assert_query_material(env, shown=selected[:2], absent=selected[2:])
    assert set(env.records("message")[-1].metadata["recall_feedback_refs"]) == {
        f"timeline:{local.id}",
        f"source:{source.encode()}",
    }


@pytest.mark.asyncio
async def test_removed_query_does_not_enter_compaction_after_restart(env: MemoryEnv) -> None:
    local = env.timeline.append("diary_written", "木卫二观测手册", ActorType.ME)
    env.index_more()
    rig = env.build()
    await env.exchange(rig)
    _assert_query_material(env, shown=(local.content,))
    await rig.shut_down()
    assert env.index.set_resources_removed([("live", local.id)], True)
    env.timeline.close()
    env.timeline.open()
    reopened = env.build()

    async def summarize(request: OrganRequest) -> OrganResponse:
        activity = json.loads(request.prompt)["自我轨迹"]
        assert "query_memory -> 已查询：详情未知" in activity and "keywords=" not in activity
        assert local.content not in request.prompt
        return OrganResponse(request.organ_id, "曾经查询过记忆")

    packed = await reopened._focus_memory.compact(
        2, 1, env.clock.now(), summarize, ModelPreference.PREFERRED
    )
    assert len(packed) == 1
    await env.exchange(reopened)
    _assert_query_material(env, absent=(local.content,))
    assert "曾经查询过记忆" in dialogue_text(env.organs.requests[-1])
    assert env.timeline.get(local.id) == local


@pytest.mark.asyncio
async def test_heuristic_empty_search_keeps_both_prompts_clear(env: MemoryEnv) -> None:
    env.organs.keywords = None
    await env.exchange(env.build(MemoryConfig(heuristic_recall_enabled=True)))
    assert len(env.index.searches) == 1
    assert all("启发式记忆" not in dialogue_text(request) for request in env.organs.requests)


@pytest.mark.asyncio
async def test_same_keyword_active_query_retains_highest_ranked_fact(env: MemoryEnv) -> None:
    config = MemoryConfig(
        consolidation_enabled=True,
        consolidation_extract_enabled=True,
        query_default_limit=1,
    )
    env.index.close()
    env.index = CountingIndex(env.database, env.timeline, clock=env.clock, config=config)
    env.index.open()
    ordinary = "木卫二合成旧日记"
    fact = "偏好木卫二合成事实"
    env.timeline.append("diary_written", ordinary, ActorType.ME)
    env.clock.advance(timedelta(days=1))
    original = env.timeline.append(
        "message",
        "我喜欢那颗有冰壳的卫星。",
        ActorType.USER,
        visibility=VisibilityScope.USER_ONLY,
    )
    env.index_more()
    source = env.seed_legacy_fact(original, "preference", fact)
    assert [hit.source for hit in env.index.search(["木卫二"], (), 1)] == [source]

    await env.exchange(env.build(config))

    planner, continued, replyer = env.organs.requests
    assert ordinary in planner.prompt and fact in planner.prompt
    result = continued.tool_history[0].results[0].content
    assert fact in result and ordinary not in result
    assert fact in dialogue_text(replyer) and original.content not in dialogue_text(replyer)


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled,extract", [(False, True), (True, False), (True, True)])
async def test_legacy_preference_recalls_fact_without_original(
    env: MemoryEnv, enabled: bool, extract: bool
) -> None:
    config = MemoryConfig(
        consolidation_enabled=enabled,
        consolidation_extract_enabled=extract,
        heuristic_recall_enabled=True,
        heuristic_max_results=1,
        query_default_limit=1,
    )
    original = env.timeline.append(
        "message",
        "我最喜欢那颗有冰壳的卫星。",
        ActorType.USER,
        visibility=VisibilityScope.USER_ONLY,
    )
    env.index_more()
    assert env.index.consolidation_batch(1) is None
    fact = "偏好木卫二"
    source = env.seed_legacy_fact(original, "preference", fact)
    # 两组使用同一份已整理的材料，只改变正常运行时的开关。
    env.index.close()
    env.index = CountingIndex(env.database, env.timeline, clock=env.clock, config=config)
    env.index.open()
    await env.exchange(env.build(config))
    planner, continued, replyer = env.organs.requests
    for prompt in (
        dialogue_text(replyer),
        planner.prompt,
        continued.tool_history[0].results[0].content,
    ):
        assert fact in prompt
        assert original.content not in prompt
    metadata = env.records("message")[-1].metadata
    assert metadata["recall_record_ids"] == []
    assert metadata["recall_source_keys"] == [source.encode()]
    assert not env.index.search([original.content], (), 5)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "days,viewer,scope,expect_fact",
    [
        (0, TrustLevel.VERIFIED_USER, VisibilityScope.USER_ONLY, True),
        (2, TrustLevel.VERIFIED_USER, VisibilityScope.USER_ONLY, False),
        (0, TrustLevel.VERIFIED_CONTACT, VisibilityScope.GROUP, False),
        (0, TrustLevel.VERIFIED_CONTACT, VisibilityScope.USER_ONLY, False),
    ],
)
async def test_fact_decay_and_visibility_change_reply_evidence(
    env: MemoryEnv, days: int, viewer: TrustLevel, scope: VisibilityScope, expect_fact: bool
) -> None:
    config = MemoryConfig(
        consolidation_enabled=True,
        consolidation_extract_enabled=True,
        consolidation_half_life_days=1.0,
        query_default_limit=1,
    )
    env.index.close()
    env.index = CountingIndex(env.database, env.timeline, clock=env.clock, config=config)
    env.index.open()
    original = env.timeline.append(
        "message",
        "冰壳下面是液态水。",
        ActorType.USER,
        visibility=VisibilityScope.USER_ONLY,
        metadata={"person_id": 17},
    )
    env.index_more()
    assert env.index.consolidation_batch(1) is None
    fact = "木卫二存在地下海洋"
    extracted = env.seed_legacy_fact(original, "fact", fact)
    source = MemorySource("synthetic", "memory", "paragraphs", (1,))
    env.clock.advance(timedelta(days=days))
    historical = HistoricalMemory(source, "木卫二观测记录", recorded_at=env.clock.now())
    env.index.publish([historical])
    env.organs.keywords = ["木卫二", "地下海洋"]
    await env.exchange(env.build(config), trust=viewer, visibility=scope)
    prompt = dialogue_text(env.organs.requests[-1])
    assert "命中：1 条" in prompt
    assert original.content not in prompt
    assert (fact in prompt) is expect_fact
    explicit = env.organs.requests[-2].tool_history[0].results[0].content
    assert (fact in explicit) is expect_fact
    assert (historical.text in explicit) != expect_fact
    assert prompt.count(historical.text) == 1
    reply = env.records("message")[-1]
    assert reply.metadata["recall_record_ids"] == []
    assert reply.metadata["recall_source_keys"] == ([extracted.encode()] if expect_fact else []) + [
        source.encode()
    ]
    assert env.index.get_history(source) == historical
    assert not env.index.search(["地下海洋"], (), 1, person_key="aureus:18")
    assert not env.index.search(["地下海洋"], (), 1, before=NOW)
    assert not env.index.search(["地下海洋"], (), 1, since=NOW + timedelta(seconds=1))
    [hit] = env.index.search(["地下海洋"], (), 1, person_key="aureus:17", since=NOW)
    assert hit.record_id is None and hit.source == extracted and hit.text == fact
    assert hit.evidence == (MemoryEvidence("platform_message", f"timeline:{original.id}"),)
    assert not env.index.search(["地下海洋"], [original.id], 1)
    assert not env.index.search(["不相关的关键词"], (), 1)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "config", [MemoryConfig(enabled=False), MemoryConfig(recall_enabled=False)]
)
async def test_switch_hides_rule_and_prevents_search(env: MemoryEnv, config: MemoryConfig) -> None:
    await env.exchange(env.build(config))
    assert "query_memory" not in {tool.name for tool in env.organs.requests[0].tools}
    assert not env.index.searches


@pytest.mark.asyncio
async def test_subagent_enabled_keeps_direct_memory_tool(env: MemoryEnv) -> None:
    env.organs.keywords = None
    await env.exchange(env.build(MemoryConfig(heuristic_recall_enabled=True), subagent=True))
    planner = env.organs.requests[0]
    names = {tool.name for tool in planner.tools}
    assert {"query_memory", "subagent"} <= names
    system, *dialogue = assemble_messages(planner)
    assert "query_memory：需要回忆以前的约定" in system["content"]
    assert "查长期记忆（含人物画像、共同经历）直接用 query_memory" in system["content"]
    assert all("要查记忆、历史、聊天资料" not in item["content"] for item in (system, *dialogue))


@pytest.mark.asyncio
async def test_no_recall_request_without_topic_association_does_not_search(env: MemoryEnv) -> None:
    env.organs.keywords = None
    await env.exchange(
        env.build(MemoryConfig(heuristic_recall_enabled=True, heuristic_topic_enabled=False)),
        content="今天阳光很好。",
    )
    assert len(env.organs.requests) == 2 and not env.index.searches


@pytest.mark.asyncio
async def test_legacy_planning_switch_does_not_skip_recall(env: MemoryEnv) -> None:
    await env.exchange(env.build(heartbeat=HeartbeatConfig(planning_enabled=False)))
    assert len(env.organs.requests) == 3
    assert [keywords for keywords, _, _ in env.index.searches] == [("木卫二",)]


@pytest.mark.asyncio
@pytest.mark.parametrize("tables", [("paragraphs",), ("fact_claims",), ("episodes", "fact_claims")])
@pytest.mark.parametrize("legacy_limit", [1, 20])
async def test_automatic_recall_shares_five_slots_by_default(
    env: MemoryEnv, legacy_limit: int, tables: tuple[str, ...]
) -> None:
    env.organs.keywords = None
    records = [
        HistoricalMemory(
            MemorySource("fixture", "memory", tables[i % len(tables)], (i,)),
            f"木卫二观测记录{i}",
            recorded_at=NOW - timedelta(days=i),
        )
        for i in range(7)
    ]
    env.index.publish(records)
    await env.exchange(env.build(MemoryConfig.model_validate({"max_results": legacy_limit})))
    [(_, _, limit)] = env.index.searches
    assert limit == 5 * 3
    plan, reply = map(dialogue_text, env.organs.requests)
    for i, record in enumerate(records):
        assert (record.text in plan) is (i < 5)
        assert (record.text in reply) is (i < 5 and record.source.table != "fact_claims")


def _wait_for_prefetch(heartbeat: Heartbeat, monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise the ready path independently of SQLite thread scheduling."""
    recall = heartbeat._conversation.recall
    original = recall._heuristic_for_plan

    async def ready(
        job: _ReplyJob, records: Sequence[TimelineRecord]
    ) -> HeuristicRecallResult | None:
        assert job.recall_key is not None
        pending = recall.heuristic_prefetch._pending[job.recall_key]
        await asyncio.wait_for(asyncio.shield(pending.task), timeout=5)
        return await original(job, records)

    monkeypatch.setattr(recall, "_heuristic_for_plan", ready)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scenario", ["normal", "group", "low", "high_stress", "fast_error", "lexical"]
)
async def test_heartbeat_impression_prefetch_gates_actual_recall(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, scenario: str
) -> None:
    lexical = scenario == "lexical"
    memory_text = "我们约好推进星舟项目。" if lexical else "我们上次讨论了木卫二的冰层。"
    env.timeline.append("diary_written", memory_text, ActorType.ME)
    env.index_more()
    monkeypatch.setenv("AUREUS_DB_PATH", str(env.database))
    migration = _alembic_config()
    command.stamp(migration, "0003_expression_runtime_versions")
    command.upgrade(migration, "0004_hybrid_memory")
    env.organs.keywords = None  # 不发主动查询工具，检索只来自预取。
    vector_only = "小林想进一步研究海底地貌。"
    if scenario == "group":
        other = env.people.meet("qq", "bob", "小林")
        env.index.publish(
            [
                HistoricalMemory(
                    MemorySource("sample", "memory", "paragraphs", (1,)),
                    vector_only,
                    person_key=f"aureus:{other.id}",
                )
            ]
        )
        [item] = env.index.knowledge_missing("synthetic-impression-space")
        await env.index.publish_knowledge_vectors(
            "synthetic-impression-space", [item], [(1.0, 0.0)]
        )
    answer = env.organs.call
    impression = "星舟项目，星舟项目。" if lexical else "想接着聊冰下海洋的观测。"
    space = "synthetic-impression-space"
    impression_calls: list[OrganRequest] = []
    embedding_inputs: list[tuple[str | bytes, ...]] = []

    async def call(request: OrganRequest) -> OrganResponse:
        if request.context.get("task") == "memory_recall_impression":
            impression_calls.append(request)
            if scenario == "fast_error":
                raise OrganCallError("fast_model", ["合成故障"])
            return OrganResponse("fast_model", impression)
        if request.organ_id == "text_embedding":
            embedding_inputs.append(request.embedding_inputs)
            return OrganResponse(
                "text_embedding", "", metadata={"embedding_space": space}, embeddings=((1.0, 0.0),)
            )
        return await answer(request)

    monkeypatch.setattr(env.organs, "call", call)
    ledger = Ledger(env.database, env.clock, calendar=env.calendar)
    ledger.open()
    try:
        body = Body(
            BodyConfig(sleep_enabled=False, stress_lowers_tier=False),
            None,
            ledger,
            env.clock,
            env.calendar,
            timeline=env.timeline,
        )
        tier = EnergyTier.LOW if scenario == "low" else EnergyTier.NORMAL
        monkeypatch.setattr(body, "read_energy", lambda: EnergyReading(tier))
        stress = (
            StressReading(True, level=1.0, high=True)
            if scenario == "high_stress"
            else StressReading(True)
        )
        monkeypatch.setattr(body, "read_stress", lambda: stress)
        heartbeat = env.build(
            MemoryConfig(
                heuristic_recall_enabled=True,
                heuristic_impression_min_new_messages=1,
                knowledge_vector_enabled=not lexical,
                graph_recall_enabled=not lexical,
            ),
            HeartbeatConfig(shutdown_grace_seconds=0, split_reply_enabled=False),
            body=body,
        )
        heartbeat.update_available_organs(
            frozenset({"planner", "replyer", "fast_model", "text_embedding"}),
            text_spaces=((0, space),),
        )
        _wait_for_prefetch(heartbeat, monkeypatch)
        await heartbeat.beat()  # 采集身体读数，再由下一拍接收测试来信。
        content = "咱们继续吧。" if lexical else "还记得木卫二吗？"
        if scenario == "group":
            heartbeat.attach_channel("qq", env.sent.append)
            heartbeat.submit(
                Perception(
                    "qq",
                    "alice",
                    content,
                    VisibilityScope.GROUP,
                    TrustLevel.VERIFIED_CONTACT,
                    route=MessageRoute("bot", "group", "room", "incoming"),
                    mentioned=True,
                )
            )
            await heartbeat.beat()
            await heartbeat.wait_for_thought()
            await heartbeat.beat()
        else:
            await env.exchange(heartbeat, content=content)

        [(keywords, _, _)] = env.index.searches
        if lexical:
            assert keywords == ("星舟项目",)
        elif scenario in {"normal", "group"}:
            assert keywords == ("木卫二", impression.rstrip("。"))
        else:
            assert keywords == ("木卫二",)
        if scenario in {"normal", "group", "fast_error", "lexical"}:
            [fast] = impression_calls
            assert fast.organ_id == "fast_model"
            assert fast.purpose is CallPurpose.OPTIONAL and content in fast.prompt
        else:
            assert not impression_calls
        assert embedding_inputs == ([(impression,)] if scenario in {"normal", "group"} else [])
        planner, replyer = env.organs.requests
        assert planner.context["task"] == "plan" and memory_text in dialogue_text(planner)
        assert replyer.context["task"] == "reply"
        if scenario == "group":
            assert vector_only in dialogue_text(planner) and vector_only in dialogue_text(replyer)
        [sent] = [message for message in env.sent if message.kind is MessageKind.REPLY]
        assert sent.content == "记得。"
    finally:
        ledger.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy_limit", [1, 20])
async def test_query_tool_defaults_to_eight_hits(env: MemoryEnv, legacy_limit: int) -> None:
    await env.exchange(
        env.build(
            MemoryConfig.model_validate(
                {"max_results": legacy_limit, "heuristic_recall_enabled": False}
            )
        )
    )
    [(_, _, limit)] = env.index.searches
    assert limit == 8 * 3
    [query] = [tool for tool in env.organs.requests[0].tools if tool.name == "query_memory"]
    assert query.parameters["required"] == ["monologue"]
    field = query.parameters["properties"]["limit"]
    assert field["default"] is None
    assert "默认 8" in field["description"] and "1–20" in field["description"]
    [bounds] = [item for item in field["anyOf"] if item.get("type") == "integer"]
    assert (bounds["minimum"], bounds["maximum"]) == (1, 20)


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", [2, 0, 21])
@pytest.mark.parametrize("legacy_limit", [1, 20])
async def test_query_tool_respects_explicit_limit(
    env: MemoryEnv, legacy_limit: int, limit: int
) -> None:
    env.organs.limit = limit
    await env.exchange(
        env.build(
            MemoryConfig.model_validate(
                {"max_results": legacy_limit, "heuristic_recall_enabled": False}
            )
        )
    )
    if 1 <= limit <= 20:
        [(_, _, actual)] = env.index.searches
        assert actual == limit * 3
    else:
        assert not env.index.searches
        assert "limit" in env.organs.requests[1].tool_history[0].results[0].content
        assert env.sent


@pytest.mark.asyncio
@pytest.mark.parametrize("self_recall", [False, True])
@pytest.mark.parametrize("unlink", [False, True])
async def test_group_explicit_recall_sees_outside_people_unless_self_recall(
    env: MemoryEnv, self_recall: bool, unlink: bool
) -> None:
    alice = env.people.meet("qq", "alice", "小青")
    linked = env.people.meet("wechat", "other-account", "小青")
    outside = env.people.meet("qq", "bob", "小蓝")
    assert env.people.link_person_account(alice.id, "wechat", "other-account")
    current, associated, unrelated = "喜欢木卫二蓝笔", "喜欢木卫二画册", "喜欢木卫二橙笔"
    env.index.publish(
        [
            HistoricalMemory(
                MemorySource("sample", "memory", "paragraphs", (person.id,)),
                text,
                person.name,
                person_key=f"aureus:{person.id}",
            )
            for person, text in ((alice, current), (linked, associated), (outside, unrelated))
        ]
    )
    rig = env.build(MemoryConfig(heuristic_recall_enabled=True))
    rig.attach_channel("qq", env.sent.append)
    rig.submit(
        Perception(
            "qq",
            "alice",
            "你记得我喜欢什么吗？" if self_recall else "还记得木卫二吗？",
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("bot", "group", "room", "incoming"),
            mentioned=True,
        )
    )
    await rig.beat()
    await rig.wait_for_thought()
    if unlink:
        assert env.people.unlink_person_account(alice.id, "wechat", "other-account")
    await rig.beat()
    assert bool(env.sent) is not (self_recall and unlink)
    planner, continued, replyer = env.organs.requests
    assert (unrelated in dialogue_text(planner)) is (not self_recall)
    for prompt in (continued.tool_history[0].results[0].content, dialogue_text(replyer)):
        assert current in prompt and associated in prompt
        assert (unrelated in prompt) is (not self_recall)


@pytest.mark.asyncio
async def test_group_automatic_recall_follows_topic_across_people(env: MemoryEnv) -> None:
    alice = env.people.meet("qq", "alice", "小青")
    linked = env.people.meet("wechat", "other-account", "小青")
    outside = env.people.meet("qq", "bob", "小蓝")
    assert env.people.link_person_account(alice.id, "wechat", "other-account")
    current, associated, unrelated = "喜欢木卫二蓝笔", "喜欢木卫二画册", "喜欢木卫二橙笔"
    env.index.publish(
        [
            HistoricalMemory(
                MemorySource("sample", "memory", "paragraphs", (person.id,)),
                text,
                person.name,
                person_key=f"aureus:{person.id}",
            )
            for person, text in ((alice, current), (linked, associated), (outside, unrelated))
        ]
    )
    env.organs.keywords = None
    rig = env.build(MemoryConfig(heuristic_recall_enabled=True))
    rig.attach_channel("qq", env.sent.append)
    rig.submit(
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
    await rig.beat()
    await rig.wait_for_thought()
    await rig.beat()
    planner, replyer = env.organs.requests
    for text in map(dialogue_text, (planner, replyer)):
        assert current in text and associated in text and unrelated in text


@pytest.mark.asyncio
@pytest.mark.parametrize("scroll", [False, True])
async def test_group_speaker_brief_and_topic_survive_scrolling(
    env: MemoryEnv,
    scroll: bool,
) -> None:
    current, external = "当前账号独有画像", "另一个平台账号独有画像"
    alice = env.people.meet("qq", "alice", "小青")
    env.people.meet("qq", "bob", "小蓝")
    absent = env.people.meet("qq", "other", "小林")
    passage = "小林正在练习吉他。"
    env.index.publish(
        [
            HistoricalMemory(
                MemorySource("sample", "memory", "paragraphs", (1,)),
                passage,
                person_key=f"aureus:{absent.id}",
            )
        ]
    )
    env.people.meet("wechat", "linked", "阿青")
    assert env.people.link_person_account(alice.id, "wechat", "linked")
    for platform, account, summary in (
        ("qq", "alice", current),
        ("wechat", "linked", external),
        ("qq", "bob", "仅旧页发言人的画像"),
    ):
        env.people.publish_history(
            [
                HistoricalRecord(
                    instance="sample",
                    kind=HistoricalKind.PROFILE,
                    source_key=account,
                    subject_key=account,
                    account=(platform, account),
                ),
                HistoricalRecord(
                    instance="sample",
                    kind=HistoricalKind.PROFILE_SNAPSHOT,
                    source_key=account,
                    subject_key=account,
                    summary=summary,
                    occurred_at=NOW.timestamp(),
                ),
            ]
        )
    env.organs.keywords = None
    original = env.organs.call

    async def call(request: OrganRequest) -> OrganResponse:
        if scroll and request.context.get("task") == "plan" and not request.tool_history:
            env.organs.requests.append(request)
            return OrganResponse(
                "planner", "", tool_calls=(ToolCall("scroll_page", "back", {"direction": "older"}),)
            )
        return await original(request)

    env.organs.call = call
    store = InboxStore(env.database, env.clock)
    rig = env.build(
        MemoryConfig(heuristic_recall_enabled=True),
        HeartbeatConfig(viewport_page_size=10, message_debounce_mode="off"),
        inbox_store=store,
    )
    rig.attach_channel("qq", env.sent.append)
    rig.set_inbox_route_filter(lambda key: key.recipient_id == "room")
    for index in range(10):
        old = store.add(
            Perception(
                "qq",
                "bob",
                f"旧群聊记录{index}",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "room", f"old-{index}"),
            )
        )
        assert old is not None
        store.mark_read([old.id])
    incoming = store.add(
        Perception(
            "qq",
            "alice",
            "小林最近怎么样？",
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
    first, *continued, reply = env.organs.requests
    for prompt in map(dialogue_text, (first, *continued, reply)):
        assert current in prompt and external in prompt and passage in prompt
        assert "仅旧页发言人的画像" not in prompt
    if scroll:
        assert len(continued) == 1
        assert "旧群聊记录0" in dialogue_text(reply)


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy_limit", [1, 20])
async def test_people_history_keeps_five_hits(
    env: MemoryEnv, legacy_limit: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    limits: list[int | None] = []

    def spy(person_id: int, **kwargs: Any) -> list[object]:
        limits.append(kwargs.get("limit"))
        return []

    monkeypatch.setattr(env.people, "history_for", spy)
    env.organs.keywords = None
    await env.exchange(env.build(MemoryConfig.model_validate({"max_results": legacy_limit})))
    assert limits == [5]


@pytest.mark.asyncio
async def test_search_failure_never_authorizes_reply(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: object) -> list[MemoryHit]:
        raise OSError("假检索故障")

    monkeypatch.setattr(env.index, "search", broken)
    await env.exchange(env.build())
    assert not env.sent and len(env.organs.requests) == 1
    assert "recall_keywords" not in env.records("message")[-1].metadata


def test_format_trims_whole_entries_and_uses_local_time() -> None:
    hits = [MemoryHit(i, NOW - timedelta(days=i), "日记", str(i) * 180) for i in range(1, 6)]
    block = format_recall(["木卫二"], hits, ZoneInfo("Asia/Shanghai"))
    assert len(block) <= 900 and "命中：4 条" in block
    assert "4. 2026-11-13 20:00 日记：" + "4" * 180 in block
    assert "5. " not in block and block.endswith("4" * 180)
    assert "没有找到相关的记忆。" in format_recall(["木卫二"], [])


@pytest.mark.parametrize(
    "raw, expected",
    [
        (None, ()),
        ("木卫二", ()),
        (["木卫二", 1], ()),
        (
            ["木", " 长" + "字" * 25, "海洋", "海洋", " 木卫二 ", "约定", "天文"],
            ("海洋", "木卫二", "约定"),
        ),
        (["a\nb", "  "], ("a b",)),
    ],
)
def test_recall_parsing_discards_only_bad_field(raw: object, expected: tuple[str, ...]) -> None:
    plan = parse_plan(
        json.dumps(
            {
                "reply": True,
                "intent": "照常回复",
                "recall": raw,
                "commit": {"what": "看照片", "due": None},
            }
        )
    )
    assert plan is not None and plan.intent == "照常回复" and plan.commit is not None
    assert plan.recall == expected


def test_initiative_prompt_has_no_recall_rule() -> None:
    assert '"recall"' not in build_initiative_plan_prompt([], "阿明", ("社交需求高",))


@pytest.mark.asyncio
async def test_memory_entry_event_selection_labels_and_web_source(env: MemoryEnv) -> None:
    user = env.people.get(1)
    assert user is not None and user.name == "阿明" and env.people.get(999) is None
    for actor, label in [
        (ActorType.ME, "我"),
        (ActorType.USER, "用户"),
        (ActorType.PERSON, "阿明"),
    ]:
        r = env.timeline.append("message", "正文", actor, metadata={"person_id": 1})
        entry = memory_entry(r, people=env.people, findings=env.findings)
        assert entry is not None and (entry.actor_label, entry.text) == (label, "正文")
    r = env.timeline.append("message", "陌生人", ActorType.PERSON, metadata={"person_id": 999})
    entry = memory_entry(r, people=env.people, findings=env.findings)
    assert entry is not None and entry.actor_label == "某人"
    finding = env.findings.add(1, "木卫二有海洋", "标题", "https://example.com")
    assert env.findings.get(finding.id) == finding and env.findings.get(999) is None
    for outcome, finding_id, expected in [
        ("found", finding.id, True),
        ("found", 999, False),
        ("no_results", finding.id, False),
    ]:
        r = env.timeline.append(
            "exploration_result",
            "结果",
            ActorType.ME,
            metadata={"outcome": outcome, "finding_id": finding_id},
        )
        entry = memory_entry(r, people=env.people, findings=env.findings)
        assert (entry is not None) is expected
        if entry is not None:
            assert entry.text == "（网页资料）木卫二有海洋" and entry.actor_label == "我"
    for kind in (
        "initiative_result",
        "agenda_added",
        "interest_changed",
        "diary_written",
        "agenda_closed",
        "judgment",
        "diary_failed",
    ):
        r = env.timeline.append(kind, "正文", ActorType.ME)
        entry = memory_entry(r, people=env.people, findings=env.findings)
        assert (entry is not None) is (
            kind in ("agenda_added", "interest_changed", "diary_written")
        )
        if entry is not None:
            assert entry.actor_label == ("日记" if kind == "diary_written" else "我")


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled, recall_enabled", [(False, True), (True, False)])
async def test_heartbeat_indexes_only_when_enabled(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, enabled: bool, recall_enabled: bool
) -> None:
    calls: list[int] = []
    index_more = env.index.index_more

    def counted(limit: int, describe: Callable[[TimelineRecord], MemoryEntry | None]) -> int:
        calls.append(limit)
        return index_more(limit, describe)

    monkeypatch.setattr(env.index, "index_more", counted)
    rig = env.build(MemoryConfig(enabled=enabled, recall_enabled=recall_enabled, index_batch=7))
    diary = env.timeline.append("diary_written", "日记记下木卫二", ActorType.ME)
    original = env.timeline.append("message", "聊天原句：记住木卫二", ActorType.USER)
    await rig.beat()
    assert calls == ([7] if enabled else [])
    assert [hit.record_id for hit in env.index.search(["木卫二"], (), 5)] == (
        [diary.id] if enabled else []
    )
    assert env.timeline.get(original.id) == original


@pytest.mark.asyncio
async def test_index_switch_and_failure_stop_without_disabling_search(
    env: MemoryEnv,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    diary = env.timeline.append("diary_written", "日记记下木卫二", ActorType.ME)
    env.timeline.append("message", "聊天原句：记住木卫二", ActorType.USER)
    off = MemoryTracker(env.index, MemoryConfig(enabled=False), env.people, env.findings)
    await off.index_more()
    assert not env.index.search(["木卫二"], (), 5)
    on = MemoryTracker(env.index, MemoryConfig(recall_enabled=False), env.people, env.findings)
    await on.index_more()
    assert [hit.record_id for hit in env.index.search(["木卫二"], (), 5)] == [diary.id]

    def broken(*args: object) -> int:
        raise OSError("假索引故障")

    monkeypatch.setattr(env.index, "index_more", broken)
    await on.index_more()
    await on.index_more()
    assert on.failed and caplog.text.count("记忆索引失败，本次运行停止索引") == 1
    assert [hit.record_id for hit in env.index.search(["木卫二"], (), 5)] == [diary.id]


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy_limit", [1, 20])
async def test_rrf_fusion_and_optional_reranker_ordering(env: MemoryEnv, legacy_limit: int) -> None:
    def source(key: str) -> MemorySource:
        return MemorySource("synthetic", "memory", "paragraphs", (key,))

    env.index.publish(
        [
            HistoricalMemory(source("first"), "两年前讨论合成星图"),
            HistoricalMemory(source("second"), "上个月绘制合成星图"),
        ]
    )
    rig = env.build(
        MemoryConfig.model_validate(
            {"max_results": legacy_limit, "heuristic_recall_enabled": False}
        )
    )
    conversation = rig._conversation

    async def search() -> list[MemoryHit] | None:
        return await conversation.recall._search_memory(
            ("合成星图",), 2, (), None, "星图", None, False
        )

    original = await search()
    assert original is not None and len(original) == 2
    calls = []

    async def call(request: OrganRequest) -> OrganResponse:
        assert request.organ_id == "reranker" and request.purpose is CallPurpose.OPTIONAL
        assert request.rerank is not None
        calls.append(request.rerank.documents)
        return OrganResponse(
            "reranker",
            "",
            ranking=RerankResponse(
                (RerankScore(1, 0.9), RerankScore(0, 0.3)),
                "synthetic",
            ),
        )

    conversation.recall._call = call
    rig.update_available_organs(frozenset({"reranker"}))
    reordered = await search()
    assert reordered == original[::-1]
    assert calls == [tuple(hit.text for hit in original)]
    rig.update_available_organs(frozenset())
    assert await search() == original


@pytest.mark.asyncio
@pytest.mark.parametrize("finish", ["stop", "reply"])
async def test_planner_input_reinforces_once_even_when_silent(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, finish: str
) -> None:
    source = MemorySource("fixture", "memory", "paragraphs", (1,))
    text = "我们约好看木卫二照片"
    env.index.publish([HistoricalMemory(source, text, recorded_at=env.clock.now())])
    monkeypatch.setenv("AUREUS_DB_PATH", str(env.database))
    migration = _alembic_config()
    command.stamp(migration, "0003_expression_runtime_versions")
    command.upgrade(migration, "0004_hybrid_memory")
    answer = env.organs.call
    requests = []

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        if request.context.get("task") == "plan" and request.tool_history and finish == "stop":
            return OrganResponse("planner", "", tool_calls=(ToolCall("stop", "stop", {}),))
        return await answer(request)

    monkeypatch.setattr(env.organs, "call", call)
    await env.exchange(env.build(MemoryConfig(heuristic_recall_enabled=True)))
    assert text in requests[0].prompt
    assert text in requests[1].tool_history[0].results[0].content
    assert any(msg.kind is MessageKind.REPLY for msg in env.sent) == (finish == "reply")
    with closing(open_connection(env.database)) as conn:
        assert [
            tuple(row)
            for row in conn.execute("SELECT item_key, reinforce_count FROM memory_reinforcement")
        ] == [(source.encode(), 1)]


@pytest.mark.asyncio
@pytest.mark.parametrize("read_tail", [False, True])
async def test_query_preview_only_reinforces_visible_memory(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, read_tail: bool
) -> None:
    sources = [MemorySource("fixture", "memory", "paragraphs", (n,)) for n in range(2)]
    texts = ["木卫二" + word * 210 for word in ("甲", "乙")]
    env.index.publish(
        [
            HistoricalMemory(source, text, recorded_at=env.clock.now())
            for source, text in zip(sources, texts, strict=True)
        ]
    )
    monkeypatch.setenv("AUREUS_DB_PATH", str(env.database))
    migration = _alembic_config()
    command.stamp(migration, "0003_expression_runtime_versions")
    command.upgrade(migration, "0004_hybrid_memory")
    answer = env.organs.call
    slices: list[str] = []

    async def call(request: OrganRequest) -> OrganResponse:
        if not request.tool_history or request.context.get("task") != "plan":
            return await answer(request)
        payload = json.loads(request.tool_history[-1].results[0].content)
        slices.append(payload.get("preview", payload.get("content", "")))
        tool = ToolCall("stop", "stop", {})
        if len(slices) == 1 and read_tail:
            tool = ToolCall(
                "read_tool_result",
                "page",
                {
                    "result_id": payload["result_id"],
                    "offset": 300,
                    "limit": 860,
                },
            )
        return OrganResponse("planner", "", tool_calls=(tool,))

    monkeypatch.setattr(env.organs, "call", call)
    rig = env.build(heartbeat=HeartbeatConfig(tool_result_preview_chars=300))
    await env.exchange(rig)
    expected = {
        source.encode()
        for source, text in zip(sources, texts, strict=True)
        if any(text[-8:] in part for part in slices)
    }
    assert len(expected) == (2 if read_tail else 1)
    # Both the original search and later pages are temporary views of revocable evidence.
    events = [
        event
        for event in env.records(EVENT_TOOL_CALLED)
        if event.metadata["tool"] in {"query_memory", "read_tool_result"}
    ]
    assert [event.metadata["tool"] for event in events] == (
        ["query_memory", "read_tool_result"] if read_tail else ["query_memory"]
    )
    assert rig.focus_memory_store is not None
    activities = [row["summary"] for row in rig.focus_memory_store.activities()]
    for event in events:
        assert any(
            item.startswith(event.metadata["tool"]) and item.endswith(" -> 已查询：详情未知")
            for item in activities
        )
        assert all("keywords=" not in item for item in activities)
        assert event.visibility is VisibilityScope.PRIVATE
        assert "成功：已查询，结果已交给规划器" in event.content
    assert all(text[-8:] not in activity for text in texts for activity in activities)
    with closing(open_connection(env.database)) as conn:
        assert dict(conn.execute("SELECT item_key, reinforce_count FROM memory_reinforcement")) == {
            key: 1 for key in expected
        }


@pytest.mark.asyncio
async def test_vector_first_person_unlink_before_adoption(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AUREUS_DB_PATH", str(env.database))
    migration = _alembic_config()
    command.stamp(migration, "0003_expression_runtime_versions")
    command.upgrade(migration, "0004_hybrid_memory")
    alice = env.people.meet("qq", "a")
    bob = env.people.meet("qq", "b")
    assert env.people.link_person_account(alice.id, "qq", "b")
    env.index.publish(
        [
            HistoricalMemory(
                MemorySource("test", "memory", "paragraphs", (bob.id,)),
                "参加游泳比赛",
                person_key=f"aureus:{bob.id}",
            )
        ]
    )
    space = "vector-unlink"
    [item] = env.index.knowledge_missing(space)
    await env.index.publish_knowledge_vectors(space, [item], [(1.0, 0.0)])
    answer = env.organs.call

    async def call(request: OrganRequest) -> OrganResponse:
        if request.organ_id == "text_embedding":
            return OrganResponse(
                "text_embedding", "", metadata={"embedding_space": space}, embeddings=((1.0, 0.0),)
            )
        return await answer(request)

    monkeypatch.setattr(env.organs, "call", call)
    rig = env.build()
    rig.update_available_organs(
        frozenset({"planner", "replyer", "text_embedding"}), text_spaces=((0, space),)
    )
    rig.attach_channel("qq", env.sent.append)
    rig.submit(
        Perception(
            "qq",
            "a",
            "你记得我喜欢什么吗？",
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("bot", "group", "room", "incoming"),
            mentioned=True,
        )
    )
    await rig.beat()
    await rig.wait_for_thought()
    assert "参加游泳比赛" in dialogue_text(env.organs.requests[-1])
    assert env.people.unlink_person_account(alice.id, "qq", "b")
    await rig.beat()
    assert not env.sent and env.records("planning_interrupted")
