"""D518: source-bound, dated reconstructions never stand in for lived actions."""

import json
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from aureus.common.sqlite import open_connection
from aureus.heartbeat.conversation_episodes import ConversationEpisodes
from aureus.memory import HistoricalMemory, MemoryEvidence, MemoryHit, MemorySource
from aureus.memory.conversation_episodes import (
    MAX_CHARS,
    SIGNATURE,
    EpisodeBatch,
    EpisodeSource,
    group_paragraphs,
    project_groups,
)
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from tests.heartbeat.test_memory_summary import Rig
from tests.heartbeat.test_memory_summary import rig as rig
from tests.memory.test_fact_supports import _FACT, _VALUE, _add, _publish, _versioned

_PREFERENCE = ModelPreference.CHEAPEST


def _proposal(*indices: int) -> str:
    return json.dumps({"episodes": [{"paragraph_indices": indices}]})


def test_every_proposed_event_needs_connected_sources() -> None:
    stamp = datetime(2026, 12, 1, tzinfo=UTC)
    one = EpisodeSource(
        1,
        ("group", "group"),
        "summary",
        1,
        "proof",
        "revision",
        "合成事实",
        stamp,
        stamp,
        ("a",),
        (),
    )
    middle = replace(one, identifier=2, participants=("a", "b"))
    last = replace(one, identifier=3, participants=("b",))
    [batch] = group_paragraphs([last, one, middle])
    assert batch.sources == (one, middle, last)
    event = project_groups(batch.sources, _proposal(1, 2, 3), SIGNATURE).episodes[0]
    assert event.participants == ("a", "b")
    for bad in (
        _proposal(1, 3),
        _proposal(1, 1),
        _proposal(3, 1),
        _proposal(4),
        _proposal(),
        '{"episodes":[{"paragraph_indices":[1],"participants":["虚构"]}]}',
        '{"episodes":[{"paragraph_indices":[1],"date":"2025-01-01"}]}',
        '{"episodes":[{"paragraph_indices":[1],"title":"虚构描述"}]}',
        '{"episodes":[{"paragraph_indices":[1]},{"paragraph_indices":[1]}]}',
    ):
        with pytest.raises(ValueError):
            project_groups(batch.sources, bad, SIGNATURE)
    full = replace(middle, identifier=1, text="字" * MAX_CHARS)
    assert len(group_paragraphs([full, replace(one, identifier=2), last])) == 3
    day = timedelta(days=1)
    with pytest.raises(ValueError):
        project_groups(
            [
                one,
                replace(middle, start=stamp + day, end=stamp + day),
                replace(last, start=stamp + day * 2, end=stamp + day * 2, participants=("a",)),
            ],
            _proposal(1, 3),
            SIGNATURE,
        )


def _worker(rig: Rig) -> ConversationEpisodes:
    rig.index.summary_scope_allowed = rig.source.allows_scope
    rig.index.summary_person_for_claim = lambda *_: 9
    return ConversationEpisodes(rig.index, rig.runner.config, rig.clock, rig.timeline)


async def _segment(worker: ConversationEpisodes, batch: EpisodeBatch) -> bool:
    async def call(request: OrganRequest) -> OrganResponse:
        assert (
            request.organ_id == "summarizer" and request.context["task"] == "conversation_episodes"
        )
        assert "aureus:9" not in batch.prompt()
        return OrganResponse(request.organ_id, _proposal(*range(1, len(batch.sources) + 1)))

    return await worker.run(call, _PREFERENCE, prepared=batch, available=lambda: True)


def _search(rig: Rig, term: str = _VALUE) -> list[MemoryHit]:
    return rig.index.search([term], (), 8, kind="episode", summary_scope=rig.scope)


@pytest.mark.parametrize("rig", [True], indirect=True)
@pytest.mark.asyncio
async def test_temporal_projection(rig: Rig) -> None:
    worker = _worker(rig)
    first = rig.clock.now()
    initial, delta = _versioned(_add(rig, "first"), "first")
    assert rig.index.commit_summary(initial, delta, rig.source.check_window)
    batch = await worker.prepare()
    assert batch and len(batch.sources) == 2
    prior = rig.index.summary_reference(rig.scope)
    rig.clock.advance(timedelta(days=31))
    assert await _segment(worker, batch)
    assert prior == rig.index.summary_reference(rig.scope)
    [event] = _search(rig)
    assert event.actor_label == "会话事件" and event.source and event.evidence
    assert event.recorded_at == first and _VALUE in event.text
    assert rig.index.recheck_summary_hits([event], rig.scope) == [event]
    [by_person] = rig.index.search(
        [],
        (),
        1,
        kind="episode",
        summary_scope=rig.scope,
        person_key="aureus:9",
        since=first,
        before=first + timedelta(days=1),
    )
    assert by_person.source == event.source and by_person.text == event.text
    assert not rig.index.search(
        [_VALUE], (), 1, kind="episode", summary_scope=rig.scope, person_key="aureus:8"
    )
    assert not rig.index.search(
        [_VALUE], (), 1, kind="episode", summary_scope=rig.scope, since=first + timedelta(days=1)
    )
    detail = rig.index.summary_resource(event.source, rig.source.allows_scope)
    assert (
        detail
        and detail.received_at == rig.clock.now()
        and detail.valid_from == detail.valid_to == first
    )
    correction = "更正，我搬到梧桐路。"
    rig.add("updated", correction)
    rig.add("extra", "合成上下文")
    window, delta = _versioned(rig.window(), "updated", "梧桐路", correction, 1)
    assert rig.index.commit_summary(window, delta, rig.source.check_window)
    assert not rig.index.search([_VALUE], (), 8, summary_scope=rig.scope)
    [historical] = _search(rig)
    assert historical.source == event.source and historical.text == event.text
    earlier = rig.index.search(
        [_VALUE], (), 8, summary_scope=rig.scope, since=first, before=first + timedelta(days=1)
    )
    assert any(hit.source == _FACT for hit in earlier)
    assert rig.index.recheck_summary_hits(earlier, rig.scope) == earlier
    rig.source.allows = lambda _: False
    assert not _search(rig)
    assert not rig.index.recheck_summary_hits([event], rig.scope)


@pytest.mark.asyncio
async def test_rebuild_equivalence(rig: Rig) -> None:
    worker = _worker(rig)
    assert _publish(rig, "one") == 1
    batch = await worker.prepare()
    assert batch and await _segment(worker, batch)
    [event] = _search(rig)
    assert event.source
    assert not await _worker(rig).prepare()
    allows = rig.source.allows_scope
    resources, count, _ = rig.index.browse_text_resources(
        "", "episodes", "", "", 0, 10, can_show_summary=allows
    )
    assert count == 1
    stale = resources[0]["removal_version"]
    plan = rig.index.preview_lifecycle(event.source, "disable", None, allows, lambda: True)
    assert plan and rig.index.apply_lifecycle(
        str(plan["plan_id"]), allows, lambda: True, undo=False
    )
    assert not _search(rig)
    assert rig.index.apply_lifecycle(str(plan["plan_id"]), allows, lambda: True, undo=True)
    [restored] = _search(rig)
    assert (restored.source, restored.text, restored.evidence) == (
        event.source,
        event.text,
        event.evidence,
    )
    identifier = event.source.key[0]
    assert isinstance(identifier, int)
    assert not rig.index.permanently_remove([("summary_delta", identifier, stale)], allows)
    [item], _, _ = rig.index.browse_text_resources(
        "", "episodes", "", "", 0, 10, can_show_summary=allows
    )
    assert rig.index.permanently_remove(
        [("summary_delta", identifier, item["removal_version"])], allows
    )
    assert not _search(rig)
    assert not await _worker(rig).prepare()
    assert rig.index.summary_resource(_FACT, allows)
    with closing(open_connection(rig.path)) as conn:
        assert not list(conn.execute("PRAGMA foreign_key_check"))


@pytest.mark.asyncio
async def test_recheck_late_revocation_and_organ_cap(rig: Rig) -> None:
    worker = _worker(rig)
    assert _publish(rig, "one") == 1
    count = 0

    async def bad(request: OrganRequest) -> OrganResponse:
        nonlocal count
        count += 1
        return OrganResponse(request.organ_id, _proposal(932))

    for _ in range(worker.config.consolidation_attempt_limit):
        batch = await worker.prepare()
        assert batch and not await worker.run(
            bad, _PREFERENCE, prepared=batch, available=lambda: True
        )
        rig.clock.advance(timedelta(minutes=1))
    assert count == worker.config.consolidation_attempt_limit
    assert not await _worker(rig).prepare()
    assert not _search(rig)


@pytest.mark.asyncio
async def test_current_deadline_and_source_removal(rig: Rig) -> None:
    worker = _worker(rig)
    first = rig.clock.now()
    assert _publish(rig, "today") == 1
    allows = rig.source.allows_scope
    [stale], _, _ = rig.index.browse_text_resources(
        "", "fact_claims", "", "", 0, 10, can_show_summary=allows
    )
    with closing(open_connection(rig.path)) as conn, conn:
        conn.execute(
            "UPDATE memory_fact_supports SET time_qualifier=?", (first.date().isoformat(),)
        )
    batch = await worker.prepare()
    assert batch and await _segment(worker, batch)
    assert not rig.index.permanently_remove([("summary", 1, stale["removal_version"])], allows)
    active = rig.index.search([_VALUE], (), 8, summary_scope=rig.scope, fact_only=True)
    assert active
    rig.clock.advance(timedelta(days=1))
    assert not rig.index.search([_VALUE], (), 8, summary_scope=rig.scope)
    assert not rig.index.search_graph_recall([_VALUE], 4, summary_scope=rig.scope)
    assert not rig.index.recheck_summary_hits(active, rig.scope)
    assert _search(rig)
    assert rig.index.search(
        [_VALUE], (), 8, summary_scope=rig.scope, since=first, before=rig.clock.now()
    )
    detail = rig.index.summary_resource(_FACT, allows)
    assert detail and not detail.is_recallable
    [current], _, _ = rig.index.browse_text_resources(
        "", "fact_claims", "", "", 0, 10, can_show_summary=allows
    )
    assert not current["is_recallable"]
    assert rig.index.permanently_remove([("summary", 1, current["removal_version"])], allows)
    assert not _search(rig)
    with closing(open_connection(rig.path)) as conn:
        assert not list(conn.execute("PRAGMA foreign_key_check"))
        assert not list(conn.execute("SELECT 1 FROM memory_conversation_episodes"))


@pytest.mark.asyncio
async def test_refresh_changed_source_only(rig: Rig) -> None:
    worker = _worker(rig)
    allows = rig.source.allows_scope
    assert _publish(rig, "original") == 1
    batch = await worker.prepare()
    assert batch and await _segment(worker, batch)
    [event] = _search(rig)
    plan = rig.index.preview_lifecycle(_FACT, "correct", "维护者核准的湖心岛", allows, lambda: True)
    assert plan and rig.index.apply_lifecycle(
        str(plan["plan_id"]), allows, lambda: True, undo=False
    )
    assert not _search(rig)
    assert not rig.index.recheck_summary_hits([event], rig.scope)
    later = await worker.prepare()
    assert later and len(later.sources) == 1 and later.sources[0].entry == 1
    assert later.fingerprint != batch.fingerprint
    assert await _segment(worker, later)
    assert not _search(rig)
    assert _search(rig, "湖心岛")
    assert not await _worker(rig).prepare()
    rig.inbox.mark_recalled(rig.key, "original")
    assert not _search(rig, "湖心岛")


def test_imported_paragraph_projects_sessionless_event(rig: Rig) -> None:
    when = rig.clock.now()
    proof = MemorySource("external", "memory", "paragraphs", (123,))
    event = MemorySource("external", "memory", "episodes", (45,))
    rig.index.publish(
        [
            HistoricalMemory(proof, "梧桐公园散步", recorded_at=when),
            HistoricalMemory(
                event,
                "午后散步",
                recorded_at=when,
                evidence=(MemoryEvidence("paragraph", "123", proof),),
            ),
        ]
    )
    [direct] = _search(rig, "午后")
    [projected] = _search(rig, "梧桐")
    assert direct.source == projected.source == event and projected.evidence[0].source == proof
    rig.index.publish(
        [HistoricalMemory(proof, "梧桐公园散步", recorded_at=when, status="inactive")]
    )
    assert not _search(rig, "午后") and not _search(rig, "梧桐")
