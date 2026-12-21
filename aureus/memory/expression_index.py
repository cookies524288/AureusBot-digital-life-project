"""记忆：表达的派生向量索引与排序，不修改语言原件。

移植 MaiBot 1.3.15 的 expression_vector_index.py（GPL-3.0，见 THIRD_PARTY.md）。
SQLite 替代 JSON/NPZ；键、有效范围及向量计算接 Aureus，不复制上游索引格式。
"""

import json
import re
from _thread import LockType
from collections import defaultdict, deque
from collections.abc import Collection, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass, field
from math import sumprod
from pathlib import Path
from sqlite3 import Connection
from threading import Lock, RLock

from aureus.common.sqlite import open_connection, write_transaction
from aureus.memory.expression_clusters import (
    ExpressionClusterMember,
    VisibleExpressionCluster,
    _embedding_text,
    _fingerprint,
    _fit_clusters,
    _unit,
)
from aureus.memory.expression_snapshot import (
    ExpressionSnapshotCache,
    read_active_version,
    read_generation,
)
from aureus.memory.language import LanguageStore
from aureus.memory.language_matching import (
    LanguageEntry,
    _terms,
    expression_usage,
    format_language,
    normalize,
    usage_member,
)

MIN_INDEXED_EXPRESSIONS = 10
EXPRESSION_BACKFILL_BATCH = 200
# 一次发布里每个写事务最多写入的向量行数（D210 第二条）。单行向量是几十 KB 的
# JSON 文本，按行数限制；若压测仍有单批超过 1 秒，再调小这个常量。
EXPRESSION_PUBLISH_BATCH_SIZE = 200
# 硬上限（D119）；实际候选数由 [language] expression_vector_candidates 给出。
MAX_VECTOR_CANDIDATES = 50
_CLUSTER_POOL_SIZE = 16
_MAX_CLUSTERS = 80
_ITEM_WEIGHT = 0.875
_CLUSTER_WEIGHT = 0.125
_DIVERSITY_LAMBDA = 0.85

type Vector = Sequence[float]
type _StoredVector = tuple[str, str, int, int]

_mutation_locks: dict[tuple[Path, str], LockType] = {}
_mutation_locks_guard = Lock()
_active_build_versions: set[tuple[Path, str, int]] = set()
_active_build_versions_guard = Lock()


def _mutation_lock(path: Path, space: str) -> LockType:
    with _mutation_locks_guard:
        key = path, space
        if key not in _mutation_locks:
            _mutation_locks[key] = Lock()
        return _mutation_locks[key]


class ExpressionIndexConflictError(RuntimeError):
    """索引准备期间同一空间发生了外部修改，拒绝覆盖新快照。"""

    def __init__(self, space: str) -> None:
        self.space = space
        super().__init__(f"表达索引空间在发布前已变化：空间={space}")


@dataclass(frozen=True)
class IndexedExpression:
    """与当前原件指纹匹配的向量和所属簇。"""

    entry: LanguageEntry
    vector: Vector
    cluster: int


@dataclass(frozen=True)
class ExpressionSpaceCoverage:
    """真实空间当前授权候选的写入覆盖，不暴露条目或模型地址。"""

    space: str
    established: int
    eligible: int
    size_bytes: int = 0
    dimension: int | None = None


@dataclass
class ExpressionIndexBuild:
    """一次逻辑重建的暂存版本；未提交前读者完全看不到这些行。"""

    _index: "ExpressionVectorIndex"
    space: str
    version: int
    base_version: int | None
    expected_version: int | None
    generation: int
    full: bool
    _mutation_guard: LockType
    _state_lock: RLock = field(default_factory=RLock)
    _closed: bool = False
    _dimension: int | None = None
    _force_publish: bool = False

    def __enter__(self) -> "ExpressionIndexBuild":
        return self

    def __exit__(self, *_error: object) -> None:
        if not self._closed:
            self.cancel()

    def stage(self, entries: Sequence[LanguageEntry], raw_vectors: Sequence[Vector]) -> None:
        """把一批向量写入暂存版本；失败会清理本版并保留活动版本。"""
        with self._state_lock:
            self._ensure_open()
            if len(entries) != len(raw_vectors):
                raise ValueError("表达向量数量或维度无效。")
            if not entries:
                return
            vectors = [_unit(tuple(vector), label="表达向量") for vector in raw_vectors]
            dimension = len(vectors[0])
            if any(len(vector) != dimension for vector in vectors):
                raise ValueError("表达向量数量或维度无效。")
            if self._dimension is not None and self._dimension != dimension:
                raise ValueError("一次表达索引重建不能混用不同维度。")
            self._dimension = dimension
            base = (
                self._index._read_version_snapshot(self.space, self.base_version)
                if self.base_version is not None
                else {}
            )
            staged = self._index._read_staged_rows(self.space, self.version)
            rows: list[tuple[str, int, str, str, str, int, int]] = []
            remove: list[str] = []
            for entry, vector in zip(entries, vectors, strict=True):
                mark = fingerprint(entry)
                encoded = json.dumps(vector)
                old = base.get(entry.entry_key)
                if not self.full and old is not None and old[:3] == (mark, encoded, dimension):
                    if entry.entry_key in staged:
                        remove.append(entry.entry_key)
                    continue
                cluster = staged.get(entry.entry_key, ("", "", 0, 0))[3]
                rows.append(
                    (
                        self.space,
                        self.version,
                        entry.entry_key,
                        mark,
                        encoded,
                        dimension,
                        cluster,
                    )
                )
            try:
                self._index._write_staging_rows(self.space, self.version, rows, remove)
            except BaseException:
                self._abort()
                raise

    def discard_incompatible(self, dimension: int) -> None:
        """让本次提交只保留指定维度的向量；即使没有新行也切换一代。"""
        with self._state_lock:
            self._ensure_open()
            if self._dimension is not None and self._dimension != dimension:
                raise ValueError("一次表达索引重建不能混用不同维度。")
            self._dimension = dimension
            self._force_publish = True

    def commit(self) -> bool:
        """完整写入后一次短事务切换活动指针；失败或冲突清理暂存。"""
        with self._state_lock:
            self._ensure_open()
            try:
                active_version, generation, staged, deleted, base = self._prepare()
                if active_version != self.expected_version or generation != self.generation:
                    raise ExpressionIndexConflictError(self.space)
                if not staged and not deleted and not self._force_publish:
                    self._abort()
                    return False
                dimension = self._final_dimension(staged, base)
                deleted_keys = set(deleted)
                if not self.full and dimension is not None:
                    deleted_keys.update(key for key, row in base.items() if row[2] != dimension)
                final = self._final_rows(base, staged, deleted_keys, dimension)
                labels = self._cluster_labels(base, final, set(staged), dimension)
                self._index._write_staging_deletions(self.space, self.version, deleted_keys)
                self._index._write_staging_clusters(
                    self.space,
                    self.version,
                    [
                        (label, self.space, self.version, key)
                        for key, label in labels.items()
                        if staged[key][3] != label
                    ],
                )
                with write_transaction(
                    self._index._path,
                    operation="memory.expression_index_commit",
                ) as connection:
                    if (
                        self._index._read_active_version(connection, self.space)
                        != self.expected_version
                        or self._read_generation(connection, self.space) != self.generation
                    ):
                        raise ExpressionIndexConflictError(self.space)
                    row = connection.execute(
                        "SELECT state FROM expression_runtime_versions "
                        "WHERE space = ? AND version = ?",
                        (self.space, self.version),
                    ).fetchone()
                    if row is None or row["state"] != "staging":
                        raise ExpressionIndexConflictError(self.space)
                    connection.execute(
                        "UPDATE expression_runtime_versions SET state = 'published', dimension = ? "
                        "WHERE space = ? AND version = ?",
                        (dimension, self.space, self.version),
                    )
                    connection.execute(
                        "INSERT INTO expression_runtime_active_versions (space, version) "
                        "VALUES (?, ?) ON CONFLICT(space) DO UPDATE SET version = excluded.version",
                        (self.space, self.version),
                    )
                    self._index._bump_generation(connection, self.space)
            except BaseException:
                self._abort()
                raise
            self._close()
            return True

    def cancel(self) -> None:
        """取消尚未提交的重建，删除暂存行，不触碰活动版本。"""
        with self._state_lock:
            self._abort()

    def _prepare(
        self,
    ) -> tuple[
        int | None,
        int,
        dict[str, _StoredVector],
        set[str],
        dict[str, _StoredVector],
    ]:
        with closing(open_connection(self._index._path, read_only=True)) as connection:
            connection.execute("BEGIN")
            active_version = self._index._read_active_version(connection, self.space)
            generation = self._read_generation(connection, self.space)
            staged = self._index._read_staged_rows(self.space, self.version, connection=connection)
            deleted = self._index._read_staged_deletions(
                self.space, self.version, connection=connection
            )
            base = (
                self._index._read_snapshot_from_connection(
                    connection, self.space, self.base_version
                )
                if self.base_version is not None
                else {}
            )
        return active_version, generation, staged, deleted, base

    def _final_dimension(
        self, staged: Mapping[str, _StoredVector], base: Mapping[str, _StoredVector]
    ) -> int | None:
        dimensions = {row[2] for row in staged.values()}
        if dimensions:
            if len(dimensions) != 1:
                raise ValueError("表达索引暂存版本包含多个维度。")
            if self._dimension is not None and dimensions != {self._dimension}:
                raise ValueError("表达索引暂存版本维度与提交维度不一致。")
            return next(iter(dimensions))
        if self._dimension is not None:
            return self._dimension
        base_dimensions = {row[2] for row in base.values()}
        if len(base_dimensions) > 1:
            raise ValueError("表达索引活动版本包含多个维度。")
        return next(iter(base_dimensions), None)

    def _final_rows(
        self,
        base: Mapping[str, _StoredVector],
        staged: Mapping[str, _StoredVector],
        deleted: set[str],
        dimension: int | None,
    ) -> dict[str, _StoredVector]:
        final = {} if self.full else dict(base)
        for key in deleted:
            final.pop(key, None)
        if dimension is not None:
            for key, row in tuple(final.items()):
                if row[2] != dimension:
                    final.pop(key)
        final.update(staged)
        return final

    def _cluster_labels(
        self,
        base: Mapping[str, _StoredVector],
        final: Mapping[str, _StoredVector],
        staged_keys: set[str],
        dimension: int | None,
    ) -> dict[str, int]:
        if not staged_keys or dimension is None:
            return {}
        ordered = sorted(staged_keys)
        if self.full:
            labels, _ = _fit_clusters(
                [tuple(json.loads(final[key][1])) for key in ordered],
                min(_MAX_CLUSTERS, len(ordered)),
            )
            return dict(zip(ordered, labels, strict=True))
        groups: dict[int, list[Vector]] = defaultdict(list)
        for key, row in base.items():
            if key in final and row[2] == dimension:
                groups[row[3]].append(tuple(json.loads(final[key][1])))
        if not groups:
            labels, _ = _fit_clusters(
                [tuple(json.loads(final[key][1])) for key in ordered],
                min(_MAX_CLUSTERS, len(ordered)),
            )
            return dict(zip(ordered, labels, strict=True))
        centroids = {
            cluster: _unit(tuple(map(sum, zip(*vectors, strict=True))), label="表达簇中心")
            for cluster, vectors in groups.items()
        }
        return {
            key: max(
                centroids,
                key=lambda cluster: sumprod(tuple(json.loads(final[key][1])), centroids[cluster]),
            )
            for key in ordered
        }

    _read_generation = staticmethod(read_generation)

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("表达索引构建已结束。")

    def _abort(self) -> None:
        if self._closed:
            return
        try:
            self._index._delete_staged_version(self.space, self.version, path=self._index._path)
        finally:
            self._close()

    def _close(self) -> None:
        if self._closed:
            return
        self._closed = True
        with _active_build_versions_guard:
            _active_build_versions.discard((self._index._path, self.space, self.version))
        self._mutation_guard.release()


class ExpressionVectorIndex:
    """供 D101 本机嵌入路线使用的派生数据。"""

    def __init__(self, path: Path) -> None:
        self._path = path.resolve()
        self._snapshot_cache = ExpressionSnapshotCache()
        with write_transaction(
            self._path, operation="memory.expression_index_schema"
        ) as connection:
            self._create_tables(connection)

    @classmethod
    def recover_interrupted_builds(cls, path: Path) -> None:
        """启动时删除未完成的暂存版本；不自动把半成品设为活动版本。"""
        database = path.resolve()
        with closing(open_connection(database, read_only=True)) as connection:
            table = connection.execute(
                "SELECT 1 FROM sqlite_master "
                "WHERE type = 'table' AND name = 'expression_runtime_versions'"
            ).fetchone()
        if table is None:
            return
        with write_transaction(database, operation="memory.expression_index_recover") as connection:
            cls._cleanup_staging(database, connection)

    @staticmethod
    def _create_tables(connection: Connection) -> None:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS expression_runtime_vectors (
                space TEXT NOT NULL, entry_key TEXT NOT NULL, fingerprint TEXT NOT NULL,
                vector TEXT NOT NULL, dimension INTEGER NOT NULL, cluster INTEGER NOT NULL,
                PRIMARY KEY (space, entry_key)
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS expression_runtime_generations (
                space TEXT PRIMARY KEY, generation INTEGER NOT NULL
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS expression_runtime_versions (
                space TEXT NOT NULL,
                version INTEGER NOT NULL,
                base_version INTEGER,
                state TEXT NOT NULL CHECK (state IN ('staging', 'published')),
                dimension INTEGER,
                PRIMARY KEY (space, version)
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS expression_runtime_version_vectors (
                space TEXT NOT NULL,
                version INTEGER NOT NULL,
                entry_key TEXT NOT NULL,
                fingerprint TEXT NOT NULL,
                vector TEXT NOT NULL,
                dimension INTEGER NOT NULL,
                cluster INTEGER NOT NULL,
                PRIMARY KEY (space, version, entry_key)
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS expression_runtime_version_deletions (
                space TEXT NOT NULL,
                version INTEGER NOT NULL,
                entry_key TEXT NOT NULL,
                PRIMARY KEY (space, version, entry_key)
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS expression_runtime_active_versions (
                space TEXT PRIMARY KEY,
                version INTEGER NOT NULL
            )
        """)

    @staticmethod
    def _cleanup_staging(path: Path, connection: Connection) -> None:
        rows = connection.execute(
            "SELECT space, version FROM expression_runtime_versions WHERE state = 'staging'"
        ).fetchall()
        for row in rows:
            key = (path, row["space"], row["version"])
            with _active_build_versions_guard:
                if key in _active_build_versions:
                    continue
            ExpressionVectorIndex._delete_staged_version(
                row["space"], row["version"], path=path, connection=connection
            )

    @staticmethod
    def _delete_staged_version(
        space: str,
        version: int,
        *,
        path: Path,
        connection: Connection | None = None,
    ) -> None:
        if connection is not None:
            row = connection.execute(
                "SELECT state FROM expression_runtime_versions WHERE space = ? AND version = ?",
                (space, version),
            ).fetchone()
            if row is None or row["state"] != "staging":
                return
            connection.execute(
                "DELETE FROM expression_runtime_version_vectors WHERE space = ? AND version = ?",
                (space, version),
            )
            connection.execute(
                "DELETE FROM expression_runtime_version_deletions WHERE space = ? AND version = ?",
                (space, version),
            )
            connection.execute(
                "DELETE FROM expression_runtime_versions WHERE space = ? AND version = ?",
                (space, version),
            )
            return
        with write_transaction(path, operation="memory.expression_index_cancel") as connection:
            ExpressionVectorIndex._delete_staged_version(
                space, version, path=path, connection=connection
            )

    def begin_rebuild(self, space: str, *, complete: bool = False) -> ExpressionIndexBuild:
        """开始一次逻辑重建；调用方可在同一构建中分多批调用 ``stage``。"""
        guard = _mutation_lock(self._path, space)
        guard.acquire()
        try:
            with write_transaction(
                self._path, operation="memory.expression_index_begin"
            ) as connection:
                base_version = self._read_active_version(connection, space)
                generation = self._read_generation(connection, space)
                version = self._next_version(connection, space)
                connection.execute(
                    "INSERT INTO expression_runtime_versions "
                    "(space, version, base_version, state, dimension) "
                    "VALUES (?, ?, ?, 'staging', NULL)",
                    (
                        space,
                        version,
                        None if complete else base_version,
                    ),
                )
            build = ExpressionIndexBuild(
                self,
                space,
                version,
                None if complete else base_version,
                base_version,
                generation,
                complete,
                guard,
            )
            with _active_build_versions_guard:
                _active_build_versions.add((self._path, space, version))
            return build
        except BaseException:
            guard.release()
            raise

    def rebuild(
        self, space: str, entries: Sequence[LanguageEntry], raw_vectors: Sequence[Vector]
    ) -> None:
        """用完整候选集发布一版；旧版在提交前继续可读。"""
        with self.begin_rebuild(space, complete=True) as build:
            build.stage(entries, raw_vectors)
            build.commit()

    def missing(
        self,
        space: str,
        entries: Sequence[LanguageEntry],
        build: ExpressionIndexBuild | None = None,
    ) -> list[LanguageEntry]:
        """只取未索引或内容已变化的候选；可把当前暂存版本算作已建。"""
        with closing(open_connection(self._path, read_only=True)) as connection:
            connection.execute("BEGIN")
            if build is None:
                known = self._read_snapshot_from_connection(connection, space)
            else:
                known = (
                    self._read_snapshot_from_connection(connection, space, build.base_version)
                    if build.base_version is not None
                    else {}
                )
                for key in self._read_staged_deletions(space, build.version, connection=connection):
                    known.pop(key, None)
                known.update(self._read_staged_rows(space, build.version, connection=connection))
        return [
            entry
            for entry in entries
            if (known_entry := known.get(entry.entry_key)) is None
            or known_entry[0] != fingerprint(entry)
        ]

    def discard_incompatible(self, space: str, dimension: int) -> None:
        """清除查询确认不兼容的派生向量，让下次补建重新编码。"""
        with self.begin_rebuild(space) as build:
            build.discard_incompatible(dimension)
            build.commit()

    def publish(
        self, space: str, entries: Sequence[LanguageEntry], raw_vectors: Sequence[Vector]
    ) -> None:
        """原子发布一个批次；读者在切换前只看到上一完整版本。"""
        if not entries and not raw_vectors:
            return
        vectors = [_unit(tuple(vector), label="表达向量") for vector in raw_vectors]
        if len(vectors) != len(entries) or len({len(vector) for vector in vectors}) != 1:
            raise ValueError("表达向量数量或维度无效。")
        dimension = len(vectors[0])
        with closing(open_connection(self._path, read_only=True)) as connection:
            connection.execute("BEGIN")
            current = self._read_snapshot_from_connection(connection, space)
        if all(
            (old := current.get(entry.entry_key)) is not None
            and old[:3] == (fingerprint(entry), json.dumps(vector), dimension)
            for entry, vector in zip(entries, vectors, strict=True)
        ) and all(row[2] == dimension for row in current.values()):
            return
        with self.begin_rebuild(space) as build:
            build.stage(entries, vectors)
            build.commit()

    def _read_snapshot(self, space: str) -> tuple[int, dict[str, _StoredVector]]:
        with closing(open_connection(self._path, read_only=True)) as connection:
            connection.execute("BEGIN")
            return (
                self._read_generation(connection, space),
                self._read_snapshot_from_connection(connection, space),
            )

    _read_generation = staticmethod(read_generation)

    @staticmethod
    def _bump_generation(connection: Connection, space: str) -> None:
        """在一个已开启的写事务里递增发布代号。"""
        connection.execute(
            "INSERT INTO expression_runtime_generations (space, generation) VALUES (?, 1) "
            "ON CONFLICT(space) DO UPDATE SET generation = generation + 1",
            (space,),
        )

    _read_active_version = staticmethod(read_active_version)

    @staticmethod
    def _next_version(connection: Connection, space: str) -> int:
        row = connection.execute(
            "SELECT COALESCE(MAX(version), 0) + 1 FROM expression_runtime_versions WHERE space = ?",
            (space,),
        ).fetchone()
        return row[0]

    @staticmethod
    def _read_snapshot_from_connection(
        connection: Connection, space: str, version: int | None = None
    ) -> dict[str, _StoredVector]:
        if version is None:
            version = ExpressionVectorIndex._read_active_version(connection, space)
        if version is None:
            return {}
        chain: list[int] = []
        current: int | None = version
        seen: set[int] = set()
        while current is not None:
            if current in seen:
                raise RuntimeError(f"表达索引版本链出现循环：空间={space}")
            seen.add(current)
            row = connection.execute(
                "SELECT base_version, state FROM expression_runtime_versions "
                "WHERE space = ? AND version = ?",
                (space, current),
            ).fetchone()
            if row is None or row["state"] != "published":
                raise RuntimeError(f"表达索引活动版本不存在或未发布：空间={space}")
            chain.append(current)
            current = row["base_version"]
        snapshot: dict[str, _StoredVector] = {}
        for item in reversed(chain):
            for key in connection.execute(
                "SELECT entry_key FROM expression_runtime_version_deletions "
                "WHERE space = ? AND version = ?",
                (space, item),
            ):
                snapshot.pop(key[0], None)
            for row in connection.execute(
                "SELECT entry_key, fingerprint, vector, dimension, cluster "
                "FROM expression_runtime_version_vectors "
                "WHERE space = ? AND version = ? ORDER BY entry_key",
                (space, item),
            ):
                snapshot[row[0]] = (row[1], row[2], row[3], row[4])
        return snapshot

    def _read_version_snapshot(self, space: str, version: int) -> dict[str, _StoredVector]:
        with closing(open_connection(self._path, read_only=True)) as connection:
            connection.execute("BEGIN")
            return self._read_snapshot_from_connection(connection, space, version)

    def _read_staged_rows(
        self,
        space: str,
        version: int,
        *,
        connection: Connection | None = None,
    ) -> dict[str, _StoredVector]:
        if connection is None:
            with closing(open_connection(self._path, read_only=True)) as opened:
                return self._read_staged_rows(space, version, connection=opened)
        return {
            row[0]: (row[1], row[2], row[3], row[4])
            for row in connection.execute(
                "SELECT entry_key, fingerprint, vector, dimension, cluster "
                "FROM expression_runtime_version_vectors "
                "WHERE space = ? AND version = ? ORDER BY entry_key",
                (space, version),
            )
        }

    def _read_staged_deletions(
        self,
        space: str,
        version: int,
        *,
        connection: Connection | None = None,
    ) -> set[str]:
        if connection is None:
            with closing(open_connection(self._path, read_only=True)) as opened:
                return self._read_staged_deletions(space, version, connection=opened)
        return {
            row[0]
            for row in connection.execute(
                "SELECT entry_key FROM expression_runtime_version_deletions "
                "WHERE space = ? AND version = ?",
                (space, version),
            )
        }

    def _write_staging_rows(
        self,
        space: str,
        version: int,
        rows: Sequence[tuple[str, int, str, str, str, int, int]],
        remove: Sequence[str],
    ) -> None:
        for start in range(0, len(rows), EXPRESSION_PUBLISH_BATCH_SIZE):
            batch = rows[start : start + EXPRESSION_PUBLISH_BATCH_SIZE]
            with write_transaction(
                self._path, operation="memory.expression_index_stage"
            ) as connection:
                if start == 0 and remove:
                    connection.executemany(
                        "DELETE FROM expression_runtime_version_vectors "
                        "WHERE space = ? AND version = ? AND entry_key = ?",
                        [(space, version, key) for key in remove],
                    )
                connection.executemany(
                    "INSERT INTO expression_runtime_version_vectors "
                    "(space, version, entry_key, fingerprint, vector, dimension, cluster) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(space, version, entry_key) DO UPDATE SET "
                    "fingerprint = excluded.fingerprint, vector = excluded.vector, "
                    "dimension = excluded.dimension, cluster = excluded.cluster",
                    batch,
                )
        if not rows and remove:
            with write_transaction(
                self._path, operation="memory.expression_index_stage"
            ) as connection:
                connection.executemany(
                    "DELETE FROM expression_runtime_version_vectors "
                    "WHERE space = ? AND version = ? AND entry_key = ?",
                    [(space, version, key) for key in remove],
                )

    def _write_staging_clusters(
        self,
        space: str,
        version: int,
        updates: Sequence[tuple[int, str, int, str]],
    ) -> None:
        for start in range(0, len(updates), EXPRESSION_PUBLISH_BATCH_SIZE):
            batch = updates[start : start + EXPRESSION_PUBLISH_BATCH_SIZE]
            with write_transaction(
                self._path, operation="memory.expression_index_stage"
            ) as connection:
                connection.executemany(
                    "UPDATE expression_runtime_version_vectors SET cluster = ? "
                    "WHERE space = ? AND version = ? AND entry_key = ?",
                    batch,
                )

    def _write_staging_deletions(self, space: str, version: int, keys: Collection[str]) -> None:
        ordered = sorted(keys)
        for start in range(0, len(ordered), EXPRESSION_PUBLISH_BATCH_SIZE):
            batch = ordered[start : start + EXPRESSION_PUBLISH_BATCH_SIZE]
            with write_transaction(
                self._path, operation="memory.expression_index_stage"
            ) as connection:
                connection.executemany(
                    "INSERT OR IGNORE INTO expression_runtime_version_deletions "
                    "(space, version, entry_key) VALUES (?, ?, ?)",
                    [(space, version, key) for key in batch],
                )

    def indexed(self, space: str, entries: Sequence[LanguageEntry]) -> list[IndexedExpression]:
        """必须同时匹配当前候选键、实时文本指纹和当前模型空间。"""
        eligible = {entry.entry_key: entry for entry in entries}
        snapshot = self._snapshot_cache.read(
            self._path,
            space,
            self._read_snapshot_from_connection,
        )
        return [
            IndexedExpression(entry, vector, cluster)
            for key, (mark, vector, cluster) in snapshot.items()
            if (entry := eligible.get(key)) is not None and fingerprint(entry) == mark
        ]

    def coverage(
        self, language: LanguageStore, space: str, scopes: frozenset[str]
    ) -> tuple[int, int]:
        """从同一个只读快照统计各授权范围内可选候选的并集。"""
        [row] = self._coverage(language, scopes, space, include_saved=False)
        return row.established, row.eligible

    def spaces(
        self, language: LanguageStore, scopes: frozenset[str], available: str | None
    ) -> list[ExpressionSpaceCoverage]:
        """列运行空间及确有已写向量的历史空间，仅统计当前授权候选。"""
        return self._coverage(language, scopes, available, include_saved=True)

    def _coverage(
        self,
        language: LanguageStore,
        scopes: frozenset[str],
        space: str | None,
        *,
        include_saved: bool,
    ) -> list[ExpressionSpaceCoverage]:
        with closing(open_connection(self._path, read_only=True)) as connection:
            connection.execute("BEGIN")
            candidates = self.candidates(language, scopes, connection)
            eligible = {entry.entry_key: fingerprint(entry) for entry in candidates}
            counts: dict[str, tuple[int, int, int | None]] = (
                {} if space is None else {space: (0, 0, None)}
            )
            if include_saved:
                keys = [
                    row[0]
                    for row in connection.execute(
                        "SELECT space FROM expression_runtime_active_versions ORDER BY space"
                    )
                ]
            else:
                keys = [] if space is None else [space]
            for key in keys:
                for entry_key, (mark, encoded, dimension, _) in self._read_snapshot_from_connection(
                    connection, key
                ).items():
                    if eligible.get(entry_key) == mark:
                        count, size, old_dimension = counts.get(key, (0, 0, None))
                        counts[key] = (
                            count + 1,
                            size + len(encoded.encode("utf-8")),
                            dimension if old_dimension is None else old_dimension,
                        )
            return [
                ExpressionSpaceCoverage(key, count, len(eligible), size, dimension)
                for key, (count, size, dimension) in counts.items()
            ]

    @staticmethod
    def candidates(
        language: LanguageStore, scopes: frozenset[str], connection: Connection | None = None
    ) -> list[LanguageEntry]:
        """构建全局语料的去重索引；网页展示授权另行核对。"""
        return distinct_expressions(language.expression_pool(connection), ())

    def browse(
        self,
        language: LanguageStore,
        *,
        allowed_entry_keys: Collection[str],
        authorized_versions: Mapping[str, str] | None = None,
    ) -> tuple[VisibleExpressionCluster, ...]:
        """Show authorized current usage groups even before vector indexing."""
        if not allowed_entry_keys:
            return ()
        with closing(open_connection(self._path, read_only=True)) as connection:
            connection.execute("BEGIN")
            eligible = {
                entry.entry_key: entry
                for entry in language.expression_pool(connection)
                if entry.entry_key in allowed_entry_keys
            }
            # Authorized unindexed members still have a local situation. Use vectors
            # from one current space at a time and reject stale fingerprints.
            displayed = {
                key: entry
                for key, entry in eligible.items()
                if authorized_versions is None
                or authorized_versions.get(key) == display_version(entry)
            }
            labels: dict[str, str] = {}
            for row in connection.execute(
                "SELECT space FROM expression_runtime_active_versions ORDER BY space"
            ):
                snapshot = self._read_snapshot_from_connection(connection, row[0])
                indexed = [
                    IndexedExpression(entry, tuple(json.loads(data)), cluster)
                    for key, (mark, data, _, cluster) in snapshot.items()
                    if (entry := displayed.get(key)) is not None and fingerprint(entry) == mark
                ]
                for usage, label in usage_labels(indexed).items():
                    labels.setdefault(usage, label)
        return tuple(
            VisibleExpressionCluster(
                _fingerprint("usage:" + ":".join(display_version(entry) for entry in group)),
                tuple(
                    ExpressionClusterMember(entry.text, entry.detail, entry.entry_key)
                    for entry in group
                ),
                "usage",
                cluster,
            )
            for cluster, group in enumerate(usage_groups(displayed.values(), labels), start=1)
        )


def usage_groups(
    entries: Collection[LanguageEntry], labels: Mapping[str, str]
) -> list[list[LanguageEntry]]:
    """Group current display entries by D451 usage, including unindexed variants."""
    groups: dict[str, list[LanguageEntry]] = defaultdict(list)
    for entry in sorted(entries, key=lambda item: item.entry_key):
        usage = expression_usage(entry)
        groups[labels.get(usage, usage)].append(entry)
    return list(groups.values())


def embedding_text(entry: LanguageEntry) -> str:
    """采用上游情景、风格的输入，不包含例句或证据。"""
    return _embedding_text(entry)


def fingerprint(entry: LanguageEntry) -> str:
    """使用本地稳定键及规范化的情景、风格。"""
    return _fingerprint(f"{entry.entry_key}\n{embedding_text(entry)}")


def display_version(entry: LanguageEntry) -> str:
    """授权绑定精确展示内容，不把向量规范化后的文本当作人工确认。"""
    return _fingerprint(json.dumps([entry.entry_key, entry.text, entry.detail], ensure_ascii=False))


def distinct_expressions(
    entries: Sequence[LanguageEntry], avoid: tuple[str, ...]
) -> list[LanguageEntry]:
    """排除避用表达；同情景同风格只保留一个候选。"""
    excluded = tuple(filter(None, map(normalize, avoid)))
    distinct: dict[tuple[str, str], LanguageEntry] = {}
    for entry in entries:
        style, situation = normalize(entry.text), normalize(entry.detail)
        if style and situation and not any(term in style for term in excluded):
            distinct.setdefault((situation, style), entry)
    return list(distinct.values())


# Require independent lexical overlap in addition to strong vector support.
# The embedding also describes style, so vector proximity alone can join homonyms.
_USAGE_SIMILARITY = 0.92
_MIN_SHARED_TERMS = 2
_MAX_TERM_ANCHORS = 8


def usage_labels(indexed: Sequence[IndexedExpression]) -> dict[str, str]:
    """Join compatible situation paraphrases without all-pairs vector comparison."""
    labels: dict[str, str] = {}
    anchors: dict[str, deque[IndexedExpression]] = defaultdict(
        lambda: deque(maxlen=_MAX_TERM_ANCHORS)
    )
    for item in sorted(indexed, key=lambda source: source.entry.entry_key):
        usage = expression_usage(item.entry)
        if usage in labels:
            continue
        labels[usage] = usage
        terms = _terms(usage)
        overlaps: dict[str, int] = defaultdict(int)
        for term in sorted(terms):
            for previous in anchors.get(term, ()):
                prior = expression_usage(previous.entry)
                overlaps[prior] += 1
                if overlaps[prior] != _MIN_SHARED_TERMS:
                    continue
                if (
                    item.entry.text != previous.entry.text
                    and re.findall(r"\d+", usage) == re.findall(r"\d+", prior)
                    and len(item.vector) == len(previous.vector)
                    and sumprod(item.vector, previous.vector) >= _USAGE_SIMILARITY
                ):
                    labels[usage] = prior
                    break
            if labels[usage] != usage:
                break
        if labels[usage] == usage:
            for term in terms:
                anchors[term].append(item)
    return labels


def rank_expressions(
    indexed: Sequence[IndexedExpression],
    raw_query: Vector,
    candidate_limit: int,
    *,
    rerank_pool: bool = False,
    usage_draws: dict[str, LanguageEntry] | None = None,
) -> list[LanguageEntry]:
    """近簇召回、成员与簇中心加权，再用 MMR 避免候选集中。

    普通选词保留 D119 的上限，重排序粗召回使用 D293 的配置上限。
    """
    query = _unit(tuple(raw_query), label="表达查询向量")
    if any(len(item.vector) != len(query) for item in indexed):
        raise ValueError("表达查询与索引向量维度不一致。")
    limit = candidate_limit if rerank_pool else min(candidate_limit, MAX_VECTOR_CANDIDATES)
    groups: dict[int, list[IndexedExpression]] = defaultdict(list)
    for item in indexed:
        groups[item.cluster].append(item)
    similarities = {
        cluster: sumprod(
            query,
            _unit(
                tuple(map(sum, zip(*(item.vector for item in group), strict=True))),
                label="表达簇中心",
            ),
        )
        for cluster, group in groups.items()
    }
    pool: list[tuple[float, IndexedExpression]] = []
    labels = usage_labels(indexed) if usage_draws is not None else {}
    usages: set[str] = set()
    for number, cluster in enumerate(sorted(groups, key=similarities.__getitem__, reverse=True), 1):
        pool.extend(
            (
                _ITEM_WEIGHT * sumprod(query, item.vector)
                + _CLUSTER_WEIGHT * similarities[cluster],
                item,
            )
            for item in groups[cluster]
        )
        if usage_draws is not None:
            usages.update(labels[expression_usage(item.entry)] for item in groups[cluster])
        size = len(pool) if usage_draws is None else len(usages)
        if number >= _CLUSTER_POOL_SIZE and size >= limit:
            break
    if usage_draws is None:
        return _select_by_mmr(pool, limit)

    # Coarse vector partitions are an accelerator. Small indexes can split a single
    # usage across many partitions, while incremental indexes can mix unrelated uses.
    best: dict[str, tuple[float, IndexedExpression]] = {}
    variants: dict[str, list[LanguageEntry]] = defaultdict(list)
    for score, item in pool:
        usage = labels[expression_usage(item.entry)]
        if usage not in best or score > best[usage][0]:
            best[usage] = (score, item)
    for item in indexed:
        usage = labels[expression_usage(item.entry)]
        if usage in best:
            variants[usage].append(item.entry)
    selected = []
    for entry in _select_by_mmr(list(best.values()), limit):
        usage = labels[expression_usage(entry)]
        if usage not in usage_draws:
            usage_draws[usage] = usage_member(variants[usage])
        selected.append(usage_draws[usage])
    return selected


def _select_by_mmr(pool: list[tuple[float, IndexedExpression]], limit: int) -> list[LanguageEntry]:
    remaining = dict(enumerate(pool))
    penalties: dict[int, float] = {}
    selected: list[tuple[float, IndexedExpression]] = []
    for _ in range(min(limit, len(pool))):
        best = max(
            remaining,
            key=lambda key: (
                _DIVERSITY_LAMBDA * remaining[key][0]
                - (1 - _DIVERSITY_LAMBDA) * penalties.get(key, 0)
            ),
        )
        match = remaining.pop(best)
        selected.append(match)
        for key, (_, item) in remaining.items():
            similarity = sumprod(item.vector, match[1].vector)
            penalties[key] = max(penalties.get(key, similarity), similarity)
    return [item.entry for _, item in sorted(selected, key=lambda match: match[0], reverse=True)]


def format_vector_expressions(entries: Sequence[LanguageEntry]) -> str:
    """用原回复参考块渲染向量路径的已选候选，不按字数裁剪（D120）。"""
    return format_language(entries, jargon=False)
