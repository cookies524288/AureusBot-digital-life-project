"""Exercise D516 using the store's real SQL and deterministic synthetic originals."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from aureus.common.sqlite import open_connection
from aureus.common.summary_work_schema import open_summary_work
from aureus.memory import parse_delta
from aureus.memory.fact_dependencies import PendingFact, SummaryUnit
from aureus.memory.summary_store import open_summaries
from aureus.memory.summary_work import (
    Partition,
    SourceRef,
    StaleWorkError,
    WorkOutcome,
    account_empty_history,
    checkpoint_delta,
    discard_checkpoints,
    discard_sources,
    get_work,
    paused_work,
    prepare_checkpoint,
    progress,
    ready_work,
    record_dispatch,
    refs_for,
    replace_window,
    reserve_window,
    restore_checkpoint,
    restore_delta,
    resume_work,
    settle_work,
    summary_cursor,
    unresolved_scopes,
    work_page,
)
from tests.memory.test_summary_protocol import _delta, _statement, _window

NOW = datetime(2026, 12, 20, tzinfo=UTC)
LATER = NOW + timedelta(minutes=1)
PART = Partition("inbox", ("synthetic-route", "group"))


@pytest.fixture
def db(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    with closing(open_connection(tmp_path / "synthetic.db")) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        open_summaries(conn)
        open_summary_work(conn)
        conn.commit()
        yield conn
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()


def _refs(*sequences: int) -> tuple[SourceRef, ...]:
    return tuple(SourceRef(seq, f"version-{seq}") for seq in sequences)


def test_lanes_and_physical_gaps(db: sqlite3.Connection) -> None:
    db.execute("UPDATE memory_summary_cutover SET sequence=21 WHERE family='inbox'")
    db.execute("INSERT INTO memory_summary_cursors VALUES (?,?,?)", (*PART.scope, 7))
    historical = replace(PART, lane="historical")
    assert progress(db, historical).scan == 7
    assert progress(db, PART).scan == 21
    assert not db.execute("SELECT * FROM memory_summary_progress").fetchall()
    with pytest.raises(StaleWorkError):
        reserve_window(db, historical, 7, _refs(23), NOW)
    current = reserve_window(db, PART, 21, _refs(27, 51), NOW)
    assert reserve_window(db, PART, 21, _refs(27, 51), NOW) == current
    with pytest.raises(StaleWorkError):
        reserve_window(db, PART, 21, _refs(29), NOW)
    receipt = settle_work(db, current.key, current.revision, WorkOutcome(), NOW)
    assert receipt.outstanding == 0 and progress(db, PART).resolved == 51
    assert summary_cursor(db, PART.scope) == 7
    older = reserve_window(db, historical, 7, _refs(10, 21), NOW)
    settle_work(db, older.key, older.revision, WorkOutcome(), NOW)
    assert summary_cursor(db, PART.scope) == 51
    other = Partition("inbox", ("empty-before-fence", "group"))
    account_empty_history(db, other)
    only = reserve_window(db, other, 21, _refs(25), NOW)
    settle_work(db, only.key, only.revision, WorkOutcome(), NOW)
    assert summary_cursor(db, other.scope) == 25


def test_middle_gap_rollback_and_compaction(db: sqlite3.Connection) -> None:
    first = reserve_window(db, PART, 0, _refs(2, 6), NOW)
    gap = reserve_window(db, PART, 6, _refs(11, 13), NOW)
    third = reserve_window(db, PART, 13, _refs(41), NOW)
    db.commit()
    with pytest.raises(RuntimeError), db:
        settle_work(db, first.key, first.revision, WorkOutcome(), NOW)
        raise RuntimeError("synthetic rollback")
    assert progress(db, PART).resolved == summary_cursor(db, PART.scope) == 0
    settle_work(db, third.key, third.revision, WorkOutcome(), NOW)
    assert summary_cursor(db, PART.scope) == 0
    settle_work(db, first.key, first.revision, WorkOutcome(committed_ids=(7, 11)), NOW)
    assert summary_cursor(db, PART.scope) == 6
    assert unresolved_scopes(db) == (PART.scope,)
    with pytest.raises(StaleWorkError):
        settle_work(db, first.key, first.revision, WorkOutcome(), NOW)
    settle_work(db, gap.key, gap.revision, WorkOutcome(), NOW)
    assert summary_cursor(db, PART.scope) == 41 and not unresolved_scopes(db)
    assert db.execute("SELECT count(*) FROM memory_summary_work").fetchone()[0] == 1
    assert tuple(
        db.execute("SELECT completed,accepted FROM memory_summary_progress").fetchone()
    ) == (
        3,
        2,
    )


def test_cap_is_charged_before_dispatch_and_review_grants_one(db: sqlite3.Connection) -> None:
    work = reserve_window(db, PART, 0, _refs(2), NOW)
    started = record_dispatch(db, work, NOW, 2)
    assert not ready_work(db, PART, LATER - timedelta(seconds=1))
    assert ready_work(db, PART, LATER) == started
    assert started.attempts == 1
    with pytest.raises(StaleWorkError):
        record_dispatch(db, work, LATER, 2)
    charged = record_dispatch(db, started, LATER, 2)
    with pytest.raises(StaleWorkError):
        resume_work(db, charged, LATER, reviewed=True)
    settle_work(db, charged.key, charged.revision, WorkOutcome(reason="format"), LATER)
    [paused] = paused_work(db, PART)
    assert not ready_work(db, PART, LATER + timedelta(days=30))
    assert not list(paused_work(db, PART, after_start=paused.start))
    with pytest.raises(StaleWorkError):
        resume_work(db, paused, LATER, reviewed=False)
    reviewed = resume_work(db, paused, LATER, reviewed=True)
    with pytest.raises(StaleWorkError):
        resume_work(db, paused, LATER, reviewed=True)
    call = record_dispatch(db, reviewed, LATER, 2)
    assert call.attempts == 3 and call.reviewed == 1 and call.state == "paused"
    settle_work(db, call.key, call.revision, WorkOutcome(reason="format"), LATER)
    assert not ready_work(db, PART, LATER + timedelta(days=1))


def test_checkpoint_rechecks_bound_original_and_background(db: sqlite3.Connection) -> None:
    excerpt = "“星舟项目”演练定在海桐馆"
    window = _window(_statement(1, excerpt + "，安排已确认。"))
    delta = parse_delta(json.dumps(_delta("海桐馆", 1, excerpt)), window)
    work = reserve_window(db, PART, 0, refs_for(window), NOW)
    call = record_dispatch(db, work, NOW, 1)
    prepared = prepare_checkpoint(call, window, delta)
    saved = checkpoint_delta(db, call, prepared, NOW)
    assert (
        saved.checkpoint and excerpt not in saved.checkpoint and "excerpt" not in saved.checkpoint
    )
    assert saved.state == "pending" and saved.stage == "validated"
    assert restore_delta(get_work(db, saved.key), window) == delta
    assert restore_delta(saved, replace(window, previous_summaries=("changed",))) is None
    changed = _window(_statement(1, "撤销演练。"))
    assert restore_delta(saved, changed) is None
    with pytest.raises(StaleWorkError):
        checkpoint_delta(db, call, prepared, NOW)
    assert discard_checkpoints(db, lambda scope: scope != PART.scope, NOW, "revoked") == 1
    paused = get_work(db, work.key)
    assert paused.state == "paused" and paused.checkpoint is None
    new = replace_window(db, paused, changed, NOW, "changed")
    assert new and new.attempts == 0 and new.key != paused.key
    assert get_work(db, paused.key).state == "invalidated"
    assert replace_window(db, new, None, NOW, "withdrawn") is None
    assert summary_cursor(db, PART.scope) == 1
    assert not unresolved_scopes(db)


def test_partition_page_authorizes_before_pagination(db: sqlite3.Connection) -> None:
    secret = Partition("inbox", ("hidden", "group"))
    reserve_window(db, secret, 0, _refs(2), LATER)
    first = reserve_window(db, PART, 0, _refs(1), NOW)
    settle_work(db, first.key, first.revision, WorkOutcome(), NOW)
    second = reserve_window(db, PART, 1, _refs(3), LATER)

    def page(offset: int, state: str | None = None):
        return work_page(db, offset=offset, limit=1, state=state, allows=lambda s: s == PART.scope)

    result = page(0)
    assert result.total == 2 and result.rows == (second,)
    assert result.pending_count == 1 and result.last_success_at == NOW
    assert result.oldest_eligible_at == LATER
    assert page(1).rows[0].key == first.key
    assert page(0, "committed").total == 1 and not page(1, "committed").rows


def test_checkpoint_binds_earlier_context_without_advancing_it(db: sqlite3.Connection) -> None:
    context = _statement(1, "星舟项目在栖松馆演练？", human=False)
    window = replace(
        _window(_statement(2, "对的。")),
        earlier=(context,),
        protocol=2,
        units=(SummaryUnit("星舟项目在栖松馆。", ("f1",)),),
        pending=(PendingFact("f2", "evidence", "facts[1]", False, (4,), 2),),
    )
    payload = _delta("栖松馆", 2, "对的。", context=(1, context.content))
    payload["relations"][0]["supports"] = ["f1"]
    delta = parse_delta(json.dumps(payload), window)
    work = reserve_window(db, PART, 0, refs_for(window), NOW)
    assert [ref.sequence for ref in work.refs] == [2]
    call = record_dispatch(db, work, NOW, 2)
    saved = checkpoint_delta(db, call, prepare_checkpoint(call, window, delta), NOW)
    cleared = replace(window, pending=(), units=(), protocol=1)
    restored = restore_checkpoint(saved, cleared)
    assert restored == (replace(window, work=saved), delta)
    assert restore_checkpoint(saved, replace(cleared, earlier=())) is None
    assert discard_sources(db, "inbox", (1,), LATER, "withdrawn") == 1
    assert get_work(db, work.key).checkpoint is None
