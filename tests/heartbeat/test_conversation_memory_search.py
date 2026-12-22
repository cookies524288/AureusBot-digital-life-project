"""Exercise live search capabilities and the background index entry together."""

import asyncio
from collections.abc import Callable
from typing import Any
from unittest.mock import Mock

import pytest

from aureus.common import MemoryConfig
from aureus.memory import HistoricalMemory, MemoryHit, MemorySource
from aureus.organs import OrganRequest, OrganResponse, RerankResponse, RerankScore
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.heartbeat.test_recall_integrity import _enable_vectors

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("change", ["none", "switch", "cancel", "graph_off"])
async def test_search_space_switch_does_not_publish_stale_candidates(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    _enable_vectors(env, monkeypatch)
    texts = ("第一份合成星图", "第二份合成星图", "远方的月球")
    env.index.publish(
        [
            HistoricalMemory(MemorySource("fixture", "memory", "paragraphs", (i,)), text)
            for i, text in enumerate(texts)
        ]
    )
    batch = env.index.knowledge_missing("first")
    assert len(batch) == 3
    await env.index.publish_knowledge_vectors("first", batch, [(1.0,)] * len(batch))
    rig = env.build(MemoryConfig(graph_recall_enabled=change != "graph_off"))
    organs = frozenset({"text_embedding", "reranker"})
    rig.update_available_organs(organs, text_spaces=((2, "first"),))
    started, release = asyncio.Event(), asyncio.Event()
    calls: list[str] = []
    rankings: list[tuple[str, ...]] = []

    async def call(request: OrganRequest) -> OrganResponse:
        calls.append(request.organ_id)
        if request.organ_id == "text_embedding":
            assert request.embedding_space == "first" and request.embedding_inputs == ("合成星图",)
            started.set()
            await release.wait()
            return OrganResponse(
                request.organ_id, "", metadata={"embedding_space": "first"}, embeddings=((1.0,),)
            )
        assert request.rerank is not None
        documents = request.rerank.documents
        rankings.append(documents)
        scores = tuple(RerankScore(i, 0.8) for i in reversed(range(len(documents))))
        return OrganResponse(request.organ_id, "", ranking=RerankResponse(scores, "fixture"))

    monkeypatch.setattr(env.organs, "call", call)
    loop = asyncio.get_running_loop()
    sparse_started, graph_started = asyncio.Event(), asyncio.Event()

    def track(event: asyncio.Event, search: Callable[..., list[MemoryHit]]) -> Mock:
        def invoke(*args: Any, **kwargs: Any) -> list[MemoryHit]:
            loop.call_soon_threadsafe(event.set)
            return search(*args, **kwargs)

        return Mock(side_effect=invoke)

    sparse = track(sparse_started, env.index.search)
    graph = track(graph_started, env.index.search_graph_recall)
    vector = Mock(wraps=env.index.search_knowledge_vectors)
    monkeypatch.setattr(env.index, "search", sparse)
    monkeypatch.setattr(env.index, "search_graph_recall", graph)
    monkeypatch.setattr(env.index, "search_knowledge_vectors", vector)
    recall = rig._conversation.recall
    pending = asyncio.create_task(
        recall._search_memory(("合成星图",), 3, (), None, "星图", None, False)
    )
    await asyncio.wait_for(started.wait(), timeout=3)
    # Both independent branches must run before the embedding is released.
    async with asyncio.timeout(3):
        await sparse_started.wait()
        if change != "graph_off":
            await graph_started.wait()
    assert sparse.call_count == 1 and sparse.call_args.args[2] == 9
    assert graph.call_count == (0 if change == "graph_off" else 1)
    if change == "cancel":
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
        vector.assert_not_called()
        assert calls == ["text_embedding"]
        return
    if change == "switch":
        rig.update_available_organs(organs, text_spaces=((2, "second"),))
    release.set()
    result = await pending
    assert result is not None
    assert vector.call_count == (0 if change == "switch" else 1)
    assert calls == ["text_embedding", "reranker"]
    [documents] = rankings
    expected = texts[:2] if change == "switch" else texts
    assert documents == expected
    assert [hit.text for hit in result] == list(reversed(documents))


@pytest.mark.parametrize("change", ["none", "switch", "cancel"])
async def test_background_batch_keeps_its_original_embedding_space(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    _enable_vectors(env, monkeypatch)
    env.index.publish(
        [
            HistoricalMemory(MemorySource("fixture", "memory", "paragraphs", (i,)), f"样本{i}")
            for i in range(2)
        ]
    )
    rig = env.build()
    organs = frozenset({"text_embedding"})
    rig.update_available_organs(organs, text_spaces=((2, "first"),))
    started, release = asyncio.Event(), asyncio.Event()
    inputs: list[tuple[str | bytes, ...]] = []

    async def embed(request: OrganRequest) -> OrganResponse:
        assert request.embedding_space == "first"
        inputs.append(request.embedding_inputs)
        started.set()
        await release.wait()
        return OrganResponse(
            request.organ_id, "", metadata={"embedding_space": "first"}, embeddings=((1.0,),)
        )

    monkeypatch.setattr(env.organs, "call", embed)
    pending = asyncio.create_task(rig._conversation.build_knowledge_batch(limit=1))
    await asyncio.wait_for(started.wait(), timeout=3)
    if change == "cancel":
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
    else:
        if change == "switch":
            rig.update_available_organs(organs, text_spaces=((2, "second"),))
        release.set()
        assert await pending == ((True, True) if change == "none" else (False, False))
    assert len(inputs) == len(inputs[0]) == 1
    assert len(env.index.knowledge_missing("first")) == (1 if change == "none" else 2)
    assert len(env.index.knowledge_missing("second")) == 2
