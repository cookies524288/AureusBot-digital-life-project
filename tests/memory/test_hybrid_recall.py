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
from aureus.common.conversation_episode_schema import EPISODE_OBJECTS
from aureus.common.fact_support_schema import FACT_SUPPORT_OBJECTS
from aureus.common.fact_version_schema import FACT_VERSION_OBJECTS
from aureus.common.history_job_schema import HISTORY_JOB_OBJECTS
from aureus.common.memory_token_schema import TOKEN_OBJECTS, TOKEN_SHADOWS
from aureus.common.summary_work_schema import SUMMARY_WORK_OBJECTS
from aureus.core.migration_schema import POST_BASELINE_OBJECTS, _normalize_sql
from aureus.core.migrations import _alembic_config, prepare_database
from aureus.memory import HistoricalMemory, MemoryHit, MemoryIndex, MemorySource
from aureus.timeline import TimelineDatabase

_PREVIOUS_REVISION = "0003_expression_runtime_versions"
_HYBRID_REVISION = "0004_hybrid_memory"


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
        for key, expected_sql in POST_BASELINE_OBJECTS.items():
            if (
                key == ("table", "memory_exclusions")
                or key in SUMMARY_WORK_OBJECTS
                or key in FACT_SUPPORT_OBJECTS
                or key in FACT_VERSION_OBJECTS
                or key in HISTORY_JOB_OBJECTS
                or key in EPISODE_OBJECTS
                or key in TOKEN_OBJECTS
                or key in TOKEN_SHADOWS
            ):
                # D457 arrived in 0029 with D516 in 0034–0036 and D517–D518 in 0037–0039.
                assert (
                    connection.execute(
                        "SELECT 1 FROM sqlite_master WHERE type=? AND name=?", key
                    ).fetchone()
                    is None
                )
                continue
            if not key[1].startswith(
                ("expression_runtime_", "memory_", "ix_memory_correction_", "ix_memory_stale_")
            ):
                continue
            actual = connection.execute(
                "SELECT sql FROM sqlite_master WHERE type = ? AND name = ?", key
            ).fetchone()
            assert actual is not None
            assert _normalize_sql(actual[0]) == _normalize_sql(expected_sql)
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
        assert (
            connection.execute(
                "SELECT name FROM sqlite_master WHERE name IN "
                "('memory_knowledge_vectors', 'memory_correction_audits', 'memory_stale_marks', "
                "'memory_reinforcement', 'ix_memory_correction_old_fact', "
                "'ix_memory_correction_new_fact', 'ix_memory_stale_operation')"
            ).fetchall()
            == []
        )
    command.upgrade(config, _HYBRID_REVISION)
    with closing(sqlite3.connect(database)) as connection:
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
