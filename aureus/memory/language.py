"""记忆子系统的习得语言和原始消息证据（D89）。"""

from __future__ import annotations

import asyncio
import json
import re
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from contextlib import closing, nullcontext
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from enum import StrEnum
from hashlib import sha256
from itertools import groupby
from pathlib import Path
from sqlite3 import Connection, Row
from typing import Any

from aureus.common.clock import Clock, SystemClock
from aureus.common.sqlite import open_connection, write_transaction
from aureus.common.write_queue import DatabaseWriteQueue, WritePriority
from aureus.memory.expression_quality import (
    QUALITY_SCHEMA,
    ExpressionQualityAction,
    ExpressionQualityDecision,
    ExpressionQualityRecord,
    ExpressionQualityStatus,
    ExpressionRescuePreview,
    QualitySourceCheck,
    apply_quality_action,
    browse_quality_records,
    quality_rescue_target,
    save_quality_decision,
    save_quality_term,
)
from aureus.memory.expression_workbench import WorkbenchExpression, read_expression_page
from aureus.memory.jargon_workbench import WorkbenchJargon, read_jargon_page
from aureus.memory.language_import import (
    EXPRESSION_TABLE,
    IMPORT_SCHEMA,
    JARGON_TABLE,
    ImportedLanguageRow,
    imported_entries,
    imported_frequencies,
    publish_rows,
)
from aureus.memory.language_matching import (
    MIN_JARGON_EVIDENCE,
    ExpressionReviewStatus,
    JargonStatus,
    LanguageEntry,
    TermFrequency,
    format_language,
    is_reference,
    match_jargons,
    normalize,
    select_expressions,
)
from aureus.memory.language_online import (
    ONLINE_BATCH_SIZE,
    ONLINE_SCHEMA,
    JargonInference,
    online_entries,
    ready_inferences,
    save_online_term,
)
from aureus.memory.learning_workbench_ids import SCHEMA as WORKBENCH_SCHEMA
from aureus.memory.learning_workbench_ids import identify as identify_workbench_ids
from aureus.memory.learning_workbench_ids import lookup as lookup_workbench_ids
from aureus.memory.learning_workbench_ids import resolve as resolve_workbench_ids
from aureus.memory.sqlite import execute_script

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
    """来自正常入站消息的样本，时间、原文和可见范围通过时间线序号定位。"""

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


def expression_proposals(
    proposals: Sequence[LanguageProposal], presented: Mapping[int, str]
) -> list[LanguageProposal]:
    """抽取、质检和写入共用同一个决定性表达筛选与稳定去重规则。"""
    candidates: dict[tuple[int, str, str], LanguageProposal] = {}
    for proposal in proposals:
        text, detail = proposal.text.strip(), proposal.detail.strip()
        if (
            proposal.kind != LanguageKind.EXPRESSION
            or not _online_text(text, MAX_TEXT)
            or not _online_text(detail, MAX_DETAIL)
            or normalize(text) == normalize(detail)
        ):
            continue
        for record_id in proposal.record_ids:
            if presented.get(record_id):
                candidates.setdefault(
                    (record_id, normalize(text), detail),
                    LanguageProposal(proposal.kind, text, detail, (record_id,)),
                )
    return list(candidates.values())


class LanguageStore:
    """在同一个运行主库读写习得语言，连接只在当前操作内使用。"""

    def __init__(
        self,
        path: Path,
        *,
        old_source_scope: Callable[[int, str], str | None] | None = None,
        clock: Clock | None = None,
        write_queue: DatabaseWriteQueue | None = None,
    ) -> None:
        self._path = path
        self._old_source_scope = old_source_scope
        self._clock = clock or SystemClock()
        self._write_queue = write_queue
        self._allows_learning_source: Callable[[str], bool] | None = None
        self.learning_evidence_available: Callable[[str, str, int, Connection], bool] | None = None
        self.learning_evidence_current: Callable[[str, int, Connection], bool] | None = None

    def set_learning_source_filter(self, allows: Callable[[str], bool]) -> None:
        """绑定宿主现行的来源授权；来源会话不是候选的目标范围。"""
        self._allows_learning_source = allows

    def learning_source_allowed(self, scope: str) -> bool:
        """判断该来源现在是否允许被读取用于学习。"""
        return self._allows_learning_source is None or self._allows_learning_source(scope)

    def available_learning_samples(
        self, scope: str, samples: Sequence[LanguageSample]
    ) -> list[LanguageSample]:
        """在请求前复验原件和来源，裁切后清理的消息不进入器官请求。"""
        if not self.learning_source_allowed(scope):
            return []
        check = self.learning_evidence_available
        if check is None:
            return list(samples)
        with closing(open_connection(self._path, read_only=True)) as connection:
            connection.execute("BEGIN")
            return [
                sample
                for sample in samples
                if check(scope, sample.source_key, sample.record_id, connection)
            ]

    def merge_frequency_terms(self, scope: str, samples: Sequence[LanguageSample]) -> int:
        """同事务消费稳定样本键并合并词频；不保存正文或重复计数。"""
        if not scope or not samples:
            return 0
        with write_transaction(
            self._path, operation="memory.language.frequency_terms"
        ) as connection:
            if not self.learning_source_allowed(scope):
                return 0
            counts: Counter[str] = Counter()
            coverage: Counter[str] = Counter()
            for sample in samples:
                if not _is_learnable(sample):
                    continue
                observed = self._observation(connection, sample)
                if observed is None or observed[1] != sample.record_id:
                    continue
                consumed = connection.execute(
                    "INSERT OR IGNORE INTO language_extractions VALUES ('frequency', ?)",
                    (observed[0],),
                )
                if consumed.rowcount:
                    terms = _FREQUENCY_TOKEN.findall(normalize(sample.content[:MAX_EXAMPLE]))
                    counts.update(terms)
                    coverage.update(set(terms))
            updated = 0
            for key, occurrences in counts.most_common(_FREQUENCY_LIMIT):
                connection.execute(
                    """INSERT INTO language_frequency_terms VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(source_scope, term_key) DO UPDATE SET
                       term=excluded.term,
                       occurrence_count=language_frequency_terms.occurrence_count
                           + excluded.occurrence_count,
                       message_count=language_frequency_terms.message_count
                           + excluded.message_count""",
                    (scope, key, key, occurrences, coverage[key]),
                )
                updated += 1
            connection.execute(
                """DELETE FROM language_frequency_terms WHERE source_scope = ? AND term_key IN (
                   SELECT term_key FROM language_frequency_terms WHERE source_scope = ?
                   ORDER BY occurrence_count DESC, message_count DESC, term_key LIMIT -1 OFFSET ?
                   )""",
                (scope, scope, _FREQUENCY_LIMIT),
            )
            return updated

    def frequency_terms(self, scope: str) -> tuple[tuple[str, int, int], ...]:
        """按原始频次和跨消息覆盖读取一个来源会话的词频。"""
        if not self.learning_source_allowed(scope):
            return ()
        with closing(open_connection(self._path, read_only=True)) as connection:
            rows = connection.execute(
                """SELECT term, occurrence_count, message_count FROM language_frequency_terms
                   WHERE source_scope = ? AND occurrence_count >= ?
                   ORDER BY occurrence_count DESC, term_key LIMIT ?""",
                (scope, _MIN_TERM_COUNT, _FREQUENCY_LIMIT),
            )
            return tuple(
                (row["term"], row["occurrence_count"], row["message_count"]) for row in rows
            )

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

    def open(self) -> None:
        """初始化语言子系统持有的表。"""
        with write_transaction(self._path, operation="memory.language_schema") as connection:
            execute_script(connection, _LANGUAGE_SCHEMA)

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
    ) -> tuple[list[WorkbenchJargon], int]:
        """在只读连接内查询全局黑话当前页和总数。"""
        with closing(open_connection(self._path, read_only=True)) as connection:
            return read_jargon_page(
                connection,
                targets,
                search,
                offset,
                limit,
                package_status=_packaged_jargon_status,
                jargon_status=jargon_status,
                is_jargon=is_jargon,
                is_global=is_global,
                is_complete=is_complete,
                removed=removed,
                ascending=ascending,
            )

    def publish(
        self,
        instance: str,
        manifest: str,
        source_counts: dict[str, int],
        rows: Iterable[ImportedLanguageRow],
    ) -> dict[str, object]:
        """发布一份正式暂存快照到显式指定的 Aureus 运行主库。"""
        with write_transaction(
            self._path,
            operation="memory.language.publish",
            busy_timeout=_LANGUAGE_PUBLISH_BUSY_TIMEOUT_SECONDS,
            create=False,
        ) as connection:
            if (
                connection.execute(
                    "SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = 'timeline'"
                ).fetchone()
                is None
            ):
                raise LanguageTargetError("language_target_not_runtime")
            execute_script(connection, _LANGUAGE_SCHEMA)
            return publish_rows(connection, instance, manifest, source_counts, rows)

    def unseen(self, samples: Sequence[LanguageSample]) -> list[LanguageSample]:
        """取本批还没有消费的真实样本，同一来源取首条。"""
        unique: dict[str, LanguageSample] = {}
        for sample in samples:
            if _is_learnable(sample):
                unique.setdefault(sample.source_key, sample)
        with closing(open_connection(self._path)) as connection:
            return [
                sample
                for sample in unique.values()
                if self._observation(connection, sample) is None
            ]

    def _pending_observations(self, samples: Sequence[LanguageSample]) -> list[LanguageSample]:
        """门闩外用只读连接预查；结果只表示“可能需要写”。

        是否真的写入仍以门闩内 INSERT OR IGNORE 的 rowcount 为准（D210 第三条），
        两个观察并发处理同一样本时也只会有一条生效。
        """
        with closing(open_connection(self._path, read_only=True)) as connection:
            return [
                sample
                for sample in samples
                if _is_learnable(sample) and self._observation(connection, sample) is None
            ]

    def observe(
        self,
        samples: Sequence[LanguageSample],
        proposals: Sequence[LanguageProposal],
        *,
        presented_content: Mapping[int, str] | None = None,
    ) -> None:
        """一次事务记录原文观察；提议只从本轮展示的原文前缀取证。"""
        change = self._prepare_observations(samples, proposals, presented_content)
        if change is not None:
            self._write_observation("memory.language.observe_samples", change)

    async def observe_learning_samples(
        self, samples: Sequence[LanguageSample], scope: str | None
    ) -> bool:
        """后台学习观察原文；等待期间被撤权时返回未处理。"""
        change = await asyncio.to_thread(self._prepare_observations, samples, (), None, scope)
        if change is None:
            return scope is None or self.learning_source_allowed(scope)
        return await self._async_write_observation("memory.language.observe_samples", change)

    def _prepare_observations(
        self,
        samples: Sequence[LanguageSample],
        proposals: Sequence[LanguageProposal],
        presented_content: Mapping[int, str] | None,
        scope: str | None = None,
    ) -> Callable[[Connection], bool] | None:
        pending = self._pending_observations(samples)
        if not pending:
            return None

        def observe(connection: Connection) -> bool:
            if scope is not None and not self.learning_source_allowed(scope):
                return False
            accepted: dict[int, LanguageSample] = {}
            for sample in pending:
                cursor = connection.execute(
                    "INSERT OR IGNORE INTO language_observations VALUES (?, ?, ?)",
                    (sample.source_key, sample.record_id, sample.speaker),
                )
                if cursor.rowcount:
                    accepted[sample.record_id] = sample
            if accepted:
                self._observe_existing(connection, accepted)
                supported = (
                    {
                        record_id: content
                        for record_id, content in presented_content.items()
                        if record_id in accepted and accepted[record_id].content.startswith(content)
                    }
                    if presented_content is not None
                    else None
                )
                for proposal in proposals:
                    self._save_proposal(connection, proposal, accepted, supported)
            return True

        return observe

    def _write_observation[Result](
        self, operation: str, change: Callable[[Connection], Result]
    ) -> Result:
        if self._write_queue is not None:
            return self._write_queue.submit(operation, WritePriority.BACKGROUND, change).result()
        with write_transaction(self._path, operation=operation) as connection:
            return change(connection)

    async def _async_write_observation[Result](
        self, operation: str, change: Callable[[Connection], Result]
    ) -> Result:
        if self._write_queue is None:
            return await asyncio.to_thread(self._write_observation, operation, change)
        receipt = self._write_queue.submit(operation, WritePriority.BACKGROUND, change)
        try:
            return await asyncio.wrap_future(receipt)
        except asyncio.CancelledError:
            receipt.cancel()
            raise

    def pending_extraction(
        self, kind: LanguageKind, samples: Sequence[LanguageSample]
    ) -> list[LanguageSample]:
        """取尚未被这条提取路消费的真实来源。"""
        unique: dict[str, LanguageSample] = {}
        for sample in samples:
            if _is_learnable(sample):
                unique.setdefault(sample.source_key, sample)
        with closing(open_connection(self._path)) as connection:
            return [
                sample
                for sample in unique.values()
                if (observed := self._observation(connection, sample)) is not None
                and observed[1] == sample.record_id
                and connection.execute(
                    "SELECT 1 FROM language_extractions WHERE kind = ? AND source_key = ?",
                    (kind, observed[0]),
                ).fetchone()
                is None
            ]

    def _pending_extractions(
        self,
        samples: Sequence[LanguageSample],
        presented: Mapping[int, str],
    ) -> list[tuple[int, str, str]]:
        """门闩外预查本条提取路可能需要的写入。

        返回（record_id、观察来源键、展示片段）；是否真的写入仍以门闩内
        INSERT OR IGNORE 的 rowcount 为准（D210 第三条）。
        """
        with closing(open_connection(self._path, read_only=True)) as connection:
            prepared: list[tuple[int, str, str]] = []
            for sample in samples:
                fragment = presented.get(sample.record_id, "")
                if (
                    not fragment
                    or not sample.content.startswith(fragment)
                    or not _is_learnable(sample)
                ):
                    continue
                observation = self._observation(connection, sample)
                if observation is None or observation[1] != sample.record_id:
                    continue
                prepared.append((sample.record_id, observation[0], fragment))
            return prepared

    def observe_extraction(
        self,
        kind: LanguageKind,
        scope: str,
        samples: Sequence[LanguageSample],
        presented: Mapping[int, str],
        proposals: Sequence[LanguageProposal],
        *,
        quality: Mapping[LanguageProposal, ExpressionQualityDecision] | None = None,
    ) -> list[JargonInference]:
        """独立消费成功的抽取，并返回本轮达到门槛的黑话候选。"""
        change = self._prepare_extractions(kind, scope, samples, presented, proposals, quality)
        if change is None:
            return []
        attempts, _ = self._write_observation("memory.language.observe_extractions", change)
        return attempts

    async def observe_learning_extraction(
        self,
        kind: LanguageKind,
        scope: str,
        samples: Sequence[LanguageSample],
        presented: Mapping[int, str],
        proposals: Sequence[LanguageProposal],
        *,
        quality: Mapping[LanguageProposal, ExpressionQualityDecision] | None = None,
    ) -> tuple[list[JargonInference], bool]:
        """后台保存抽取；等待期间被撤权时返回未处理。"""
        change = await asyncio.to_thread(
            self._prepare_extractions, kind, scope, samples, presented, proposals, quality
        )
        if change is None:
            return [], self.learning_source_allowed(scope)
        return await self._async_write_observation("memory.language.observe_extractions", change)

    def _prepare_extractions(
        self,
        kind: LanguageKind,
        scope: str,
        samples: Sequence[LanguageSample],
        presented: Mapping[int, str],
        proposals: Sequence[LanguageProposal],
        quality: Mapping[LanguageProposal, ExpressionQualityDecision] | None,
    ) -> Callable[[Connection], tuple[list[JargonInference], bool]] | None:
        if not self.learning_source_allowed(scope):
            return None
        pending = self._pending_extractions(samples, presented)
        if not pending:
            return None

        def observe(connection: Connection) -> tuple[list[JargonInference], bool]:
            if not self.learning_source_allowed(scope):
                return [], False
            accepted: dict[int, tuple[str, str]] = {}
            for record_id, source_key, fragment in pending:
                changed = connection.execute(
                    "INSERT OR IGNORE INTO language_extractions VALUES (?, ?)", (kind, source_key)
                )
                if changed.rowcount:
                    accepted[record_id] = (source_key, fragment)
            if kind == LanguageKind.EXPRESSION:
                self._save_expressions(connection, scope, accepted, proposals, quality)
                return [], True
            return self._save_jargons(connection, scope, accepted, proposals), True

        return observe

    @staticmethod
    def _save_expressions(
        connection: Connection,
        scope: str,
        accepted: Mapping[int, tuple[str, str]],
        proposals: Sequence[LanguageProposal],
        quality: Mapping[LanguageProposal, ExpressionQualityDecision] | None,
    ) -> None:
        candidates = expression_proposals(
            proposals, {record_id: fragment for record_id, (_, fragment) in accepted.items()}
        )
        for candidate in candidates:
            record_id = candidate.record_ids[0]
            source_key, fragment = accepted[record_id]
            if quality is None:
                save_online_term(
                    connection,
                    candidate.kind,
                    scope,
                    candidate.text,
                    candidate.detail,
                    ((source_key, fragment),),
                )
                continue
            decision = quality.get(candidate)
            if decision is None:
                continue
            save_quality_decision(
                connection, scope, source_key, record_id, candidate.text, candidate.detail, decision
            )
            if decision.status == ExpressionQualityStatus.PASSED:
                save_quality_term(connection, scope, candidate.text, candidate.detail, source_key)

    @staticmethod
    def _save_jargons(
        connection: Connection,
        scope: str,
        accepted: Mapping[int, tuple[str, str]],
        proposals: Sequence[LanguageProposal],
    ) -> list[JargonInference]:
        terms: dict[int, str] = {}
        for proposal in proposals:
            text, detail = proposal.text.strip(), proposal.detail.strip()
            if proposal.kind != LanguageKind.JARGON or not _online_text(text, MAX_TEXT):
                continue
            sources = [
                accepted[record_id]
                for record_id in dict.fromkeys(proposal.record_ids)
                if record_id in accepted and normalize(text) in normalize(accepted[record_id][1])
            ]
            if sources:
                term = save_online_term(connection, proposal.kind, scope, text, detail, sources)
                if term is not None:
                    terms[term] = text
        return ready_inferences(connection, terms)

    def record_jargon_inference(
        self, attempt: JargonInference, outcome: str, meaning: str = ""
    ) -> None:
        """追加本档的有效判定；未能推断不改变此前生效的释义。"""
        if outcome == "accepted" and (
            not _online_text(meaning, MAX_DETAIL) or normalize(attempt.text) == normalize(meaning)
        ):
            outcome, meaning = "insufficient", ""
        with write_transaction(
            self._path, operation="memory.language.jargon_inference"
        ) as connection:
            row = connection.execute(
                "SELECT scope FROM language_online_terms WHERE id = ?", (attempt.term_id,)
            ).fetchone()
            if row is None or not self.learning_source_allowed(row["scope"]):
                return
            connection.execute(
                "INSERT OR IGNORE INTO language_jargon_decisions VALUES (?, ?, ?, ?)",
                (attempt.term_id, attempt.evidence_count, outcome, meaning),
            )

    def expression_quality_page(
        self,
        scopes: Sequence[str],
        offset: int,
        limit: int,
        *,
        status: ExpressionQualityStatus | None = None,
        start: date | None = None,
        end: date | None = None,
    ) -> tuple[list[ExpressionQualityRecord], int]:
        """在同一个读事务中查询已获准来源的质检记录和计数。"""
        with closing(open_connection(self._path)) as connection:
            connection.execute("BEGIN")
            return browse_quality_records(
                connection, scopes, offset, limit, status=status, start=start, end=end
            )

    def maintain_expression_quality(
        self,
        identifier: int,
        action: ExpressionQualityAction,
        source_check: QualitySourceCheck,
        now: datetime,
        *,
        version: str | None = None,
    ) -> ExpressionRescuePreview | str | None:
        """无版本只预览，确认时以当前授权及目标版本复核后原子追加。"""
        if version is None:
            transaction = closing(open_connection(self._path))
        else:
            transaction = write_transaction(
                self._path, operation="memory.language.expression_quality"
            )
        with transaction as connection, connection if version is None else nullcontext():
            if version is None:
                connection.execute("BEGIN")
            target = quality_rescue_target(connection, identifier, action, source_check)
            if target is None:
                return None
            row, actions, preview = target
            if version is None:
                return preview
            if version != preview.version:
                return None
            return apply_quality_action(connection, row, actions, action, now)

    @staticmethod
    def _observe_existing(connection: Connection, samples: dict[int, LanguageSample]) -> None:
        """表达原样再次出现时补证据，保留原有的情景和例句。"""
        entries = connection.execute(
            "SELECT id, text_key FROM language_entries WHERE kind = ?", (LanguageKind.EXPRESSION,)
        ).fetchall()
        imported = [
            (row["instance"], row["source_key"], normalize(row["text"]))
            for row in connection.execute(
                """SELECT instance, source_key, text FROM language_import_rows
                   WHERE table_name = ? AND status = 'received'""",
                (EXPRESSION_TABLE,),
            )
        ]
        for sample in samples.values():
            content = normalize(sample.content)
            connection.executemany(
                "INSERT OR IGNORE INTO language_evidence VALUES (?, ?)",
                [
                    (entry["id"], sample.source_key)
                    for entry in entries
                    if entry["text_key"] in content
                ],
            )
            connection.executemany(
                "INSERT OR IGNORE INTO language_import_observations VALUES (?, ?, ?, ?)",
                [
                    (instance, EXPRESSION_TABLE, key, sample.source_key)
                    for instance, key, text in imported
                    if text in content
                ],
            )

    @staticmethod
    def _save_proposal(
        connection: Connection,
        proposal: LanguageProposal,
        samples: dict[int, LanguageSample],
        presented_content: Mapping[int, str] | None,
    ) -> None:
        supporting = _supporting_samples(proposal, samples, presented_content)
        if not supporting:
            return
        keys = (proposal.kind, normalize(proposal.text), normalize(proposal.detail))
        connection.execute(
            """INSERT OR IGNORE INTO language_entries
               (kind, text_key, detail_key, text, detail, example) VALUES (?, ?, ?, ?, ?, ?)""",
            (*keys, proposal.text.strip(), proposal.detail.strip(), supporting[0].content),
        )
        entry_id = connection.execute(
            "SELECT id FROM language_entries WHERE (kind, text_key, detail_key) = (?, ?, ?)", keys
        ).fetchone()["id"]
        identify_workbench_ids(connection, proposal.kind, (_local_key("observed", entry_id),))
        connection.executemany(
            "INSERT OR IGNORE INTO language_evidence VALUES (?, ?)",
            [(entry_id, sample.source_key) for sample in supporting],
        )

    def add_entry(
        self,
        kind: LanguageKind,
        content: LanguageContent,
        *,
        origin_scope: str | None = None,
        recorded_at: datetime | None = None,
        allowed: Callable[[], bool] | None = None,
    ) -> str:
        """新增一条维护者指定的语言参考，返回稳定标识。"""
        content = content.validated(allow_empty_detail=kind == LanguageKind.JARGON)
        with write_transaction(self._path, operation="memory.language.add_entry") as connection:
            if allowed is not None and not allowed():
                raise ValueError("创建来源已撤权，请刷新后重试。")
            text_key, detail_key = normalize(content.text), normalize(content.detail)
            if (
                connection.execute(
                    """SELECT 1 FROM language_entries
                   WHERE kind = ? AND text_key = ? AND detail_key = ? LIMIT 1""",
                    (kind, text_key, detail_key),
                ).fetchone()
                is not None
            ):
                raise ValueError("这条表达/黑话已经存在。")
            if any(
                normalize(row["text"]) == text_key and normalize(row["detail"]) == detail_key
                for row in connection.execute(
                    "SELECT text, detail FROM language_manual WHERE kind = ?", (kind,)
                )
            ):
                raise ValueError("这条表达/黑话已经存在。")
            row = connection.execute(
                "INSERT INTO language_manual (kind, text, detail, example) VALUES (?, ?, ?, ?) "
                "RETURNING id",
                (kind, content.text, content.detail, content.example),
            ).fetchone()
            key = _local_key("manual", row["id"])
            identify_workbench_ids(connection, kind, (key,))
            if recorded_at is not None:
                connection.execute(
                    "INSERT INTO learning_workbench_metadata VALUES (?, ?, ?, ?)",
                    (kind, key, origin_scope, recorded_at.timestamp()),
                )
            return key

    def record_usage(self, kind: LanguageKind, keys: Sequence[str], now: datetime) -> None:
        """记录本次真正选入回复参考的现存学习条目。"""
        if not keys:
            return
        entry_keys: dict[int, str] = {}
        for key in keys:
            try:
                identity = json.loads(key)
            except (TypeError, json.JSONDecodeError):
                continue
            if (
                not isinstance(identity, list)
                or len(identity) != 2
                or identity[0] != "observed"
                or not isinstance(identity[1], int)
                or isinstance(identity[1], bool)
                or identity[1] < 1
            ):
                continue
            entry_id = identity[1]
            if key == _local_key("observed", entry_id):
                entry_keys[entry_id] = key
        if not entry_keys:
            return

        values = ", ".join("(?, ?)" for _ in entry_keys)
        parameters: list[object] = [
            value for entry_id, key in entry_keys.items() for value in (entry_id, key)
        ]
        timestamp = now.isoformat()
        parameters.extend((timestamp, timestamp, kind))
        with write_transaction(self._path, operation="memory.language.record_usage") as connection:
            connection.execute(
                f"""WITH requested(entry_id, entry_key) AS (VALUES {values})
                    INSERT INTO language_usage
                        (entry_key, first_used_at, last_used_at, use_count)
                    SELECT requested.entry_key, ?, ?, 1
                    FROM requested
                    JOIN language_entries AS entry ON entry.id = requested.entry_id
                    WHERE entry.kind = ?
                    ON CONFLICT(entry_key) DO UPDATE SET
                        use_count = language_usage.use_count + 1,
                        last_used_at = excluded.last_used_at""",
                parameters,
            )

    @property
    def database_path(self) -> Path:
        """供同库策展报告使用。"""
        return self._path

    def curate_expression(self, source: LanguageEntry, keep: LanguageEntry | None) -> bool:
        """复核原条目后合并证据并停止重复表达，原件继续保留。"""
        with write_transaction(self._path, operation="memory.language.curate_expression") as conn:
            entries = {entry.entry_key: entry for entry in self.expression_pool(conn)}
            if entries.get(source.entry_key) != source or (
                keep is not None and entries.get(keep.entry_key) != keep
            ):
                return False
            key = json.loads(source.entry_key)
            if (
                key[0] != "observed"
                or source.original is not None
                or source.review_status not in (None, "pending")
            ):
                return False
            protected = conn.execute(
                "SELECT 1 FROM language_expression_reviews WHERE entry_key=? "
                "UNION SELECT 1 FROM language_usage WHERE entry_key=? "
                "AND julianday(restored_at) > julianday(?)",
                (
                    source.entry_key,
                    source.entry_key,
                    (self._clock.now() - timedelta(days=1)).isoformat(),
                ),
            ).fetchone()
            if protected:
                return False
            if keep is not None:
                keep_key = json.loads(keep.entry_key)
                if keep_key[0] != "observed":
                    return False
                conn.execute(
                    "INSERT OR IGNORE INTO language_evidence(entry_id, source_key) "
                    "SELECT ?, source_key FROM language_evidence WHERE entry_id=?",
                    (keep_key[1], key[1]),
                )
            conn.execute(
                "INSERT INTO language_edits(entry_key, is_enabled) VALUES (?, 0) "
                "ON CONFLICT(entry_key) DO UPDATE SET is_enabled=0",
                (source.entry_key,),
            )
        return True

    def deduplicate(self, kind: LanguageKind, limit: int | None = None) -> int:
        """合并本地重复语言条目并停用非保留项，不删除任何原件。"""
        if limit is not None and limit <= 0:
            return 0
        with write_transaction(self._path, operation="memory.language.deduplicate") as connection:
            removed = {
                row["entry_key"]
                for row in connection.execute("SELECT entry_key FROM language_removed")
            }
            review_table = (
                "language_expression_reviews"
                if kind == LanguageKind.EXPRESSION
                else "language_jargon_reviews"
            )
            protected = {
                row["entry_key"]
                for row in connection.execute(f"SELECT DISTINCT entry_key FROM {review_table}")
            }
            protected.update(
                row["entry_key"]
                for row in connection.execute(
                    "SELECT entry_key FROM language_usage "
                    "WHERE julianday(restored_at) > julianday(?)",
                    ((self._clock.now() - timedelta(days=1)).isoformat(),),
                )
            )
            candidates: list[_DeduplicateCandidate] = []
            for row in connection.execute(
                """SELECT entry.id, coalesce(edit.text, entry.text) AS text,
                          coalesce(edit.detail, entry.detail) AS detail, edit.is_enabled,
                          (SELECT count(*) FROM language_evidence WHERE entry_id = entry.id)
                              AS evidence_count
                   FROM language_entries AS entry LEFT JOIN language_edits AS edit
                       ON edit.entry_key = json_array('observed', entry.id)
                   WHERE entry.kind = ? ORDER BY entry.id""",
                (kind,),
            ):
                entry_key = _local_key("observed", row["id"])
                candidates.append(
                    _DeduplicateCandidate(
                        (normalize(row["text"]), normalize(row["detail"])),
                        entry_key,
                        row["id"],
                        False,
                        row["evidence_count"],
                        row["is_enabled"] != 0,
                        entry_key in removed,
                        entry_key in protected,
                    )
                )
            for row in connection.execute(
                """SELECT manual.id, coalesce(edit.text, manual.text) AS text,
                          coalesce(edit.detail, manual.detail) AS detail, edit.is_enabled
                   FROM language_manual AS manual LEFT JOIN language_edits AS edit
                       ON edit.entry_key = json_array('manual', manual.id)
                   WHERE manual.kind = ? ORDER BY manual.id""",
                (kind,),
            ):
                entry_key = _local_key("manual", row["id"])
                candidates.append(
                    _DeduplicateCandidate(
                        (normalize(row["text"]), normalize(row["detail"])),
                        entry_key,
                        None,
                        True,
                        0,
                        row["is_enabled"] != 0,
                        entry_key in removed,
                        entry_key in protected,
                    )
                )

            groups: dict[tuple[str, str], list[_DeduplicateCandidate]] = {}
            for candidate in candidates:
                groups.setdefault(candidate.group, []).append(candidate)
            disabled = 0
            for group in groups.values():
                if limit is not None and disabled >= limit:
                    break
                eligible = [
                    candidate
                    for candidate in group
                    if candidate.enabled and not candidate.removed and not candidate.protected
                ]
                if len(eligible) < 2:
                    continue
                winner = min(
                    eligible,
                    key=lambda candidate: (
                        not candidate.manual,
                        0 if candidate.manual else -candidate.evidence_count,
                        candidate.entry_id if candidate.entry_id is not None else 0,
                    ),
                )
                losers = [candidate for candidate in eligible if candidate != winner]
                if limit is not None:
                    losers = losers[: limit - disabled]
                if winner.entry_id is not None and not winner.manual:
                    for candidate in losers:
                        source_id = candidate.entry_id
                        if (
                            source_id is not None
                            and source_id != winner.entry_id
                            and not candidate.removed
                            and not candidate.protected
                        ):
                            connection.execute(
                                """INSERT OR IGNORE INTO language_evidence
                                   (entry_id, source_key)
                                   SELECT ?, source_key FROM language_evidence
                                   WHERE entry_id = ?""",
                                (winner.entry_id, source_id),
                            )
                for candidate in losers:
                    connection.execute(
                        """INSERT INTO language_edits
                           (entry_key, text, detail, example, is_enabled)
                           VALUES (?, NULL, NULL, NULL, 0)
                           ON CONFLICT(entry_key) DO UPDATE SET is_enabled = 0""",
                        (candidate.entry_key,),
                    )
                    disabled += 1
            return disabled

    def disable_unused(self, kind: LanguageKind, limit: int, now: datetime) -> int:
        """停用尚无释义、从未被召回且未受人工关注的学习条目。"""
        if limit <= 0:
            return 0
        review_table = (
            "language_expression_reviews"
            if kind == LanguageKind.EXPRESSION
            else "language_jargon_reviews"
        )
        restored_before = (now - timedelta(days=1)).isoformat()
        with write_transaction(
            self._path, operation="memory.language.disable_unused"
        ) as connection:
            rows = connection.execute(
                f"""SELECT entry.id
                    FROM language_entries AS entry
                    LEFT JOIN language_edits AS edit
                        ON edit.entry_key = json_array('observed', entry.id)
                    LEFT JOIN language_usage AS usage
                        ON usage.entry_key = json_array('observed', entry.id)
                    WHERE entry.kind = ?
                      AND coalesce(edit.is_enabled, 1) = 1
                      AND trim(coalesce(edit.detail, entry.detail)) = ''
                      AND NOT EXISTS (
                          SELECT 1 FROM language_removed AS removed
                          WHERE removed.entry_key = json_array('observed', entry.id)
                      )
                      AND coalesce(usage.use_count, 0) = 0
                      AND (usage.restored_at IS NULL OR usage.restored_at < ?)
                      AND NOT EXISTS (
                          SELECT 1 FROM {review_table} AS review
                          WHERE review.entry_key = json_array('observed', entry.id)
                      )
                    ORDER BY entry.id LIMIT ?""",
                (kind, restored_before, limit),
            ).fetchall()
            keys = [_local_key("observed", row["id"]) for row in rows]
            connection.executemany(
                """INSERT INTO language_edits
                   (entry_key, text, detail, example, is_enabled)
                   VALUES (?, NULL, NULL, NULL, 0)
                   ON CONFLICT(entry_key) DO UPDATE SET is_enabled = 0""",
                ((key,) for key in keys),
            )
            return len(keys)

    def workbench_metadata(self, kind: LanguageKind) -> dict[str, dict[str, object]]:
        """读取工作台实际记载的来源及时间，存量缺失值保持缺失。"""
        with closing(open_connection(self._path)) as connection:
            return {
                row["entry_key"]: dict(row)
                for row in connection.execute(
                    "SELECT * FROM learning_workbench_metadata WHERE kind = ?", (kind,)
                )
            }

    def workbench_exports(
        self, kind: LanguageKind, keys: Sequence[str], allowed: Callable[[], bool]
    ) -> list[dict[str, Any]]:
        """校验全组目标和授权后，导出本项目的 JSON 记录。"""
        with closing(open_connection(self._path)) as connection:
            connection.execute("BEGIN")
            if not allowed():
                raise PermissionError("来源已撤权。")
            entries = {
                entry.entry_key: entry
                for entry in self._catalog_entries(connection, kind, include_disabled=True)
            }
            if not set(keys) <= entries.keys():
                raise LookupError("所选内容已经变更。")
            result: list[dict[str, Any]] = []
            for key in dict.fromkeys(keys):
                entry = entries[key]
                if entry.is_removed:
                    raise LookupError("已移除条目不能导出。")
                if kind == LanguageKind.EXPRESSION:
                    result.append(
                        {
                            "situation": entry.detail,
                            "style": entry.text,
                            "content_list": json.dumps([entry.example] if entry.example else []),
                            "count": entry.count,
                            "last_active_time": None,
                            "create_time": None,
                            "checked": False,
                            "modified_by": None,
                        }
                    )
                else:
                    result.append(
                        {
                            "content": entry.text,
                            "meaning": entry.detail,
                            "count": entry.count,
                            "is_jargon": entry.jargon_status == JargonStatus.CONFIRMED,
                            "is_complete": bool(entry.detail),
                            "is_global": False,
                            "created_by": "MANUAL",
                        }
                    )
            return result

    def save_package(self, kind: LanguageKind, rows: Sequence[LanguagePackageRow]) -> int:
        """一次追加整包原件，不覆盖任何现有条目。"""
        with write_transaction(self._path, operation="memory.language.save_package") as connection:
            added = connection.executemany(
                """INSERT INTO language_package_rows VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(digest) DO NOTHING""",
                (
                    (
                        row.digest,
                        kind,
                        row.content.text,
                        row.content.detail,
                        row.content.example,
                        row.count,
                        row.source_chat_name,
                        row.original,
                    )
                    for row in rows
                ),
            ).rowcount
            identify_workbench_ids(connection, kind, (f"package:{row.digest}" for row in rows))
            return added

    def package_recall_count(self, kind: LanguageKind, rows: Sequence[LanguagePackageRow]) -> int:
        """统计包中不同条目的复用资格，不修改原件；已有条目以当前状态为准。"""
        keys = {f"package:{row.digest}": row for row in rows}
        existing = {
            entry.entry_key: (
                entry.can_reference_jargon()
                if kind == LanguageKind.JARGON
                else entry.can_reference_expression()
            )
            for entry in self.entries(kind, include_disabled=True)
            if entry.entry_key in keys
        }
        return sum(
            existing[key] if key in existing else _approved_new_package(kind, row)
            for key, row in keys.items()
        )

    def import_workbench_entries(
        self,
        kind: LanguageKind,
        rows: Sequence[LanguagePackageRow],
        scopes: tuple[str, ...],
        recorded_at: datetime,
        allowed: Callable[[], bool],
        *,
        overwrite: bool = False,
        groups: Sequence[tuple[Sequence[LanguagePackageRow], tuple[str, ...]]] | None = None,
    ) -> int | None:
        """按明确选择原子导入；覆盖只写现有条目的内容层。"""
        with write_transaction(
            self._path, operation="memory.language.import_entries"
        ) as connection:
            if not allowed():
                return None
            return sum(
                self._apply_workbench_group(
                    connection, kind, items, targets, recorded_at, overwrite
                )
                for items, targets in (((rows, scopes),) if groups is None else groups)
            )

    def _apply_workbench_group(
        self,
        connection: Connection,
        kind: LanguageKind,
        rows: Sequence[LanguagePackageRow],
        scopes: tuple[str, ...],
        recorded_at: datetime,
        overwrite: bool,
    ) -> int:
        if rows:
            manual_keys = {
                _local_key("manual", row[0])
                for row in connection.execute(
                    "SELECT id FROM language_manual WHERE kind = ?", (kind,)
                )
            }
            existing = {
                (normalize(entry.text), normalize(entry.detail)): entry
                for entry in self._catalog_entries(connection, kind, include_disabled=True)
                if (
                    not scopes
                    and entry.package_source is None
                    and entry.learning_source is None
                    and entry.restricted_scope is None
                )
                or (
                    scopes
                    and set(scopes) == set(entry.scope_keys)
                    and entry.learning_source is None
                )
                or (entry.entry_key in manual_keys and scopes == (entry.learning_source,))
            }
            added = 0
            seen = set()
            for row in rows:
                content = row.content.validated(allow_empty_detail=kind == LanguageKind.JARGON)
                pair = (normalize(content.text), normalize(content.detail))
                if pair in seen:
                    continue
                seen.add(pair)
                if (entry := existing.get(pair)) is not None:
                    if overwrite and not entry.is_removed:
                        connection.execute(
                            """INSERT INTO language_edits VALUES (?, ?, ?, ?, NULL)
                               ON CONFLICT(entry_key) DO UPDATE SET text = excluded.text,
                               detail = excluded.detail, example = excluded.example""",
                            (entry.entry_key, content.text, content.detail, content.example),
                        )
                        identify_workbench_ids(connection, kind, (entry.entry_key,))
                        added += 1
                    continue
                identifier = (
                    connection.execute(
                        "INSERT INTO language_manual (kind, text, detail, example) "
                        "VALUES (?, ?, ?, ?) RETURNING id",
                        (kind, content.text, content.detail, content.example),
                    ).fetchone()[0]
                    if not scopes
                    else None
                )
                if scopes:
                    digest = sha256(json.dumps((row.digest, sorted(scopes))).encode()).hexdigest()
                    connection.execute(
                        "INSERT INTO language_package_rows VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            digest,
                            kind,
                            content.text,
                            content.detail,
                            content.example,
                            row.count,
                            row.source_chat_name,
                            row.original,
                        ),
                    )
                    connection.executemany(
                        "INSERT INTO language_package_scopes VALUES (?, ?)",
                        ((digest, scope) for scope in scopes),
                    )
                    key = f"package:{digest}"
                else:
                    assert identifier is not None
                    key = _local_key("manual", identifier)
                    connection.execute(
                        "INSERT INTO learning_workbench_metadata VALUES (?, ?, NULL, ?)",
                        (kind, key, recorded_at.timestamp()),
                    )
                identify_workbench_ids(connection, kind, (key,))
                added += 1
            return added
        return 0

    def package_originals(self, kind: LanguageKind) -> dict[str, tuple[str, str]]:
        """供导出查找待映射条目的原始作用域标签和资源包字段。"""
        with closing(open_connection(self._path)) as connection:
            rows = connection.execute(
                "SELECT digest, source_chat_name, original FROM language_package_rows "
                "WHERE kind = ?",
                (kind,),
            )
            return {
                f"package:{row['digest']}": (row["source_chat_name"], row["original"])
                for row in rows
            }

    def package_scope(
        self,
        kind: LanguageKind,
        entry_key: str,
        conversation_keys: Sequence[str],
        *,
        confirm: bool,
    ) -> tuple[str, ...] | None:
        """返回原来的会话标记；确认只改维护元数据，不启停语料。"""
        prefix = "package:"
        if not entry_key.startswith(prefix):
            return None
        digest = entry_key.removeprefix(prefix)
        transaction = (
            write_transaction(self._path, operation="memory.language.package_scope")
            if confirm
            else closing(open_connection(self._path))
        )
        with transaction as connection, nullcontext() if confirm else connection:
            if not confirm:
                connection.execute("BEGIN")
            if (
                connection.execute(
                    "SELECT 1 FROM language_package_rows WHERE kind = ? AND digest = ?",
                    (kind, digest),
                ).fetchone()
                is None
            ):
                return None
            previous = tuple(
                row["conversation_key"]
                for row in connection.execute(
                    "SELECT conversation_key FROM language_package_scopes "
                    "WHERE digest = ? ORDER BY conversation_key",
                    (digest,),
                )
            )
            if confirm:
                connection.execute(
                    "DELETE FROM language_package_scopes WHERE digest = ?", (digest,)
                )
                connection.executemany(
                    "INSERT INTO language_package_scopes VALUES (?, ?)",
                    ((digest, key) for key in sorted(set(conversation_keys))),
                )
        return previous

    def set_removed(
        self,
        kind: LanguageKind,
        keys: Sequence[str],
        removed: bool,
        *,
        allowed: Callable[[], bool] | None = None,
    ) -> bool:
        """标记整批条目移除或恢复，不触碰原件及原有召回设置。"""
        with write_transaction(self._path, operation="memory.language.set_removed") as connection:
            if allowed is not None and not allowed():
                return False
            if not set(keys) <= {entry.entry_key for entry in self._read_entries(connection, kind)}:
                return False
            statement = (
                "INSERT OR IGNORE INTO language_removed VALUES (?)"
                if removed
                else "DELETE FROM language_removed WHERE entry_key = ?"
            )
            connection.executemany(statement, ((key,) for key in keys))
        return True

    def classify_jargons(
        self,
        keys: Sequence[str],
        status: JargonStatus,
        now: datetime,
        *,
        allowed: Callable[[], bool] = lambda: True,
    ) -> int | None:
        """锁定后复验整批条目，只记载真正变化的定性。"""
        with write_transaction(
            self._path, operation="memory.language.classify_jargons"
        ) as connection:
            entries = {
                entry.entry_key: entry
                for entry in self._catalog_entries(
                    connection, LanguageKind.JARGON, include_disabled=True
                )
                if not entry.is_removed
            }
            if not set(keys) <= entries.keys() or not allowed():
                return None
            return connection.executemany(
                """INSERT INTO language_jargon_reviews (entry_key, status, recorded_at)
                   VALUES (?, ?, ?)""",
                (
                    (key, status, now.isoformat())
                    for key in dict.fromkeys(keys)
                    if entries[key].jargon_status != status
                ),
            ).rowcount

    def review_expressions(
        self,
        keys: Sequence[str],
        status: ExpressionReviewStatus,
        reason: str,
        recorded_at: datetime,
    ) -> int:
        """为整批表达追加人工审核；任何目标不存在时不写入。"""
        reason = reason.strip()
        if status == ExpressionReviewStatus.REJECTED and not reason:
            raise ValueError("请填写拒绝理由。")
        if len(reason) > MAX_REVIEW_REASON:
            raise ValueError(f"审核理由最多 {MAX_REVIEW_REASON} 字。")
        targets = set(keys)
        with write_transaction(
            self._path, operation="memory.language.review_expressions"
        ) as connection:
            entries = self._read_entries(connection, LanguageKind.EXPRESSION)
            if not targets <= {entry.entry_key for entry in entries}:
                return 0
            timestamp = recorded_at.isoformat()
            connection.executemany(
                """INSERT INTO language_expression_reviews (entry_key, status, reason, recorded_at)
                   VALUES (?, ?, ?, ?)""",
                ((key, status, reason, timestamp) for key in targets),
            )
        return len(targets)

    def expression_reviews(self, entry_key: str) -> list[ExpressionReview]:
        """从新到旧读取单条表达的人工审核历史。"""
        with closing(open_connection(self._path)) as connection:
            rows = connection.execute(
                """SELECT status, reason, recorded_at FROM language_expression_reviews
                   WHERE entry_key = ? ORDER BY id DESC""",
                (entry_key,),
            )
            return [
                ExpressionReview(
                    ExpressionReviewStatus(row["status"]), row["reason"], row["recorded_at"]
                )
                for row in rows
            ]

    def update_entry(
        self,
        kind: LanguageKind,
        entry_key: str,
        content: LanguageContent | None,
        is_enabled: bool | None,
    ) -> bool:
        """保存指定条目的内容或启停覆盖，返回条目是否存在。"""
        if content is not None:
            content = content.validated(allow_empty_detail=kind == LanguageKind.JARGON)
        with write_transaction(self._path, operation="memory.language.update_entry") as connection:
            entry = next(
                (
                    entry
                    for entry in self._catalog_entries(connection, kind, include_disabled=True)
                    if entry.entry_key == entry_key
                ),
                None,
            )
            if entry is None:
                return False
            if entry.pending_scope and is_enabled:
                raise ValueError("包记录未达到复用条件，不能参与召回。")
            connection.execute(
                """INSERT INTO language_edits (entry_key, text, detail, example, is_enabled)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(entry_key) DO UPDATE SET
                       text = coalesce(excluded.text, text),
                       detail = coalesce(excluded.detail, detail),
                       example = coalesce(excluded.example, example),
                       is_enabled = coalesce(excluded.is_enabled, is_enabled)""",
                (
                    entry_key,
                    content.text if content else None,
                    content.detail if content else None,
                    content.example if content else None,
                    is_enabled,
                ),
            )
            if is_enabled and not entry.is_enabled:
                timestamp = self._clock.now().isoformat()
                connection.execute(
                    """INSERT INTO language_usage
                       (entry_key, first_used_at, last_used_at, use_count, restored_at)
                       VALUES (?, ?, ?, 0, ?)
                       ON CONFLICT(entry_key) DO UPDATE SET restored_at = excluded.restored_at""",
                    (entry_key, timestamp, timestamp, timestamp),
                )
        return True

    def entries(self, kind: LanguageKind, *, include_disabled: bool = False) -> list[LanguageEntry]:
        """返回可用语言和关联证据，管理页可以同时浏览停用条目。"""
        with closing(open_connection(self._path)) as connection:
            connection.execute("BEGIN")
            return self._catalog_entries(connection, kind, include_disabled=include_disabled)

    def _catalog_entries(
        self, connection: Connection, kind: LanguageKind, *, include_disabled: bool = False
    ) -> list[LanguageEntry]:
        entries = self._read_entries(connection, kind)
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
        entries = self._exclude_withdrawn_evidence(connection, kind, entries)
        if kind == LanguageKind.JARGON:
            return [entry for entry in entries if entry.can_reference_jargon()]
        return [entry for entry in entries if entry.is_enabled]

    def _exclude_withdrawn_evidence(
        self, connection: Connection, kind: LanguageKind, entries: Sequence[LanguageEntry]
    ) -> list[LanguageEntry]:
        check = self.learning_evidence_current
        if check is None:
            return list(entries)
        withdrawn: set[str] = set()
        verified: dict[tuple[str, int], bool] = {}
        for row in connection.execute(
            """SELECT term.id, term.scope, observation.record_id
                   FROM language_online_terms AS term
                   JOIN language_online_evidence AS evidence ON evidence.term_id = term.id
                   JOIN language_observations AS observation USING (source_key)
                   WHERE term.kind = ?""",
            (kind,),
        ):
            entry_key = f"online:{row['id']}"
            if entry_key in withdrawn:
                continue
            source = (row["scope"], row["record_id"])
            if source not in verified:
                verified[source] = check(*source, connection)
            if not verified[source]:
                withdrawn.add(entry_key)
        return [entry for entry in entries if entry.entry_key not in withdrawn]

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

    @staticmethod
    def _read_entries(connection: Connection, kind: LanguageKind) -> list[LanguageEntry]:
        minimum = MIN_JARGON_EVIDENCE if kind == LanguageKind.JARGON else 1
        rows = connection.execute(
            """SELECT entry.id, entry.text, entry.detail, entry.example,
                      observation.record_id, observation.speaker
               FROM language_entries AS entry
               JOIN language_evidence AS evidence ON evidence.entry_id = entry.id
               JOIN language_observations AS observation USING (source_key)
               WHERE entry.kind = ?
               ORDER BY entry.id, observation.record_id""",
            (kind,),
        )
        entries: list[LanguageEntry] = []
        for entry_id, group in groupby(rows, key=lambda row: row["id"]):
            evidence = list(group)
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
        entries.extend(online_entries(connection, kind))
        entries.extend(imported_entries(connection, source_table))
        entries.extend(LanguageStore._package_entries(connection, kind))
        entries.extend(
            LanguageEntry(
                row["text"],
                row["detail"],
                row["example"],
                0,
                (),
                frozenset(),
                entry_key=_local_key("manual", row["id"]),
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
            """SELECT package.*, scope.conversation_key, corpus.digest IS NOT NULL AS active,
                      CASE WHEN json_valid(package.original) THEN
                          json_type(package.original, '$.checked') = 'true' END AS checked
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
                        _packaged_jargon_status(row["original"])
                        if kind == LanguageKind.JARGON
                        else None
                    ),
                )
            )
        return entries

    def jargon_reference(
        self,
        texts: Sequence[str],
        *,
        conversation_key: str | None = None,
        selected_keys: list[str] | None = None,
    ) -> str:
        """生成规划与回复的黑话参考，按统一库的高频词加权。"""
        with closing(open_connection(self._path)) as connection:
            frequencies = imported_frequencies(connection)
            rows = connection.execute(
                """SELECT term, rank, occurrence_count FROM (
                       SELECT term, row_number() OVER (
                           ORDER BY occurrence_count DESC, term_key
                       ) AS rank,
                              occurrence_count
                       FROM (
                           SELECT min(term) AS term, term_key,
                                  sum(occurrence_count) AS occurrence_count
                           FROM language_frequency_terms GROUP BY term_key
                       ) WHERE occurrence_count >= ?
                       )""",
                (_MIN_TERM_COUNT,),
            )
            for row in rows:
                key = normalize(row["term"])
                previous = frequencies.get(key)
                current = TermFrequency(row["rank"], row["occurrence_count"])
                if previous is None or current.count > previous.count:
                    frequencies[key] = current
        entries = self.entries(LanguageKind.JARGON)
        matches = match_jargons(texts, entries, frequencies)
        reference = format_language(matches, jargon=True)
        if reference and selected_keys is not None:
            selected_keys.extend(entry.entry_key for entry in matches)
        return reference

    def expression_reference(
        self,
        topic: str,
        intent: str,
        avoid: tuple[str, ...],
        speaker: str,
        *,
        conversation_key: str | None = None,
        selected_keys: list[str] | None = None,
    ) -> str:
        """生成 Replyer 的情景表达参考。"""
        entries = self.expression_candidates(conversation_key)
        matches = select_expressions(entries, topic, intent, avoid, None)
        reference = format_language(matches, jargon=False)
        if reference and selected_keys is not None:
            selected_keys.extend(entry.entry_key for entry in matches)
        return reference

    def expression_candidates(self, conversation_key: str | None) -> list[LanguageEntry]:
        """返回全局表达候选；兼容旧调用传入的会话参数。"""
        return self.expression_pool()

    def expression_pool(self, connection: Connection | None = None) -> list[LanguageEntry]:
        """读取可复用表达；可在调用方的同库读事务中取值。"""
        return (
            self.entries(LanguageKind.EXPRESSION)
            if connection is None
            else self._catalog_entries(connection, LanguageKind.EXPRESSION)
        )


def _packaged_jargon_status(original: str) -> JargonStatus:
    fields = json.loads(original)
    if fields.get("aureus_jargon_status") == JargonStatus.CANDIDATE:
        return JargonStatus.CANDIDATE
    return JargonStatus.CONFIRMED if fields.get("is_jargon", True) else JargonStatus.NON_JARGON


def _approved_new_package(kind: LanguageKind, package: LanguagePackageRow) -> bool:
    fields = json.loads(package.original)
    if kind == LanguageKind.EXPRESSION:
        return fields.get("checked") is True
    return (
        bool(package.content.detail.strip())
        and fields.get("is_jargon") is True
        and fields.get("aureus_jargon_status") != JargonStatus.CANDIDATE
    )
