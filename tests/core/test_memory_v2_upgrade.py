"""T8: exercise upgrade and restore only in isolated fabricated homes."""

from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from sqlite3 import Connection, OperationalError

import pytest

from aureus.common import AureusPaths, ManualClock
from aureus.common.sqlite import open_connection
from aureus.common.write_queue import DatabaseWriteQueue, WritePriority
from aureus.core import migrations
from aureus.core.portability import export_data, import_data
from aureus.memory import HistoricalMemory, MemoryIndex, MemorySource
from aureus.memory.summary_work import (
    Partition,
    SourceRef,
    WorkItem,
    cutover,
    get_work,
    record_dispatch,
    reserve_window,
)
from aureus.timeline import ActorType, TimelineDatabase

_NOW = datetime(2026, 12, 26, tzinfo=UTC)
_PREVIOUS = "0033_memo_revisions"
_EXCLUDED = MemorySource("synthetic", "memory", "fact_claims", (99,))
_TABLES = (
    "people",
    "accounts",
    "historical_person_keys",
    "local_profile_aliases",
    "local_profile_content",
    "memory_summary_cursors",
    "memory_summary_deltas",
    "memory_summary_facts",
    "memory_history",
    "memory_history_snapshots",
    "memory_edits",
    "memory_correction_audits",
    "memory_exclusions",
    "timeline",
)


def _previous(path: Path) -> AureusPaths:
    home = AureusPaths(path)
    home.data_dir.mkdir(parents=True)
    migrations._upgrade_database(home.database_file, _PREVIOUS)
    with closing(open_connection(home.database_file)) as db, db:
        db.execute("INSERT INTO people VALUES(17,'contact','虚构甲',?)", (_NOW.isoformat(),))
        db.execute("INSERT INTO accounts VALUES('qq','synthetic-account',17)")
        db.execute("INSERT INTO historical_person_keys VALUES('synthetic','A',17)")
        db.execute("""INSERT INTO local_profile_aliases VALUES('synthetic','A','["甲的别名"]')""")
        db.execute(
            """INSERT INTO local_profile_content VALUES('synthetic','A','手工画像','[]',NULL)"""
        )
        db.execute("INSERT INTO memory_summary_cursors VALUES('route','group',4)")
        db.execute(
            """INSERT INTO memory_summary_deltas
               VALUES(2,'route','group','原始摘要','[]','[]',?)""",
            (_NOW.isoformat(),),
        )
        db.execute("""INSERT INTO memory_summary_facts VALUES
            (7,2,'f1','旧地点','地点','旧址','speaker','[]',8),
            (8,2,'f2','新地点','地点','现址','speaker','[]',NULL)""")
        db.execute(
            """INSERT INTO memory_correction_audits VALUES(
            11,'change',?,?,'[]','[17]','applied',?,NULL)""",
            (
                MemorySource("aureus", "memory", "summary_facts", (7,)).encode(),
                MemorySource("aureus", "memory", "summary_facts", (8,)).encode(),
                _NOW.isoformat(),
            ),
        )
        db.execute("INSERT INTO memory_history_snapshots VALUES('synthetic','fixed')")
        for number, content in ((71, "未编辑的海港"), (72, "停用的海港")):
            db.execute(
                """INSERT INTO memory_history(id,source_key,content,actor_label,person_key,
                recorded_at,status,evidence) VALUES(?,?,?,'虚构甲','aureus:17',?,'active','[]')""",
                (
                    number,
                    MemorySource("synthetic", "memory", "fact_claims", (number,)).encode(),
                    content,
                    _NOW.timestamp(),
                ),
            )
        db.execute("""INSERT INTO memory_edits(kind,entry_id,edited_content,is_enabled,revision)
            VALUES('history',71,'合成港口',1,3),('history',72,NULL,0,5)""")
        db.execute(
            "INSERT INTO memory_exclusions VALUES('history',99,?,NULL)", (_EXCLUDED.encode(),)
        )
        db.execute(
            """INSERT INTO timeline(id,timestamp,actor_type,event_type,content,visibility)
            VALUES(24,?,'user','message','尚未处理的原件','user_only')""",
            (_NOW.isoformat(),),
        )
    return home


def _check(path: Path, *extra: str) -> dict[str, list[tuple[object, ...]]]:
    with closing(open_connection(path, read_only=True)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        return {
            table: [tuple(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY 1,2")]
            for table in (*_TABLES, *extra)
        }


@pytest.mark.asyncio
async def test_upgrade_and_restore(tmp_path: Path) -> None:
    home = _previous(tmp_path / "original")
    before = _check(home.database_file)
    clock = ManualClock(_NOW)
    upgraded = migrations.prepare_database(home, clock)
    assert upgraded.from_version == _PREVIOUS and upgraded.to_version == migrations.target_version()
    backup = upgraded.backup_path
    assert backup and _check(backup) == before == _check(home.database_file)
    with closing(open_connection(home.database_file)) as db:
        assert cutover(db, "timeline") == 24
        assert not db.execute("SELECT 1 FROM memory_summary_work").fetchall()

    timeline = TimelineDatabase(home.database_file, clock)
    timeline.open()
    writer = DatabaseWriteQueue(home.database_file)
    index = MemoryIndex(home.database_file, timeline, clock, write_queue=writer)
    index.open()
    try:
        new = timeline.append("message", "升级后追加的原件", ActorType.USER)

        def charge(conn: Connection) -> WorkItem:
            pending = reserve_window(
                conn,
                Partition("timeline", ("home", "user_only")),
                24,
                (SourceRef(new.id, "original-revision"),),
                _NOW,
            )
            return record_dispatch(conn, pending, _NOW, 1)

        receipt = writer.submit("test.reserve", WritePriority.BACKGROUND, charge).result(timeout=5)
        assert receipt.state == "paused" and receipt.attempts == 1
        writer.close()
        with pytest.raises(RuntimeError, match="写队列已关闭"):
            await index.resume_summary_work(
                receipt.key, receipt.revision, reviewed=True, allows=lambda _: True
            )
        assert index.token_coverage().pending > 0
    finally:
        writer.close()
        index.close()
        timeline.close()
    protected = ("memory_summary_work", "memory_summary_progress", "memory_summary_cutover")
    after = _check(home.database_file, *protected)
    copied = AureusPaths(tmp_path / "recovered")
    package = tmp_path / "copy.zip"
    export_data(home, package, clock)
    import_data(copied, package, clock)
    assert migrations.prepare_database(copied, clock).backup_path is None
    assert _check(copied.database_file, *protected) == after
    copied_timeline = TimelineDatabase(copied.database_file, clock)
    copied_timeline.open()
    copied_index = MemoryIndex(copied.database_file, copied_timeline, clock)
    copied_index.open()
    try:
        copied_index.index_more(100, lambda _: None)
        assert copied_index.token_coverage().complete
        [kept] = copied_index.search(("港口",), (), 5)
        assert kept.text == "合成港口" and kept.owner_key == "aureus:17"
        assert not copied_index.search(("海港",), (), 5)
        assert copied_index.publish([HistoricalMemory(_EXCLUDED, "不应复活")]) == 0
        with copied_index.read_connection() as db:
            assert get_work(db, receipt.key) == receipt
    finally:
        copied_index.close()
        copied_timeline.close()
    assert _check(copied.database_file, *protected) == after

    # Restore only into a separate, empty target. Later originals must survive.
    restored = AureusPaths(tmp_path / "before-upgrade")
    restored.data_dir.mkdir(parents=True)
    migrations._restore_database(backup, restored.database_file)
    assert migrations.current_version(restored) == _PREVIOUS
    assert _check(restored.database_file) == _check(backup) == before
    assert _check(home.database_file, *protected) == after
    assert after["timeline"][-1][0] == new.id > 24


def test_failed_upgrade_preserves_the_previous_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = _previous(tmp_path / "failed")
    before = _check(home.database_file)
    original = migrations._upgrade_database

    def fail(database: Path, revision: str) -> None:
        original(database, revision)
        raise OperationalError("synthetic failure after migration")

    with monkeypatch.context() as patch:
        patch.setattr(migrations, "_upgrade_database", fail)
        with pytest.raises(migrations.MigrationError) as failure:
            migrations.prepare_database(home, ManualClock(_NOW))
    assert isinstance(failure.value.__cause__, OperationalError)
    assert migrations.current_version(home) == _PREVIOUS
    assert _check(home.database_file) == before
    assert migrations.prepare_database(home, ManualClock(_NOW)).from_version == _PREVIOUS
    assert _check(home.database_file) == before
