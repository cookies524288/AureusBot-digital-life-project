"""精炼知识的派生向量存储，按内容指纹核对索引。"""

import sqlite3
import struct
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from hashlib import sha256
from itertools import batched
from math import hypot, inf, isfinite, sumprod
from typing import Literal

from aureus.memory.history import HistoricalMemory, MemorySource

type KnowledgeKind = Literal["summary", "fact", "candidate", "history", "profile"]


@dataclass(frozen=True)
class KnowledgeItem:
    """当前可召回的派生知识，含稳定来源和嵌入内容。"""

    kind: KnowledgeKind
    memory: HistoricalMemory

    @property
    def key(self) -> str:
        """使用召回各路共享的来源键。"""
        return self.memory.source.encode()

    @property
    def fingerprint(self) -> str:
        """标识嵌入使用的正文版本。"""
        return sha256(self.memory.text.encode("utf-8")).hexdigest()


def _unit(vector: Sequence[float]) -> tuple[float, ...]:
    norm = hypot(*vector)
    if not norm or not isfinite(norm):
        raise ValueError("知识向量必须非空、有限且非零")
    return tuple(value / norm for value in vector)


def vector_available(connection: sqlite3.Connection) -> bool:
    """仅在已迁移到 0004 的数据库上启用派生向量。"""
    return (
        connection.execute(
            "SELECT 1 FROM sqlite_schema WHERE name = 'memory_knowledge_vectors'"
        ).fetchone()
        is not None
    )


def _rows(
    connection: sqlite3.Connection, space: str, kinds: set[KnowledgeKind]
) -> Iterable[sqlite3.Row]:
    if not kinds:
        return ()
    placeholders = ",".join("?" for _ in kinds)
    return connection.execute(
        "SELECT item_kind, item_key, fingerprint, vector_blob FROM memory_knowledge_vectors "
        f"WHERE embedding_space = ? AND item_kind IN ({placeholders})",
        (space, *kinds),
    )


def _fingerprints(connection: sqlite3.Connection, space: str) -> dict[tuple[str, str], str]:
    return {
        (row["item_kind"], row["item_key"]): row["fingerprint"]
        for row in connection.execute(
            "SELECT item_kind, item_key, fingerprint FROM memory_knowledge_vectors "
            "WHERE embedding_space = ?",
            (space,),
        )
    }


def knowledge_coverage(
    connection: sqlite3.Connection, space: str, items: Iterable[KnowledgeItem]
) -> tuple[int, int]:
    """Count only current items whose persisted fingerprint still matches."""
    recorded = _fingerprints(connection, space)
    established = eligible = 0
    for item in items:
        eligible += 1
        if recorded.get((item.kind, item.key)) == item.fingerprint:
            established += 1
    return established, eligible


def missing_items(
    connection: sqlite3.Connection,
    space: str,
    items: Iterable[KnowledgeItem],
    limit: int,
) -> list[KnowledgeItem]:
    """取待写入的固定批次及一个额外条目，供调用方判断是否继续。"""
    recorded = _fingerprints(connection, space)
    result = []
    for item in items:
        if recorded.get((item.kind, item.key)) != item.fingerprint:
            result.append(item)
            if len(result) == limit + 1:
                break
    return result


def store_vectors(
    connection: sqlite3.Connection,
    space: str,
    items: Sequence[KnowledgeItem],
    vectors: Sequence[Sequence[float]],
    updated_at: float,
) -> None:
    """在调用方写入事务保存同一空间的单位 float32 向量。"""
    if not vectors:
        return
    dimension = len(vectors[0])
    if any(len(vector) != dimension for vector in vectors):
        raise ValueError("知识向量的维度不一致")

    def current(item: KnowledgeItem) -> bool:
        # A background embedding may finish after the source was permanently removed.
        if item.kind == "candidate":
            return (
                connection.execute(
                    "SELECT 1 FROM memory_candidates WHERE fingerprint=?", item.memory.source.key
                ).fetchone()
                is not None
            )
        if item.kind in ("summary", "fact"):
            return (
                connection.execute(
                    "SELECT 1 FROM memory_exclusions WHERE kind=? AND entry_id=?",
                    (
                        "summary" if item.kind == "fact" else "summary_delta",
                        *item.memory.source.key,
                    ),
                ).fetchone()
                is None
            )
        return (
            item.kind != "history"
            or connection.execute(
                "SELECT 1 FROM memory_exclusions WHERE kind='history' AND source_key=?", (item.key,)
            ).fetchone()
            is None
        )

    connection.executemany(
        """INSERT INTO memory_knowledge_vectors VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(embedding_space, item_kind, item_key) DO UPDATE SET
        fingerprint = excluded.fingerprint, vector_blob = excluded.vector_blob,
        updated_at = excluded.updated_at""",
        (
            (
                space,
                item.kind,
                item.key,
                item.fingerprint,
                struct.pack(f"<{dimension}f", *_unit(v)),
                updated_at,
            )
            for item, v in zip(items, vectors, strict=True)
            if current(item)
        ),
    )


def _vector_source(kind: str, key: str) -> MemorySource | None:
    """Ignore unbound historical vector keys, as the current source-key join does."""
    try:
        source = MemorySource.decode(key)
    except (TypeError, ValueError):
        return None
    table = {
        "fact": "summary_facts",
        "summary": "summary_deltas",
        "candidate": "extracted_facts",
        "profile": "profile_summary",
    }.get(kind, source.table)
    if source.table != table or source.encode() != key:
        return None
    return source


def find_vectors(
    connection: sqlite3.Connection,
    space: str,
    query: Sequence[float],
    items: Iterable[KnowledgeItem],
    limit: int,
    *,
    load_batch: Callable[[Sequence[MemorySource]], Iterable[KnowledgeItem]],
    load_kinds: set[KnowledgeKind],
) -> list[tuple[HistoricalMemory, float]]:
    """Rank first, then verify as many batches as needed for the requested live results."""
    if limit <= 0:
        return []
    unit = _unit(query)
    layout = struct.Struct(f"<{len(unit)}f")
    current = {(item.kind, item.key): item for item in items}
    ranked: list[tuple[float | None, str, str, str]] = []
    kinds = load_kinds.copy()
    kinds.update(item.kind for item in current.values())
    for row in _rows(connection, space, kinds):
        kind, key = row["item_kind"], row["item_key"]
        if kind not in load_kinds and (kind, key) not in current:
            continue
        blob = row["vector_blob"]
        score = sumprod(unit, layout.unpack(blob)) if len(blob) == layout.size else None
        if score is None or score > 0:
            ranked.append((score, key, kind, row["fingerprint"]))
    # A dimension mismatch is an error only if its original and fingerprint are current.
    if not ranked:
        return []
    ranked.sort(key=lambda row: (-inf if row[0] is None else -row[0], row[1]))
    matches: list[tuple[HistoricalMemory, float]] = []
    for batch in batched(ranked, min(limit, len(ranked))):
        sources = [
            source
            for _, key, kind, _ in batch
            if kind in load_kinds and (source := _vector_source(kind, key)) is not None
        ]
        loaded = {(item.kind, item.key): item for item in load_batch(sources)} if sources else {}
        for score, key, kind, fingerprint in batch:
            item = current.get((kind, key)) or loaded.get((kind, key))
            if item is None or fingerprint != item.fingerprint:
                continue
            if score is None:
                raise ValueError("同一嵌入空间的知识向量维度与查询不一致")
            matches.append((item.memory, score))
            if len(matches) == limit:
                return matches
    return matches
