"""Require each ranked channel to identify the same eligible observation before clipping."""

from contextlib import closing
from dataclasses import replace
from datetime import timedelta

import pytest

from aureus.common.sqlite import open_connection
from aureus.memory import MemoryHit, MemorySource, parse_delta
from aureus.memory.recall_ranking import lexical_percentiles
from tests.heartbeat.test_memory_summary import Rig, _answer
from tests.heartbeat.test_memory_summary import rig as rig
from tests.memory.test_fact_supports import _TEXT, _VALUE, _add, _publish


@pytest.fixture(autouse=True)
def _access(rig: Rig) -> None:
    rig.index.summary_scope_allowed = rig.source.allows_scope
    rig.index.summary_person_for_claim = lambda *_: 9


@pytest.mark.asyncio
@pytest.mark.parametrize("rig", [True], indirect=True)
async def test_independent_proof_date_owner_and_recheck(rig: Rig) -> None:
    index = rig.index
    first = rig.clock.now()
    window = _add(rig, "early")
    rig.clock.advance(timedelta(days=3))
    delta = parse_delta(_answer(_VALUE, _TEXT, message="early"), window)
    assert index.commit_summary(window, delta, rig.source.check_window)
    rig.clock.advance(timedelta(days=7))
    last = rig.clock.now()
    assert _publish(rig, "late") == 0
    batch = index.knowledge_missing("local")
    await index.publish_knowledge_vectors("local", batch, [(1.0,)] * len(batch))
    [old] = index.search(
        (), (), 1, summary_scope=rig.scope, fact_only=True, since=first, before=last
    )
    [new] = index.search((), (), 1, summary_scope=rig.scope, person_key="aureus:9")
    [vector] = index.search_knowledge_vectors(
        "local",
        (1.0,),
        1,
        summary_scope=rig.scope,
        fact_only=True,
        since=first,
        before=last,
        person_keys=("aureus:9",),
    )
    [graph] = index.search_graph_recall(
        ("阿青",), 1, summary_scope=rig.scope, before=last, person_keys=("aureus:9",)
    )
    for hit in (old, vector, graph):
        assert hit.owner_key == "aureus:9" and not hit.is_shared_fact
        assert hit.recorded_at == first and hit.evidence[0].reference == "early"
    assert new.source == old.source and new.recorded_at == last
    assert new.evidence[0].reference == "late"
    hits = [old, new, graph, vector]
    assert index.recheck_summary_hits(hits, rig.scope) == hits
    assert not index.search((), (), 1, summary_scope=rig.scope, person_key="aureus:8")
    assert not index.search((_VALUE,), (), 1, summary_scope=lambda _: False)
    assert not index.search_knowledge_vectors(
        "local", (1.0,), 1, summary_scope=rig.scope, person_keys=("aureus:8",)
    )
    assert not index.search_graph_recall(("阿青",), 1, summary_scope=rig.scope, before=first)
    rig.inbox.mark_recalled(rig.key, "early")
    assert index.recheck_summary_hits(hits, rig.scope) == [new]
    assert not index.search((), (), 1, summary_scope=rig.scope, before=last)
    assert not index.search_knowledge_vectors(
        "local", (1.0,), 1, summary_scope=rig.scope, before=last
    )
    assert not index.search_graph_recall(("阿青",), 1, summary_scope=rig.scope, before=last)
    index.summary_person_for_claim = lambda *_: 8
    assert not index.recheck_summary_hits([new], rig.scope)


def test_undated_unlinked_person_is_not_a_shared_answer(rig: Rig) -> None:
    rig.index.summary_person_for_claim = None
    assert _publish(rig, "unknown") == 1
    with closing(open_connection(rig.path)) as conn, conn:
        conn.execute("UPDATE memory_fact_supports SET observed_at=NULL")
    [hit] = rig.index.search(("居住地点",), (), 1, summary_scope=rig.scope, fact_only=True)
    assert not hit.owner_key and not hit.is_shared_fact and hit.recorded_at is None
    assert not rig.index.search(
        ("居住地点",),
        (),
        1,
        summary_scope=rig.scope,
        fact_only=True,
        before=rig.clock.now() + timedelta(days=1),
    )
    assert not rig.index.search(
        ("居住地点",),
        (),
        1,
        summary_scope=rig.scope,
        fact_only=True,
        window_person_keys=("aureus:9",),
    )


def test_duplicate_branch_evidence_cannot_merge_unrelated_sources(rig: Rig) -> None:
    hit = MemoryHit(
        None, rig.clock.now(), "", "same", MemorySource("a", "memory", "fact_claims", (1,))
    )
    other = replace(hit, source=MemorySource("b", "memory", "fact_claims", (1,)))
    preferred = replace(hit, first_person=(9, ("aureus:9",)))
    assert rig.index.fuse_recall([hit, other], [preferred], [], 2) == [preferred, other]
    assert rig.index.fuse_recall([other, hit, hit], [], [], 2) == [other, hit]
    assert lexical_percentiles([other, hit, replace(other, sparse_score=-5)]) == {
        ("fact_claims", 0.0): 0.0,
        ("fact_claims", -5.0): 1.0,
    }
