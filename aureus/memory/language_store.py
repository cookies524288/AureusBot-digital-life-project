"""习得语言的表结构、目录读取和稳定编号。"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from hashlib import sha256
from itertools import groupby
from pathlib import Path
from sqlite3 import Connection, Row

from aureus.common import SqliteStoreBase
from aureus.common.clock import Clock, SystemClock
from aureus.common.language_maintenance_schema import LANGUAGE_MAINTENANCE_SCHEMA
from aureus.common.sqlite import open_connection, write_transaction
from aureus.common.write_queue import DatabaseWriteQueue
from aureus.memory.expression_quality import (
    QUALITY_SCHEMA,
)
from aureus.memory.expression_workbench import WorkbenchExpression, read_expression_page
from aureus.memory.jargon_workbench import JargonFilters, WorkbenchJargon, read_jargon_page
from aureus.memory.language_import import (
    EXPRESSION_TABLE,
    IMPORT_SCHEMA,
    JARGON_TABLE,
    imported_author_sql,
    imported_checked_sql,
    imported_entries,
    packaged_jargon_status,
    restore_legacy_expression_fields,
)
from aureus.memory.language_matching import (
    MIN_JARGON_EVIDENCE,
    ExpressionReviewStatus,
    JargonStatus,
    LanguageAuthor,
    LanguageEntry,
    is_reference,
    normalize,
)
from aureus.memory.language_online import (
    ONLINE_BATCH_SIZE,
    ONLINE_SCHEMA,
    ObservationCheck,
    online_entries,
)
from aureus.memory.learning_workbench_ids import SCHEMA as WORKBENCH_SCHEMA
from aureus.memory.learning_workbench_ids import WorkbenchOrder
from aureus.memory.learning_workbench_ids import identify as identify_workbench_ids
from aureus.memory.learning_workbench_ids import lookup as lookup_workbench_ids
from aureus.memory.learning_workbench_ids import resolve as resolve_workbench_ids
from aureus.memory.sqlite import execute_script
from aureus.timeline import TimelineDatabase

MAX_TEXT = 80
MAX_DETAIL = 160
MAX_EXAMPLE = 2000
MAX_REVIEW_REASON = 500
BATCH_SIZE = ONLINE_BATCH_SIZE
_FREQUENCY_LIMIT = 1000
_LANGUAGE_PUBLISH_BUSY_TIMEOUT_SECONDS = 5.0
_MIN_TERM_COUNT = 2
_FREQUENCY_TOKEN = re.compile(r"[a-z][a-z0-9_+-]+|[\u3400-\u9fff]{2,}")
_MEDIA_MARKERS = ("[表情包", "[图片")
_EXCLUDED_MARKERS = ("SELF", *_MEDIA_MARKERS)
_SCHEMA = """
CREATE TABLE IF NOT EXISTS language_observations (
    source_key TEXT PRIMARY KEY,
    record_id INTEGER NOT NULL,
    speaker TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS language_frequency_terms (
    source_scope TEXT NOT NULL,
    term_key TEXT NOT NULL,
    term TEXT NOT NULL,
    occurrence_count INTEGER NOT NULL,
    message_count INTEGER NOT NULL,
    PRIMARY KEY(source_scope, term_key)
);
CREATE TABLE IF NOT EXISTS language_entries (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    detail TEXT NOT NULL,
    example TEXT NOT NULL,
    text_key TEXT NOT NULL,
    detail_key TEXT NOT NULL,
    UNIQUE(kind, text_key, detail_key)
);
CREATE TABLE IF NOT EXISTS language_evidence (
    entry_id INTEGER NOT NULL REFERENCES language_entries(id),
    source_key TEXT NOT NULL REFERENCES language_observations(source_key),
    PRIMARY KEY(entry_id, source_key)
);
CREATE TABLE IF NOT EXISTS language_manual (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    detail TEXT NOT NULL,
    example TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS language_manual_kind ON language_manual(kind);
CREATE TABLE IF NOT EXISTS language_edits (
    entry_key TEXT PRIMARY KEY,
    text TEXT,
    detail TEXT,
    example TEXT,
    is_enabled INTEGER
);
CREATE TABLE IF NOT EXISTS language_package_rows (
    digest TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    detail TEXT NOT NULL,
    example TEXT NOT NULL,
    count INTEGER NOT NULL,
    source_chat_name TEXT NOT NULL,
    original TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS language_package_kind ON language_package_rows(kind);
CREATE TABLE IF NOT EXISTS language_removed (entry_key TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS language_jargon_reviews (
    id INTEGER PRIMARY KEY,
    entry_key TEXT NOT NULL,
    status TEXT NOT NULL,
    recorded_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS language_jargon_reviews_entry ON language_jargon_reviews (entry_key, id);
CREATE TABLE IF NOT EXISTS language_package_scopes (
    digest TEXT NOT NULL REFERENCES language_package_rows(digest),
    conversation_key TEXT NOT NULL,
    PRIMARY KEY(digest, conversation_key)
);
CREATE TABLE IF NOT EXISTS language_expression_reviews (
    id INTEGER PRIMARY KEY,
    entry_key TEXT NOT NULL,
    status TEXT NOT NULL,
    reason TEXT NOT NULL,
    recorded_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS language_expression_reviews_entry
    ON language_expression_reviews (entry_key, id);
CREATE TABLE IF NOT EXISTS language_usage (
    entry_key TEXT PRIMARY KEY,
    first_used_at TEXT NOT NULL,
    last_used_at TEXT NOT NULL,
    use_count INTEGER NOT NULL CHECK (use_count >= 0),
    restored_at TEXT
);
"""

_PACKAGE_CORPUS_SCHEMA = """
CREATE VIEW IF NOT EXISTS language_reusable_packages AS
    SELECT package.digest FROM language_package_rows AS package
    LEFT JOIN language_edits AS edit ON edit.entry_key = 'package:' || package.digest
    WHERE CASE package.kind
      WHEN 'expression' THEN coalesce(
        (SELECT status = 'approved' FROM language_expression_reviews AS review
         WHERE review.entry_key = 'package:' || package.digest ORDER BY id DESC LIMIT 1),
        CASE WHEN json_valid(package.original) THEN
          json_type(package.original, '$.checked') = 'true' END
      )
      WHEN 'jargon' THEN length(trim(coalesce(edit.detail, package.detail))) > 0 AND coalesce(
        (SELECT status = 'confirmed' FROM language_jargon_reviews AS review
         WHERE review.entry_key = 'package:' || package.digest ORDER BY id DESC LIMIT 1),
        CASE WHEN json_valid(package.original) THEN
          json_type(package.original, '$.is_jargon') = 'true'
          AND json_extract(package.original, '$.aureus_jargon_status') IS NOT 'candidate'
        END
      )
    END;
"""

_LANGUAGE_SCHEMA = (
    _SCHEMA
    + IMPORT_SCHEMA
    + ONLINE_SCHEMA
    + QUALITY_SCHEMA
    + WORKBENCH_SCHEMA
    + _PACKAGE_CORPUS_SCHEMA
    + LANGUAGE_MAINTENANCE_SCHEMA.replace("CREATE TABLE ", "CREATE TABLE IF NOT EXISTS ")
    + ";"
)


class LanguageKind(StrEnum):
    """两种语言材料的用途。"""

    EXPRESSION = "expression"
    JARGON = "jargon"


class LanguageTargetError(ValueError):
    """语言发布要求一个已有的 Aureus 运行主库。"""


@dataclass(frozen=True)
class LanguageContent:
    """维护者在网页填写的词、释义或场景及例句。"""

    text: str
    detail: str
    example: str = ""

    def validated(self, *, allow_empty_detail: bool = False) -> LanguageContent:
        """去掉首尾空白，检查必填内容和最大长度。"""
        text, detail, example = self.text.strip(), self.detail.strip(), self.example.strip()
        if not text or (not detail and not allow_empty_detail):
            raise ValueError("请填写词或表达，以及释义或使用场景。")
        if len(text) > MAX_TEXT or len(detail) > MAX_DETAIL or len(example) > MAX_EXAMPLE:
            raise ValueError(
                f"词或表达最多 {MAX_TEXT} 字，释义或场景 {MAX_DETAIL} 字，例句 {MAX_EXAMPLE} 字。"
            )
        return LanguageContent(text, detail, example)


@dataclass(frozen=True)
class _DeduplicateCandidate:
    """参与本地重复合并排序的条目快照。"""

    group: tuple[str, str]
    entry_key: str
    entry_id: int | None
    manual: bool
    evidence_count: int
    enabled: bool
    removed: bool
    protected: bool


def _local_key(kind: str, entry_id: int) -> str:
    return json.dumps((kind, entry_id), separators=(",", ":"))


@dataclass(frozen=True)
class LanguagePackageRow:
    """语言包原件；来源会话不是复用授权。"""

    content: LanguageContent
    count: int
    source_chat_name: str
    original: str

    @property
    def digest(self) -> str:
        """以原始包条目及其会话标签去重，不依赖文件名或导出时间。"""
        return sha256(json.dumps((self.source_chat_name, self.original)).encode()).hexdigest()


@dataclass(frozen=True)
class LanguageSample:
    """来自正常入站消息的样本，平台原件用 inbox:<id> 来源键，旧证据沿用时间线编号。"""

    source_key: str
    record_id: int
    speaker: str
    content: str
    previous_source_key: str | None = None
    scope: str | None = None


@dataclass(frozen=True)
class LanguageProposal:
    """器官建议，证据仍须由记忆子系统核验。"""

    kind: LanguageKind
    text: str
    detail: str
    record_ids: tuple[int, ...]


@dataclass(frozen=True)
class ExpressionReview:
    """一条追加写入的人工审核记录。"""

    status: ExpressionReviewStatus
    reason: str
    recorded_at: str


def _is_learnable(sample: LanguageSample) -> bool:
    return (
        bool(normalize(sample.content))
        and not is_reference(sample.content)
        and sample.speaker != "SELF"
        and not any(marker in sample.content for marker in _MEDIA_MARKERS)
    )


def _supporting_samples(
    proposal: LanguageProposal,
    samples: dict[int, LanguageSample],
    presented_content: Mapping[int, str] | None,
) -> list[LanguageSample]:
    term, detail = normalize(proposal.text), normalize(proposal.detail)
    if not term or not detail or len(term) > MAX_TEXT or len(detail) > MAX_DETAIL:
        return []
    if term == detail or any(
        marker in f"{proposal.text} {proposal.detail}" for marker in _EXCLUDED_MARKERS
    ):
        return []
    if is_reference(proposal.text) or is_reference(proposal.detail):
        return []
    return [
        samples[record_id]
        for record_id in dict.fromkeys(proposal.record_ids)
        if record_id in samples
        and term
        in normalize(
            samples[record_id].content
            if presented_content is None
            else presented_content.get(record_id, "")
        )
    ]


def _online_text(text: str, limit: int) -> bool:
    return (
        0 < len(text) <= limit
        and any(character.isalnum() for character in text)
        and not is_reference(text)
        and not any(marker in text for marker in _EXCLUDED_MARKERS)
    )


class LanguageSqlStore(SqliteStoreBase):
    """为表达与黑话策略提供共享持久化查询。"""

    def __init__(
        self,
        path: Path,
        *,
        old_source_scope: Callable[[int, str], str | None] | None = None,
        clock: Clock | None = None,
        write_queue: DatabaseWriteQueue | None = None,
    ) -> None:
        super().__init__(path, write_queue=write_queue)
        self._path = self.db_path
        self._old_source_scope = old_source_scope
        self._clock = clock or SystemClock()
        self._allows_learning_source: Callable[[str], bool] | None = None
        self.observed_original_current: ObservationCheck | None = None
        self.learning_evidence_available: Callable[[str, str, int, Connection], bool] | None = None
        self.learning_evidence_current: Callable[[str, str, int, Connection], bool] | None = None
        # Robot marks gate collection, without suppressing previously learned terms (D167).
        self.learning_input_current: Callable[[str, str, int, Connection], bool] | None = None

    def _observation(
        self, connection: Connection, sample: LanguageSample
    ) -> tuple[str, int | None] | None:
        row = connection.execute(
            "SELECT record_id FROM language_observations WHERE source_key = ?", (sample.source_key,)
        ).fetchone()
        if row is not None:
            return sample.source_key, row["record_id"]
        if sample.previous_source_key is None:
            return None
        previous = connection.execute(
            "SELECT record_id FROM language_observations WHERE source_key = ?",
            (sample.previous_source_key,),
        ).fetchone()
        if previous is None:
            return None
        old_scope = (
            self._old_source_scope(previous["record_id"], sample.previous_source_key)
            if self._old_source_scope
            else None
        )
        if old_scope is None or sample.scope is None:
            return sample.previous_source_key, None
        if old_scope == sample.scope:
            return sample.previous_source_key, previous["record_id"]
        return None

    def _unavailable_sources(
        self, connection: Connection, kind: LanguageKind, samples: Sequence[LanguageSample]
    ) -> tuple[set[str], set[str]]:
        """Skip consumed or replayed keys and defer ambiguous legacy aliases before batching."""
        keys = [
            key
            for sample in samples
            for key in (sample.source_key, sample.previous_source_key)
            if key is not None
        ]
        observed = {
            row["source_key"]: row
            for row in connection.execute(
                """SELECT observation.source_key, observation.record_id,
                          extraction.kind IS NOT NULL AS consumed
                   FROM language_observations AS observation
                   LEFT JOIN language_extractions AS extraction
                      ON extraction.source_key = observation.source_key AND extraction.kind = ?
                   WHERE observation.source_key IN (SELECT value FROM json_each(?))""",
                (kind, json.dumps(keys)),
            )
        }
        retired, deferred = set(), set()
        for sample in samples:
            row = observed.get(sample.source_key)
            if row is None and sample.previous_source_key in observed:
                alias = self._observation(connection, sample)
                if alias is None:
                    continue  # A different scope owns that old key.
                if alias[1] is None:
                    deferred.add(sample.source_key)
                    continue
                row = observed[alias[0]]
            if row is not None and (row["consumed"] or row["record_id"] != sample.record_id):
                retired.add(sample.source_key)
        return retired, deferred

    def _inbox_extracted(
        self, connection: Connection, scope: str, kind: str, sample: LanguageSample
    ) -> bool:
        """Follow the verified timeline record's inbox pointer, never its numeric ID."""
        if self.learning_evidence_available is None or sample.source_key.startswith("inbox:"):
            return False
        _, inbox_id = TimelineDatabase.learning_record_reference(sample.record_id, connection)
        if inbox_id is None:
            return False
        consumed = connection.execute(
            "SELECT 1 FROM language_extractions WHERE kind = ? AND source_key = ?",
            (kind, f"inbox:{inbox_id}"),
        ).fetchone()
        return consumed is not None and (
            self._old_source_scope is None
            or self._old_source_scope(sample.record_id, sample.source_key) == scope
        )

    def open(self) -> None:
        """初始化语言子系统持有的表。"""
        with write_transaction(self._path, operation="memory.language_schema") as connection:
            execute_script(connection, _LANGUAGE_SCHEMA)
            restore_legacy_expression_fields(connection)

    def maintenance_anchor(self) -> datetime:
        """Record the first enabled session and restore only completed periods."""
        with write_transaction(self._path, operation="memory.maintenance_start") as conn:
            conn.execute(
                "INSERT OR IGNORE INTO language_maintenance(id, started_at) VALUES (1, ?)",
                (self._clock.now().isoformat(),),
            )
            anchor = conn.execute(
                "SELECT coalesce(completed_at, started_at) FROM language_maintenance WHERE id=1"
            ).fetchone()[0]
        return datetime.fromisoformat(anchor)

    def complete_maintenance(self, now: datetime) -> None:
        """Publish the next interval anchor after finishing every phase."""
        with write_transaction(self._path, operation="memory.maintenance_done") as conn:
            conn.execute(
                "INSERT INTO language_maintenance(id, started_at, completed_at) VALUES (1, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET completed_at=excluded.completed_at",
                (now.isoformat(), now.isoformat()),
            )

    def review_cursor(self, kind: LanguageKind) -> str | None:
        """Read the last reviewed key for the requested pool."""
        with closing(open_connection(self._path, read_only=True)) as conn:
            row = conn.execute(
                "SELECT expression_cursor, jargon_cursor FROM language_maintenance WHERE id=1"
            ).fetchone()
        return row[f"{kind.value}_cursor"] if row else None

    @staticmethod
    def advance_review(conn: Connection, kind: LanguageKind, cursor: str, recorded_at: str) -> None:
        """Commit the review position and corresponding report together."""
        column = f"{kind.value}_cursor"
        conn.execute(
            f"INSERT INTO language_maintenance(id, started_at, {column}) VALUES (1, ?, ?) "
            f"ON CONFLICT(id) DO UPDATE SET {column}=excluded.{column}",
            (recorded_at, cursor),
        )

    def workbench_ids(self, kind: LanguageKind, keys: Iterable[str]) -> dict[str, int]:
        """只读查询语言条目的稳定编号；缺编号的键不在结果里（D208 第二条）。"""
        with closing(open_connection(self._path, read_only=True)) as connection:
            return lookup_workbench_ids(connection, kind, keys)

    def missing_workbench_keys(self, kind: LanguageKind) -> list[str]:
        """只读扫描当前目录，列出还没有工作台编号的条目键（D208 第三条）。"""
        with closing(open_connection(self._path, read_only=True)) as connection:
            connection.execute("BEGIN")
            keys = {
                entry.entry_key
                for entry in self._catalog_entries(connection, kind, include_disabled=True)
            }
            known = lookup_workbench_ids(connection, kind, keys)
        return sorted(keys - known.keys())

    def assign_workbench_ids(self, kind: LanguageKind, keys: Sequence[str]) -> None:
        """用一个短写事务补齐这批条目的编号；已有编号不变（D208 第三条）。"""
        if not keys:
            return
        with write_transaction(
            self._path, operation="memory.language_workbench_backfill"
        ) as connection:
            identify_workbench_ids(connection, kind, keys)

    def resolve_workbench_ids(
        self, kind: LanguageKind, identifiers: Iterable[int]
    ) -> dict[int, str]:
        """解析已分配的工作台编号，目标仍由调用方复验。"""
        with closing(open_connection(self._path)) as connection, connection:
            return resolve_workbench_ids(connection, kind, identifiers)

    def workbench_expression_page(
        self,
        targets: Collection[str],
        search: str,
        offset: int,
        limit: int,
        *,
        ascending: bool,
        removed: bool,
        order_by: WorkbenchOrder = "id",
    ) -> tuple[list[WorkbenchExpression], int]:
        """查询全局表达列表页及总数；群键只用于筛选来源，读取不进入写门闩。"""
        with closing(open_connection(self._path, read_only=True)) as connection:
            return read_expression_page(
                connection,
                targets,
                search,
                offset,
                limit,
                ascending=ascending,
                removed=removed,
                order_by=order_by,
            )

    def workbench_jargon_page(
        self,
        targets: Collection[str],
        search: str,
        offset: int,
        limit: int,
        *,
        jargon_status: str | None = None,
        is_jargon: bool | None = None,
        is_global: bool | None = None,
        is_complete: bool | None = None,
        removed: bool = False,
        ascending: bool = False,
        created_by: LanguageAuthor | None = None,
        order_by: WorkbenchOrder = "id",
    ) -> tuple[list[WorkbenchJargon], int]:
        """在只读连接内查询全局黑话当前页和总数。"""
        with closing(open_connection(self._path, read_only=True)) as connection:
            return read_jargon_page(
                connection,
                targets,
                search,
                offset,
                limit,
                check=self.learning_evidence_current,
                filters=JargonFilters(
                    jargon_status=jargon_status,
                    is_jargon=is_jargon,
                    is_global=is_global,
                    is_complete=is_complete,
                    removed=removed,
                    created_by=created_by,
                ),
                ascending=ascending,
                order_by=order_by,
            )

    def entries(self, kind: LanguageKind, *, include_disabled: bool = False) -> list[LanguageEntry]:
        """返回可用语言和关联证据，管理页可以同时浏览停用条目。"""
        with closing(open_connection(self._path)) as connection:
            connection.execute("BEGIN")
            return self._catalog_entries(connection, kind, include_disabled=include_disabled)

    def curation_sources(
        self, entries: Sequence[LanguageEntry]
    ) -> dict[str, list[tuple[str, int, str | None]]]:
        """Resolve original source keys without exposing them on the public entry projection."""
        online = [int(e.entry_key[7:]) for e in entries if e.entry_key.startswith("online:")]
        observed = [
            json.loads(e.entry_key)[1] for e in entries if e.entry_key.startswith('["observed",')
        ]
        sources: dict[str, list[tuple[str, int, str | None]]] = {}
        with closing(open_connection(self._path, read_only=True)) as connection:
            rows = connection.execute(
                """SELECT 'online:' || term.id, source_key, record_id, scope
                   FROM language_online_terms AS term
                   JOIN language_online_evidence AS evidence ON evidence.term_id = term.id
                   JOIN language_observations USING (source_key)
                   WHERE term.id IN (SELECT value FROM json_each(?))
                   UNION ALL
                   SELECT json_array('observed', entry_id), source_key, record_id, NULL
                   FROM language_evidence JOIN language_observations USING (source_key)
                   WHERE entry_id IN (SELECT value FROM json_each(?))""",
                (json.dumps(online), json.dumps(observed)),
            )
            for entry, key, record_id, scope in rows:
                sources.setdefault(entry, []).append((key, record_id, scope))
        return sources

    def _catalog_entries(
        self, connection: Connection, kind: LanguageKind, *, include_disabled: bool = False
    ) -> list[LanguageEntry]:
        entries = self._read_entries(connection, kind, include_disabled=include_disabled)
        edits = {
            row["entry_key"]: row for row in connection.execute("SELECT * FROM language_edits")
        }
        removed = {row["entry_key"] for row in connection.execute("SELECT * FROM language_removed")}
        if kind == LanguageKind.EXPRESSION:
            reviews = {
                row["entry_key"]: ExpressionReviewStatus(row["status"])
                for row in connection.execute(
                    """SELECT entry_key, status, max(id) FROM language_expression_reviews
                       GROUP BY entry_key"""
                )
            }
            checked = {
                f"online:{row['term_id']}": row
                for row in connection.execute(
                    """SELECT term_id, is_scoped,
                       EXISTS (SELECT 1 FROM language_expression_quality_actions AS action
                       WHERE action.term_id = term.term_id AND action.action = 'withdrawn')
                       AS is_withdrawn FROM language_expression_quality_terms AS term"""
                )
            }
            removed.update(key for key, row in checked.items() if row["is_withdrawn"])
            entries = [
                replace(
                    entry,
                    review_status=reviews.get(
                        entry.entry_key, entry.review_status or ExpressionReviewStatus.PENDING
                    ),
                    restricted_scope=(
                        entry.learning_source
                        if entry.entry_key in checked and checked[entry.entry_key]["is_scoped"]
                        else None
                    ),
                )
                for entry in entries
            ]
        else:
            classifications = {
                row["entry_key"]: JargonStatus(row["status"])
                for row in connection.execute(
                    """SELECT entry_key, status, max(id) FROM language_jargon_reviews
                       GROUP BY entry_key"""
                )
            }
            entries = [
                replace(
                    entry, jargon_status=classifications.get(entry.entry_key, entry.jargon_status)
                )
                for entry in entries
            ]
        entries = [self._apply_edit(entry, edits.get(entry.entry_key)) for entry in entries]
        origins = {
            row["entry_key"]: row["origin_scope"]
            for row in connection.execute(
                "SELECT entry_key, origin_scope FROM learning_workbench_metadata WHERE kind = ?",
                (kind,),
            )
        }
        entries = [
            replace(entry, learning_source=origins[entry.entry_key])
            if entry.entry_key in origins
            else entry
            for entry in entries
        ]
        entries = [
            replace(entry, is_enabled=False, is_removed=True)
            if entry.entry_key in removed
            else entry
            for entry in entries
        ]
        if include_disabled:
            return entries
        if kind == LanguageKind.JARGON:
            return [entry for entry in entries if entry.can_reference_jargon()]
        return [
            entry
            for entry in entries
            if entry.is_enabled and (entry.count or not entry.entry_key.startswith("online:"))
        ]

    def browse_page(
        self,
        kind: LanguageKind,
        offset: int,
        limit: int,
        *,
        conversation_key: str = "",
        origin_conversation_key: str = "",
        authorized_conversation_key: str = "",
        text: str = "",
        is_enabled: bool | None = None,
        review: ExpressionReviewStatus | None = None,
        jargon_status: JargonStatus | None = None,
        shared: bool = False,
        is_removed: bool = False,
    ) -> tuple[list[LanguageEntry], int]:
        """分别筛选可信来源和明确授权，兼容旧调用的并集语义。"""
        term = text.strip().casefold()
        matches = [
            entry
            for entry in self.entries(kind, include_disabled=True)
            if (
                not conversation_key
                or conversation_key == entry.learning_source
                or conversation_key in entry.scope_keys
            )
            and (not origin_conversation_key or origin_conversation_key == entry.learning_source)
            and (not authorized_conversation_key or authorized_conversation_key in entry.scope_keys)
            and entry.is_removed == is_removed
            and (is_enabled is None or entry.is_enabled == is_enabled)
            and (review is None or entry.review_status == review)
            and (jargon_status is None or entry.jargon_status == jargon_status)
            and (not shared or (entry.package_source is None and entry.restricted_scope is None))
            and (
                not term
                or any(
                    term in field.casefold()
                    for field in (entry.text, entry.detail, entry.example, *(entry.original or ()))
                )
            )
        ]
        return matches[offset : offset + limit], len(matches)

    @staticmethod
    def _apply_edit(entry: LanguageEntry, row: Row | None) -> LanguageEntry:
        if row is None:
            return entry
        entry = replace(entry, is_enabled=not entry.pending_scope and row["is_enabled"] != 0)
        if row["text"] is None:
            return entry
        return replace(
            entry,
            text=row["text"],
            detail=row["detail"],
            example=row["example"],
            original=(entry.text, entry.detail, entry.example),
        )

    def _read_entries(
        self, connection: Connection, kind: LanguageKind, *, include_disabled: bool
    ) -> list[LanguageEntry]:
        minimum = MIN_JARGON_EVIDENCE if kind == LanguageKind.JARGON else 1
        rows = connection.execute(
            """SELECT entry.id, entry.text, entry.detail, entry.example,
                      observation.record_id, observation.speaker, observation.source_key
               FROM language_entries AS entry
               JOIN language_evidence AS evidence ON evidence.entry_id = entry.id
               JOIN language_observations AS observation USING (source_key)
               WHERE entry.kind = ?
               ORDER BY entry.id, observation.record_id""",
            (kind,),
        )
        entries: list[LanguageEntry] = []
        for entry_id, group in groupby(rows, key=lambda row: row["id"]):
            evidence = [
                row
                for row in group
                if include_disabled
                or self.observed_original_current is None
                or self.observed_original_current(row["source_key"], row["record_id"], connection)
            ]
            if len(evidence) >= minimum:
                first = evidence[0]
                entries.append(
                    LanguageEntry(
                        first["text"],
                        first["detail"],
                        first["example"],
                        len(evidence),
                        tuple(row["record_id"] for row in evidence),
                        frozenset(row["speaker"] for row in evidence),
                        entry_key=_local_key("observed", entry_id),
                        jargon_status=JargonStatus.CONFIRMED
                        if kind == LanguageKind.JARGON
                        else None,
                    )
                )
        source_table = JARGON_TABLE if kind == LanguageKind.JARGON else EXPRESSION_TABLE
        entries.extend(online_entries(connection, kind, self.learning_evidence_current))
        entries.extend(imported_entries(connection, source_table))
        entries.extend(LanguageSqlStore._package_entries(connection, kind))
        entries.extend(
            LanguageEntry(
                row["text"],
                row["detail"],
                row["example"],
                0,
                (),
                frozenset(),
                entry_key=_local_key("manual", row["id"]),
                created_by="MANUAL" if kind == LanguageKind.JARGON else None,
                jargon_status=(
                    None
                    if kind != LanguageKind.JARGON
                    else JargonStatus.CONFIRMED
                    if row["detail"]
                    else JargonStatus.CANDIDATE
                ),
            )
            for row in connection.execute(
                "SELECT * FROM language_manual WHERE kind = ? ORDER BY id DESC", (kind,)
            )
        )
        return entries

    @staticmethod
    def _package_entries(connection: Connection, kind: LanguageKind) -> list[LanguageEntry]:
        rows = connection.execute(
            f"""SELECT package.*, scope.conversation_key, corpus.digest IS NOT NULL AS active,
                      {imported_checked_sql("package.original")} AS checked,
                      {imported_author_sql("package.original")} AS created_by
               FROM language_package_rows AS package
               LEFT JOIN language_package_scopes AS scope USING (digest)
               LEFT JOIN language_reusable_packages AS corpus USING (digest)
               WHERE kind = ? ORDER BY digest, conversation_key""",
            (kind,),
        )
        entries: list[LanguageEntry] = []
        for digest, group in groupby(rows, key=lambda row: row["digest"]):
            sources = list(group)
            row = sources[0]
            keys = tuple(
                source["conversation_key"] for source in sources if source["conversation_key"]
            )
            entries.append(
                LanguageEntry(
                    row["text"],
                    row["detail"],
                    row["example"],
                    row["count"],
                    (),
                    frozenset(),
                    entry_key=f"package:{digest}",
                    is_enabled=bool(row["active"]),
                    pending_scope=not row["active"],
                    scope_keys=keys,
                    package_source=row["source_chat_name"],
                    review_status=(
                        ExpressionReviewStatus.APPROVED
                        if kind == LanguageKind.EXPRESSION and row["checked"]
                        else None
                    ),
                    jargon_status=(
                        packaged_jargon_status(row["original"])
                        if kind == LanguageKind.JARGON
                        else None
                    ),
                    created_by=row["created_by"] if kind == LanguageKind.JARGON else None,
                )
            )
        return entries

    def expression_pool(self, connection: Connection | None = None) -> list[LanguageEntry]:
        """读取可复用表达；可在调用方的同库读事务中取值。"""
        return (
            self.entries(LanguageKind.EXPRESSION)
            if connection is None
            else self._catalog_entries(connection, LanguageKind.EXPRESSION)
        )
