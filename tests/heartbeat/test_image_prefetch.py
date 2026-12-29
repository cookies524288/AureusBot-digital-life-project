"""3.278 T7. Image readers share a turn without waiting on late local results."""

import asyncio
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from threading import Event

import pytest

from aureus.common import HeartbeatConfig, ManualClock
from aureus.heartbeat.conversation_deps import ConversationCapabilities
from aureus.heartbeat.conversation_memory_search import ConversationMemorySearch, SearchOptions
from aureus.heartbeat.conversation_round import _Heard, _ReplyJob
from aureus.heartbeat.image_memory_work import ImageMemoryWork
from aureus.heartbeat.image_recall import ImageRecall
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import InboxMessage
from aureus.heartbeat.memory_summary_source import PlatformSummarySource
from aureus.heartbeat.perception import MessageComponent
from aureus.heartbeat.reply_strategy import choose_strategy
from aureus.memory import HistoricalMemory, MemoryHit, MemoryIndex, MemorySource
from aureus.memory.image_search import ImageQuery, ImageSearchResult
from aureus.organs import OrganRequest, OrganResponse
from aureus.timeline import TimelineDatabase
from tests.heartbeat.image_memory_cases import ASKED, pixels
from tests.heartbeat.test_image_memory_source import _DATA, _GROUP, _PHOTO, message, save
from tests.heartbeat.test_image_memory_work import _A, _B, archive_for, worker_for
from tests.heartbeat.test_memory_summary import Rig
from tests.heartbeat.test_memory_summary import rig as rig
from tests.memory.test_image_links import _publish
from tests.memory.test_image_links import worker as worker

pytestmark = pytest.mark.asyncio


@pytest.fixture
def reader(tmp_path: Path) -> Iterator[tuple[ImageRecall, ImageMemoryWork]]:
    clock = ManualClock(ASKED)
    worker = worker_for(tmp_path, clock)
    store = worker.source.store
    timeline = TimelineDatabase(store.db_path, clock)
    timeline.open()
    index = MemoryIndex(store.db_path, timeline, clock)
    index.open()
    source = PlatformSummarySource(store, index, clock=clock)
    source.allows = worker.source.allows
    index.summary_scope_allowed = source.allows_scope
    index.summary_evidence = source.check_evidence
    try:
        yield ImageRecall(worker.source, worker.config, index, clock), worker
    finally:
        index.close()
        timeline.close()


def _job(*rows: InboxMessage) -> _ReplyJob:
    strategy = choose_strategy(None, HeartbeatConfig())
    batch = tuple(_Heard(row.perception, inbox_message_to_record(row), False) for row in rows)
    return _ReplyJob(
        strategy,
        (),
        tuple(item.record for item in batch),
        "",
        "",
        "",
        strategy,
        None,
        False,
        lambda *_: ("", ""),
        target_candidates=batch,
        summary_scope=(rows[-1].conversation.language_scope_key(), rows[-1].perception.visibility),
        recall_key=batch[-1].recall_key(),
    )


def _picture(worker: ImageMemoryWork, name: str, data: bytes = _DATA) -> InboxMessage:
    archive = archive_for(worker)
    source = message(_PHOTO, route=replace(_GROUP, message_id=name))
    row = save(
        worker.source.store, replace(source, components=source.components[1:], content="[图片]")
    )
    archive.save(row, _PHOTO, data, "image/png")
    return row


def _text(worker: ImageMemoryWork, text: str) -> InboxMessage:
    return save(
        worker.source.store,
        replace(
            message(route=replace(_GROUP, message_id="query")),
            content=text,
            components=(MessageComponent("text", 0, text=text),),
        ),
    )


async def _completed(images: ImageRecall, job: _ReplyJob) -> ImageSearchResult:
    active = images._window(job)
    assert active
    await active.task
    result = images.ready(job)
    assert result
    return result


async def test_picture_only_restarts_and_repeated_positions(
    reader: tuple[ImageRecall, ImageMemoryWork],
) -> None:
    images, worker = reader
    prior = _picture(worker, "history")
    assert worker.source.store.save_image_note(prior.id, prior.perception, 0, _A)
    current = _picture(worker, "current")
    await worker.run_slice()
    job = _job(current)
    images.prefetch(job.target_candidates)
    first = await _completed(images, job)
    assert first.status == "ok" and first.queries == 1
    [hit] = first.hits
    [entry] = hit.encounters
    assert hit.match_kind == "exact" and entry.ref.witness.location.row_id == str(prior.id)
    assert entry.observations[0].text == _A.value
    images.start(job)
    assert images.ready(job) == first
    images.remembered(job).add(entry.recall_key)
    images.start(job)
    assert (await _completed(images, job)).reused == 1
    new = _picture(worker, "restart", pixels("other"))
    await worker.run_slice()
    extended = _job(current, new)
    images.start(extended)
    second = await _completed(images, extended)
    assert second.reused == 1 and second.queries == 2 and second.hits == first.hits
    assert images.remembered(extended) == {entry.recall_key}
    alias = _picture(worker, "alias")
    await worker.run_slice()
    merged = _job(current, new, alias)
    images.start(merged)
    [latest] = (await _completed(images, merged)).hits
    assert {item.row_id for item in latest.aliases} == {str(current.id), str(alias.id)}
    assert latest.encounters == (entry,)
    assert images.current(job, first.hits)
    assert worker.source.store.save_image_note(prior.id, prior.perception, 0, _B, expected_note=_A)
    assert not images.current(job, first.hits)


async def test_text_tools_and_rechecks(reader: tuple[ImageRecall, ImageMemoryWork]) -> None:
    images, worker = reader
    prior = _picture(worker, "history")
    assert worker.source.store.save_image_note(prior.id, prior.perception, 0, _A)
    await worker.run_slice()
    job = _job(_text(worker, "之前那张赤红方块照片上有什么？"))
    images.start(job)
    result = await _completed(images, job)
    assert result.status == "ok" and result.hits[0].match_kind == "text"
    assert images.current_scope(job.summary_scope, result.hits)
    assert not images.current_scope(None, result.hits)
    worker.source.learns = lambda _: False
    images.config = images.config.model_copy(update={"image_write_enabled": False})
    query = ImageQuery("by_text", text="赤红方块")
    assert images.search(job, query).hits == result.hits
    images.config = images.config.model_copy(update={"image_recall_enabled": False})
    assert images.search(job, query).status == "disabled"
    assert not images.current(job, result.hits)
    images.config = worker.config
    worker.source.store.mark_recalled(prior.conversation, "history")
    assert not images.current(job, result.hits)
    assert not images.search(job, query).hits


async def test_explicit_message_requires_same_source(
    reader: tuple[ImageRecall, ImageMemoryWork],
) -> None:
    images, worker = reader
    old = _picture(worker, "old")
    current = _picture(worker, "current")
    await worker.run_slice()
    job = _job(current)
    assert images.for_message(job, current.id, 0, False, 3, expected=current.perception).hits
    assert not images.for_message(job, current.id, 0, False, 3, expected=old.perception).hits
    assert not images.for_message(job, current.id, 0, False, 3, "segment").hits
    assert not images.for_message(job, old.id, 0, False, 3).hits
    assert not images.for_message(job, current.id, 1, False, 3).hits
    worker.source.allows = lambda _: False
    assert not images.for_message(job, current.id, 0, False, 3).hits


async def test_late_results_and_interruption(
    reader: tuple[ImageRecall, ImageMemoryWork],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    images, worker = reader
    job = _job(_picture(worker, "one"))
    entered, release = Event(), Event()

    def wait(*args: object) -> ImageSearchResult:
        entered.set()
        assert release.wait(5)
        return ImageSearchResult("empty")

    monkeypatch.setattr(images, "_search", wait)
    images.start(job)
    try:
        assert await asyncio.to_thread(entered.wait, 5)
        result = images.ready(job)
        assert result and result.status == "waiting"
    finally:
        release.set()
    assert (await _completed(images, job)).late
    images.cancel_disallowed(lambda _: False)
    cancelled = images.ready(job)
    assert cancelled and cancelled.status == "cancelled"


async def test_failure_is_distinct_and_redacted(
    reader: tuple[ImageRecall, ImageMemoryWork],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    images, worker = reader
    job = _job(_picture(worker, "one"))

    def fail(*args: object) -> ImageSearchResult:
        raise RuntimeError("private description")

    monkeypatch.setattr(images, "_search", fail)
    images.start(job)
    assert (await _completed(images, job)).status == "failed"
    assert "private description" not in caplog.text and "RuntimeError" in caplog.text


@pytest.mark.parametrize("rig", [True], indirect=True)
async def test_existing_embedding_and_results_match_only_the_same_query(
    rig: Rig,
    worker: ImageMemoryWork,
) -> None:
    _publish(rig, worker, "initial")
    batch = rig.index.knowledge_missing("local")
    assert batch
    await rig.index.publish_knowledge_vectors("local", batch, [(1.0, 0.0)] * len(batch))
    images = ImageRecall(worker.source, worker.config, rig.index, rig.clock)
    job = _job(_text(worker, "住所"))
    images.start(job)
    assert not (await _completed(images, job)).hits
    deliver = images.hints(rig.scope, tuple(job.messages))
    assert deliver
    changed = (job.messages[0].model_copy(update={"content": "别的事情"}),)
    assert images.hints(rig.scope, changed) is None
    calls: list[tuple[str | bytes, ...]] = []

    async def embedding(request: OrganRequest) -> OrganResponse:
        calls.append(request.embedding_inputs)
        return OrganResponse(
            "text_embedding", "", metadata={"embedding_space": "local"}, embeddings=((1.0, 0.0),)
        )

    search = ConversationMemorySearch(
        memory=rig.index,
        memory_config=worker.config,
        people=None,
        capabilities=ConversationCapabilities(knowledge_space="local"),
        call=embedding,
        can_recall_profiles=lambda: False,
    )
    hits = await search.search_memory(
        ("住所",),
        3,
        (),
        None,
        "住所",
        rig.scope,
        False,
        options=SearchOptions(image_hints=deliver),
    )
    assert hits
    window = images._window(job)
    assert window and window.enriched
    await window.enriched
    result = images.ready(job)
    assert result and result.hits[0].match_kind == "linked"
    assert images.current(job, result.hits)
    assert calls == [("住所",)]
    images.cancel_disallowed(lambda _: False)
    images.start(job)
    assert not (await _completed(images, job)).hits


@pytest.mark.parametrize("rig", [True], indirect=True)
async def test_packaged_observation_cannot_bypass_image_recall(rig: Rig) -> None:
    index = rig.index
    index._config = index._config.model_copy(update={"image_recall_enabled": False})
    photo = MemorySource("a-memorix-bundle", "synthetic", "image_observations", ("1",))
    text = MemorySource("a-memorix-bundle", "synthetic", "paragraphs", ("2",))
    observation = HistoricalMemory(photo, "白栎图片说明")
    paragraph = HistoricalMemory(text, "白栎独立文字")
    index.publish([observation, paragraph])
    assert index.get_history(photo) == observation
    assert {hit.source for hit in index.search(["白栎"], (), 8)} == {text}
    assert index.association_history_record(photo) is None
    assert index.association_history_record(text) == paragraph
    assert not index.search_graph_recall(["白栎"], 8, summary_scope=rig.scope)
    batch = index.knowledge_missing("local")
    assert len(batch) == 1 and batch[0].memory == paragraph
    await index.publish_knowledge_vectors("local", batch, [(1.0, 0.0)])
    assert {hit.source for hit in index.search_knowledge_vectors("local", (1.0, 0.0), 8)} == {text}
    assert not index.recheck_resource_hits([MemoryHit.from_knowledge(observation, 1.0)])
