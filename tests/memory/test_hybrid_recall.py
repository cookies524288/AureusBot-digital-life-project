"""长期记忆的派生数据迁移和混合召回。"""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from alembic import command

from aureus.common import AureusPaths, ManualClock
from aureus.core.migration_schema import POST_BASELINE_OBJECTS, _normalize_sql
from aureus.core.migrations import _alembic_config, prepare_database
from aureus.memory import HistoricalMemory, MemoryHit, MemoryIndex, MemorySource
from aureus.timeline import TimelineDatabase

_PREVIOUS_REVISION = "0003_expression_runtime_versions"
_HYBRID_REVISION = "0004_hybrid_memory"
_EXPRESSION_OBJECTS = {
    ("table", "expression_runtime_versions"),
    ("table", "expression_runtime_version_vectors"),
    ("table", "expression_runtime_version_deletions"),
    ("table", "expression_runtime_active_versions"),
}
_HYBRID_OBJECTS = _EXPRESSION_OBJECTS | {
    ("table", "memory_knowledge_vectors"),
    ("table", "memory_correction_audits"),
    ("table", "memory_stale_marks"),
    ("table", "memory_reinforcement"),
    ("index", "ix_memory_correction_old_fact"),
    ("index", "ix_memory_correction_new_fact"),
    ("index", "ix_memory_stale_operation"),
}


def _assert_revision_objects(
    connection: sqlite3.Connection, expected: set[tuple[str, str]]
) -> None:
    """核对该版本在迁移清单中的全部对象和定义，后续版本新增的对象应当不存在。"""
    names = {name for _, name in POST_BASELINE_OBJECTS}
    actual = {
        (kind, name): _normalize_sql(sql)
        for kind, name, sql in connection.execute("SELECT type, name, sql FROM sqlite_master")
        if name in names
    }
    assert actual == {key: _normalize_sql(POST_BASELINE_OBJECTS[key]) for key in expected}


@pytest.mark.parametrize("existing", [False, True])
def test_migration_0004_upgrade_and_downgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, existing: bool
) -> None:
    database = tmp_path / "memory.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(database))
    config = _alembic_config()
    saved_index = ("synthetic", 8)
    if existing:
        command.upgrade(config, _PREVIOUS_REVISION)
        with closing(sqlite3.connect(database)) as connection, connection:
            connection.execute(
                "INSERT INTO expression_runtime_active_versions VALUES (?, ?)", saved_index
            )

    command.upgrade(config, _HYBRID_REVISION)
    with closing(sqlite3.connect(database)) as connection, connection:
        _assert_revision_objects(connection, _HYBRID_OBJECTS)
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (
            _HYBRID_REVISION,
        )
        for table in (
            "memory_knowledge_vectors",
            "memory_correction_audits",
            "memory_stale_marks",
            "memory_reinforcement",
        ):
            assert connection.execute(f"SELECT * FROM {table}").fetchall() == []
        assert connection.execute(
            "SELECT * FROM expression_runtime_active_versions"
        ).fetchall() == ([saved_index] if existing else [])
        connection.execute(
            "INSERT INTO memory_knowledge_vectors VALUES (?, ?, ?, ?, ?, ?)",
            ("space", "fact", "synthetic:1", "fingerprint", b"\x00\x00\x80\x3f", 1.0),
        )

    command.downgrade(config, _PREVIOUS_REVISION)
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (
            _PREVIOUS_REVISION,
        )
        assert connection.execute(
            "SELECT * FROM expression_runtime_active_versions"
        ).fetchall() == ([saved_index] if existing else [])
        _assert_revision_objects(connection, _EXPRESSION_OBJECTS)
    command.upgrade(config, _HYBRID_REVISION)
    with closing(sqlite3.connect(database)) as connection:
        _assert_revision_objects(connection, _HYBRID_OBJECTS)
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (
            _HYBRID_REVISION,
        )
        assert connection.execute(
            "SELECT * FROM expression_runtime_active_versions"
        ).fetchall() == ([saved_index] if existing else [])
        assert connection.execute("SELECT * FROM memory_knowledge_vectors").fetchall() == []


@pytest.mark.asyncio
async def test_semantic_recall_finds_synonym_without_literal_overlap(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path)
    clock = ManualClock(datetime(2026, 12, 4, tzinfo=UTC))
    prepare_database(paths, clock)
    timeline = TimelineDatabase(paths.database_file, clock)
    timeline.open()
    index = MemoryIndex(paths.database_file, timeline, clock)
    index.open()
    try:
        source = MemorySource("synthetic", "memory", "paragraphs", ("p1",))
        assert index.publish([HistoricalMemory(source, "海豚擅长回声定位。")]) == 1
        assert not index.search(("宽吻鲸",), (), 5)
        batch = index.knowledge_missing("space-a")
        assert [item.memory.source for item in batch] == [source]
        await index.publish_knowledge_vectors("space-a", batch, ((2.0, 0.0),))
        assert not index.knowledge_missing("space-a")
        [match] = index.search_knowledge_vectors("space-a", (5.0, 0.0), 5)
        assert match.source == source and match.relevance == pytest.approx(1.0)
        assert not index.search_knowledge_vectors("space-b", (5.0, 0.0), 5)
        assert index.update_resource("history", 1, "鳄鱼喜欢晒太阳。", None)
        assert not index.search_knowledge_vectors("space-a", (5.0, 0.0), 5)
        assert index.knowledge_missing("space-a")[0].memory.text == "鳄鱼喜欢晒太阳。"
    finally:
        index.close()
        timeline.close()


@pytest.mark.asyncio
async def test_export_bundle_excludes_knowledge_vectors(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path)
    clock = ManualClock(datetime(2026, 12, 4, tzinfo=UTC))
    prepare_database(paths, clock)
    timeline = TimelineDatabase(paths.database_file, clock)
    timeline.open()
    index = MemoryIndex(paths.database_file, timeline, clock)
    index.open()
    try:
        source = MemorySource("synthetic", "memory", "paragraphs", ("p1",))
        index.publish([HistoricalMemory(source, "合成资料")])
        batch = index.knowledge_missing("private-synthetic-space")
        await index.publish_knowledge_vectors("private-synthetic-space", batch, ((1.0,),))
        exported = BytesIO()
        index.export_knowledge(exported)
        with ZipFile(exported) as archive:
            assert all("vector" not in name for name in archive.namelist())
            assert all(
                b"private-synthetic-space" not in archive.read(name) for name in archive.namelist()
            )
    finally:
        index.close()
        timeline.close()


def test_rrf_fusion_is_deterministic_and_deduplicates(tmp_path: Path) -> None:
    database = tmp_path / "memory.db"
    timeline = TimelineDatabase(database)
    index = MemoryIndex(database, timeline)
    sparse = MemoryHit(1, None, "", "字面")
    both = MemoryHit(2, None, "", "双路")
    vector = MemoryHit(3, None, "", "语义")
    assert index.fuse_recall([sparse, both], [vector, both], [both], 3) == [both, vector, sparse]
    assert not database.exists()
