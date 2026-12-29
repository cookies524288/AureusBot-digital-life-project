"""D401 checks lookup work with real scoped originals, independent of timings."""

import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import timedelta

import pytest

from aureus.memory import LifecycleAction, MemorySource, SummaryScope, parse_delta
from aureus.memory.knowledge_vectors import KnowledgeItem
from aureus.memory.summary_protocol import SummaryEvidence
from tests.heartbeat.test_memory_summary import Rig, _answer
from tests.heartbeat.test_memory_summary import rig as rig


def _pair(rig: Rig, paragraph: str, edges: tuple[tuple[str, str], tuple[str, str]]) -> None:
    facts, relations = [], []
    for index, (author, place) in enumerate(edges):
        identifier = f"{author}-{place}"
        rig.add(identifier, f"我住在{place}。", sender=author, name=author)
        facts.append(
            {
                "fact_id": f"f{index}",
                "text": f"{author}的住所位于{place}。",
                "predicate": "住所",
                "value": place,
                "source": {"message_id": identifier, "sender_id": author, "excerpt": place},
                "image_evidence": [],
            }
        )
        relations.append({"subject": author, "predicate": "住所", "object": place})
    window = rig.window()
    delta = parse_delta(
        json.dumps(
            {
                "summary": paragraph,
                "facts": facts,
                "relations": relations,
                "entities": list(dict.fromkeys(value for edge in edges for value in edge)),
            }
        ),
        window,
    )
    assert rig.index.commit_summary(window, delta, rig.source.check_window)


def _seed(rig: Rig) -> tuple[list[str], list[str]]:
    _pair(rig, "一起去Straße旅行。", (("Alpha", "Centre"), ("Beta", "Centre")))
    _pair(rig, "另一次相聚。", (("Alpha", "West"), ("Gamma", "East")))
    _pair(rig, "无关资料。", (("Outside", "North"), ("Other", "South")))
    checked: list[str] = []
    resolved: list[str] = []

    def check(
        connection: sqlite3.Connection,
        scope: SummaryScope,
        evidence: SummaryEvidence,
    ) -> bool:
        checked.extend(message for _, message, _ in evidence.locations)
        return rig.source.check_evidence(connection, scope, evidence)

    def person(connection: sqlite3.Connection, scope: SummaryScope, sender: str) -> int:
        resolved.append(sender)
        return 10 if sender == "Alpha" else 20

    rig.index.summary_scope_allowed = rig.source.allows_scope
    rig.index.summary_evidence = check
    rig.index.summary_person_for_claim = person
    return checked, resolved


def test_keyword_miss_skips_all_provenance_work(rig: Rig) -> None:
    checked, resolved = _seed(rig)
    assert not rig.index.search(
        ["not-present"], (), 2, summary_scope=rig.scope, window_person_keys=("aureus:10",)
    )
    assert not checked and not resolved
    hits = rig.index.search(
        ["CENTRE"], (), 2, summary_scope=rig.scope, window_person_keys=("aureus:10",)
    )
    assert [hit.evidence[0].reference for hit in hits] == ["Alpha-Centre"]
    assert checked == ["Alpha-Centre"]
    assert sorted(resolved) == ["Alpha", "Beta"]


def test_effective_paragraph_filter_keeps_casefold_date_and_all_sources(rig: Rig) -> None:
    checked, resolved = _seed(rig)
    [hit] = rig.index.search(["STRASSE", "旅行"], (), 2, summary_scope=rig.scope)
    assert hit.relevance == 2 and hit.source == MemorySource(
        "aureus", "memory", "summary_deltas", (1,)
    )
    assert hit.source is not None
    assert checked == ["Alpha-Centre", "Beta-Centre"] and not resolved
    checked.clear()
    assert not rig.index.search(
        ["STRASSE"], (), 2, summary_scope=rig.scope, since=rig.clock.now() + timedelta(seconds=1)
    )
    assert not checked
    allows = rig.source.allows_scope
    plan = rig.index.preview_lifecycle(hit.source, "correct", "新段落 Maße。", allows, lambda: True)
    assert plan is not None
    assert rig.index.apply_lifecycle(str(plan["plan_id"]), allows, lambda: True, undo=False)
    checked.clear()
    assert not rig.index.search(["strasse"], (), 2, summary_scope=rig.scope)
    assert not checked
    [edited] = rig.index.search(["MASSE"], (), 2, summary_scope=rig.scope)
    assert edited.source == hit.source and edited.text == "新段落 Maße。"
    assert checked == ["Alpha-Centre", "Beta-Centre"]
    rig.inbox.mark_recalled(rig.key, "Beta-Centre")
    assert not rig.index.search(["MASSE"], (), 2, summary_scope=rig.scope)


def test_recheck_only_selected_sources_once_and_all_supporting_facts(rig: Rig) -> None:
    checked, _ = _seed(rig)
    [paragraph] = rig.index.search(["旅行"], (), 2, summary_scope=rig.scope)
    [independent] = rig.index.search(["West"], (), 2, summary_scope=rig.scope)
    [supporting] = rig.index.search(["Beta"], (), 2, summary_scope=rig.scope)
    checked.clear()
    selected = [paragraph, independent, supporting, paragraph]
    assert rig.index.recheck_summary_hits(selected, rig.scope) == selected
    assert sorted(checked) == ["Alpha-Centre", "Alpha-West", "Beta-Centre"]
    checked.clear()
    rig.inbox.mark_recalled(rig.key, "Alpha-Centre")
    assert rig.index.recheck_summary_hits(selected, rig.scope) == [independent, supporting]
    assert sorted(checked) == ["Alpha-Centre", "Alpha-West", "Beta-Centre"]
    rig.source.allows = lambda _: False
    assert not rig.index.recheck_summary_hits(selected, rig.scope)


def test_runtime_graph_limits_evidence_to_seed_edges_and_keeps_two_hops(rig: Rig) -> None:
    checked, _ = _seed(rig)
    assert not rig.index.search_graph_recall(["unknown"], 2, summary_scope=rig.scope)
    assert not checked
    hits = rig.index.search_graph_recall(["Alpha", "Beta"], 2, summary_scope=rig.scope)
    assert [hit.evidence[0].reference for hit in hits] == ["Alpha-Centre", "Beta-Centre"]
    assert sorted(checked) == ["Alpha-Centre", "Alpha-West", "Beta-Centre"]
    checked.clear()
    rig.inbox.mark_recalled(rig.key, "Beta-Centre")
    hits = rig.index.search_graph_recall(["Alpha", "Beta"], 2, summary_scope=rig.scope)
    assert [hit.evidence[0].reference for hit in hits] == ["Alpha-West", "Alpha-Centre"]
    assert sorted(checked) == ["Alpha-Centre", "Alpha-West", "Beta-Centre"]


def test_rechecking_mixed_sources_does_not_accept_numeric_aliases(rig: Rig) -> None:
    checked, _ = _seed(rig)
    [real] = rig.index.search(["Alpha", "Centre"], (), 1, summary_scope=rig.scope)
    assert real.source is not None
    alias = replace(real, source=replace(real.source, key=(1.0,)))
    checked.clear()
    [verified] = rig.index.recheck_summary_hits([alias, real], rig.scope)
    assert verified is real
    assert checked == ["Alpha-Centre"]


def _correct(rig: Rig, source: MemorySource, text: str) -> None:
    allows = rig.source.allows_scope
    plan = rig.index.preview_lifecycle(source, "correct", text, allows, lambda: True)
    assert plan is not None
    assert rig.index.apply_lifecycle(str(plan["plan_id"]), allows, lambda: True, undo=False)


@pytest.mark.asyncio
@pytest.mark.parametrize("rig", [True], indirect=True)
@pytest.mark.parametrize("fact", [False, True])
async def test_clipped_keyword_and_vector_hits_require_current_full_text(
    rig: Rig, fact: bool
) -> None:
    checked, _ = _seed(rig)
    table = "summary_facts" if fact else "summary_deltas"
    source = MemorySource("aureus", "memory", table, (1,))
    prefix = "A long description of a city. " * 6
    assert len(prefix) == 180
    _correct(rig, source, prefix + "originalSuffix")
    [keyword] = rig.index.search(["originalSuffix"], (), 3, summary_scope=rig.scope, fact_only=fact)
    [item] = [
        entry for entry in rig.index.knowledge_missing("local") if entry.memory.source == source
    ]
    await rig.index.publish_knowledge_vectors("local", [item], [(1.0,)])
    [vector] = rig.index.search_knowledge_vectors("local", (1.0,), 3, summary_scope=rig.scope)
    assert keyword.text == vector.text == prefix
    assert keyword.source == vector.source == source
    checked.clear()
    hits = [keyword, vector]
    assert rig.index.recheck_summary_hits(hits, rig.scope) == hits
    expected = ["Alpha-Centre"] if fact else ["Alpha-Centre", "Beta-Centre"]
    assert sorted(checked) == expected

    _correct(rig, source, prefix + "revisedSuffix")
    assert not rig.index.search(["originalSuffix"], (), 3, summary_scope=rig.scope)
    [current] = rig.index.search(["revisedSuffix"], (), 3, summary_scope=rig.scope)
    assert current.text == prefix and current.source == source
    checked.clear()
    [verified] = rig.index.recheck_summary_hits([*hits, current], rig.scope)
    assert verified is current and sorted(checked) == expected


def test_graph_hit_rejected_after_correction_outside_display_prefix(rig: Rig) -> None:
    rig.index.summary_scope_allowed = rig.source.allows_scope
    rig.add("m1", "我住在晴桂巷。")
    rig.add("m2", "收到。")
    window = rig.window()
    payload = json.loads(_answer("晴桂巷", "我住在晴桂巷"))
    prefix = "阿青：居住地点是晴桂巷。" + "街区背景介绍。" * 27
    payload["facts"][0]["text"] = prefix + "原文"
    delta = parse_delta(json.dumps(payload), window)
    assert rig.index.commit_summary(window, delta, rig.source.check_window)
    [hit] = rig.index.search_graph_recall(["阿青"], 3, summary_scope=rig.scope)
    assert hit.source is not None and hit.text == prefix[:180]
    assert rig.index.recheck_summary_hits([hit], rig.scope) == [hit]
    _correct(rig, hit.source, prefix + "修订")
    assert not rig.index.search_graph_recall(["阿青"], 3, summary_scope=rig.scope)
    assert not rig.index.recheck_summary_hits([hit], rig.scope)


def test_runtime_graph_ranks_seeds_only_after_checking_originals(rig: Rig) -> None:
    checked, _ = _seed(rig)
    # The exact seed has stronger priority than either substring until withdrawn.
    words = ["Outside", "Alpha and Beta"]
    assert not rig.index.search_graph_recall(words, 2, summary_scope=rig.scope)
    rig.inbox.mark_recalled(rig.key, "Outside-North")
    checked.clear()
    hits = rig.index.search_graph_recall(words, 2, summary_scope=rig.scope)
    assert [hit.evidence[0].reference for hit in hits] == ["Alpha-Centre", "Beta-Centre"]
    assert sorted(checked) == ["Alpha-Centre", "Alpha-West", "Beta-Centre", "Outside-North"]


@pytest.mark.asyncio
@pytest.mark.parametrize("rig", [True], indirect=True)
async def test_vectors_filter_space_and_score_before_live_summary_checks(rig: Rig) -> None:
    checked, resolved = _seed(rig)
    batch = rig.index.knowledge_missing("local")
    assert len(batch) == 9
    vectors = [(1.0, 0.0) if item.memory.source.key == (1,) else (-1.0, 0.0) for item in batch]
    await rig.index.publish_knowledge_vectors("local", batch, vectors)
    checked.clear()
    resolved.clear()
    for space, query in (("empty", (1.0, 0.0)), ("local", (0.0, 1.0))):
        assert not rig.index.search_knowledge_vectors(space, query, 2, summary_scope=rig.scope)
        assert not checked and not resolved
    hits = rig.index.search_knowledge_vectors("local", (1.0, 0.0), 2, summary_scope=rig.scope)
    assert [hit.source.table for hit in hits if hit.source] == ["summary_deltas", "summary_facts"]
    assert checked == ["Alpha-Centre", "Beta-Centre"]
    assert resolved == ["Alpha"]
    checked.clear()
    [fact] = rig.index.search_knowledge_vectors(
        "local", (1.0, 0.0), 1, summary_scope=rig.scope, fact_only=True
    )
    assert fact.is_summary_fact and checked == ["Alpha-Centre"]
    rig.inbox.mark_recalled(rig.key, "Beta-Centre")
    assert rig.index.search_knowledge_vectors("local", (1.0, 0.0), 1, summary_scope=rig.scope) == [
        fact
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("rig", [True], indirect=True)
async def test_vector_ranking_continues_past_removed_stale_or_withdrawn_hits(rig: Rig) -> None:
    checked, resolved = _seed(rig)
    facts = [item for item in rig.index.knowledge_missing("local") if item.kind == "fact"]
    await rig.index.publish_knowledge_vectors("local", facts, [(1.0, 0.0)] * len(facts))
    allows = rig.source.allows_scope
    actions: list[tuple[KnowledgeItem, LifecycleAction, str | None]] = [
        (facts[0], "disable", None),
        (facts[1], "correct", "新版本"),
    ]
    for item, action, text in actions:
        plan = rig.index.preview_lifecycle(item.memory.source, action, text, allows, lambda: True)
        assert plan is not None
        assert rig.index.apply_lifecycle(str(plan["plan_id"]), allows, lambda: True, undo=False)
    rig.inbox.mark_recalled(rig.key, "Alpha-West")
    checked.clear()
    resolved.clear()
    [hit] = rig.index.search_knowledge_vectors("local", (1.0, 0.0), 1, summary_scope=rig.scope)
    assert hit.source == facts[3].memory.source
    assert checked == ["Beta-Centre", "Alpha-West", "Gamma-East"]
    assert resolved == ["Beta", "Gamma"]
    with pytest.raises(ValueError, match="维度"):
        rig.index.search_knowledge_vectors("local", (1.0,), 1, summary_scope=rig.scope)


@pytest.mark.asyncio
@pytest.mark.parametrize("rig", [True], indirect=True)
async def test_stale_vector_dimensions_and_unknown_historical_keys_are_inert(rig: Rig) -> None:
    checked, _ = _seed(rig)
    [fact] = rig.index.knowledge_missing("local")[:1]
    assert fact.kind == "fact"
    await rig.index.publish_knowledge_vectors("local", (fact,), ((1.0, 0.0),))
    with closing(sqlite3.connect(rig.path)) as database, database:
        database.execute("UPDATE memory_knowledge_vectors SET fingerprint='stale'")
        database.execute(
            "INSERT INTO memory_knowledge_vectors VALUES (?,?,?,?,?,?)",
            ("local", "fact", "legacy:unbound", "stale", b"", 1.0),
        )
    checked.clear()
    assert not rig.index.search_knowledge_vectors("local", (1.0,), 1)
    assert not rig.index.search_knowledge_vectors("local", (1.0,), 0, summary_scope=rig.scope)
    assert not rig.index.search_knowledge_vectors(
        "local", (1.0,), 1, fact_only=False, summary_scope=rig.scope
    )
    assert not rig.index.search_knowledge_vectors(
        "local", (1.0,), 1, person_keys=(), summary_scope=rig.scope
    )
    assert not checked
    assert not rig.index.search_knowledge_vectors("local", (1.0,), 1, summary_scope=rig.scope)
    assert checked == ["Alpha-Centre"]
