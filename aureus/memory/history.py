"""迁入的长期记忆原件、溯源和可重建全文检索。

当前事实的状态与时间判定移植自安装版 A_Memorix 2.0.0
core/storage/metadata_fact.py::list_current_person_fact_claims（AGPL-3.0）。
适配为通用记忆状态和时钟参数，保留稳定性等源字段供发布层解释。
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from typing import Literal

from aureus.memory.message_boundary import (
    MESSAGE_SOURCE_TABLES,
    has_knowledge_text,
    is_knowledge_source,
    is_message_source,
)
from aureus.memory.sparse import ranked_matches
from aureus.memory.token_index import refresh_tokens

type SourceValue = str | int | float | dict[str, str]
type FactOrigin = Literal["person", "summary", "historical", "legacy"]
type MemoryStatus = Literal[
    "active", "inactive", "conflicted", "superseded", "retracted", "deleted", "missing"
]
MEDIA_ASSET_TABLES = ("images", "image_assets", "image_occurrences", "image_memory_links")


@dataclass(frozen=True)
class MemorySource:
    """3.2 的实例、库角色、表及有序原主键。"""

    instance: str
    role: str
    table: str
    key: tuple[SourceValue, ...]

    def encode(self) -> str:
        """为 SQLite 保留来源范围和主键类型。"""
        return json.dumps(
            [self.instance, self.role, self.table, self.key],
            ensure_ascii=False,
            separators=(",", ":"),
        )

    @classmethod
    def decode(cls, value: str) -> MemorySource:
        """读回由 encode 写入的来源。"""
        instance, role, table, key = json.loads(value)
        return cls(instance, role, table, tuple(key))


@dataclass(frozen=True)
class MemoryEvidence:
    """证据或关系指向的原始标识，不能解析的引用同样保留。"""

    kind: str
    reference: str
    source: MemorySource | None = None
    status: MemoryStatus | None = None


@dataclass(frozen=True)
class FactSupport:
    """One independently verifiable source group exposed to the authorized detail view."""

    origin: FactOrigin
    observed_at: datetime | None
    recorded_at: datetime
    status: MemoryStatus
    evidence: tuple[MemoryEvidence, ...]


@dataclass(frozen=True)
class HistoricalMemory:
    """迁入的一件资料，标签仅供展示，人物键用于精确过滤。"""

    source: MemorySource
    text: str
    actor_label: str = ""
    person_key: str | None = None
    recorded_at: datetime | None = None
    time_precision: str | None = None
    status: MemoryStatus = "active"
    valid_from: datetime | None = None
    valid_to: datetime | None = None
    evidence: tuple[MemoryEvidence, ...] = ()
    received_at: datetime | None = None
    entry_id: int | None = None
    is_enabled: bool = True
    is_recallable: bool = True
    original_text: str | None = None
    is_removed: bool = False
    supports: tuple[FactSupport, ...] = ()
    possible_duplicates: tuple[int, ...] = ()
    superseded_by: int | None = None
    is_shared_fact: bool = False
    has_independent_support: bool = False


class MemorySnapshotConflictError(ValueError):
    """已发布的实例快照与本次来源或时间规则不同。"""


def _epoch(value: datetime | None) -> float | None:
    return value.astimezone(UTC).timestamp() if value is not None else None


def _date(value: float | None) -> datetime | None:
    return datetime.fromtimestamp(value, UTC) if value is not None else None


def decode_history_row(row: sqlite3.Row) -> HistoricalMemory:
    """还原按来源存储的原件和证据。"""
    evidence: list[MemoryEvidence] = []
    for item in json.loads(row["evidence"]):
        source = item["source"]
        if source is not None:
            source["key"] = tuple(source["key"])
        evidence.append(
            MemoryEvidence(
                item["kind"],
                item["reference"],
                MemorySource(**source) if source else None,
                item.get("status"),
            )
        )
    return HistoricalMemory(
        MemorySource.decode(row["source_key"]),
        row["content"],
        row["actor_label"],
        row["person_key"],
        _date(row["recorded_at"]),
        row["time_precision"],
        row["status"],
        _date(row["valid_from"]),
        _date(row["valid_to"]),
        tuple(evidence),
        _date(row["received_at"]),
    )


def open_history(conn: sqlite3.Connection) -> None:
    """打开原件表，派生索引缺失时从原件重建。"""
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS memory_history (
                id INTEGER PRIMARY KEY,
                source_key TEXT NOT NULL UNIQUE,
                content TEXT NOT NULL,
                actor_label TEXT NOT NULL,
                person_key TEXT,
                recorded_at REAL,
                time_precision TEXT,
                status TEXT NOT NULL,
                valid_from REAL,
                valid_to REAL,
                evidence TEXT NOT NULL,
                received_at REAL
            )
        """)
        columns = conn.execute("PRAGMA table_info(memory_history)")
        if not any(column[1] == "received_at" for column in columns):
            conn.execute("ALTER TABLE memory_history ADD COLUMN received_at REAL")
        conn.execute("""
            CREATE INDEX IF NOT EXISTS memory_history_person_time
            ON memory_history(person_key, recorded_at)
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS memory_history_snapshots (
                instance TEXT PRIMARY KEY, fingerprint TEXT NOT NULL
            )
        """)
        fts = conn.execute(
            "SELECT sql FROM sqlite_schema WHERE name = 'memory_history_fts'"
        ).fetchone()
        if fts is None or "memory_history_indexable" not in fts["sql"]:
            conn.execute("DROP TRIGGER IF EXISTS memory_history_insert")
            conn.execute("DROP TRIGGER IF EXISTS memory_history_update")
            conn.execute("DROP TABLE IF EXISTS memory_history_fts")
            conn.execute(f"""
                CREATE VIEW IF NOT EXISTS memory_history_indexable AS
                SELECT id, content FROM memory_history WHERE NOT ({is_message_source("source_key")})
            """)
            conn.execute("""
                CREATE VIRTUAL TABLE memory_history_fts USING fts5(
                    content, content = 'memory_history_indexable',
                    content_rowid = 'id', tokenize = 'trigram'
                )
            """)
            conn.execute("INSERT INTO memory_history_fts(memory_history_fts) VALUES ('rebuild')")
        conn.execute(f"""
            CREATE TRIGGER IF NOT EXISTS memory_history_insert AFTER INSERT ON memory_history
            WHEN NOT ({is_message_source("new.source_key")}) BEGIN
                INSERT INTO memory_history_fts(rowid, content) VALUES (new.id, new.content);
            END
        """)
        conn.execute(f"""
            CREATE TRIGGER IF NOT EXISTS memory_history_update AFTER UPDATE ON memory_history BEGIN
                INSERT INTO memory_history_fts(memory_history_fts, rowid, content)
                    SELECT 'delete', old.id, old.content
                    WHERE NOT ({is_message_source("old.source_key")});
                INSERT INTO memory_history_fts(rowid, content)
                    SELECT new.id, new.content WHERE NOT ({is_message_source("new.source_key")});
            END
        """)


def publish_history(
    conn: sqlite3.Connection,
    records: Iterable[HistoricalMemory],
    snapshot: tuple[str, str] | None,
) -> int:
    """在调用方事务内按来源发布一批，返回首次发布或更新的条数。"""
    written = 0
    if snapshot is not None:
        conn.execute("INSERT OR IGNORE INTO memory_history_snapshots VALUES (?, ?)", snapshot)
        match = conn.execute(
            "SELECT fingerprint FROM memory_history_snapshots WHERE instance = ?", snapshot[:1]
        ).fetchone()
        if match[0] != snapshot[1]:
            raise MemorySnapshotConflictError
    for record in records:
        written += put_history_record(conn, record)
    return written


def put_history_record(conn: sqlite3.Connection, record: HistoricalMemory) -> int:
    """在调用方的事务中写入一条长期记忆。"""
    result = conn.execute(
        """
        INSERT INTO memory_history (
            id, source_key, content, actor_label, person_key, recorded_at, time_precision,
            status, valid_from, valid_to, evidence, received_at
        ) SELECT max(coalesce((SELECT max(id) FROM memory_history),0),
                     coalesce((SELECT max(entry_id) FROM memory_exclusions
                               WHERE kind='history'),0))+1,
                 ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
          WHERE NOT EXISTS (
            SELECT 1 FROM memory_exclusions WHERE kind='history' AND source_key=?
          )
        ON CONFLICT(source_key) DO UPDATE SET
            (content, actor_label, person_key, recorded_at, time_precision,
             status, valid_from, valid_to, evidence, received_at) =
            (excluded.content, excluded.actor_label, excluded.person_key,
             excluded.recorded_at, excluded.time_precision, excluded.status,
             excluded.valid_from, excluded.valid_to, excluded.evidence,
             excluded.received_at)
        WHERE (content, actor_label, person_key, recorded_at, time_precision,
               status, valid_from, valid_to, evidence, received_at) IS NOT
              (excluded.content, excluded.actor_label, excluded.person_key,
               excluded.recorded_at, excluded.time_precision, excluded.status,
               excluded.valid_from, excluded.valid_to, excluded.evidence,
               excluded.received_at) RETURNING id
        """,
        (
            record.source.encode(),
            record.text,
            record.actor_label,
            record.person_key,
            _epoch(record.recorded_at),
            record.time_precision,
            record.status,
            _epoch(record.valid_from),
            _epoch(record.valid_to),
            json.dumps([asdict(item) for item in record.evidence], ensure_ascii=False),
            _epoch(record.received_at),
            record.source.encode(),
        ),
    )
    if not (written := result.fetchone()):
        return 0
    refresh_tokens(conn, "history", written[0])
    return 1


def read_history(conn: sqlite3.Connection, source: MemorySource) -> HistoricalMemory | None:
    """按来源读原件，包含已归档状态。"""
    if source.table in MESSAGE_SOURCE_TABLES:
        return None
    row = conn.execute(
        "SELECT * FROM memory_history WHERE source_key = ?", (source.encode(),)
    ).fetchone()
    return decode_history_row(row) if row is not None else None


def _valid_episode(table: str, now: str) -> str:
    """Every declared paragraph must still be current in the same imported collection."""
    return f"""({table}.source_key->>2!='episodes' OR NOT EXISTS (
        SELECT 1 FROM json_each({table}.evidence) p
        LEFT JOIN memory_history h2 ON h2.source_key=json_array(
            {table}.source_key->>0,{table}.source_key->>1,'paragraphs',p.value->'$.source.key')
        LEFT JOIN memory_edits e2 ON e2.kind='history' AND e2.entry_id=h2.id
        WHERE p.value->>'$.kind'='paragraph' AND (
          p.value->>'$.source.instance' IS NOT {table}.source_key->>0 OR
          p.value->>'$.source.role' IS NOT {table}.source_key->>1 OR
          p.value->>'$.source.table' IS NOT 'paragraphs' OR
          h2.id IS NULL OR h2.status!='active'
          OR h2.valid_from>{now} OR h2.valid_to<={now}
          OR NOT coalesce(e2.is_enabled,1) OR coalesce(e2.is_removed,0)
          OR coalesce(e2.is_bundle_removed,0) OR e2.edited_content IS NOT NULL
        )
    ))"""


def active_history_knowledge(
    conn: sqlite3.Connection,
    now: datetime,
    *,
    start_id: int = 0,
    limit: int = -1,
    source: MemorySource | Sequence[MemorySource] | None = None,
) -> Iterator[HistoricalMemory]:
    """读取仍可召回的迁入知识，取材、复核和知识向量共用维护后的正文。"""
    if isinstance(source, MemorySource):
        source = (source,)
    source_filter = (
        " AND h.source_key IN (SELECT value FROM json_each(:sources))" if source is not None else ""
    )
    rows = conn.execute(
        f"""SELECT h.*, coalesce(edit.edited_content, h.content) AS effective_content
        FROM memory_history h LEFT JOIN memory_edits edit
            ON edit.kind='history' AND edit.entry_id=h.id
        WHERE h.id >= :start AND {is_knowledge_source("h.source_key")} {source_filter}
            AND h.status = 'active' AND {_valid_episode("h", ":now")}
            AND (h.valid_from IS NULL OR h.valid_from <= :now)
            AND (h.valid_to IS NULL OR h.valid_to > :now)
            AND coalesce(edit.is_enabled, 1) AND NOT coalesce(edit.is_removed, 0)
            AND NOT coalesce(edit.is_bundle_removed, 0) ORDER BY h.id LIMIT :limit""",
        {
            "now": now.timestamp(),
            "start": start_id,
            "limit": limit,
            "sources": json.dumps([item.encode() for item in source])
            if source is not None
            else None,
        },
    )
    for row in rows:
        if has_knowledge_text(row["effective_content"]):
            yield replace(decode_history_row(row), text=row["effective_content"])


def browse_history(
    conn: sqlite3.Connection,
    query: str,
    status: str,
    offset: int,
    limit: int,
    *,
    now: datetime,
    recall: str = "",
    source_table: str = "",
    omit_image_type: str = "",
) -> tuple[list[HistoricalMemory], int]:
    """返回一页记录、维护覆盖和筛选总数，包括被归档的记录。"""
    conn.execute("BEGIN")
    filtered = f"""WITH annotated AS (
           SELECT history.*, edit.edited_content, coalesce(edit.is_enabled, 1) AS is_enabled,
                  (status = 'active' AND (valid_from IS NULL OR valid_from <= ?)
                   AND (valid_to IS NULL OR valid_to > ?) AND coalesce(edit.is_enabled, 1))
                    AS is_recallable
           FROM memory_history AS history
           LEFT JOIN memory_edits AS edit ON edit.kind = 'history' AND edit.entry_id = history.id
           WHERE NOT coalesce(edit.is_removed, 0) AND NOT coalesce(edit.is_bundle_removed, 0)
             AND NOT ({is_message_source("history.source_key")})
           ), filtered AS (SELECT * FROM annotated AS history
           WHERE (? = '' OR status = ?)
             AND (? = '' OR json_extract(source_key, '$[2]') = ?
                  OR (? = 'text' AND json_extract(source_key, '$[2]') IN
                      ('paragraphs', 'relations', 'fact_claims', 'episodes')))
             AND (? = '' OR is_recallable = (? = 'enabled'))
             AND (? = '' OR NOT EXISTS (
                  SELECT 1 FROM json_each(history.evidence) evidence_item
                  WHERE json_extract(evidence_item.value, '$.kind') = 'media_type'
                    AND json_extract(evidence_item.value, '$.reference') = ?))
             AND (? = '' OR instr(lower(coalesce(edited_content, content)), lower(?)) > 0
                         OR instr(lower(content), lower(?)) > 0
                         OR instr(lower(actor_label), lower(?)) > 0
                         OR instr(lower(source_key), lower(?)) > 0))"""
    params = (
        now.timestamp(),
        now.timestamp(),
        status,
        status,
        source_table,
        source_table,
        source_table,
        recall,
        recall,
        omit_image_type,
        omit_image_type,
        query,
        query,
        query,
        query,
        query,
    )
    total = conn.execute(f"{filtered} SELECT count(*) FROM filtered", params).fetchone()[0]
    rows = conn.execute(
        f"{filtered} SELECT * FROM filtered ORDER BY id DESC LIMIT ? OFFSET ?",
        (*params, limit, offset),
    ).fetchall()
    return [
        replace(
            decode_history_row(row),
            entry_id=row["id"],
            is_enabled=bool(row["is_enabled"]),
            is_recallable=bool(row["is_recallable"]),
            text=row["edited_content"] if row["edited_content"] is not None else row["content"],
            original_text=row["content"] if row["edited_content"] is not None else None,
        )
        for row in rows
    ], total


def count_history_sources(conn: sqlite3.Connection) -> dict[str, int]:
    """按来源表汇总已迁入的记录。"""
    return dict(
        conn.execute(f"""
        SELECT json_extract(source_key, '$[2]'), count(*) FROM memory_history
        WHERE NOT ({is_message_source("source_key")}) GROUP BY 1
    """).fetchall()
    )


def search_history(
    conn: sqlite3.Connection,
    keywords: Sequence[str],
    limit: int,
    *,
    now: datetime,
    person_keys: tuple[str, ...] | None,
    window_person_keys: Sequence[str] | None = None,
    since: datetime | None,
    before: datetime | None,
    fact_only: bool | None = None,
    episode_only: bool = False,
) -> list[tuple[HistoricalMemory, int, float]]:
    """只查当前有效的资料。起始时间包含端点，截止时间排除端点。"""
    matches = ranked_matches(keywords, "history")
    if not matches.prefix and person_keys is None and since is None and before is None:
        return []
    conn.create_function("has_knowledge_text", 1, has_knowledge_text, deterministic=True)
    # 上游的有效区间为 [valid_from, valid_to)，查询时刻来自 Aureus 时钟。
    where = [
        "status = 'active'",
        "(valid_from IS NULL OR valid_from <= ?)",
        "(valid_to IS NULL OR valid_to > ?)",
        "coalesce(edit.is_enabled, 1) = 1",
        "NOT coalesce(edit.is_removed, 0)",
        "NOT coalesce(edit.is_bundle_removed, 0)",
        is_knowledge_source("memory_history.source_key"),
        "has_knowledge_text(coalesce(edit.edited_content, memory_history.content))",
    ]
    point = now.timestamp()
    parameters: list[str | int | float] = [point, point, point, point]
    where.append(_valid_episode("memory_history", "?"))
    if episode_only:
        where.append("memory_history.source_key->>2='episodes'")
    if fact_only is not None:
        fact_source = "json_extract(memory_history.source_key, '$[2]') = 'fact_claims'"
        where.append(fact_source if fact_only else f"NOT ({fact_source})")
    if not matches.prefix and keywords:
        return []
    _append_filters(where, parameters, person_keys, since, before)
    if window_person_keys is not None:
        placeholders = ",".join("?" for _ in window_person_keys)
        where.append(f"(person_key IS NULL OR person_key IN ({placeholders}))")
        parameters.extend(window_person_keys)
    parameters.append(limit)
    rows = conn.execute(
        matches.prefix
        + "SELECT memory_history.*, edit.edited_content, "
        + matches.scores
        + " FROM "
        + matches.source("memory_history", "memory_history.id")
        + " LEFT JOIN memory_edits AS edit "
        + "ON edit.kind = 'history' AND edit.entry_id = memory_history.id WHERE "
        + " AND ".join(where)
        + " ORDER BY relevance DESC, recorded_at DESC, sparse_score, source_key LIMIT ?",
        [*matches.parameters, *parameters],
    )
    return [
        (
            replace(decode_history_row(row), text=row["edited_content"] or row["content"]),
            row["relevance"],
            row["sparse_score"],
        )
        for row in rows
    ]


def _append_filters(
    where: list[str],
    parameters: list[str | int | float],
    person_keys: tuple[str, ...] | None,
    since: datetime | None,
    before: datetime | None,
) -> None:
    if person_keys is not None:
        where.append("person_key IN (" + ",".join("?" for _ in person_keys) + ")")
        parameters.extend(person_keys)
    if since is not None:
        where.append("recorded_at >= ?")
        parameters.append(since.timestamp())
    if before is not None:
        where.append("recorded_at < ?")
        parameters.append(before.timestamp())
