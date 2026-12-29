"""D295 关系账本的迁移和真实互动统计。"""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from alembic import command

from aureus.core.migration_schema import POST_BASELINE_OBJECTS, _normalize_sql
from aureus.core.migrations import _alembic_config

_PREVIOUS = "0004_hybrid_memory"
_CURRENT = "0005_people_social_ledger"
_ADDED = {
    "person_threads",
    "person_interaction_stats",
    "person_social_edges",
    "idx_person_threads_open",
}


@pytest.mark.parametrize("existing", [False, True])
def test_migration_0005_upgrade_and_downgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, existing: bool
) -> None:
    database = tmp_path / "people.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(database))
    config = _alembic_config()
    if existing:
        command.upgrade(config, _PREVIOUS)
        with closing(sqlite3.connect(database)) as conn, conn:
            conn.execute("INSERT INTO people VALUES (1, 'contact', 'Test', '2026-12-05')")
    command.upgrade(config, _CURRENT)
    with closing(sqlite3.connect(database)) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == (_CURRENT,)
        for kind, name, statement in conn.execute("SELECT type, name, sql FROM sqlite_master"):
            if name in _ADDED:
                assert _normalize_sql(statement) == _normalize_sql(
                    POST_BASELINE_OBJECTS[kind, name]
                )
        assert {row[0] for row in conn.execute("SELECT name FROM sqlite_master")} >= _ADDED
    command.downgrade(config, _PREVIOUS)
    with closing(sqlite3.connect(database)) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == (_PREVIOUS,)
        assert conn.execute("SELECT name FROM people").fetchall() == (
            [("Test",)] if existing else []
        )
        assert _ADDED.isdisjoint(row[0] for row in conn.execute("SELECT name FROM sqlite_master"))


@pytest.fixture
def ledger_rig(tmp_path, monkeypatch):
    from datetime import UTC, datetime

    from aureus.common import ManualClock, PeopleConfig
    from aureus.common.write_queue import DatabaseWriteQueue
    from aureus.people.directory import PeopleDirectory
    from aureus.people.social_ledger import SocialLedger

    db = tmp_path / "ledger.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(db))
    command.upgrade(_alembic_config(), _CURRENT)
    clock = ManualClock(datetime(2026, 12, 5, tzinfo=UTC))
    people = PeopleDirectory(db, clock)
    people.open()
    queue = DatabaseWriteQueue(db)
    try:
        yield SocialLedger(db, clock, PeopleConfig(), people, queue), people, clock, db
    finally:
        queue.close()
        people.close()


@pytest.mark.asyncio
async def test_threads_ttl_clamp_auto_expire_and_fulfill(ledger_rig):
    from datetime import timedelta

    ledger, people, clock, db = ledger_rig
    person = people.meet("qq", "alice").id
    first = await ledger.add_thread(person, "复盘比赛", "m1", "direct", 90)
    assert ledger.open_threads(person)[0].expires_at == clock.now() + timedelta(days=30)
    assert not await ledger.close_thread(person, first, fulfilled=True, source_scope="group")
    assert await ledger.close_thread(person, first, fulfilled=True, source_scope="direct")
    second = await ledger.add_thread(person, "确认路线", "m2", "direct", 1)
    assert ledger.open_threads(person, source_scope="group") == ()
    clock.advance(timedelta(days=1))
    await ledger.expire_threads()
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute(
            "SELECT status FROM person_threads WHERE id=?", (second,)
        ).fetchone() == ("expired",)
    assert not ledger.open_threads(person)


@pytest.mark.asyncio
async def test_neglect_pure_code_calculation_and_daily_decay_with_fake_clock(ledger_rig):
    from datetime import timedelta

    ledger, people, clock, _ = ledger_rig
    person = people.meet("qq", "alice").id
    assert ledger.interaction(person).neglect == 0
    for _ in range(3):
        await ledger.note_interaction(person, outbound=True)
    stats = ledger.interaction(person)
    assert stats.neglect == 1 and stats.recent_reply_rate == 0
    clock.advance(timedelta(days=2))
    assert ledger.interaction(person).neglect == pytest.approx(0.8)
    await ledger.note_interaction(person, outbound=False)
    stats = ledger.interaction(person)
    assert stats.neglect == 0 and stats.days_since_bidirectional == 0
    assert stats.recent_reply_rate == pytest.approx(1 / 3)


@pytest.mark.asyncio
async def test_social_edges_require_valid_pair_and_distinguish_banter_vs_conflict(ledger_rig):
    ledger, people, _, _ = ledger_rig
    a = people.meet("qq", "first").id
    b = people.meet("qq", "second").id
    assert not await ledger.note_edge(a, a, "friendly", 0.9, "m1")
    assert not await ledger.note_edge(a, b, "conflict", 0.9, "")
    assert await ledger.note_edge(b, a, "banter", 0.9, "m1,m2")
    assert [edge.relation_kind for edge in ledger.edges(a)] == ["banter"]
    assert await ledger.note_edge(a, b, "conflict", 0.8, "m3,m4")
    assert [edge.relation_kind for edge in ledger.edges(b)] == ["conflict"]


@pytest.mark.asyncio
async def test_linked_accounts_aggregate_and_reconciliation_needs_positive_streak(ledger_rig):
    ledger, people, _, _ = ledger_rig
    person = people.meet("qq", "first").id
    linked = people.meet("other", "second").id
    assert people.link_person_account(person, "other", "second")
    await ledger.add_thread(person, "讨论计划", "m1", "direct")
    assert len(ledger.open_threads(linked)) == 1
    await ledger.note_interaction(person, outbound=True)
    assert ledger.interaction(linked).unanswered_outbound_streak == 1
    await ledger.note_judge(person, positive=True)
    await ledger.note_judge(linked, positive=True)
    assert not ledger.interaction(person, 30).reconciliation
    await ledger.note_judge(person, positive=True)
    assert ledger.interaction(linked, 30).reconciliation
    assert not ledger.interaction(linked, 40).reconciliation
    await ledger.note_judge(linked, positive=False)
    assert not ledger.interaction(person, 30).reconciliation


@pytest.mark.asyncio
@pytest.mark.parametrize("order", [None, 4, 6])
async def test_delayed_inbox_does_not_answer_a_future_receipt(ledger_rig, order):
    from datetime import timedelta

    ledger, people, clock, _ = ledger_rig
    a = people.meet("qq", "a").id
    b = people.meet("qq", "b").id
    assert people.link_person_account(a, "qq", "b")
    sent = clock.now()
    for n in (2, 1, 0):
        await ledger.note_interaction(
            a, outbound=True, at=sent - timedelta(seconds=n), inbox_order=5
        )
    clock.advance(timedelta(minutes=5))
    await ledger.note_interaction(b, outbound=False, at=sent - timedelta(minutes=5), inbox_order=4)
    assert ledger.interaction(a).unanswered_outbound_streak == 3
    assert ledger.interaction(b).recent_reply_rate == 0
    await ledger.note_interaction(b, outbound=False, at=sent, inbox_order=order)
    assert ledger.interaction(a).unanswered_outbound_streak == (0 if order == 6 else 3)
    for _ in range(2):
        await ledger.note_interaction(
            b, outbound=False, at=sent + timedelta(seconds=1), inbox_order=6
        )
    assert ledger.interaction(a).unanswered_outbound_streak == 0
    assert ledger.interaction(b).recent_reply_rate == pytest.approx(1 / 3)
