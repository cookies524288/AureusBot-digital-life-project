"""T12. Replay the frozen C1 originals against real writers, search and fitted dispatch."""

import asyncio
import json
import re
from collections import Counter
from collections.abc import AsyncIterator, Collection, Iterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from aureus.channels.qq_inbound import apply_forward_data
from aureus.common import MemoryConfig
from aureus.heartbeat import MediaReference, MessageComponent, Perception
from aureus.heartbeat.conversation_recall_status import source_id
from aureus.heartbeat.conversation_round import _ReplyJob
from aureus.heartbeat.heuristic_recall import HeuristicRecallResult
from aureus.heartbeat.image_description_worker import ImageDescriptionWorker
from aureus.heartbeat.image_material import lines_in
from aureus.heartbeat.image_memory_source import ImageMemorySource
from aureus.heartbeat.image_memory_work import ImageMemoryWork
from aureus.heartbeat.image_recall import ImageRecall, from_config
from aureus.heartbeat.image_recognition import Position, RecognitionTicket
from aureus.heartbeat.inbox_store import InboxImageNote, InboxMessage
from aureus.heartbeat.media_wait import MediaWaitBudget, WaitResult
from aureus.heartbeat.perception import FORWARD_UNAVAILABLE
from aureus.heartbeat.recall import MAX_RECALL_CHARS
from aureus.heartbeat.round_timing import timing_now
from aureus.memory import HistoricalMemory, MemorySource
from aureus.memory.emoji import EmojiStore
from aureus.memory.image_occurrences import grant_revision, occurrence_from_row, record_occurrence
from aureus.memory.image_search import ImageQuery, search_images
from aureus.memory.image_targets import ImageTarget
from aureus.memory.summary_candidates import validate_candidates
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.organs.embedding_organ import ImageEmbeddingRoute
from aureus.timeline import TimelineRecord
from tests.heartbeat import image_memory_cases as frozen
from tests.heartbeat import test_memory_v2_replay
from tests.heartbeat.image_memory_cases import ASKED, CASES, OBSERVED, REVISED, Case
from tests.heartbeat.image_memory_parent import (
    Media,
    dispatch,
    pad_page,
    publish_target,
    tokens,
    visible_text,
)
from tests.heartbeat.test_image_description_worker import _submit
from tests.heartbeat.test_image_memory_source import _GROUP, _PHOTO, message, save
from tests.heartbeat.test_image_vector_space import Rig
from tests.heartbeat.test_memory_summary import _EMPTY
from tests.heartbeat.test_person_fact_writeback import Conversation
from tests.memory.test_image_search import _picture

pytestmark = pytest.mark.asyncio
_TOOL = "query_image_memory"
_CASES = {c.key: c for c in CASES}


@pytest.fixture(scope="module")
def totals() -> Iterator[Counter[str]]:
    measurements: Counter[str] = Counter()
    yield measurements
    print("\nT12-total", json.dumps(measurements, separators=(",", ":")))


@pytest.fixture(autouse=True)
def check_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    wait = MediaWaitBudget.wait

    async def sample(
        budget: MediaWaitBudget,
        ticket: RecognitionTicket | None,
        positions: Collection[Position],
        *,
        visual: bool,
        resolved: bool = False,
    ) -> WaitResult:
        result = await wait(budget, ticket, positions, visual=visual, resolved=resolved)
        assert not budget.claimed and result.elapsed_ms == 0
        return result

    monkeypatch.setattr(MediaWaitBudget, "wait", sample)


def _route(name: str) -> ImageEmbeddingRoute:
    return ImageEmbeddingRoute(
        *(sha256(f"{name}/{k}".encode()).hexdigest() for k in ("space", "model", "protocol"))
    )


_ROUTES = {name: _route(name) for name in ("fixture", "retired")}


class CandidateMedia(Media):
    """Retain the C1 media pipeline. Certify each fixture vector with P8 metadata."""

    def __init__(self, chat: Conversation, case: Case) -> None:
        env = chat.env
        catalog = EmojiStore(env.database, env.path / "memory", env.clock)
        catalog.open()
        super().__init__(chat, case, catalog)
        self.index._spaces = lambda: tuple((i, r.space) for i, r in enumerate(_ROUTES.values(), 1))
        self.index.vector_space.routes = lambda: tuple(_ROUTES.values()) if self.vectors else ()
        source = ImageMemorySource(
            chat.store,
            lambda _: True,
            lambda _: True,
            grant_revision=lambda conn, key: str(grant_revision(conn, key.language_scope_key())),
            files=self.archive._files,
            emoji_store=catalog,
            assets=self.assets,
        )
        self.index.vector_space.source = source
        self.worker = ImageMemoryWork(source, chat.runner.config, env.clock, chat.runner.source)
        self.worker.attach(self.archive)
        chat.heart.image_memory = self.worker
        chat.runner.image_source = source
        service = chat.heart._conversation.recall
        self.reader = ImageRecall(source, chat.runner.config, env.index, env.clock, self.index)
        service.images = service.heuristic_prefetch.images = self.reader

    async def embed(self, request: OrganRequest) -> OrganResponse:
        stub = await super().embed(request)
        route = _ROUTES[stub.metadata["embedding_space"]]
        return replace(
            stub,
            metadata={
                "embedding_space": route.space,
                "image_model": route.model,
                "image_protocol": route.protocol,
            },
        )

    async def drain(self) -> int:
        peak = 0
        for _ in range(5):
            count = await self.worker.run_slice()
            if not count:
                return peak
            assert count <= 4
            peak = max(peak, count)
        pytest.fail("Unbounded local acquisition")

    def prefetch(self, patch: pytest.MonkeyPatch) -> None:
        service = self.chat.heart._conversation.recall
        if not self.case.ready:
            # Disable speculative admission only. The direct path must finish inside
            # the existing media and text preparation. Never wait on the image read.
            patch.setattr(self.reader, "prefetch", lambda _: None)
            patch.setattr(service.heuristic_prefetch, "start", lambda *a, **kw: None)
            return
        original = service._heuristic_for_plan

        async def ready(
            job: _ReplyJob, records: Sequence[TimelineRecord]
        ) -> HeuristicRecallResult | None:
            assert job.recall_key
            text = service.heuristic_prefetch._pending[job.recall_key]
            await asyncio.wait_for(asyncio.shield(text.task), 5)
            if window := self.reader._window(job):
                await asyncio.wait_for(asyncio.shield(window.task), 5)
            return await original(job, records)

        patch.setattr(service, "_heuristic_for_plan", ready)


@asynccontextmanager
async def _runtime(
    path: Path, case: Case, when: datetime, config: MemoryConfig
) -> AsyncIterator[CandidateMedia]:
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(test_memory_v2_replay, "MemoryConfig", lambda: config)
        async with test_memory_v2_replay.assembly(path, patch, when) as chat:
            yield CandidateMedia(chat, case)


async def _seed(media: CandidateMedia) -> InboxMessage | None:
    case, chat = media.case, media.chat
    env = chat.env
    prior = env.people.meet("qq", case.actor, "小林")
    if case.reporter == "250":
        env.people.meet("qq", "250", "小夏")
    if case.independent:
        record = HistoricalMemory(
            MemorySource("fixture", "memory", "fact_claims", (case.key,)),
            "木卫二观测定在周六。",
            person_key=f"aureus:{prior.id}",
            recorded_at=OBSERVED,
        )
        assert env.index.publish([record]) == 1
    if case.family == "unconfirmed":
        await media.failed_send()
    history = await media.add(history=True) if case.history else None
    if history and history.direction == "incoming":
        chat.store.mark_read([history.id])
    await media.drain()
    return history


async def _revise(media: CandidateMedia, history: InboxMessage | None) -> str | None:
    case, chat = media.case, media.chat
    if history:
        media.revise(history)
    await media.drain()
    pad_page(chat, case)
    return await publish_target(chat, case) if case.assertion else None


async def _prepare_without_restart(media: CandidateMedia) -> tuple[InboxMessage | None, str | None]:
    history = await _seed(media)
    media.chat.env.clock.advance(REVISED - OBSERVED)
    target = await _revise(media, history)
    media.chat.env.clock.advance(ASKED - REVISED)
    return history, target


def _script(media: CandidateMedia, current: InboxMessage, target: str | None) -> None:
    case, chat = media.case, media.chat
    organs = chat.env.organs
    answer = organs.call
    policy = media.reader.config

    async def call(request: OrganRequest) -> OrganResponse:
        if request.context.get("task") != "plan":
            return await answer(request)
        tools = {t.name for t in request.tools}
        assert (_TOOL in tools) == (policy.image_query_tool_enabled and policy.image_recall_enabled)
        if not case.tool or (
            request.tool_history and request.tool_history[-1].calls[0].name == _TOOL
        ):
            return await answer(request)
        organs.requests.append(request)
        if case.tool == "by_memory" and not request.tool_history:
            arguments = {"keywords": case.topic}
            if case.episode:
                arguments["kind"] = "episode"
            action = ToolCall("query_memory", "target", arguments)
        else:
            if case.tool == "by_memory":
                kind = "episode" if case.episode else "fact"
                body = request.tool_history[-1].results[0].content
                assert target and source_id(target) in body
                found = re.search(kind + r" memory_id=(t[a-f0-9]+)", body)
                assert found
                arguments = {"mode": case.tool, "memory_id": found[1]}
            elif case.tool == "by_text":
                arguments = {"mode": case.tool, "query": case.topic}
            else:
                path = f"attachment.{case.query_position}"
                assert f"图片记忆 m{current.id}" in request.prompt and path in request.prompt
                arguments = {"message_id": f"m{current.id}", "component_path": path}
            action = ToolCall(_TOOL, "lookup", arguments)
        return OrganResponse("planner", "", tool_calls=(action,))

    organs.call = call


def _bindings(media: CandidateMedia, history: InboxMessage | None) -> dict[str, str]:
    case = media.case
    found = {}
    with media.chat.store.read_connection() as conn:
        assert not conn.execute("SELECT 1 FROM memory_image_work WHERE attempts>0").fetchone()
        for row in conn.execute("SELECT * FROM memory_image_occurrences"):
            ref = occurrence_from_row(row)
            witness = ref.witness
            if not history or witness.location.row_id != str(history.id):
                continue
            pos = int(witness.location.path)
            if case.match:
                assert ref.state == "active" and witness.observed_at == OBSERVED
                assert witness.speaker_id == case.reporter
                picture = case.history[0 if case.family == "self" else pos]
                assert witness.digest == picture.digest
            source = MemorySource("aureus", "memory", "image_occurrences", (ref.id,))
            found[f"{case.key}/history/{pos}"] = source_id(source.encode())
    return found


def _check(
    media: CandidateMedia,
    requests: list[OrganRequest],
    history: InboxMessage | None,
    target: str | None,
    indexed: int,
) -> None:
    case = media.case
    status = media.chat.heart._conversation.recall.status
    calls = status.dispatches
    assert len(calls) == len(requests) == 2 + int(bool(case.tool)) + int(bool(target))
    assert [r.context["task"] for r in requests] == ["plan"] * (len(calls) - 1) + ["reply"]
    assert all(not r.vision_images and not r.media_bytes for r in requests)
    assert status.image_attempts == int(bool(case.tool))
    assert indexed == len(media.vectors)
    ids = _bindings(media, history)
    expected = tuple(ids[k] for k in case.expected)
    permitted = {ids[k] for k in case.permitted if k in ids}
    actual = (status.image_planner, status.image_replyer)
    assert status.image_status not in ("", "failed", "timeout", "waiting", "cancelled")
    assert status.image_queries <= frozen.QUERY_COUNT
    if target:
        assert source_id(target) in calls[-2].explicit
        assert source_id(target) in visible_text(requests[-2])
    for request, call in zip(requests, calls, strict=True):
        text = visible_text(request)
        assert not any(t in text for t in case.forbidden_text)
        assert not any(p.digest in text for p in case.current + case.history)
        for line in lines_in((request.prompt, *(v for _, v in request.preceding_messages))):
            identifier = source_id(line.key)
            assert identifier in call.sources and identifier in (*expected, *permitted)
    for request, sent, shown in zip(requests[-2:], calls[-2:], actual, strict=True):
        text = visible_text(request)
        lines = lines_in((request.prompt, *(v for _, v in request.preceding_messages)))
        assert all(key in text and key in sent.sources for key in shown)
        if case.independent:
            independent = MemorySource("fixture", "memory", "fact_claims", (case.key,))
            assert tuple(sent.sources) == (source_id(independent.encode()),)
            assert "木卫二观测定在周六" in text
        if not case.match:
            assert set(shown) <= permitted
            assert tuple(source_id(line.key) for line in lines) == shown
            if case.family == "disabled":
                assert case.history[0].scene in text
            continue
        assert expected == shown, (
            case.key,
            status.image_status,
            status.image_visual_status,
            status.image_excluded,
            status.image_queries,
        )
        [key] = expected
        if case.tool and sent.task == "plan":
            result = json.loads(request.tool_history[-1].results[0].content)
            assert result["status"] == "ok" and not result["truncated"]
            [hit] = result["hits"]
            assert hit["source"] == key and hit["match_kind"] == case.match
            assert hit["source_status"] == "active" and key in sent.explicit
            assert case.history[case.historical_position].scene in str(hit["observations"])
            continue
        [line] = lines
        assert line in text and source_id(line.key) == key and line.hit.match_kind == case.match
        assert "2026-11-09 10:30" in line and key in (sent.explicit if case.tool else sent.natural)
        if target:
            assert source_id(target) in line
            assert ("关联事件" if case.episode else "关联事实") in line
        if case.family == "self":
            assert "我已发送" in line and "关联发送回执" in line
        if case.family == "exact":
            author = "本轮发言者" if case.actor == case.reporter else "另一位发言者"
            assert author in line and f"附件{case.query_position + 1}" in line
        if case.family == "visual":
            assert "不能据此" in line and line.hit.similarity == pytest.approx(
                case.history[0].score
            )
        if case.family in ("visual", "text"):
            assert (case.revised_scene or case.history[0].scene) in text
        if case.evicted:
            assert not line.hit.encounters[0].available
    assert status.image_planner_chars <= (
        frozen.SHARED_CHARS if case.tool else frozen.PLANNER_CHARS
    )
    assert status.image_replyer_chars <= frozen.REPLYER_CHARS


def _report(media: CandidateMedia, requests: list[OrganRequest], indexed: int) -> dict[str, int]:
    case = media.case
    status = media.chat.heart._conversation.recall.status
    calls = status.dispatches
    metrics = {
        "positives": int(bool(case.match)),
        "controls": int(not case.match),
        "planner_chars": status.image_planner_chars,
        "replyer_chars": status.image_replyer_chars,
        "planner_tokens": tokens(requests[-2]),
        "replyer_tokens": tokens(requests[-1]),
        "earlier_tokens": sum(map(tokens, requests[:-2])),
        "requests": len(requests),
        "image_tools": status.image_attempts,
        "memory_tools": int(case.tool == "by_memory"),
        "index_preparations": indexed,
        "episode_preparations": int(case.episode),
        "queries": status.image_queries,
        "exact_candidates": status.image_exact_candidates,
        "visual_candidates": status.image_visual_candidates,
        "elapsed_ms": status.image_elapsed_ms,
        "fit_ms": status.image_fit_ms,
        "late": int(status.image_late),
    }
    row = {
        "key": case.key,
        "planner": status.image_planner,
        "replyer": status.image_replyer,
        "planner_all": calls[-2].sources,
        "replyer_all": calls[-1].sources,
        "status": status.image_status,
        "visual": status.image_visual_status,
        "excluded": status.image_excluded,
        **metrics,
    }
    print("\nT12", json.dumps(row, separators=(",", ":")))
    return metrics


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.key)
async def test_frozen_image_journey(
    tmp_path: Path, case: Case, monkeypatch: pytest.MonkeyPatch, totals: Counter[str]
) -> None:
    config = MemoryConfig(image_recall_enabled=case.family != "disabled")
    assert MAX_RECALL_CHARS == frozen.AUTOMATIC_CHARS
    assert (config.heuristic_max_results, config.max_recall_chars) == (
        frozen.ITEMS,
        frozen.SHARED_CHARS,
    )
    assert (config.image_query_count, config.image_candidate_limit, config.image_result_limit) == (
        frozen.QUERY_COUNT,
        frozen.CANDIDATES,
        frozen.RESULTS,
    )
    assert (config.image_planner_chars, config.image_replyer_chars) == (
        frozen.PLANNER_CHARS,
        frozen.REPLYER_CHARS,
    )
    async with _runtime(tmp_path, case, OBSERVED, config) as media:
        history = await _seed(media)
        indexed = media.indexed
    async with _runtime(tmp_path, case, REVISED, config) as media:
        target = await _revise(media, history)
        indexed += media.indexed
    async with _runtime(tmp_path, case, ASKED, config) as media:
        media.prefetch(monkeypatch)
        current = await media.add(history=False)
        await media.drain()
        _script(media, current, target)
        index = media.chat.env.index
        reinforce = AsyncMock(wraps=index.reinforce_recall)
        monkeypatch.setattr(index, "reinforce_recall", reinforce)
        requests = await dispatch(media.chat, current)
        _check(media, requests, history, target, indexed + media.indexed)
        counts = Counter(key for call in reinforce.await_args_list for key in call.args[0])
        assert all(c == 1 for c in counts.values())
        assert {source_id(k) for k in counts} == {
            k
            for call in media.chat.heart._conversation.recall.status.dispatches
            for k in call.sources
        }
        totals.update(_report(media, requests, indexed + media.indexed))


@pytest.mark.parametrize("recognition", [False, True])
async def test_direct_with_pending_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, recognition: bool
) -> None:
    """Keep acquisition pending throughout dispatch, with or without a blocked recognizer."""
    case = replace(_CASES["E1"], history=(frozen.Picture("E1"),))
    async with _runtime(tmp_path, case, OBSERVED, MemoryConfig()) as media:
        history, _ = await _prepare_without_restart(media)
        chat = media.chat
        media.prefetch(monkeypatch)
        release, started, acquiring = asyncio.Event(), asyncio.Event(), asyncio.Event()
        run = media.worker.run_slice

        async def blocked() -> int:
            acquiring.set()
            await release.wait()
            return await run()

        async def describe(_: Perception, item: MediaReference, data: bytes, mime: str) -> str:
            started.set()
            await release.wait()
            return "稍后完成的说明"

        monkeypatch.setattr(media.worker, "run_slice", blocked)
        worker = ImageDescriptionWorker(chat.store, media.read, describe=describe)
        current = await media.add(history=False)
        try:
            if recognition:
                _submit(worker, current)
                await asyncio.wait_for(started.wait(), 5)
            requests = await asyncio.wait_for(dispatch(chat, current), 5)
            assert acquiring.is_set() and not release.is_set() and media.worker.due()
            with chat.store.read_connection() as conn:
                assert (
                    conn.execute("SELECT count(*) FROM memory_image_occurrences").fetchone()[0] == 1
                )
            assert all("稍后完成的说明" not in visible_text(r) for r in requests)
            _check(media, requests, history, None, media.indexed)
        finally:
            release.set()
            await asyncio.wait_for(worker.wait(), 5)
        if recognition:
            saved = chat.store.get_visible_image(current.conversation, current.id, 0)
            assert saved and saved[2] and saved[2].value == "稍后完成的说明"


@pytest.mark.parametrize(
    ("option", "enabled", "key", "planner", "replyer"),
    [
        ("write", False, "E5", False, False),
        ("self", False, "S5", False, False),
        ("stickers", False, "S6", False, False),
        ("local_compensation", False, "T6", False, False),
        ("recall", False, "E5", False, False),
        ("auto_recall", False, "E5", False, False),
        ("auto_recall", False, "T8", True, True),
        ("exact_recall", False, "E5", False, False),
        ("similar_recall", False, "V5", False, False),
        ("text_recall", False, "T6", False, False),
        ("query_tool", False, "E5", True, True),
        ("replyer", False, "E5", True, False),
        ("sticker_auto", False, "S6", False, False),
        ("sticker_auto", True, "S6", True, True),
    ],
)
async def test_independent_switches(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    option: str,
    enabled: bool,
    key: str,
    planner: bool,
    replyer: bool,
) -> None:
    case = _CASES[key]
    if option == "sticker_auto":
        case = replace(case, query="[图片]")
    config = MemoryConfig.model_validate({f"image_{option}_enabled": enabled})
    async with _runtime(tmp_path, case, OBSERVED, config) as media:
        history, _ = await _prepare_without_restart(media)
        media.prefetch(monkeypatch)
        current = await media.add(history=False)
        await media.drain()
        _script(media, current, None)
        requests = await dispatch(media.chat, current)
        status = media.chat.heart._conversation.recall.status
        ids = _bindings(media, history)
        acquiring = option not in {"write", "self", "stickers"} or enabled
        assert bool(ids) == acquiring
        for request, call, actual, allowed in zip(
            requests[-2:],
            status.dispatches[-2:],
            (status.image_planner, status.image_replyer),
            (planner, replyer),
            strict=True,
        ):
            assert actual == (tuple(ids.values()) if allowed else ())
            text = visible_text(request)
            for identifier in ids.values():
                assert (identifier in text) == (identifier in call.sources) == allowed
            assert not any(t in text for t in case.forbidden_text)
            if option in {"write", "recall", "exact_recall"}:
                assert case.history[0].scene in text


@pytest.mark.parametrize("enabled", [False, True])
async def test_resolved_forward_acquisition(tmp_path: Path, enabled: bool) -> None:
    config = MemoryConfig(image_forwards_enabled=enabled)
    async with _runtime(tmp_path, _CASES["N06b"], OBSERVED, config) as media:
        store = media.chat.store
        card = MessageComponent("forward", 0, text=FORWARD_UNAVAILABLE, forward_id="outer")
        row = save(store, replace(message(), content=FORWARD_UNAVAILABLE, components=(card,)))
        outer = [{"name": "甲", "content": [{"type": "image", "data": {"file": _PHOTO.file_id}}]}]
        apply_forward_data(store, row, {"outer": outer}, lambda: True)
        await media.drain()
        with store.read_connection() as conn:
            origins = [r[0] for r in conn.execute("SELECT origin FROM memory_image_occurrences")]
            assert origins == (["forward"] if enabled else [])


@pytest.mark.parametrize("enabled", [False, True])
async def test_late_compensation_budget(tmp_path: Path, enabled: bool) -> None:
    case = replace(_CASES["R1"], history=(frozen.Picture("R1"),))
    config = MemoryConfig(image_paid_compensation_enabled=enabled)
    async with _runtime(tmp_path, case, OBSERVED, config) as media:
        chat = media.chat
        chat.env.people.meet("qq", case.actor, "小林")
        history = await media.add(history=True)
        await media.drain()
        pad_page(chat, case)
        source = chat.runner.source
        assert source
        window = source.next_window(2)
        assert window and window.messages[0].message_id == "R1-history"
        window, delta = validate_candidates(_EMPTY, window)
        assert chat.env.index.commit_summary(window, delta, source.check_window)
        chat.env.clock.advance(REVISED - OBSERVED)
        note = InboxImageNote("vlm_direct", "迟到的场景说明")
        assert chat.store.save_image_note(history.id, history.perception, 0, note)
        await media.drain()
        with chat.store.read_connection() as conn:
            [row] = conn.execute(
                "SELECT attempts,attempt_limit FROM memory_image_work WHERE stage='compensate'"
            )
            assert tuple(row) == (0, config.consolidation_attempt_limit if enabled else 0)


def _elapsed(start: float) -> float:
    return round((timing_now() - start) * 1000, 3)


def _indexed_reads(media: CandidateMedia, current: InboxMessage, target: str) -> None:
    """Explain the actual statements traced from the production digest and reverse paths."""
    store = media.chat.store
    with store.write_tx("test.distractors") as conn:
        for i in range(1000):
            record_occurrence(conn, _picture(i + 100, f"unrelated-{i}"), OBSERVED)
    with store.read_connection() as conn:
        population = conn.execute("SELECT count(*) FROM memory_image_occurrences").fetchone()[0]
        assert population == 1002
        picture = media.worker.source.capture(
            current, 0, "attachment", purpose="recall", connection=conn
        )
        assert picture and picture.digest
        fact = ImageTarget("fact", str(MemorySource.decode(target).key[0]))
        scope = (current.conversation.language_scope_key(), current.perception.visibility)
        context = media.reader._context(conn, scope, lambda: False)
        assert context
        for query, kind, condition, index, expected in (
            (
                ImageQuery(pictures=(picture,), incoming=(picture,)),
                "exact",
                "FROM memory_image_occurrences WHERE digest=",
                "ix_image_digest",
                2,
            ),
            (
                ImageQuery("by_memory", target=fact),
                "linked",
                "l.target_type=json_extract",
                "ix_image_link_target",
                1,
            ),
        ):
            statements: list[str] = []
            conn.set_trace_callback(statements.append)
            start = timing_now()
            result = search_images(query, context, from_config(media.reader.config))
            elapsed = _elapsed(start)
            conn.set_trace_callback(None)
            assert result.status == "ok"
            [hit] = result.hits
            assert hit.match_kind == kind and hit.digest == picture.digest
            [entry] = hit.encounters
            assert entry.ref.witness.message_id == "R1-history"
            [lookup] = (sql for sql in statements if condition in sql)
            plan = [row[3] for row in conn.execute("EXPLAIN QUERY PLAN " + lookup)]
            assert any("SEARCH" in detail and index in detail for detail in plan)
            if kind == "linked":
                reads = [sql for sql in statements if "FROM memory_image_occurrences" in sql]
                assert reads
                for sql in dict.fromkeys(reads):
                    plan.extend(row[3] for row in conn.execute("EXPLAIN QUERY PLAN " + sql))
                assert any(
                    "SEARCH memory_image_occurrences USING INTEGER PRIMARY KEY" in detail
                    for detail in plan
                )
            assert all("SCAN memory_image_occurrences" not in detail for detail in plan)
            rows = len(conn.execute(lookup).fetchall())
            assert rows == expected
            print(
                "\nT12-index",
                json.dumps(
                    {
                        "kind": kind,
                        "population": population,
                        "rows": rows,
                        "ms": elapsed,
                        "plan": plan,
                        "statements": len(statements),
                    }
                ),
            )


async def test_indexed_lookups(tmp_path: Path) -> None:
    case = replace(_CASES["R1"], current=(frozen.Picture("R1"),))
    async with _runtime(tmp_path, case, OBSERVED, MemoryConfig()) as media:
        _, target = await _prepare_without_restart(media)
        assert target
        current = await media.add(history=False)
        await media.drain()
        await asyncio.to_thread(_indexed_reads, media, current, target)


async def test_bounded_candidates_and_queue(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    _, query = await rig.add("query", archive=False)
    records = 64
    start = timing_now()
    for i in range(records):
        await rig.add(str(i), 0.81 + 0.002 * i)
    prepared = _elapsed(start)
    start = timing_now()
    result = await asyncio.to_thread(rig.search, query, limit=frozen.CANDIDATES)
    searched = _elapsed(start)
    assert result.scanned == records and result.peak == frozen.CANDIDATES
    assert [key for key, _ in result.scores] == [
        frozen.Picture(str(i)).digest
        for i in range(records - 1, records - 1 - frozen.CANDIDATES, -1)
    ]
    for i in range(records):
        save(rig.store, message(_PHOTO, route=replace(_GROUP, message_id=f"queued-{i}")))
    with rig.store.read_connection() as conn:
        [queued] = conn.execute(
            "SELECT count(*) FROM memory_image_work WHERE state='pending' AND stage='acquire'"
        ).fetchone()
        assert queued == records
    start = timing_now()
    slices = [await rig.worker.run_slice() for _ in range(records // 4 + 1)]
    assert slices == [4] * (records // 4) + [0]
    print(
        "\nT12-bounds",
        json.dumps(
            {
                "prepared_ms": prepared,
                "search_ms": searched,
                "scanned": result.scanned,
                "peak": result.peak,
                "queued": queued,
                "slice_peak": max(slices),
                "drain_ms": _elapsed(start),
                "preparations": len(rig.inputs),
            }
        ),
    )
