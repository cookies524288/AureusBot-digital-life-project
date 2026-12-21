"""D99 and D100 keep selected live and imported knowledge current within a turn."""

import asyncio
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import timedelta

import pytest

from aureus.common import HeartbeatConfig, IndexingConfig, MemoryConfig
from aureus.memory import HistoricalMemory, MemoryEntry, MemoryEvidence, MemorySource
from aureus.memory.edits import MemoryKind
from aureus.memory.index import MAX_HIT_CHARS
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.timeline import ActorType
from tests.heartbeat.test_recall_continuation import _ENTER, _LEAVE, _QUERY, _STOP, _history
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.heartbeat.test_recall_integrity import _enable_vectors
from tests.memory.test_bundle_interop import TEXT as BUNDLE_TEXT
from tests.memory.test_bundle_interop import _make_bundle, _png
from tests.prompt_assertions import dialogue_text

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("kind", ["live", "history"])
@pytest.mark.parametrize("explicit", [False, True])
@pytest.mark.parametrize("change", ["none", "other", "plan", "reply", "permanent"])
async def test_selected_resource_stays_current_across_calls(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, kind: MemoryKind, explicit: bool, change: str
) -> None:
    local = env.timeline.append("diary_written", "Cobalt diary", ActorType.ME)
    imported = HistoricalMemory(
        MemorySource("fixture", "memory", "paragraphs", (42,)), "Amber notes"
    )
    env.index.publish([imported])
    env.index_more()
    [row] = env.index.browse_history("", "", 0, 1)
    assert local.id == row.entry_id == 1
    term, target = ("Cobalt", local.content) if kind == "live" else ("Amber", imported.text)
    other: MemoryKind = "history" if kind == "live" else "live"
    env.organs.keywords = [term] if explicit else None
    rig = env.build(MemoryConfig(heuristic_recall_enabled=not explicit))
    answer = env.organs.call
    seen: list[str] = []

    async def call(request: OrganRequest) -> OrganResponse:
        task = request.context["task"]
        if target in dialogue_text(request) or target in _history(request):
            seen.append(task)
            if len(seen) == 1 and change == "other":
                assert env.index.set_resources_removed([(other, local.id)], True)
            if task == "reply" and change == "permanent":
                rows, _, _ = env.index.browse_text_resources(term, "", "", "", 0, 10)
                [item] = rows
                assert env.index.permanently_remove([(kind, local.id, item["removal_version"])])
            if task == change:
                assert env.index.set_resources_removed([(kind, local.id)], True)
                assert not env.index.search([term], (), 1)
        return await answer(request)

    monkeypatch.setattr(env.organs, "call", call)
    await env.exchange(rig, content=f"还记得{term}吗？")
    assert seen == (["plan"] if change == "plan" else ["plan", "reply"])
    if change in {"none", "other"}:
        assert len(env.sent) == 1
        return
    assert not env.sent and not env.records("reply_delivered")
    assert "来源已变化" in rig._conversation.recall.describe_recall()
    [record] = env.records("planning_interrupted")
    assert record.content == "已选记忆来源已变化或不可用"
    actions = record.metadata["actions"]
    assert [item["status"] for item in actions if item["action"] == "query_memory"] == (
        ["requested", "completed"] if explicit else []
    )
    assert not any(item["status"] == "failed" for item in actions)
    [rejected] = [item for item in actions if item["status"] == "rejected"]
    assert rejected["action"] == ("planner" if change == "plan" else "reply")
    assert "已选记忆来源已变化" in rejected["reason"] and target not in str(rejected)
    if change == "permanent":
        assert not env.index.set_resources_removed([(kind, local.id)], False)
        return
    assert env.index.set_resources_removed([(kind, local.id)], False)
    monkeypatch.setattr(env.organs, "call", answer)
    await env.exchange(rig, content=f"以前的 {term}？")
    assert len(env.sent) == 1 and target in dialogue_text(env.organs.requests[-1])


@pytest.mark.parametrize(
    ("kind", "change"),
    [
        ("live", "disable"),
        ("history", "disable"),
        ("live", "tail"),
        ("history", "tail"),
        ("history", "expire"),
        ("history", "replace"),
    ],
)
async def test_effective_resource_version_changes_before_reply(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, kind: MemoryKind, change: str
) -> None:
    text = "Cobalt" + "A" * MAX_HIT_CHARS + "1"
    source = MemorySource("fixture", "memory", "episodes", (42,))
    if kind == "history":
        env.index.publish(
            [HistoricalMemory(source, text, valid_to=env.clock.now() + timedelta(seconds=1))]
        )
    else:
        env.timeline.append("diary_written", text, ActorType.ME)
        env.index_more()
    env.organs.keywords = ["Cobalt"]
    rig = env.build()
    answer = env.organs.call

    async def call(request: OrganRequest) -> OrganResponse:
        if request.tool_history:
            assert text[:MAX_HIT_CHARS] in _history(request)
            if change == "expire":
                env.clock.advance(timedelta(seconds=1))
            elif change == "disable":
                assert env.index.update_resource(kind, 1, None, False)
            elif change == "replace":
                env.index.publish([HistoricalMemory(source, text[:-1] + "2")])
            else:
                assert env.index.update_resource(kind, 1, text[:-1] + "2", None)
        return await answer(request)

    monkeypatch.setattr(env.organs, "call", call)
    await env.exchange(rig)
    assert [r.organ_id for r in env.organs.requests] == ["planner", "planner"]
    assert not env.sent
    assert "来源已变化" in rig._conversation.recall.describe_recall()


@pytest.mark.parametrize("uninstall", [False, True])
async def test_vector_only_bundle_checked_after_query(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, uninstall: bool
) -> None:
    installed = env.index.install_bundle(_make_bundle("vector", _png()), "merge")
    _enable_vectors(env, monkeypatch)
    env.organs.keywords = ["Cobalt"]
    assert not env.index.search(["Cobalt"], (), 1)
    rig = env.build()
    rig.update_available_organs(
        frozenset({"planner", "replyer", "text_embedding"}), text_spaces=((0, "space"),)
    )
    answer = env.organs.call

    async def call(request: OrganRequest) -> OrganResponse:
        if request.organ_id == "text_embedding":
            return OrganResponse(
                request.organ_id, "", metadata={"embedding_space": "space"}, embeddings=((1.0,),)
            )
        if request.tool_history and uninstall:
            assert env.index.set_bundle_installed(installed["installation_id"], False)
        return await answer(request)

    monkeypatch.setattr(env.organs, "call", call)
    assert await rig._conversation.build_knowledge_batch() == (False, True)
    await env.exchange(rig)
    assert BUNDLE_TEXT in _history(env.organs.requests[1])
    assert len(env.organs.requests) == (2 if uninstall else 3)
    assert len(env.sent) == int(not uninstall)


@pytest.mark.parametrize("withdraw", [False, True])
async def test_navigation_retains_selected_resource(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, withdraw: bool
) -> None:
    source = MemorySource("fixture", "memory", "fact_claims", (4,))
    env.index.publish([HistoricalMemory(source, "Salt observation")])
    rig = env.build(heartbeat=HeartbeatConfig(planner_max_rounds=8))
    rig.attach_channel("web", env.sent.append)
    actions = iter([ToolCall("enter_conversation", "enter", _ENTER), _QUERY, _LEAVE, _STOP])

    async def call(request: OrganRequest) -> OrganResponse:
        env.organs.requests.append(request)
        return OrganResponse(request.organ_id, "", tool_calls=(next(actions),))

    monkeypatch.setattr(env.organs, "call", call)
    rig._navigation.open_lobby("Synthetic navigation")
    for step in range(3):
        if step == 2 and withdraw:
            assert env.index.set_resources_removed([("history", 1)], True)
        await rig.beat()
        await rig.wait_for_thought()
    requests = env.organs.requests
    assert len(requests) == (3 if withdraw else 4)
    assert all("Salt observation" in _history(request) for request in requests[2:])


@pytest.mark.parametrize("withdraw", [False, True])
async def test_completed_delegation_rechecks_source_before_callback(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, withdraw: bool
) -> None:
    local = env.timeline.append("diary_written", "Salt observation", ActorType.ME)
    env.index_more()
    rig = env.build(heartbeat=HeartbeatConfig(planner_subagent_async_enabled=True), subagent=True)
    release = asyncio.Event()
    delegated = False

    async def call(request: OrganRequest) -> OrganResponse:
        nonlocal delegated
        if request.context["task"] == "subagent":
            if not request.tool_history:
                return OrganResponse(request.organ_id, "", tool_calls=(_QUERY,))
            assert local.content in _history(request)
            await release.wait()
            return OrganResponse(request.organ_id, "Synthetic conclusion")
        env.organs.requests.append(request)
        if not delegated:
            delegated = True
            action = ToolCall("subagent", "delegate", {"task": "Look up Salt"})
        else:
            action = _STOP
        return OrganResponse(request.organ_id, "", tool_calls=(action,))

    monkeypatch.setattr(env.organs, "call", call)
    await env.exchange(rig)
    release.set()
    async with asyncio.timeout(3):
        while not rig._subagent_callbacks:
            await asyncio.sleep(0)
    [callback] = rig._subagent_callbacks
    assert callback.result_summary == "Synthetic conclusion"
    if withdraw:
        assert env.index.set_resources_removed([("live", local.id)], True)
    env.organs.requests.clear()
    await rig.beat()
    await rig.wait_for_thought()
    await rig.beat()
    assert not rig._subagent_callbacks
    if withdraw:
        assert not env.organs.requests
    else:
        [request] = env.organs.requests
        assert callback.result_summary in dialogue_text(request)


@pytest.mark.parametrize("legacy_index", [False, True])
async def test_recheck_keeps_unaffected_rows_and_uses_only_effective_text(
    env: MemoryEnv, legacy_index: bool
) -> None:
    source = MemorySource("fixture", "memory", "fact_claims", (82,))
    imported = HistoricalMemory(source, "Salt note")
    env.index.publish([imported])
    local = env.timeline.append("interest_changed", "Salt interest", ActorType.ME)
    if legacy_index:
        env.index.index_more(5000, lambda row: MemoryEntry("我", row.content))
    else:
        env.index_more()
    assert env.index.update_resource("history", 1, "Salt override", None)
    hits = env.index.search(["Salt"], (), 5)
    assert {hit.text for hit in hits} == {
        "兴趣改动方向不明（来源不明）：Salt interest",
        "Salt override",
    }
    env.index.publish([HistoricalMemory(source, "Revised original")])
    assert env.index.recheck_resource_hits(hits) == hits
    assert env.index.set_resources_removed([("history", 1)], True)
    [remaining] = env.index.recheck_resource_hits(hits)
    assert remaining.record_id == local.id and remaining.is_fact
    assert env.index.update_resource("live", local.id, "Salt corrected", None)
    assert not env.index.recheck_resource_hits([remaining])
    [edited] = env.index.search(["Salt"], (), 5)
    assert (
        edited.record_id == local.id
        and edited.text == "兴趣改动方向不明（来源不明）：Salt corrected"
    )
    assert env.index.recheck_resource_hits([edited]) == [edited]
    assert env.timeline.get(local.id) == local


async def test_republished_import_uses_current_attribution_and_eligibility(env: MemoryEnv) -> None:
    source = MemorySource("fixture", "memory", "episodes", (5,))
    item = HistoricalMemory(source, "Salt note", recorded_at=env.clock.now())
    env.index.publish([item])
    [hit] = env.index.search(["Salt"], (), 1)
    env.index.publish([replace(item, received_at=env.clock.now())])
    assert env.index.recheck_resource_hits([hit]) == [hit]
    evidence = MemoryEvidence("material", "synthetic", MemorySource("fixture", "notes", "x", (7,)))
    for changed in (
        replace(item, actor_label="Another speaker"),
        replace(item, time_precision="day"),
        replace(item, recorded_at=None),
        replace(item, evidence=(evidence,)),
        replace(item, status="retracted"),
        replace(item, valid_from=env.clock.now() + timedelta(days=1)),
    ):
        env.index.publish([changed])
        assert env.index.recheck_resource_hits([hit]) == []


async def test_removal_purges_vectors_and_rechecks_consolidation(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_vectors(env, monkeypatch)
    local = env.timeline.append("diary_written", "Saffron diary", ActorType.ME)
    env.index_more()
    source = MemorySource("fixture", "memory", "paragraphs", (42,))
    independent = MemorySource("fixture", "memory", "paragraphs", (43,))
    env.index.publish([HistoricalMemory(source, "Cobalt"), HistoricalMemory(independent, "Amber")])
    batch = env.index.consolidation_batch(3)
    assert batch is not None
    vectors = env.index.knowledge_missing("test")
    assert source in [item.memory.source for item in vectors]
    await env.index.publish_knowledge_vectors("test", vectors, [[1.0] for _ in vectors])
    items, _, _ = env.index.browse_text_resources("", "", "", "", 0, 10)
    targets = [
        (r["kind"], r["entry_id"], r["removal_version"]) for r in items if r["text"] != "Amber"
    ]
    assert len(targets) == 2
    assert env.index.permanently_remove(targets)
    await env.index.publish_knowledge_vectors("test", vectors, [[1.0] for _ in vectors])
    assert env.index.save_consolidation(batch, [("fact", "Stale proposal", batch.items[0])])
    assert env.timeline.get(local.id) == local
    with closing(sqlite3.connect(env.database)) as conn:
        assert conn.execute("SELECT item_key FROM memory_knowledge_vectors").fetchall() == [
            (independent.encode(),)
        ]
        assert conn.execute("SELECT content FROM memory_candidates").fetchall() == [("Amber",)]
        assert conn.execute("SELECT count(*) FROM memory_extracted_fts").fetchone() == (0,)


async def test_competing_removals_commit_once_and_erase_derived_fts(env: MemoryEnv) -> None:
    local = env.timeline.append("diary_written", "Saffron diary", ActorType.ME)
    env.index_more()
    batch = env.index.consolidation_batch(1)
    assert batch is not None
    assert env.index.save_consolidation(batch, [("fact", "Derived saffron", batch.items[0])])
    [item], _, _ = env.index.browse_text_resources("Saffron", "", "", "", 0, 10)
    targets = [("live", local.id, item["removal_version"])]
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(env.index.permanently_remove, [targets, targets])) == [False, True]
    with closing(sqlite3.connect(env.database)) as conn:
        assert conn.execute("SELECT count(*) FROM memory_removal_operations").fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM memory_candidates").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM memory_extracted_fts").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM memory_candidate_evidence").fetchone() == (0,)


@pytest.mark.parametrize(("global_cap", "knowledge_cap"), [(2, 5), (5, 2)])
async def test_automatic_knowledge_batches_respect_both_caps(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, global_cap: int, knowledge_cap: int
) -> None:
    _enable_vectors(env, monkeypatch)
    env.index.publish(
        [
            HistoricalMemory(
                MemorySource("fixture", "memory", "paragraphs", (n,)), f"Test text {n}"
            )
            for n in range(5)
        ]
    )
    rig = env.build(MemoryConfig(knowledge_vector_backfill_batch=knowledge_cap))
    rig._indexing = IndexingConfig(batch_size=global_cap, interval_seconds=0)
    rig.update_available_organs(frozenset({"text_embedding"}), text_spaces=((0, "space"),))
    calls: list[int] = []

    async def call(request: OrganRequest) -> OrganResponse:
        assert request.organ_id == "text_embedding" and request.embedding_space == "space"
        calls.append(len(request.embedding_inputs))
        return OrganResponse(
            request.organ_id,
            "",
            metadata={"embedding_space": "space"},
            embeddings=((1.0,),) * calls[-1],
        )

    monkeypatch.setattr(env.organs, "call", call)
    await rig._build_indexes()
    assert calls == [2, 2, 1]
    assert env.index.knowledge_missing("space") == []


async def test_knowledge_coverage_and_independent_semantic_reranking(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    from threading import Event

    from aureus.core.embedding_progress import EmbeddingProgress, IndexProgress
    from aureus.core.model_runtime import EmbeddingSpaces
    from tests.heartbeat.test_index_building import _runtime

    _enable_vectors(env, monkeypatch)
    env.index.publish(
        [
            HistoricalMemory(MemorySource("fixture", "memory", "paragraphs", (i,)), f"fixture {i}")
            for i in range(3)
        ]
    )
    config = MemoryConfig(knowledge_vector_enabled=True, recall_enabled=True, rerank_enabled=True)
    rig = env.build(config)
    runtime = _runtime(env.database.parent)
    runtime.available_organs = frozenset({"text_embedding"})
    runtime.embedding_spaces = EmbeddingSpaces(text=((2, "first"), (3, "unused")))
    rig.update_available_organs(runtime.available_organs, text_spaces=runtime.embedding_spaces.text)
    progress = EmbeddingProgress(runtime, memory=env.index, memory_config=config)

    async def read(**updates: bool) -> dict[str, IndexProgress]:
        source = replace(progress, memory_config=config.model_copy(update=updates))
        result = await source.read("text_embedding")
        assert result
        return {row.kind: row for row in result}

    async def call(request: OrganRequest) -> OrganResponse:
        assert request.embedding_space == "first" and len(request.embedding_inputs) == 1
        return OrganResponse(
            request.organ_id, "", metadata={"embedding_space": "first"}, embeddings=((1.0,),)
        )

    monkeypatch.setattr(env.organs, "call", call)
    assert (await read())["knowledge"].state == "missing"
    assert await rig._conversation.build_knowledge_batch(limit=1) == (True, True)
    rows = await read()
    item = rows["knowledge"]
    assert (item.state, item.route, item.established, item.eligible) == ("partial", 2, 1, 3)
    assert rows["memory_semantic"].state == "on_demand"
    assert rows["memory_rerank"].state == "no_model"
    runtime.available_organs |= {"reranker"}
    assert (await read())["memory_rerank"].state == "on_demand"
    assert (await read(rerank_enabled=False))["memory_rerank"].state == "disabled"
    off = await read(recall_enabled=False)
    assert off["knowledge"] == item
    assert off["memory_semantic"].state == off["memory_rerank"].state == "disabled"
    no_index = await read(knowledge_vector_enabled=False)
    assert no_index["knowledge"].state == no_index["memory_semantic"].state == "disabled"
    assert no_index["memory_rerank"].state == "on_demand"
    runtime.embedding_spaces = EmbeddingSpaces()
    runtime.available_organs = frozenset({"reranker"})
    no_space = await read()
    assert no_space["knowledge"].state == no_space["memory_semantic"].state == "no_model"
    assert no_space["memory_rerank"].state == "on_demand"
    runtime.embedding_spaces = EmbeddingSpaces(text=((1, "second"),))
    runtime.available_organs |= {"text_embedding"}
    assert (await read())["knowledge"].established == 0
    assert env.index.knowledge_coverage("first") == (1, 3)
    started, release = Event(), Event()
    coverage = env.index.knowledge_coverage

    def delayed(space: str) -> tuple[int, int] | None:
        counts = coverage(space)
        started.set()
        assert release.wait(5)
        return counts

    monkeypatch.setattr(env.index, "knowledge_coverage", delayed)
    pending = asyncio.create_task(progress.read("text_embedding"))
    try:
        assert await asyncio.to_thread(started.wait, 5)
        runtime.embedding_spaces = EmbeddingSpaces(text=((1, "first"),))
    finally:
        release.set()
    assert await pending is None
    assert (await read())["knowledge"].established == 1
