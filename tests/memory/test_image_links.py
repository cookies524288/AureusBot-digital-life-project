"""T4. Join actual Inbox and V2 publications in either order without copying speech."""

import json
from contextlib import closing
from dataclasses import replace
from datetime import timedelta
from sqlite3 import Connection

import pytest

from aureus.common.sqlite import open_connection
from aureus.heartbeat.image_memory_source import ImageMemorySource
from aureus.heartbeat.image_memory_work import ImageMemoryWork
from aureus.memory import parse_delta
from aureus.memory.image_links import (
    occurrences_for_targets,
    reconcile_links,
    remap_image_links,
    targets_for_occurrences,
)
from aureus.memory.image_occurrences import get_occurrence
from aureus.memory.image_targets import ImageTarget, LinkAccess
from aureus.memory.summary_candidates import validate_candidates
from tests.heartbeat.test_memory_summary import Rig, _answer
from tests.heartbeat.test_memory_summary import rig as rig
from tests.memory.test_conversation_episodes import _segment, _worker
from tests.memory.test_fact_supports import _FACT, _versioned
from tests.memory.test_image_evidence import _pair
from tests.memory.test_summary_candidates import _envelope, _fact

_TEXT = "图中是我住的云杉路。"
_VALUE = "云杉路"
_TARGET = ImageTarget("fact", "1")


@pytest.fixture
def worker(rig: Rig) -> ImageMemoryWork:
    rig.index.summary_scope_allowed = rig.source.allows_scope
    source = ImageMemorySource(rig.inbox, rig.key.__eq__, rig.key.__eq__)
    worker = ImageMemoryWork(source, rig.runner.config, rig.clock, rig.source)
    worker.attach()
    return worker


def _access(rig: Rig, worker: ImageMemoryWork) -> LinkAccess:
    return LinkAccess(
        rig.source.allows_scope,
        rig.source.check_evidence,
        lambda db, witness: worker.source.current(witness, "recall", connection=db),
        rig.clock.now(),
    )


def _drain(rig: Rig, worker: ImageMemoryWork) -> None:
    with closing(open_connection(rig.path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        assert worker.process(db) == 1


@pytest.mark.parametrize("first", ["image", "fact"])
@pytest.mark.parametrize("declared", [True, False])
def test_quoted_context_belongs_to_another_speaker(
    rig: Rig, worker: ImageMemoryWork, first: str, declared: bool
) -> None:
    rig.add("photo", "[图片]", image=True)
    rig.clock.advance(timedelta(minutes=1))
    rig.add("reply", "这张照片里的公路车是我的。", sender="201", name="林澄", quote="photo")
    proposal = _fact(
        2,
        subject="U2",
        text="U2 目前骑公路车",
        context=["M1"],
        image_evidence=[_pair("M1")] if declared else [],
    )
    window, delta = validate_candidates(_envelope(proposal), rig.window())
    assert not window.pending
    if first == "image":
        _drain(rig, worker)
    assert rig.index.commit_summary(window, delta, rig.source.check_window)
    if first == "fact":
        _drain(rig, worker)
    access = _access(rig, worker)
    with closing(open_connection(rig.path)) as db:
        [link] = occurrences_for_targets(db, [_TARGET], access)
        ref = get_occurrence(db, link.occurrence_id)
        assert ref and ref.witness.speaker_id == "200" and link.reporter == "201"
        assert link.observed_at == rig.clock.now() and ref.witness.observed_at != link.observed_at
        assert [
            tuple(r) for r in db.execute("SELECT observed_at, text FROM memory_image_observations")
        ] == [(rig.clock.now().timestamp(), None)]
    rig.inbox.mark_recalled(rig.key, "reply")
    with closing(open_connection(rig.path)) as db:
        assert not occurrences_for_targets(db, [_TARGET], access)


def _groups(db: Connection) -> list[tuple[str, str, str]]:
    return [
        tuple(row)
        for row in db.execute(
            "SELECT observation,locations,revisions FROM memory_fact_supports ORDER BY observation"
        )
    ]


@pytest.mark.parametrize("first", ["image", "fact"])
@pytest.mark.parametrize("declared", [True, False])
def test_only_verified_support_is_linked(
    rig: Rig,
    worker: ImageMemoryWork,
    first: str,
    declared: bool,
) -> None:
    rig.add("m1", _TEXT, image=True)
    rig.add("m2", "其他话题")
    window = rig.window()
    payload = _answer(_VALUE, _TEXT, image=("m1", "0") if declared else None)
    if first == "image":
        _drain(rig, worker)
    rig.clock.advance(timedelta(seconds=3))
    assert rig.index.commit_summary(window, parse_delta(payload, window), rig.source.check_window)
    access = _access(rig, worker)
    with closing(open_connection(rig.path)) as db:
        prior = _groups(db)
        assert len(prior) == 1
        assert json.loads(prior[0][1])[0][2] == (["0"] if declared else [])
        assert db.execute("SELECT count(*) FROM memory_image_pending_links").fetchone()[0] == int(
            first == "fact"
        )
    if first == "fact":
        _drain(rig, worker)
    with closing(open_connection(rig.path)) as db, db:
        assert not db.execute("SELECT 1 FROM memory_image_pending_links").fetchone()
        links = targets_for_occurrences(db, (1, 1), access)
        assert len(links) == 5
        assert {link.target.kind for link in links} == {"fact", "summary", "relation", "entity"}
        [fact] = occurrences_for_targets(db, (_TARGET,), access)
        assert fact in links and fact.reporter == "200"
        assert (
            fact.support_key == prior[0][0] and fact.observed_at == window.messages[0].observed_at
        )
        for link in links:
            assert occurrences_for_targets(db, (link.target,), access) == (link,)
        assert len(targets_for_occurrences(db, (1,), access, limit=1)) == 1
        assert len(targets_for_occurrences(db, (1,), replace(access, graph=False))) == 2
        assert not occurrences_for_targets(
            db, (_TARGET,), replace(access, current=lambda *_: False)
        )
        assert tuple(
            db.execute("SELECT kind,text,confirmation FROM memory_image_observations").fetchone()
        ) == ("user_statement", None, "reported")
        assert not db.execute("SELECT 1 FROM memory_image_fts").fetchone()
        db.execute("BEGIN IMMEDIATE")
        ref = get_occurrence(db, 1)
        assert ref
        replay = reconcile_links(
            db, ref, replace(access, current=worker.learning), rig.source.messages_for_image
        )
        assert replay.linked == replay.pending == 0
        assert _groups(db) == prior and targets_for_occurrences(db, (1,), access) == links
        db.execute("UPDATE memory_image_links SET state='unlinked' WHERE id=?", (fact.id,))
        assert not reconcile_links(db, ref, access, rig.source.messages_for_image).linked
        assert not targets_for_occurrences(db, (1,), access)


@pytest.mark.parametrize("text", ["我住在云杉路。", "这周去玩，我住在云杉路。"])
def test_no_association_by_proximity(rig: Rig, worker: ImageMemoryWork, text: str) -> None:
    rig.add("m1", text, image=True)
    rig.add("m2", "其他话题")
    window = rig.window()
    delta = parse_delta(_answer(_VALUE, text), window)
    assert rig.index.commit_summary(window, delta, rig.source.check_window)
    _drain(rig, worker)
    with closing(open_connection(rig.path)) as db:
        assert len(_groups(db)) == 1
        assert not db.execute("SELECT 1 FROM memory_image_links").fetchone()
        assert not db.execute("SELECT 1 FROM memory_image_observations").fetchone()


@pytest.mark.asyncio
async def test_bound_units_and_episode_require_active_exact_support(
    rig: Rig,
    worker: ImageMemoryWork,
) -> None:
    episodes = _worker(rig)
    rig.add("initial", _TEXT, image=True)
    rig.add("context", "其他话题")
    _drain(rig, worker)
    window, delta = _versioned(rig.window(), "initial", _VALUE, _TEXT)
    assert rig.index.commit_summary(window, delta, rig.source.check_window)
    batch = await episodes.prepare()
    assert batch and await _segment(episodes, batch)
    access = _access(rig, worker)
    with closing(open_connection(rig.path)) as db:
        links = targets_for_occurrences(db, [1], access)
        assert len(links) == 6
        [episode] = [item.target for item in links if item.target.kind == "episode"]
        assert len(occurrences_for_targets(db, [episode], access)) == 1
    plan = rig.index.preview_lifecycle(_FACT, "disable", None, access.allows, lambda: True)
    assert plan
    for undo in (False, True):
        assert rig.index.apply_lifecycle(
            str(plan["plan_id"]), access.allows, lambda: True, undo=undo
        )
        with closing(open_connection(rig.path)) as db:
            current = targets_for_occurrences(db, [1], access)
            assert {item.target for item in current} == (
                {item.target for item in links} if undo else set()
            )
            assert not set(current).intersection(links)
    rig.inbox.mark_recalled(rig.key, "initial")
    with closing(open_connection(rig.path)) as db:
        assert not targets_for_occurrences(db, [1], access)
        assert not occurrences_for_targets(db, [episode, _TARGET], access)


def _publish(rig: Rig, worker: ImageMemoryWork, message: str) -> None:
    rig.add(message, _TEXT, image=True)
    rig.add("context-" + message, "合成上下文")
    _drain(rig, worker)
    window = rig.window()
    proposal = parse_delta(_answer(_VALUE, _TEXT, message=message), window)
    assert rig.index.commit_summary(window, proposal, rig.source.check_window)


def test_remap_requires_the_same_active_support_and_merges_only_duplicates(
    rig: Rig,
    worker: ImageMemoryWork,
) -> None:
    _publish(rig, worker, "initial")
    _publish(rig, worker, "again")
    access = _access(rig, worker)
    other = ImageTarget("fact", "2")
    with closing(open_connection(rig.path)) as db, db:
        first, second = occurrences_for_targets(db, [_TARGET], access)
        assert first.support_key != second.support_key
        db.execute(
            """INSERT INTO memory_summary_facts
               SELECT 2,delta_id,local_id,text,predicate,value,sender_id,evidence,superseded_by
               FROM memory_summary_facts WHERE id=1"""
        )
        db.execute(
            """INSERT INTO memory_fact_versions
               SELECT 2,owner_key,subject,predicate,assertion,observed_at,valid_from,valid_to
               FROM memory_fact_versions WHERE fact_id=1"""
        )
        assert remap_image_links(db, {1: 2}, access) == 0
        db.execute(
            "UPDATE memory_fact_supports SET fact_id=2 WHERE observation=?", (first.support_key,)
        )
        assert remap_image_links(db, {1: 2}, access) == 1
        assert occurrences_for_targets(db, [_TARGET], access) == (second,)
        [moved] = occurrences_for_targets(db, [other], access)
        assert moved.support_key == first.support_key and moved.occurrence_id == first.occurrence_id
        db.execute("UPDATE memory_image_links SET state='active' WHERE id=?", (first.id,))
        assert remap_image_links(db, {1: 2}, access) == 0
        assert occurrences_for_targets(db, [other], access) == (moved,)
        db.execute("UPDATE memory_fact_supports SET fact_id=2")
        db.execute("UPDATE memory_summary_facts SET text='无关说法' WHERE id=2")
        assert remap_image_links(db, {1: 2}, access) == 0
        assert not occurrences_for_targets(db, [_TARGET, other], access)


def test_query_plan_and_sibling_survival(rig: Rig, worker: ImageMemoryWork) -> None:
    _publish(rig, worker, "initial")
    _publish(rig, worker, "again")
    access = _access(rig, worker)
    rig.inbox.mark_recalled(rig.key, "initial")
    with closing(open_connection(rig.path)) as db:
        queries: list[str] = []
        db.set_trace_callback(queries.append)
        [survivor] = occurrences_for_targets(db, [_TARGET], access, limit=1)
        assert survivor.occurrence_id == 2
        assert survivor in targets_for_occurrences(db, [1, 2], access)
        db.set_trace_callback(None)
        plans = [
            " ".join(row[3] for row in db.execute("EXPLAIN QUERY PLAN " + sql))
            for sql in queries
            if "CROSS JOIN memory_image_links" in sql
        ]
        assert "ix_image_link_target" in plans[0]
        assert "ix_image_edge" in plans[1]
        assert all("SCAN l" not in plan for plan in plans)
        assert not targets_for_occurrences(db, [1], access)
    [item], _, _ = rig.index.browse_text_resources(
        "", "fact_claims", "", "", 0, 10, can_show_summary=access.allows
    )
    assert rig.index.permanently_remove([("summary", 1, item["removal_version"])], access.allows)
    with closing(open_connection(rig.path)) as db:
        assert not db.execute("SELECT 1 FROM memory_image_links").fetchone()
        assert not db.execute(
            "SELECT 1 FROM memory_image_observations WHERE state='active'"
        ).fetchone()
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


@pytest.mark.parametrize("rig", [True], indirect=True)
@pytest.mark.asyncio
async def test_correction_and_rollback_do_not_restore_unlinked_edges(
    rig: Rig, worker: ImageMemoryWork
) -> None:
    _publish(rig, worker, "initial")
    access = _access(rig, worker)
    with closing(open_connection(rig.path)) as db, db:
        links = targets_for_occurrences(db, [1], access)
        entity = next(item for item in links if item.target.kind == "entity")
        db.execute("UPDATE memory_image_links SET state='unlinked' WHERE id=?", (entity.id,))
    rig.clock.advance(timedelta(hours=1))
    correction = "更正，图中是我搬到的松月路。"
    rig.add("move", correction, image=True)
    rig.add("context", "其他话题")
    window, delta = _versioned(rig.window(), "move", "松月路", correction, 1)
    assert rig.index.commit_summary(window, delta, rig.source.check_window)
    _drain(rig, worker)
    current = replace(access, now=rig.clock.now())
    with closing(open_connection(rig.path)) as db:
        assert not targets_for_occurrences(db, [1], current)
        assert not targets_for_occurrences(db, [2], access)
        assert targets_for_occurrences(db, [2], current)
        assert [
            tuple(r)
            for r in db.execute("SELECT kind,state FROM memory_image_observations ORDER BY id")
        ] == [("user_statement", "superseded"), ("correction", "active")]
        operation = db.execute("SELECT operation_id FROM memory_correction_audits").fetchone()[0]
    assert await rig.index.rollback_memory_correction(operation)
    with closing(open_connection(rig.path)) as db:
        restored = targets_for_occurrences(db, [1], current)
        assert restored and entity.id not in {link.id for link in restored}
        assert not set(restored).intersection(links)
        assert not targets_for_occurrences(db, [2], current)
