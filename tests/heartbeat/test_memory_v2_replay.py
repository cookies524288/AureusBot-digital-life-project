"""Replay the frozen M1 synthetic inputs through actual fitting and fake delivery."""

import asyncio
import json
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, closing
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest
import pytest_asyncio

from aureus.common import BudgetCalendar, HeartbeatConfig, MemoryConfig
from aureus.common.sqlite import (
    WriteTiming,
    add_write_timing_observer,
    open_connection,
    remove_write_timing_observer,
)
from aureus.common.write_queue import DatabaseWriteQueue
from aureus.heartbeat.conversation_recall_status import RecallStatus, source_id
from aureus.heartbeat.conversation_round import _RoundTrace
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore
from aureus.heartbeat.packed_recall import PackedRecall
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel
from aureus.heartbeat.planner_continuation import visible_memory_keys
from aureus.heartbeat.recall import MAX_RECALL_CHARS
from aureus.memory import HistoricalMemory, MemoryHit, MemorySource
from aureus.memory.history_jobs import HistoryRequest
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat import test_recall_flow
from tests.heartbeat.test_daytime_consolidation import DayRig, cycle
from tests.heartbeat.test_daytime_consolidation import day as day
from tests.heartbeat.test_person_fact_writeback import Conversation
from tests.heartbeat.test_recall_flow import MemoryEnv, _wait_for_prefetch
from tests.heartbeat.test_replyer_facts import _keys
from tests.heartbeat.test_summary_work import _originals
from tests.memory.summary_inputs import summary_inputs
from tests.memory.v2_baseline import _insert, _read
from tests.memory.v2_cases import (
    CAP,
    CHANGE,
    CHARS,
    FIRST,
    GROUPS,
    LAST,
    ORIGINAL_RANKS,
    ORIGINALS,
    PROBES,
    SEEDED_RANKS,
    START,
    Evidence,
    Message,
    Probe,
    score,
    windows,
)
from tests.memory.v2_reference import NATIVE, reference
from tests.prompt_assertions import dialogue_text


def _propose(payload: dict[str, Any], person: bool) -> dict[str, Any]:
    """Select claims by the visible authors' words, independent of future probes."""
    by_text = {e.statement: e for e in ORIGINALS.values() if not e.imported and not e.forwarded}
    facts = []
    for row in payload["messages"]:
        event = by_text.get(row["content"])
        if not event or not row["can_be_evidence"]:
            continue
        author = row["sender_id"]
        context = [
            item["message_id"]
            for item in payload["messages"]
            if event.question
            and item["content"] == event.question
            and item["directed_to"] == author
        ]
        previous = next(
            (
                item["id"]
                for item in payload["previous_facts"]
                if item["subject"] == author and item["predicate"] == event.topic
            ),
            None,
        )
        facts.append(
            {
                "id": f"F{len(facts) + 1}",
                "subject": author,
                "predicate": event.topic,
                "value": event.value,
                "text": event.claim.replace("小林", author),
                "evidence": [row["message_id"]],
                "context": context,
                "time": "current",
                "replaces": previous if event.replaces else None,
            }
        )
    return (
        {"facts": facts}
        if person
        else {"facts": facts, "summary": [], "entities": [], "relations": []}
    )


@dataclass
class Run:
    requests: Counter[str] = field(default_factory=Counter)
    input_chars: int = 0
    output_chars: int = 0
    written: int = 0
    rejected: Counter[str] = field(default_factory=Counter)
    planner: dict[str, list[Evidence]] = field(default_factory=dict)
    replyer: dict[str, list[Evidence]] = field(default_factory=dict)
    exposures: Counter[str] = field(default_factory=Counter)
    sources: set[str] = field(default_factory=set)
    timings: list[WriteTiming] = field(default_factory=list)

    async def extract(self, request: OrganRequest) -> OrganResponse:
        assert request.organ_id in ("utils", "summarizer")
        task = str(request.context["task"])
        self.requests[task] += 1
        raw = request.prompt.splitlines()[-1]
        if task == "fact_deduplication":
            payload = json.loads(raw)
            result = {
                "decisions": [
                    {
                        "fact_id": item["fact_id"],
                        "action": "keep",
                        "target_id": None,
                        "candidate_ids": [],
                    }
                    for item in payload["facts"]
                ]
            }
        else:
            result = _propose(summary_inputs(raw), request.organ_id == "utils")
        text = json.dumps(result, ensure_ascii=False)
        self.input_chars += len(request.prompt)
        self.output_chars += len(text)
        return OrganResponse(request.organ_id, text)

    async def ingest(self, chat: Conversation, when: datetime) -> None:
        for window in windows(when):
            private = len(window) < 36
            key = ConversationKey(
                "qq", "100", "private" if private else "group", "202" if private else "300"
            )
            incoming = []
            for message in window:
                _insert(chat.store, message, private)
                if message.actor != "100":
                    entry = chat.store.find_platform_message(key, message.key)
                    assert entry
                    incoming.append(entry.id)
                if message.key.startswith("a-"):
                    original = chat.store.find_platform_message(key, message.target)
                    assert original
                    await chat.confirm(original)
            chat.store.mark_read(incoming)
            chat.env.clock.advance(timedelta(hours=1))
            for _ in range(len(window) + 3):
                outcome = await chat.runner.run(self.extract, ModelPreference.CHEAPEST)
                chat.runner.finish(outcome, chat.env.clock.now())
                if outcome.reason == "idle":
                    break
                if not outcome.completed:
                    self.rejected[outcome.reason] += 1
                self.written += outcome.facts_written
            else:
                pytest.fail("Unbounded consolidation")


def _seed(env: MemoryEnv, when: datetime, owners: dict[str, int], seeded: bool) -> None:
    retired = {e.replaces for e in ORIGINALS.values() if e.replaces}
    records = [
        HistoricalMemory(
            MemorySource(
                "fixture", "memory", "episodes" if e.imported else "fact_claims", (e.key,)
            ),
            e.claim,
            e.actor,
            f"aureus:{owners[e.actor]}",
            e.observed,
            valid_to=CHANGE if e.key in retired else None,
        )
        for e in ORIGINALS.values()
        if (e.imported or seeded) and not e.forwarded and e.observed == when
    ]
    if records:
        assert env.index.publish(records) == len(records)
    if when == START:
        rows, _, _ = env.index.browse_text_resources("", "", "", "", 0, 100)
        deleted = {e.claim for e in ORIGINALS.values() if e.excluded}
        selected = [
            (r["kind"], r["entry_id"], r["removal_version"]) for r in rows if r["text"] in deleted
        ]
        assert len(selected) == 3 and env.index.permanently_remove(selected)


@asynccontextmanager
async def assembly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, when: datetime
) -> AsyncIterator[Conversation]:
    monkeypatch.setattr(test_recall_flow, "NOW", when)
    env = MemoryEnv(tmp_path)
    env.calendar = BudgetCalendar(ZoneInfo("UTC"))
    env.organs.keywords = None
    queue = DatabaseWriteQueue(env.database)
    try:
        for service in (env.timeline, env.index):
            monkeypatch.setattr(service, "_write_queue", queue)
        store = InboxStore(env.database, env.clock, write_queue=queue)
        heart = env.build(
            MemoryConfig(),
            HeartbeatConfig(
                message_debounce_mode="off",
                split_reply_enabled=False,
                shutdown_grace_seconds=0,
                # An unrelated idle monologue can start on the delivery tick and
                # race the next probe. Leave all conversation recall paths intact.
                associative_thoughts_enabled=False,
            ),
            inbox_store=store,
        )
        heart.attach_channel("qq", env.sent.append, confirms_delivery=True)
        heart.set_inbox_route_filter(lambda _: True)
        runner = heart._memory_consolidator
        assert runner
        try:
            yield Conversation(env, heart, runner, store)
        finally:
            await heart.shut_down()
    finally:
        await asyncio.to_thread(queue.close)
        for service in (env.index, env.findings, env.people, env.timeline):
            service.close()


@pytest_asyncio.fixture
async def chat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Conversation]:
    async with assembly(tmp_path, monkeypatch, START) as active:
        yield active


async def _deliver(chat: Conversation, probe: Probe) -> list[OrganRequest]:
    private = probe.actor == "202"
    env, heart = chat.env, chat.heart
    env.organs.requests.clear()
    sent = len(env.sent)
    assert heart.submit(
        Perception(
            "qq",
            probe.actor,
            probe.query,
            VisibilityScope.USER_ONLY if private else VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute(
                "100",
                "private" if private else "group",
                "202" if private else "300",
                "probe-" + probe.label,
            ),
            sender_nickname="小林",
            mentioned=True,
        )
    )
    # A queued commit from the previous turn can occupy a tick. Submit once,
    # allowing the single thought slot and its delivery receipt to settle.
    for _ in range(4):
        await heart.beat()
        if len(env.sent) > sent:
            break
        await heart.wait_for_thought()
    assert len(env.sent) == sent + 1, (probe, env.organs.requests)
    confirm = env.sent[-1].confirm_platform_delivery
    assert confirm is not None
    confirm(f"delivered-{probe.label}")
    await heart.flush_channel_records()
    return env.organs.requests


async def _probe(chat: Conversation, probe: Probe, fitted: list[MemoryHit], run: Run) -> None:
    env, heart = chat.env, chat.heart
    fitted.clear()
    requests = await _deliver(chat, probe)
    assert len(requests) == 2, (probe, [(r.organ_id, r.context.get("task")) for r in requests])
    plan, reply = requests
    assert plan.context["task"] == "plan" and reply.context["task"] == "reply"
    assert all(" ".join(hit.text.split()) in dialogue_text(plan) for hit in fitted)
    by_key = {hit.recall_key: _read(env.index, hit) for hit in fitted}
    assert set(_keys(plan)) == set(by_key)
    assert all(
        " ".join(hit.text.split()) in dialogue_text(reply)
        for hit in fitted
        if hit.recall_key in _keys(reply)
    )
    for sent_call, request in zip(
        heart._conversation.recall.status.dispatches, (plan, reply), strict=True
    ):
        assert sent_call.sources == sent_call.natural == tuple(map(source_id, _keys(request)))
        assert not sent_call.explicit and sent_call.task == request.context["task"]
        run.sources.update(sent_call.sources)
        run.exposures[sent_call.task] += len(sent_call.natural)
        run.exposures["explicit"] += len(sent_call.explicit)
    run.planner[probe.label] = [by_key[key] for key in _keys(plan)]
    run.replyer[probe.label] = [by_key[key] for key in _keys(reply)]


async def _replay(
    chat: Conversation, monkeypatch: pytest.MonkeyPatch, *, seeded: bool, ready: bool
) -> Run:
    env = chat.env
    owners = {
        actor: env.people.meet("qq", actor, "小林").id
        for actor in sorted({e.actor for e in ORIGINALS.values()})
    }
    if ready:
        _wait_for_prefetch(chat.heart, monkeypatch)
    else:
        monkeypatch.setattr(
            chat.heart._conversation.heuristic_prefetch, "start", lambda *args, **kwargs: None
        )
    run = Run()
    fitted: list[MemoryHit] = []
    reinforce = AsyncMock(wraps=env.index.reinforce_recall)
    monkeypatch.setattr(env.index, "reinforce_recall", reinforce)
    commit = PackedRecall.commit

    def observed(pack: PackedRecall, status: RecallStatus, trace: _RoundTrace | None) -> None:
        commit(pack, status, trace)
        fitted.extend(pack.hits)

    monkeypatch.setattr(PackedRecall, "commit", observed)
    for when, at in ((START, FIRST), (CHANGE, LAST)):
        env.clock.advance(when - env.clock.now())
        _seed(env, when, owners, seeded)
        if not seeded:
            chat.heart.update_available_organs(frozenset({"utils", "summarizer"}))
            add_write_timing_observer(run.timings.append)
            try:
                await run.ingest(chat, when)
            finally:
                remove_write_timing_observer(run.timings.append)
        chat.heart.update_available_organs(frozenset({"planner", "replyer"}))
        env.clock.advance(at - env.clock.now())
        env.index.close()
        env.index.open()
        for probe in PROBES:
            if probe.at == at:
                reinforce.reset_mock()
                await _probe(chat, probe, fitted, run)
                if fitted:
                    expected = {hit.recall_key for hit in fitted}
                    reinforce.assert_awaited_once_with(expected)
                    run.exposures["reinforced"] += len(expected)
                else:
                    reinforce.assert_not_awaited()
    return run


def _verify_resources(chat: Conversation, run: Run, seeded: bool) -> None:
    with chat.env.index.read_connection() as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        facts = conn.execute("SELECT count(*) FROM memory_summary_facts").fetchone()[0]
        observations, distinct = conn.execute(
            "SELECT count(*),count(DISTINCT fact_id) FROM memory_fact_supports"
        ).fetchone()
        # Completed receipts are compacted. Read cumulative counters and the
        # original delivery keys, not just the last receipt in each scope.
        work, attempts, accepted = conn.execute(
            """SELECT coalesce(sum(completed),0),coalesce(sum(attempts),0),coalesce(sum(accepted),0)
               FROM memory_summary_progress"""
        ).fetchone()
        delivered, personal = conn.execute(
            """SELECT count(DISTINCT work_key),coalesce(sum(accepted_count),0)
               FROM memory_person_receipts WHERE completed_at IS NOT NULL"""
        ).fetchone()
        pending = conn.execute(
            "SELECT count(*) FROM memory_summary_work WHERE state!='committed'"
        ).fetchone()[0]
    print(
        f"facts={facts} observations={observations} written={run.written} "
        f"summaries={work} summary_attempts={attempts} personal={delivered} pending={pending} "
        f"calls={dict(run.requests)} rejected={dict(run.rejected)}"
    )
    assert not run.rejected and not pending
    assert facts == distinct == observations == run.written
    assert work == attempts == run.requests["memory_consolidation"]
    assert delivered == run.requests["person_fact_writeback"]
    assert accepted + personal == facts
    if seeded:
        assert not facts and not attempts
        assert not run.requests and not run.timings
        return
    expected = sum(not e.imported and not e.forwarded for e in ORIGINALS.values())
    assert facts == expected
    cost = (run.input_chars + 2 * run.output_chars) / 1_000_000
    peak = max(run.timings, key=lambda sample: sample.held_seconds)
    delay = max(
        sample.caller_seconds for sample in run.timings if sample.caller_seconds is not None
    )
    print(
        f"input={run.input_chars} output={run.output_chars} simulated={cost:.6f} "
        f"per_fact={cost / facts:.8f} samples={len(run.timings)} "
        f"held={peak.held_seconds * 1000:.3f}ms ({peak.operation}) caller={delay * 1000:.3f}ms"
    )
    assert run.output_chars and cost <= 0.066305
    assert peak.held_seconds < 0.250


@pytest.mark.asyncio
@pytest.mark.parametrize("ready", [False, True])
@pytest.mark.parametrize("seeded", [True, False])
async def test_comparable_scores(
    chat: Conversation, monkeypatch: pytest.MonkeyPatch, seeded: bool, ready: bool
) -> None:
    """Compare independent final requests. Repeated delivery never changes the denominator."""
    assert MemoryConfig().heuristic_max_results == CAP and MAX_RECALL_CHARS == NATIVE.chars == CHARS
    run = await _replay(chat, monkeypatch, seeded=seeded, ready=ready)
    baseline = SEEDED_RANKS if seeded else ORIGINAL_RANKS
    benchmarks = {}
    for limit in (NATIVE.limit, CAP):
        upstream, _ = reference(seeded=seeded, enabled=True, limit=limit)
        _, comparable, unsafe = score(upstream, limit)
        benchmarks[limit] = (len(comparable), len(unsafe))
    print(
        f"T9 {seeded=} {ready=} unique_sources={len(run.sources)} exposures={dict(run.exposures)} "
        f"upstream_cap_hits_violations={benchmarks}"
    )
    for task, actual in (("plan", run.planner), ("reply", run.replyer)):
        groups, ranks, violations = score(actual)
        changes = Counter(
            (baseline.get(key, 0), ranks.get(key, 0)) for key in baseline.keys() | ranks.keys()
        )
        print(task, groups, dict(sorted(changes.items())), violations)
        assert len(actual) == len(PROBES)
        assert not violations
        assert len(ranks) >= max(38, benchmarks[CAP][0])
        assert groups.keys() == set(GROUPS)
        assert all(key in ranks for key in ("s0", "s2", "c0"))
    _verify_resources(chat, run, seeded)


async def _replace_recent_experience(chat: Conversation, answer: InboxMessage) -> None:
    focus = chat.heart._focus_memory
    env = chat.env
    await focus.record_rule_items(
        [inbox_message_to_record(answer)], reason="对话", scope_label="qq", now=env.clock.now()
    )
    requests = []

    async def roll(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse(request.organ_id, "讨论过骑车" if len(requests) == 1 else "今天晴朗。")

    for count in (4, 3):
        for _ in range(count):
            env.clock.advance(timedelta(minutes=1))
            neutral = env.timeline.append("message", "今日晴", ActorType.USER)
            await focus.record_rule_items(
                [neutral], reason="观察", scope_label="web", now=env.clock.now()
            )
        await focus.compact(5, 2, env.clock.now(), roll, ModelPreference.CHEAPEST)
    first, second = requests
    assert "公路车" in first.prompt and "讨论过骑车" in second.prompt
    snapshot = await focus.snapshot()
    assert snapshot.rolling_text == "今天晴朗。" and "公路车" not in str(snapshot.rows)


def _bikes(chat: Conversation, actor: str) -> dict[str, MemoryHit]:
    source = chat.runner.source
    assert source
    person = chat.env.people.find("qq", actor)
    assert person
    hits = chat.env.index.search(
        ("骑车",),
        (),
        8,
        summary_scope=source.allows_scope,
        person_key=f"aureus:{person.id}",
        fact_only=True,
    )
    return {hit.evidence[0].reference: hit for hit in hits}


async def _follow_source(
    chat: Conversation, actor: str, message: str, value: str, monkeypatch: pytest.MonkeyPatch
) -> str:
    env = chat.env
    chat.heart.update_available_organs(frozenset({"planner", "replyer"}))
    env.organs.keywords = None
    facts = _bikes(chat, actor)
    assert list(facts) == [message]
    fact = facts[message]
    key = fact.recall_key
    assert key and value in fact.text
    expected = source_id(key)
    reinforce = AsyncMock(wraps=env.index.reinforce_recall)
    monkeypatch.setattr(env.index, "reinforce_recall", reinforce)
    plan, reply = await _deliver(chat, Probe("natural-" + message, "short", actor, "骑车"))
    for request in (plan, reply):
        assert key in _keys(request) and value in dialogue_text(request)
    assert all(
        expected in call.natural for call in chat.heart._conversation.recall.status.dispatches
    )
    reinforce.assert_awaited_once_with(set(_keys(plan)))
    env.organs.keywords = ["骑车"]
    reinforce.reset_mock()
    first, second, reply = await _deliver(
        chat, Probe("query-" + message, "speaker", actor, "我说过骑车吗？")
    )
    explicit = visible_memory_keys(second)
    assert key in explicit and value in second.tool_history[-1].results[0].content
    assert key in _keys(first) and key in _keys(reply)
    automatic, query, adopted = chat.heart._conversation.recall.status.dispatches
    assert (
        expected in automatic.natural
        and expected in query.explicit
        and expected in adopted.explicit
    )
    assert _keys(reply).count(key) == dialogue_text(reply).count(value) == 1
    shown = [key for call in reinforce.await_args_list for key in call.args[0]]
    assert len(shown) == len(set(shown)) and key in shown
    print(
        f"T9 journey {actor=} {message=} {expected=} "
        f"automatic={len(automatic.natural)} explicit={len(explicit)} reinforced={len(shown)}"
    )
    env.organs.keywords = None
    return key


@pytest.mark.asyncio
@pytest.mark.parametrize("private", [False, True])
async def test_end_to_end_cases(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, private: bool
) -> None:
    """Mandatory regression outside the frozen score. Rebuild every runtime object twice."""
    actor = "202" if private else "200"
    key = ConversationKey(
        "qq", "100", "private" if private else "group", actor if private else "300"
    )

    def insert(chat: Conversation, message: Message) -> InboxMessage:
        _insert(chat.store, message, private)
        row = chat.store.find_platform_message(key, message.key)
        assert row
        if message.actor != "100":
            chat.store.mark_read([row.id])
        return row

    def move_past_originals(chat: Conversation, batch: str) -> None:
        # No original or quote should supply the answer from the QQ viewport.
        for i in range(HeartbeatConfig().viewport_page_size + 1):
            insert(chat, Message(f"neutral-{batch}-{i}", actor, "嗯。"))

    run = Run()
    before = START - timedelta(days=8)
    async with assembly(tmp_path, monkeypatch, before) as chat:
        env = chat.env
        env.people.meet("qq", actor, "小林")
        historical = insert(chat, Message("early", actor, "我的骑车装备是旅行车。"))
        with closing(open_connection(env.database)) as db, db:
            db.execute(
                "UPDATE memory_summary_cutover SET sequence=? WHERE family='inbox'",
                (historical.id,),
            )
        env.clock.advance(START - env.clock.now())
        insert(chat, Message("q-s0", "100", ORIGINALS["s0"].question, actor))
        answer = insert(chat, Message("s0", actor, "公路车"))
        if not private:
            env.people.meet("qq", "250", "小林")
            insert(chat, Message("other0", "250", "我的骑车装备是山地车。"))
        insert(chat, Message("a-s0", "100", "这个细节我记下来了。", "s0"))
        chat.heart.update_available_organs(frozenset({"utils", "summarizer"}))
        await chat.confirm(answer)
        assert (await chat.runner.run(run.extract, ModelPreference.CHEAPEST)).facts_written == 1
        assert list(_bikes(chat, actor)) == ["s0"]
        move_past_originals(chat, "first")
        env.clock.advance(timedelta(hours=1))
        outcome = await chat.runner.run(run.extract, ModelPreference.CHEAPEST)
        assert outcome.completed and outcome.facts_written == int(not private)
        if not private:
            assert list(_bikes(chat, "250")) == ["other0"]
        await _replace_recent_experience(chat, answer)

    async with assembly(tmp_path, monkeypatch, FIRST) as chat:
        assert (await chat.heart._focus_memory.snapshot()).rolling_text == "今天晴朗。"
        original_key = await _follow_source(chat, actor, "s0", "公路车", monkeypatch)
        plan, reply = await _deliver(chat, Probe("unrelated", "topic", actor, "游泳"))
        assert all(original_key not in _keys(request) for request in (plan, reply))
        chat.env.clock.advance(CHANGE - chat.env.clock.now())
        insert(chat, Message("c0", actor, "我的骑车换成折叠车了。"))
        move_past_originals(chat, "changed")
        chat.heart.update_available_organs(frozenset({"summarizer"}))
        chat.env.clock.advance(timedelta(hours=1))
        assert (await chat.runner.run(run.extract, ModelPreference.CHEAPEST)).facts_written == 1
        assert list(_bikes(chat, actor)) == ["c0"]
        source = chat.runner.source
        assert source
        index = chat.env.index
        preview = index.preview_history(HistoryRequest("all"), source.allows_scope)
        assert preview.eligible == 1
        await index.start_history(preview.reference, 1, source.allows_scope)
        assert (await chat.runner.run(run.extract, ModelPreference.CHEAPEST)).completed
        assert list(_bikes(chat, actor)) == ["c0"]
        with index.read_connection() as db:
            [earlier] = db.execute("""SELECT observed_at,recorded_at FROM memory_fact_supports
                                      WHERE origin='historical'""")
            assert datetime.fromisoformat(earlier[0]) == before
            assert datetime.fromisoformat(earlier[1]) > CHANGE

    async with assembly(tmp_path, monkeypatch, LAST) as chat:
        new_key = await _follow_source(chat, actor, "c0", "折叠车", monkeypatch)
        assert original_key != new_key


@pytest.mark.asyncio
async def test_confirmed_backfill_respects_fresh_work_budget(day: DayRig) -> None:
    heart = day.wake()
    runner = heart._memory_consolidator
    assert runner and runner.source
    allows = runner.source.allows_scope
    fence = day.add("已确认旧窗口")
    with closing(open_connection(day.database)) as db, db:
        db.execute("UPDATE memory_summary_cutover SET sequence=? WHERE family='timeline'", (fence,))
    preview = day.index.preview_history(HistoryRequest("all"), allows)
    assert preview.eligible == 1
    await day.index.start_history(preview.reference, 1, allows)
    fresh = day.add("优先新来信")
    await cycle(heart)
    assert len(day.organs.requests) == 1 and _originals(day.organs.requests[0]) == ["优先新来信"]
    assert day.cursor() < fresh
    day.clock.advance(timedelta(minutes=59, seconds=59))
    await cycle(heart)
    assert len(day.organs.requests) == 1
    day.clock.advance(timedelta(seconds=1))
    await cycle(heart)
    assert len(day.organs.requests) == 2 and _originals(day.organs.requests[1]) == ["已确认旧窗口"]
    assert day.cursor() == fresh and await day.index.ready_history(allows) is None
