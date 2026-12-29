"""表达向量索引的版本发布、读者隔离与并发边界（D259/D284）。"""

import asyncio
import json
import os
import subprocess
import sys
from array import array
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from math import sqrt
from pathlib import Path
from sqlite3 import Connection, IntegrityError
from threading import Event

import pytest

from aureus.common import BudgetCalendar, ManualClock, sqlite
from aureus.common.sqlite import enable_wal, open_connection, write_transaction
from aureus.memory import expression_index, expression_ranking
from aureus.memory.expression_index import (
    EXPRESSION_PUBLISH_BATCH_SIZE,
    ExpressionIndexConflictError,
    ExpressionVectorIndex,
)
from aureus.memory.expression_ranking import (
    MAX_VECTOR_CANDIDATES,
    IndexedExpression,
    Vector,
    rank_expressions,
    usage_groups,
    usage_labels,
)
from aureus.memory.language_matching import LanguageEntry
from aureus.organs import CallAttempt
from aureus.safety import Ledger

SPACE = "synthetic-index"
OTHER_SPACE = "synthetic-other-index"
BATCH_ENTRY_COUNT = EXPRESSION_PUBLISH_BATCH_SIZE * 2 + 50


def _entry(number: int, *, text_prefix: str = "说法") -> LanguageEntry:
    return LanguageEntry(
        f"{text_prefix}{number:03}",
        f"场景{number:03}",
        "",
        1,
        (number,),
        frozenset(),
        entry_key=f"numbered:{number:03}",
    )


def _vector(number: int, *, offset: float = 0.0) -> tuple[float, float]:
    return (1.0 + number, 1.0 + offset)


@pytest.mark.parametrize(
    ("left", "right", "same_style", "similarity", "at_default", "at_lower"),
    [
        ("高兴欢迎朋友", "开心欢迎朋友", False, 0.92, 1, 1),
        ("高兴欢迎朋友", "开心欢迎朋友", False, 0.90, 2, 1),
        ("同意朋友请求", "拒绝朋友请求", False, 0.91, 2, 1),
        ("答应第1个请求", "答应第2个请求", False, 1.0, 2, 2),
        ("称赞朋友表现", "批评朋友表现", True, 1.0, 2, 2),
        ("朋友到访", "朋友离开", False, 1.0, 2, 2),
    ],
)
def test_usage_similarity_tradeoffs_with_controlled_unit_vectors(
    monkeypatch: pytest.MonkeyPatch,
    left: str,
    right: str,
    same_style: bool,
    similarity: float,
    at_default: int,
    at_lower: int,
) -> None:
    """Measure the threshold boundary independently of any provider's embedding quality."""
    first = LanguageEntry("说法甲", left, "", 1, (), frozenset(), entry_key="a")
    second = LanguageEntry(
        "说法甲" if same_style else "说法乙", right, "", 1, (), frozenset(), entry_key="b"
    )
    indexed = [
        IndexedExpression(first, (1.0, 0.0), 1),
        IndexedExpression(second, (similarity, sqrt(1 - similarity**2)), 2),
    ]
    assert len(usage_groups([first, second], usage_labels(indexed))) == at_default
    monkeypatch.setattr(expression_ranking, "_USAGE_SIMILARITY", 0.90)
    assert len(usage_groups([first, second], usage_labels(indexed))) == at_lower


def _snapshot(
    index: ExpressionVectorIndex, space: str = SPACE
) -> dict[str, tuple[str, str, int, int]]:
    return index._read_snapshot(space)[1]


def _generation(path: Path, space: str = SPACE) -> int:
    with closing(open_connection(path, read_only=True)) as connection:
        row = connection.execute(
            "SELECT generation FROM expression_runtime_generations WHERE space = ?", (space,)
        ).fetchone()
    return 0 if row is None else row["generation"]


def _active_version(path: Path, space: str = SPACE) -> int | None:
    with closing(open_connection(path, read_only=True)) as connection:
        row = connection.execute(
            "SELECT version FROM expression_runtime_active_versions WHERE space = ?", (space,)
        ).fetchone()
    return None if row is None else row["version"]


def _staging_versions(path: Path, space: str = SPACE) -> list[int]:
    with closing(open_connection(path, read_only=True)) as connection:
        return [
            row[0]
            for row in connection.execute(
                "SELECT version FROM expression_runtime_versions "
                "WHERE space = ? AND state = 'staging' ORDER BY version",
                (space,),
            )
        ]


def _published_versions(path: Path, space: str = SPACE) -> list[int]:
    with closing(open_connection(path, read_only=True)) as connection:
        return [
            row[0]
            for row in connection.execute(
                "SELECT version FROM expression_runtime_versions "
                "WHERE space = ? AND state = 'published' ORDER BY version",
                (space,),
            )
        ]


def _staged_row_count(path: Path, space: str = SPACE) -> int:
    with closing(open_connection(path, read_only=True)) as connection:
        return connection.execute(
            "SELECT COUNT(*) FROM expression_runtime_version_vectors "
            "WHERE space = ? AND version IN "
            "(SELECT version FROM expression_runtime_versions "
            "WHERE space = ? AND state = 'staging')",
            (space, space),
        ).fetchone()[0]


def _external_publish(
    path: Path,
    space: str,
    entries: Sequence[LanguageEntry],
    vectors: Sequence[Vector],
) -> int:
    """模拟另一个进程提交一个完整版本。"""
    with write_transaction(path, operation="test.external_publish") as connection:
        base = ExpressionVectorIndex._read_active_version(connection, space)
        version = ExpressionVectorIndex._next_version(connection, space)
        dimension = len(vectors[0])
        connection.execute(
            "INSERT INTO expression_runtime_versions "
            "(space, version, base_version, state, dimension) VALUES (?, ?, ?, 'published', ?)",
            (space, version, base, dimension),
        )
        connection.executemany(
            "INSERT INTO expression_runtime_version_vectors "
            "(space, version, entry_key, fingerprint, vector, dimension, cluster) "
            "VALUES (?, ?, ?, ?, ?, ?, 0)",
            [
                (
                    space,
                    version,
                    entry.entry_key,
                    expression_ranking.fingerprint(entry),
                    json.dumps(vector),
                    dimension,
                )
                for entry, vector in zip(entries, vectors, strict=True)
            ],
        )
        connection.execute(
            "INSERT INTO expression_runtime_active_versions (space, version) VALUES (?, ?) "
            "ON CONFLICT(space) DO UPDATE SET version = excluded.version",
            (space, version),
        )
        ExpressionVectorIndex._bump_generation(connection, space)
    return version


@pytest.fixture
def vector_index(tmp_path: Path) -> tuple[Path, ExpressionVectorIndex]:
    path = tmp_path / "index.sqlite"
    with closing(open_connection(path)) as connection:
        enable_wal(connection)
    return path, ExpressionVectorIndex(path)


def test_rank_expressions_respects_candidate_limit() -> None:
    """60 条已索引候选按上限截断，默认硬上限是 50。"""
    indexed = [IndexedExpression(_entry(index), (1.0, index / 100), 0) for index in range(60)]
    assert MAX_VECTOR_CANDIDATES == 50
    assert len(rank_expressions(indexed, (1.0, 0.0), 50)) == 50
    assert len(rank_expressions(indexed, (1.0, 0.0), 20)) == 20
    assert len(rank_expressions(indexed, (1.0, 0.0), 5)) == 5


@pytest.mark.asyncio
async def test_ledger_records_while_expression_commit_is_fitting(
    vector_index: tuple[Path, ExpressionVectorIndex], monkeypatch: pytest.MonkeyPatch
) -> None:
    path, index = vector_index
    ledger = Ledger(
        path, ManualClock(datetime(2026, 11, 29, tzinfo=UTC)), calendar=BudgetCalendar(UTC)
    )
    ledger.open()
    fitting = Event()
    release_fit = Event()
    fit = expression_index._fit_clusters

    def pause_fit(
        vectors: Sequence[tuple[float, ...]], count: int
    ) -> tuple[list[int], list[tuple[float, ...]]]:
        fitting.set()
        assert release_fit.wait(10)
        return fit(vectors, count)

    monkeypatch.setattr(expression_index, "_fit_clusters", pause_fit)
    monkeypatch.setattr(sqlite, "WRITE_GATE_TIMEOUT_SECONDS", 0.25)
    publish = asyncio.create_task(asyncio.to_thread(index.rebuild, SPACE, [_entry(1)], [(1.0,)]))
    try:
        assert await asyncio.to_thread(fitting.wait, 5)
        await ledger.record_with_retry("planner", [CallAttempt("synthetic", "synthetic", 1, 1)])
        assert len(ledger.entries()) == 1
        assert _snapshot(index) == {}
    finally:
        release_fit.set()
        try:
            await publish
        finally:
            ledger.close()
    assert len(_snapshot(index)) == 1


def test_noop_publish_does_not_open_a_write_transaction(
    vector_index: tuple[Path, ExpressionVectorIndex],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path, index = vector_index
    entries = [_entry(1), _entry(2)]
    vectors = [(1.0, 0.0), (0.0, 1.0)]
    index.publish(SPACE, entries, vectors)
    version = _active_version(path)
    generation = _generation(path)
    transactions: list[str] = []

    @contextmanager
    def trace(database: Path, *, operation: str) -> Iterator[Connection]:
        transactions.append(operation)
        with write_transaction(database, operation=operation) as connection:
            yield connection

    monkeypatch.setattr(expression_index, "write_transaction", trace)
    index.publish(SPACE, entries, vectors)
    assert transactions == []
    assert _active_version(path) == version
    assert _generation(path) == generation


def test_readers_see_old_snapshot_until_complete_switch(
    vector_index: tuple[Path, ExpressionVectorIndex],
) -> None:
    path, index = vector_index
    old_entries = [_entry(1), _entry(2)]
    new_entries = [_entry(2), _entry(3)]
    index.publish(SPACE, old_entries, [(1.0, 0.0), (0.0, 1.0)])
    old_version = _active_version(path)
    old_rows = _snapshot(index)

    build = index.begin_rebuild(SPACE, complete=True)
    build.stage(new_entries, [(1.0,), (-1.0,)])
    assert _active_version(path) == old_version
    assert _snapshot(index) == old_rows
    assert {item.entry.entry_key for item in index.indexed(SPACE, new_entries)} == {"numbered:002"}
    build.commit()

    assert _active_version(path) != old_version
    assert set(_snapshot(index)) == {entry.entry_key for entry in new_entries}
    assert {item.entry.entry_key for item in index.indexed(SPACE, new_entries)} == {
        entry.entry_key for entry in new_entries
    }
    assert old_version in _published_versions(path)


def test_full_rebuild_removes_entries_absent_from_new_snapshot(
    vector_index: tuple[Path, ExpressionVectorIndex],
) -> None:
    path, index = vector_index
    index.publish(SPACE, [_entry(1), _entry(2)], [(1.0, 0.0), (0.0, 1.0)])
    index.rebuild(SPACE, [_entry(2), _entry(3)], [(0.0, 1.0), (-1.0, 0.0)])
    assert set(_snapshot(index)) == {"numbered:002", "numbered:003"}
    assert _active_version(path) is not None


def test_dimension_change_drops_incompatible_rows_in_one_version(
    vector_index: tuple[Path, ExpressionVectorIndex],
) -> None:
    path, index = vector_index
    index.publish(SPACE, [_entry(1), _entry(2)], [(1.0, 0.0), (0.0, 1.0)])
    old_version = _active_version(path)
    index.publish(SPACE, [_entry(3)], [(1.0,)])
    assert set(_snapshot(index)) == {"numbered:003"}
    assert _active_version(path) != old_version
    assert _snapshot(index)["numbered:003"][2] == 1


def test_failed_build_keeps_old_version_and_cleans_staging(
    vector_index: tuple[Path, ExpressionVectorIndex],
) -> None:
    path, index = vector_index
    index.publish(SPACE, [_entry(1), _entry(2)], [(1.0, 0.0), (0.0, 1.0)])
    old_version = _active_version(path)
    old_rows = _snapshot(index)
    with write_transaction(path, operation="test.reject_stage_insert") as connection:
        connection.execute("""
            CREATE TRIGGER reject_expression_stage_insert
            BEFORE INSERT ON expression_runtime_version_vectors
            WHEN NEW.entry_key = 'numbered:003'
            BEGIN SELECT RAISE(ABORT, 'synthetic staging failure'); END
        """)
    with pytest.raises(IntegrityError, match="synthetic staging failure"):
        index.rebuild(SPACE, [_entry(2), _entry(3)], [(0.0, 1.0), (-1.0, 0.0)])
    assert _active_version(path) == old_version
    assert _snapshot(index) == old_rows
    assert _staging_versions(path) == []
    assert _staged_row_count(path) == 0


def test_cancel_cleans_staging_without_changing_active_version(
    vector_index: tuple[Path, ExpressionVectorIndex],
) -> None:
    path, index = vector_index
    index.publish(SPACE, [_entry(1)], [(1.0, 0.0)])
    old_version = _active_version(path)
    build = index.begin_rebuild(SPACE, complete=True)
    build.stage([_entry(2)], [(0.0, 1.0)])
    assert _staging_versions(path)
    build.cancel()
    assert _active_version(path) == old_version
    assert _staging_versions(path) == []
    assert set(_snapshot(index)) == {"numbered:001"}


def test_startup_cleanup_removes_interrupted_staging(
    vector_index: tuple[Path, ExpressionVectorIndex],
) -> None:
    path, index = vector_index
    index.publish(SPACE, [_entry(1)], [(1.0, 0.0)])
    old_version = _active_version(path)
    with write_transaction(path, operation="test.interrupted_staging") as connection:
        connection.execute(
            "INSERT INTO expression_runtime_versions "
            "(space, version, base_version, state, dimension) "
            "VALUES (?, 99, ?, 'staging', 2)",
            (SPACE, old_version),
        )
        connection.execute(
            "INSERT INTO expression_runtime_version_vectors "
            "(space, version, entry_key, fingerprint, vector, dimension, cluster) "
            "VALUES (?, 99, ?, ?, ?, 2, 0)",
            (
                SPACE,
                _entry(2).entry_key,
                expression_ranking.fingerprint(_entry(2)),
                json.dumps((0.0, 1.0)),
            ),
        )
    ExpressionVectorIndex.recover_interrupted_builds(path)
    assert _staging_versions(path) == []
    assert _active_version(path) == old_version
    assert set(_snapshot(index)) == {"numbered:001"}


def test_external_commit_is_rejected_without_overwriting_it(
    vector_index: tuple[Path, ExpressionVectorIndex],
) -> None:
    path, index = vector_index
    index.publish(SPACE, [_entry(1)], [(1.0, 0.0)])
    build = index.begin_rebuild(SPACE, complete=True)
    build.stage([_entry(2)], [(0.0, 1.0)])
    external_version = _external_publish(path, SPACE, [_entry(9)], [(1.0, 1.0)])
    with pytest.raises(ExpressionIndexConflictError):
        build.commit()
    assert _active_version(path) == external_version
    assert set(_snapshot(index)) == {"numbered:001", "numbered:009"}
    assert _staging_versions(path) == []


def test_cross_process_commit_is_rejected_without_losing_other_rows(
    vector_index: tuple[Path, ExpressionVectorIndex],
) -> None:
    path, index = vector_index
    index.publish(SPACE, [_entry(1)], [(1.0, 0.0)])
    build = index.begin_rebuild(SPACE, complete=True)
    build.stage([_entry(2)], [(0.0, 1.0)])
    script = """
import sys
from array import array
from pathlib import Path
from aureus.memory import ExpressionVectorIndex
from aureus.memory.language_matching import LanguageEntry

db = Path(sys.argv[1])
entry = LanguageEntry('外部说法', '外部场景', '', 1, (2,), frozenset(), entry_key='numbered:009')
ExpressionVectorIndex(db).publish('synthetic-index', [entry], [(1.0, 1.0)])
"""
    environment = dict(os.environ, PYTHONPATH=str(Path(__file__).parents[2]))
    subprocess.run(
        [sys.executable, "-c", script, str(path)],
        cwd=Path(__file__).parents[2],
        env=environment,
        check=True,
        capture_output=True,
        text=True,
    )
    with pytest.raises(ExpressionIndexConflictError):
        build.commit()
    assert set(_snapshot(index)) == {"numbered:001", "numbered:009"}
    assert _staging_versions(path) == []


def test_staging_writes_in_short_batches_and_switch_is_one_short_transaction(
    vector_index: tuple[Path, ExpressionVectorIndex],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path, index = vector_index
    entries = [_entry(number) for number in range(BATCH_ENTRY_COUNT)]
    vectors = [_vector(number) for number in range(BATCH_ENTRY_COUNT)]
    changes: list[tuple[str, int]] = []

    @contextmanager
    def trace(database: Path, *, operation: str) -> Iterator[Connection]:
        with write_transaction(database, operation=operation) as connection:
            yield connection
            changes.append((operation, connection.total_changes))

    monkeypatch.setattr(expression_index, "write_transaction", trace)
    build = index.begin_rebuild(SPACE, complete=True)
    build.stage(entries, vectors)
    assert _snapshot(index) == {}
    assert _staged_row_count(path) == BATCH_ENTRY_COUNT
    build.commit()
    stage_changes = [
        count for operation, count in changes if operation == "memory.expression_index_stage"
    ]
    assert stage_changes[:3] == [
        EXPRESSION_PUBLISH_BATCH_SIZE,
        EXPRESSION_PUBLISH_BATCH_SIZE,
        BATCH_ENTRY_COUNT - EXPRESSION_PUBLISH_BATCH_SIZE * 2,
    ]
    assert _active_version(path) is not None
    assert len(_snapshot(index)) == BATCH_ENTRY_COUNT


def test_discard_waits_for_same_space_build(
    vector_index: tuple[Path, ExpressionVectorIndex], monkeypatch: pytest.MonkeyPatch
) -> None:
    path, index = vector_index
    index.publish(SPACE, [_entry(1)], [(1.0, 0.0)])
    staging = Event()
    release = Event()
    finished = Event()
    original_stage = index._write_staging_rows

    def pause_stage(
        space: str,
        version: int,
        rows: Sequence[tuple[str, int, str, str, str, int, int]],
        remove: Sequence[str],
    ) -> None:
        staging.set()
        assert release.wait(10)
        original_stage(space, version, rows, remove)

    def discard() -> None:
        index.discard_incompatible(SPACE, 2)
        finished.set()

    monkeypatch.setattr(index, "_write_staging_rows", pause_stage)
    with ThreadPoolExecutor(max_workers=2) as pool:
        build = pool.submit(index.rebuild, SPACE, [_entry(2)], [(1.0,)])
        assert staging.wait(5)
        discard_future = pool.submit(discard)
        try:
            assert not finished.wait(0.05)
        finally:
            release.set()
        build.result(timeout=5)
        discard_future.result(timeout=5)
    assert finished.is_set()
    assert set(_snapshot(index)) == set()
    assert _generation(path) == 3


def test_indexed_reuses_snapshot_until_generation_changes(
    vector_index: tuple[Path, ExpressionVectorIndex], monkeypatch: pytest.MonkeyPatch
) -> None:
    path, index = vector_index
    entries = [_entry(1), _entry(2)]
    vectors = [(1.0, 0.0), (0.0, 1.0)]
    index.publish(SPACE, entries, vectors)
    read = index._read_snapshot_from_connection
    reads = 0

    def counted(connection: Connection, space: str, version: int | None = None):
        nonlocal reads
        reads += 1
        return read(connection, space, version)

    monkeypatch.setattr(index, "_read_snapshot_from_connection", counted)
    first = index.indexed(SPACE, entries)
    second = index.indexed(SPACE, entries)
    assert reads == 1
    assert [
        (
            item.entry.entry_key,
            expression_ranking.fingerprint(item.entry),
            item.cluster,
            tuple(item.vector),
        )
        for item in first
    ] == [
        (
            item.entry.entry_key,
            expression_ranking.fingerprint(item.entry),
            item.cluster,
            tuple(item.vector),
        )
        for item in second
    ]
    assert all(isinstance(item.vector, array) and item.vector.typecode == "d" for item in second)
    _external_publish(path, SPACE, entries, [(0.0, 1.0), (1.0, 0.0)])
    changed = index.indexed(SPACE, entries)
    assert reads == 2
    assert tuple(changed[0].vector) == (0.0, 1.0)


def test_indexed_cache_is_per_space(
    vector_index: tuple[Path, ExpressionVectorIndex], monkeypatch: pytest.MonkeyPatch
) -> None:
    path, index = vector_index
    entries = [_entry(1)]
    _external_publish(path, SPACE, entries, [(1.0, 0.0)])
    _external_publish(path, OTHER_SPACE, entries, [(0.0, 1.0)])
    read = index._read_snapshot_from_connection
    spaces = []

    def counted(connection: Connection, space: str, version: int | None = None):
        spaces.append(space)
        return read(connection, space, version)

    monkeypatch.setattr(index, "_read_snapshot_from_connection", counted)
    assert tuple(index.indexed(SPACE, entries)[0].vector) == (1.0, 0.0)
    assert tuple(index.indexed(OTHER_SPACE, entries)[0].vector) == (0.0, 1.0)
    assert tuple(index.indexed(SPACE, entries)[0].vector) == (1.0, 0.0)
    assert spaces == [SPACE, OTHER_SPACE, SPACE]
