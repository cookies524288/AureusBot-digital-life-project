"""Exercise paid-stage boundaries through the real Inbox and writer with fake organs."""

import asyncio
from dataclasses import replace
from datetime import timedelta
from sqlite3 import Connection

import pytest

from aureus.heartbeat.fact_deduplication import deduplicate
from aureus.heartbeat.memory_summary_source import partition_for
from aureus.heartbeat.summary_jobs import SummaryJobs
from aureus.memory import SummaryDelta, SummaryWindow, parse_delta
from aureus.memory.fact_comparisons import restore_comparisons
from aureus.memory.summary_work import (
    WorkItem,
    checkpoint_delta,
    get_work,
    prepare_checkpoint,
    record_dispatch,
    refs_for,
    reserve_window,
    restore_checkpoint,
)
from aureus.organs import CallPurpose, ModelPreference, OrganRequest, OrganResponse
from tests.heartbeat.test_memory_summary import Rig, _answer
from tests.heartbeat.test_memory_summary import rig as rig

_SOURCE = "我住在晴桂巷。"
_VOTE = '{"decisions":[{"fact_id":"f1","action":"reuse","target_id":"c1"}]}'


async def _validated(rig: Rig, *, exact: bool = False) -> tuple[SummaryWindow, SummaryDelta]:
    rig.index.summary_scope_allowed = rig.source.allows_scope
    rig.index.summary_person_for_claim = lambda *_: 8
    rig.add("m1", _SOURCE)
    rig.add("m2", "合成的上下文")
    first = rig.window()
    delta = parse_delta(_answer("晴桂巷", _SOURCE), first)
    assert rig.index.commit_summary(first, delta, rig.source.check_window)
    rig.clock.advance(timedelta(minutes=1))
    rig.add("m3", _SOURCE)
    rig.add("m4", "合成的上下文")
    window = rig.window()
    proposal = _answer("晴桂巷", _SOURCE, message="m3")
    delta = parse_delta(proposal if exact else proposal.replace("地点是", "地点位于"), window)
    now = rig.clock.now()

    def save(conn: Connection) -> WorkItem:
        work = reserve_window(
            conn, partition_for(window.scope), window.start, refs_for(window), now
        )
        charged = record_dispatch(conn, work, now, 2)
        return checkpoint_delta(conn, charged, prepare_checkpoint(charged, window, delta), now)

    work = await SummaryJobs(rig.timeline, rig.clock).update(save)
    return replace(window, work=work), delta


def _read(rig: Rig, window: SummaryWindow) -> WorkItem:
    assert window.work
    with rig.index.read_connection() as conn:
        return get_work(conn, window.work.key)


@pytest.mark.asyncio
@pytest.mark.parametrize("rig", [True], indirect=True)
async def test_resume_vote_reuses_validated_proposal_and_embedding(rig: Rig) -> None:
    window, delta = await _validated(rig)
    jobs = SummaryJobs(rig.timeline, rig.clock)
    space = "synthetic-space"
    items = [item for item in rig.index.knowledge_missing(space) if item.kind == "fact"]
    assert len(items) == 1
    await rig.index.publish_knowledge_vectors(space, items, [(0.0, 1.0)])
    calls: list[str] = []

    async def call(request: OrganRequest) -> OrganResponse:
        assert window.work and rig.index.active_summary_work == window.work.key
        assert request.purpose == CallPurpose.OPTIONAL
        calls.append(request.organ_id)
        if request.embedding_inputs:
            assert request.embedding_inputs == (delta.facts[0].text,)
            return OrganResponse(
                request.organ_id, "", metadata={"embedding_space": space}, embeddings=((0.0, 1.0),)
            )
        assert request.model_preference == ModelPreference.CHEAPEST
        assert request.context == {"task": "fact_deduplication"}
        assert "c1" in request.prompt and window.previous_facts[0].revision not in request.prompt
        return OrganResponse(
            request.organ_id, _VOTE if len(calls) == 3 else _VOTE.replace("c1", "c9")
        )

    async def run() -> tuple[SummaryWindow, SummaryDelta] | str:
        return await deduplicate(
            rig.source,
            window,
            delta,
            call,
            ModelPreference.CHEAPEST,
            lambda: True,
            jobs,
            rig.clock,
            rig.runner.config.model_copy(update={"knowledge_vector_enabled": True}),
            knowledge_space=lambda: space,
        )

    assert await run() == "format"
    assert rig.index.active_summary_work is None
    assert calls == ["text_embedding", "summarizer"]
    rig.index.close()
    rig.index.open()
    work = _read(rig, window)
    assert (work.state, work.stage, work.field) == ("pending", "validated", "decisions")
    assert work.attempts == 3 and work.stage_attempts == 1
    assert restore_comparisons(work).vector_ids == ((1,),)
    rig.clock.advance(timedelta(minutes=1))
    restored = restore_checkpoint(work, window)
    assert restored
    window, delta = restored
    result = await run()
    assert not isinstance(result, str)
    window, delta = result
    [decision] = window.decisions
    assert (decision.action, decision.target, decision.revision) == (
        "reuse",
        1,
        window.previous_facts[0].revision,
    )
    assert window.work and (window.work.stage, window.work.attempts) == ("deduplicated", 4)
    assert await run() == result
    assert calls == ["text_embedding", "summarizer", "summarizer"]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["exact", "disabled", "missing", "withdrawn", "interrupted"])
async def test_no_unadmitted_comparison(rig: Rig, mode: str) -> None:
    window, delta = await _validated(rig, exact=mode == "exact")
    config = rig.runner.config.model_copy(
        update={"semantic_deduplication_enabled": mode != "disabled"}
    )
    if mode == "withdrawn":
        rig.source.allows = lambda _: False
    jobs = SummaryJobs(rig.timeline, rig.clock)
    idle = True

    async def call(_: OrganRequest) -> OrganResponse:
        nonlocal idle
        assert mode == "interrupted"
        idle = False
        return OrganResponse("summarizer", _VOTE)

    run = deduplicate(
        rig.source,
        window,
        delta,
        call,
        ModelPreference.CHEAPEST,
        lambda: idle,
        jobs,
        rig.clock,
        config,
        has_summarizer=mode != "missing",
    )
    if mode == "interrupted":
        with pytest.raises(asyncio.CancelledError):
            await run
        work = _read(rig, window)
        assert work.reason == "cancelled" and work.stage == "validated" and work.attempts == 2
        assert rig.index.active_summary_work is None
        return
    result = await run
    assert _read(rig, window).attempts == 1
    if mode == "exact":
        assert not isinstance(result, str) and result[0].decisions[0].target == 1
    elif mode == "disabled":
        assert result == (window, delta)
    elif mode == "withdrawn":
        assert result == "source_changed" and _read(rig, window).checkpoint is None
    else:
        assert result == "no_summarizer" and _read(rig, window).stage == "validated"
