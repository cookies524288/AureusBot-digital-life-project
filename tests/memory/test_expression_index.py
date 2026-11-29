"""表达向量候选上限（D119）和原子发布（D187）。"""

import asyncio
import logging
import os
import subprocess
import sys
import time
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from sqlite3 import Connection, IntegrityError
from threading import Event

import pytest

from aureus.common import BudgetCalendar, ManualClock, sqlite
from aureus.common.sqlite import enable_wal, open_connection, write_transaction
from aureus.memory import expression_index
from aureus.memory.expression_index import (
    EXPRESSION_PUBLISH_BATCH_SIZE,
    MAX_VECTOR_CANDIDATES,
    ExpressionIndexConflictError,
    ExpressionVectorIndex,
    IndexedExpression,
    Vector,
    rank_expressions,
)
from aureus.memory.language_matching import LanguageEntry
from aureus.organs import CallAttempt
from aureus.safety import Ledger

SPACE = "synthetic-index"
OTHER_SPACE = "synthetic-other-index"


def _entry(number: int) -> LanguageEntry:
    return LanguageEntry(
        f"说法{number:02}",
        f"场景{number:02}",
        "",
        1,
        (number,),
        frozenset(),
        entry_key=f"synthetic:{number:02}",
    )


def _snapshot(path: Path, space: str = SPACE) -> list[tuple[str, str, str, int, int]]:
    with closing(open_connection(path, read_only=True)) as connection:
        return [
            (key, mark, vector, dimension, cluster)
            for key, mark, vector, dimension, cluster in connection.execute(
                "SELECT entry_key, fingerprint, vector, dimension, cluster "
                "FROM expression_runtime_vectors WHERE space = ? ORDER BY entry_key",
                (space,),
            )
        ]


BATCH_ENTRY_COUNT = EXPRESSION_PUBLISH_BATCH_SIZE * 2 + 50


def _numbered_entry(number: int, *, text_prefix: str = "说法") -> LanguageEntry:
    """编号固定三位，条目键的字典序与数字顺序一致，批次边界可预测。"""
    return LanguageEntry(
        f"{text_prefix}{number:03}",
        f"场景{number:03}",
        "",
        1,
        (number,),
        frozenset(),
        entry_key=f"numbered:{number:03}",
    )


def _numbered_vector(number: int, *, offset: float = 0.0) -> tuple[float, float]:
    return (1.0 + number, 1.0 + offset)


def _generation(path: Path, space: str = SPACE) -> int:
    with closing(open_connection(path, read_only=True)) as connection:
        row = connection.execute(
            "SELECT generation FROM expression_runtime_generations WHERE space = ?", (space,)
        ).fetchone()
    return 0 if row is None else row["generation"]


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
async def test_ledger_records_while_expression_publish_is_fitting(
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

    def pause_fit(vectors: Sequence[Vector], count: int) -> tuple[list[int], list[Vector]]:
        fitting.set()
        assert release_fit.wait(10)
        return fit(vectors, count)

    monkeypatch.setattr(expression_index, "_fit_clusters", pause_fit)
    monkeypatch.setattr(sqlite, "WRITE_GATE_TIMEOUT_SECONDS", 0.25)
    publish = asyncio.create_task(asyncio.to_thread(index.publish, SPACE, [_entry(1)], [(1.0,)]))
    try:
        assert await asyncio.to_thread(fitting.wait, 5)
        await ledger.record_with_retry("planner", [CallAttempt("synthetic", "synthetic", 1, 1)])
        assert len(ledger.entries()) == 1
        assert _snapshot(path) == []
    finally:
        release_fit.set()
        try:
            await publish
        finally:
            ledger.close()
    assert len(_snapshot(path)) == 1


def test_publication_changes_only_different_rows_and_keeps_other_spaces(
    vector_index: tuple[Path, ExpressionVectorIndex],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    path, index = vector_index
    entries = [_entry(1), _entry(2)]
    vectors = [(1.0, 0.0), (0.0, 1.0)]
    index.publish(SPACE, entries, vectors)
    index.publish(OTHER_SPACE, entries, vectors)
    before = _snapshot(path)
    other = _snapshot(path, OTHER_SPACE)
    transaction_changes: list[int] = []

    @contextmanager
    def trace_transaction(database: Path, *, operation: str) -> Iterator[Connection]:
        with write_transaction(database, operation=operation) as connection:
            yield connection
            transaction_changes.append(connection.total_changes)

    monkeypatch.setattr(expression_index, "write_transaction", trace_transaction)
    monkeypatch.setattr(sqlite, "SLOW_WRITE_WARNING_SECONDS", 0.0)
    monkeypatch.setattr(sqlite, "SLOW_WRITE_ERROR_SECONDS", 10.0)
    caplog.set_level(logging.WARNING, logger="aureus.common.sqlite")
    index.publish(SPACE, entries, vectors)
    assert _snapshot(path) == before
    assert transaction_changes == []
    assert not any(
        "memory.expression_index_publish" in record.getMessage() for record in caplog.records
    )

    replaced = _entry(3)
    index.publish(SPACE, [entries[0], replaced], [(1.0, 0.0), (0.0, -1.0)])
    # 向量和簇标签各自分批，写入的行数不少于“新增一条、删除一条、代号加一”。
    assert transaction_changes
    assert sum(transaction_changes) >= 2
    publish_records = [
        record.getMessage()
        for record in caplog.records
        if "operation=memory.expression_index_publish" in record.getMessage()
    ]
    assert len(publish_records) == len(transaction_changes)
    assert all("held_ms=" in record for record in publish_records)
    [first, second] = index.indexed(SPACE, [entries[0], replaced])
    assert first.vector == (1.0, 0.0)
    assert second.vector == (0.0, -1.0)
    assert _snapshot(path, OTHER_SPACE) == other


def test_discard_waits_for_same_space_publication(
    vector_index: tuple[Path, ExpressionVectorIndex], monkeypatch: pytest.MonkeyPatch
) -> None:
    path, index = vector_index
    fitting = Event()
    release_fit = Event()
    discard_started = Event()
    discard_finished = Event()
    fit = expression_index._fit_clusters

    def pause_fit(vectors: Sequence[Vector], count: int) -> tuple[list[int], list[Vector]]:
        fitting.set()
        assert release_fit.wait(10)
        return fit(vectors, count)

    def discard() -> None:
        discard_started.set()
        index.discard_incompatible(SPACE, 2)
        discard_finished.set()

    monkeypatch.setattr(expression_index, "_fit_clusters", pause_fit)
    with ThreadPoolExecutor(max_workers=2) as pool:
        publish = pool.submit(index.publish, SPACE, [_entry(1)], [(1.0,)])
        discard_future = None
        try:
            assert fitting.wait(5)
            discard_future = pool.submit(discard)
            assert discard_started.wait(5)
            assert not discard_finished.wait(0.05)
        finally:
            release_fit.set()
        publish.result(timeout=5)
        assert discard_future is not None
        discard_future.result(timeout=5)
    assert discard_finished.is_set()
    assert _snapshot(path) == []


def test_readers_see_complete_old_then_new_snapshot(
    vector_index: tuple[Path, ExpressionVectorIndex], monkeypatch: pytest.MonkeyPatch
) -> None:
    path, index = vector_index
    old_entries = [_entry(1), _entry(2)]
    new_entries = [_entry(2), _entry(3)]
    index.publish(SPACE, old_entries, [(1.0, 0.0), (0.0, 1.0)])
    index.publish(OTHER_SPACE, old_entries, [(1.0, 0.0), (0.0, 1.0)])
    before = _snapshot(path)
    other = _snapshot(path, OTHER_SPACE)
    written = Event()
    allow_commit = Event()

    @contextmanager
    def pause_commit(database: Path, *, operation: str) -> Iterator[Connection]:
        with write_transaction(database, operation=operation) as connection:
            yield connection
            written.set()
            assert allow_commit.wait(10)

    monkeypatch.setattr(expression_index, "write_transaction", pause_commit)
    with ThreadPoolExecutor(max_workers=4) as pool:
        publish = pool.submit(index.publish, SPACE, new_entries, [(1.0,), (-1.0,)])
        try:
            assert written.wait(5)
            assert [result for result in pool.map(_snapshot, [path] * 3)] == [before] * 3
        finally:
            allow_commit.set()
        publish.result(timeout=5)
        after = _snapshot(path)
        assert list(pool.map(_snapshot, [path] * 3)) == [after] * 3
    assert [(row[0], row[3]) for row in after] == [(entry.entry_key, 1) for entry in new_entries]
    assert _snapshot(path, OTHER_SPACE) == other


def test_publication_succeeds_when_generation_unchanged(
    vector_index: tuple[Path, ExpressionVectorIndex],
) -> None:
    """没有别的发布者改动同一空间时代号只由本次发布递增。"""
    path, index = vector_index
    assert _generation(path) == 0

    index.publish(SPACE, [_entry(1), _entry(2)], [(1.0, 0.0), (0.0, 1.0)])
    assert _generation(path) == 1

    index.publish(SPACE, [_entry(1), _entry(2)], [(0.0, 1.0), (-1.0, 0.0)])
    assert _generation(path) == 2
    [first, second] = index.indexed(SPACE, [_entry(1), _entry(2)])
    assert first.vector == (0.0, 1.0)
    assert second.vector == (-1.0, 0.0)


def test_publication_conflict_detected_by_generation(
    vector_index: tuple[Path, ExpressionVectorIndex], monkeypatch: pytest.MonkeyPatch
) -> None:
    """准备期间代号变化时拒绝发布，不覆盖对方的改动。"""
    path, index = vector_index
    index.publish(SPACE, [_entry(1)], [(1.0, 0.0)])
    before = _snapshot(path)
    assert _generation(path) == 1
    fitting = Event()
    release_fit = Event()
    fit = expression_index._fit_clusters

    def pause_fit(vectors: Sequence[Vector], count: int) -> tuple[list[int], list[Vector]]:
        fitting.set()
        assert release_fit.wait(10)
        return fit(vectors, count)

    monkeypatch.setattr(expression_index, "_fit_clusters", pause_fit)
    with ThreadPoolExecutor(max_workers=1) as pool:
        publish = pool.submit(index.publish, SPACE, [_entry(1)], [(0.0, 1.0)])
        try:
            assert fitting.wait(5)
            with write_transaction(path, operation="test.other_publisher") as connection:
                index._bump_generation(connection, SPACE)
        finally:
            release_fit.set()
        with pytest.raises(ExpressionIndexConflictError):
            publish.result(timeout=5)
    assert _snapshot(path) == before
    assert _generation(path) == 2


def test_publication_writes_in_batches(
    vector_index: tuple[Path, ExpressionVectorIndex], monkeypatch: pytest.MonkeyPatch
) -> None:
    """超过一批的发布按 200 行一个短事务写入，最后一个事务带上代号。"""
    path, index = vector_index
    entries = [_numbered_entry(number) for number in range(BATCH_ENTRY_COUNT)]
    vectors = [_numbered_vector(number) for number in range(BATCH_ENTRY_COUNT)]
    sizes: list[int] = []

    @contextmanager
    def trace(database: Path, *, operation: str) -> Iterator[Connection]:
        with write_transaction(database, operation=operation) as connection:
            yield connection
            sizes.append(connection.total_changes)

    monkeypatch.setattr(expression_index, "write_transaction", trace)
    assert EXPRESSION_PUBLISH_BATCH_SIZE == 200
    index.publish(SPACE, entries, vectors)
    # 前两个事务各 200 行；最后一个事务写入剩下的 50 行和 1 行发布代号。
    assert sizes == [200, 200, 51]
    assert _generation(path) == 1
    assert len(_snapshot(path)) == BATCH_ENTRY_COUNT


def test_publication_writes_relabels_in_batches(
    vector_index: tuple[Path, ExpressionVectorIndex], monkeypatch: pytest.MonkeyPatch
) -> None:
    """簇标签更新也按 200 行一个短事务写入，完成后全部生效。"""
    path, index = vector_index
    entries = [_numbered_entry(number) for number in range(BATCH_ENTRY_COUNT)]
    vectors = [_numbered_vector(number) for number in range(BATCH_ENTRY_COUNT)]
    index.publish(SPACE, entries, vectors)
    stored = [cluster for *_, cluster in _snapshot(path)]
    shifted = [(cluster + 1) % expression_index._MAX_CLUSTERS for cluster in stored]

    def shifted_fit(_vectors: Sequence[Vector], _count: int) -> tuple[list[int], list[Vector]]:
        return shifted, []

    sizes: list[int] = []

    @contextmanager
    def trace(database: Path, *, operation: str) -> Iterator[Connection]:
        with write_transaction(database, operation=operation) as connection:
            yield connection
            sizes.append(connection.total_changes)

    monkeypatch.setattr(expression_index, "_fit_clusters", shifted_fit)
    monkeypatch.setattr(expression_index, "write_transaction", trace)
    index.publish(SPACE, entries, vectors)
    # 前两个事务各 200 行簇标签；最后一个事务写入剩下的 50 行和 1 行发布代号。
    assert sizes == [200, 200, 51]
    assert [cluster for *_, cluster in _snapshot(path)] == shifted
    assert _generation(path) == 2


def test_indexed_during_partial_publication_matches_fingerprints(
    vector_index: tuple[Path, ExpressionVectorIndex], monkeypatch: pytest.MonkeyPatch
) -> None:
    """第一批提交后、发布完成前，读者只拿到新指纹匹配的行。"""
    _path, index = vector_index
    old_entries = [_numbered_entry(number) for number in range(BATCH_ENTRY_COUNT)]
    old_vectors = [_numbered_vector(number) for number in range(BATCH_ENTRY_COUNT)]
    index.publish(SPACE, old_entries, old_vectors)
    new_entries = [
        _numbered_entry(number, text_prefix="新说法") for number in range(BATCH_ENTRY_COUNT)
    ]
    new_vectors = [_numbered_vector(number, offset=1.0) for number in range(BATCH_ENTRY_COUNT)]
    first_batch_done = Event()
    release = Event()
    calls = 0

    @contextmanager
    def trace(database: Path, *, operation: str) -> Iterator[Connection]:
        nonlocal calls
        calls += 1
        with write_transaction(database, operation=operation) as connection:
            yield connection
        if calls == 1:
            first_batch_done.set()
            assert release.wait(10)

    monkeypatch.setattr(expression_index, "write_transaction", trace)
    with ThreadPoolExecutor(max_workers=1) as pool:
        publish = pool.submit(index.publish, SPACE, new_entries, new_vectors)
        try:
            assert first_batch_done.wait(5)
            during = {
                item.entry.entry_key: item.vector for item in index.indexed(SPACE, new_entries)
            }
        finally:
            release.set()
        publish.result(timeout=5)

    written = {entry.entry_key for entry in new_entries[:EXPRESSION_PUBLISH_BATCH_SIZE]}
    expected = {
        entry.entry_key: expression_index._unit(vector, label="测试向量")
        for entry, vector in zip(new_entries, new_vectors, strict=True)
    }
    assert set(during) == written
    assert during == {key: expected[key] for key in written}
    assert {item.entry.entry_key for item in index.indexed(SPACE, new_entries)} == {
        entry.entry_key for entry in new_entries
    }


def test_conflict_midway_keeps_written_rows_consistent(
    vector_index: tuple[Path, ExpressionVectorIndex], monkeypatch: pytest.MonkeyPatch
) -> None:
    """中途冲突时先提交的批次保留，且每行的指纹与向量属于同一版内容。"""
    path, index = vector_index
    old_entries = [_numbered_entry(number) for number in range(BATCH_ENTRY_COUNT)]
    old_vectors = [_numbered_vector(number) for number in range(BATCH_ENTRY_COUNT)]
    index.publish(SPACE, old_entries, old_vectors)
    new_entries = [
        _numbered_entry(number, text_prefix="新说法") for number in range(BATCH_ENTRY_COUNT)
    ]
    new_vectors = [_numbered_vector(number, offset=1.0) for number in range(BATCH_ENTRY_COUNT)]
    calls = 0

    @contextmanager
    def trace(database: Path, *, operation: str) -> Iterator[Connection]:
        nonlocal calls
        calls += 1
        if calls == 2:
            with write_transaction(database, operation="test.other_publisher") as connection:
                index._bump_generation(connection, SPACE)
        with write_transaction(database, operation=operation) as connection:
            yield connection

    monkeypatch.setattr(expression_index, "write_transaction", trace)
    with pytest.raises(ExpressionIndexConflictError):
        index.publish(SPACE, new_entries, new_vectors)

    written = {entry.entry_key for entry in new_entries[:EXPRESSION_PUBLISH_BATCH_SIZE]}
    marks = {entry.entry_key: expression_index.fingerprint(entry) for entry in new_entries}
    rows = _snapshot(path)
    assert len(rows) == BATCH_ENTRY_COUNT
    assert {key: mark for key, mark, *_ in rows if key in written} == {
        key: marks[key] for key in written
    }
    assert {item.entry.entry_key for item in index.indexed(SPACE, new_entries)} == written
    assert _generation(path) == 2


def test_relabel_conflict_keeps_written_batches(
    vector_index: tuple[Path, ExpressionVectorIndex], monkeypatch: pytest.MonkeyPatch
) -> None:
    """簇标签分批中途冲突时，先提交的标签保留，未写批次保持原值。"""
    path, index = vector_index
    entries = [_numbered_entry(number) for number in range(BATCH_ENTRY_COUNT)]
    vectors = [_numbered_vector(number) for number in range(BATCH_ENTRY_COUNT)]
    index.publish(SPACE, entries, vectors)
    stored = [cluster for *_, cluster in _snapshot(path)]
    shifted = [(cluster + 1) % expression_index._MAX_CLUSTERS for cluster in stored]

    def shifted_fit(_vectors: Sequence[Vector], _count: int) -> tuple[list[int], list[Vector]]:
        return shifted, []

    calls = 0

    @contextmanager
    def trace(database: Path, *, operation: str) -> Iterator[Connection]:
        nonlocal calls
        calls += 1
        if calls == 2:
            with write_transaction(database, operation="test.other_publisher") as connection:
                index._bump_generation(connection, SPACE)
        with write_transaction(database, operation=operation) as connection:
            yield connection

    monkeypatch.setattr(expression_index, "_fit_clusters", shifted_fit)
    monkeypatch.setattr(expression_index, "write_transaction", trace)
    with pytest.raises(ExpressionIndexConflictError):
        index.publish(SPACE, entries, vectors)

    assert [cluster for *_, cluster in _snapshot(path)] == [
        *shifted[:EXPRESSION_PUBLISH_BATCH_SIZE],
        *stored[EXPRESSION_PUBLISH_BATCH_SIZE:],
    ]
    assert {item.entry.entry_key for item in index.indexed(SPACE, entries)} == {
        entry.entry_key for entry in entries
    }
    assert _generation(path) == 2


def test_publication_rolls_back_dimension_cleanup_on_insert_error(
    vector_index: tuple[Path, ExpressionVectorIndex],
) -> None:
    path, index = vector_index
    index.publish(SPACE, [_entry(1), _entry(2)], [(1.0, 0.0), (0.0, 1.0)])
    before = _snapshot(path)
    with write_transaction(path, operation="test.reject_expression_insert") as connection:
        connection.execute("""
            CREATE TRIGGER reject_expression_insert BEFORE INSERT ON expression_runtime_vectors
            WHEN NEW.dimension = 1 AND NEW.entry_key = 'synthetic:03'
            BEGIN SELECT RAISE(ABORT, 'synthetic insert failure'); END
        """)
    with pytest.raises(IntegrityError, match="synthetic insert failure"):
        index.publish(SPACE, [_entry(2), _entry(3)], [(1.0,), (-1.0,)])
    assert _snapshot(path) == before


def test_external_process_change_is_rejected_without_losing_its_row(
    vector_index: tuple[Path, ExpressionVectorIndex],
) -> None:
    """真实跨进程发布者递增代号后，准备中的发布不能覆盖它的行。"""
    path, index = vector_index
    index.publish(SPACE, [_entry(1)], [(1.0, 0.0)])
    before = _snapshot(path)
    ready = path.with_name("publisher-ready")
    release = path.with_name("publisher-release")
    script = """
import sys
import time
from pathlib import Path
from aureus.memory import expression_index
from aureus.memory.expression_index import ExpressionVectorIndex
from aureus.memory.language_matching import LanguageEntry

db, ready, release = map(Path, sys.argv[1:])
entry = LanguageEntry('说法02', '场景02', '', 1, (2,), frozenset(), entry_key='synthetic:02')
index = ExpressionVectorIndex(db)
original = expression_index._fit_clusters

def wait_for_external_writer(vectors, count):
    ready.write_text('ready', encoding='utf-8')
    while not release.exists():
        time.sleep(0.005)
    return original(vectors, count)

expression_index._fit_clusters = wait_for_external_writer
try:
    index.publish('synthetic-index', [entry], [(0.0, 1.0)])
except Exception as error:
    Path(str(release) + '.result').write_text(type(error).__name__, encoding='utf-8')
else:
    Path(str(release) + '.result').write_text('committed', encoding='utf-8')
"""
    environment = dict(os.environ, PYTHONPATH=str(Path(__file__).parents[2]))
    process = subprocess.Popen(
        [sys.executable, "-c", script, str(path), str(ready), str(release)],
        cwd=Path(__file__).parents[2],
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 10
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert ready.exists(), "跨进程发布实验未进入聚类阶段"
        with closing(open_connection(path)) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "UPDATE expression_runtime_vectors SET fingerprint = ?, vector = ? "
                "WHERE space = ? AND entry_key = ?",
                ("external-change", "[0.0, 1.0]", SPACE, "synthetic:01"),
            )
            connection.execute(
                "UPDATE expression_runtime_generations SET generation = generation + 1 "
                "WHERE space = ?",
                (SPACE,),
            )
            connection.commit()
        release.write_text("release", encoding="utf-8")
        process.wait(timeout=10)
        result = Path(str(release) + ".result").read_text(encoding="utf-8")
        assert result == ExpressionIndexConflictError.__name__
        assert _snapshot(path) == [
            ("synthetic:01", "external-change", "[0.0, 1.0]", 2, before[0][4])
        ]
    finally:
        release.touch()
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
        for marker in (ready, release, Path(str(release) + ".result")):
            marker.unlink(missing_ok=True)
