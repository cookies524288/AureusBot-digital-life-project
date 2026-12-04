"""精炼知识的派生向量存储，按内容指纹核对索引。"""

import sqlite3
import struct
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from hashlib import sha256
from math import hypot, isfinite, sumprod
from typing import Literal

from aureus.memory.history import HistoricalMemory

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


def _rows(connection: sqlite3.Connection, space: str) -> Iterable[sqlite3.Row]:
    return connection.execute(
        "SELECT item_kind, item_key, fingerprint, vector_blob FROM memory_knowledge_vectors "
        "WHERE embedding_space = ?",
        (space,),
    )


def missing_items(
    connection: sqlite3.Connection,
    space: str,
    items: Iterable[KnowledgeItem],
    limit: int,
) -> list[KnowledgeItem]:
    """取待写入的固定批次及一个额外条目，供调用方判断是否继续。"""
    recorded = {
        (row["item_kind"], row["item_key"]): row["fingerprint"]
        for row in connection.execute(
            "SELECT item_kind, item_key, fingerprint FROM memory_knowledge_vectors "
            "WHERE embedding_space = ?",
            (space,),
        )
    }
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
        ),
    )


def find_vectors(
    connection: sqlite3.Connection,
    space: str,
    query: Sequence[float],
    items: Iterable[KnowledgeItem],
    limit: int,
) -> list[tuple[HistoricalMemory, float]]:
    """召回当前仍有来源、指纹匹配且余弦值为正的条目。"""
    unit = _unit(query)
    layout = struct.Struct(f"<{len(unit)}f")
    current = {(item.kind, item.key): item for item in items}
    matches: list[tuple[HistoricalMemory, float]] = []
    for row in _rows(connection, space):
        item = current.get((row["item_kind"], row["item_key"]))
        if item is None or row["fingerprint"] != item.fingerprint:
            continue
        blob = row["vector_blob"]
        if len(blob) != layout.size:
            raise ValueError("同一嵌入空间的知识向量维度与查询不一致")
        score = sumprod(unit, layout.unpack(blob))
        if score > 0:
            matches.append((item.memory, score))
    matches.sort(key=lambda hit: (-hit[1], hit[0].source.encode()))
    return matches[:limit]
