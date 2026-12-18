"""习得语言的在线观察、候选提议与召回策略（D89）。"""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import closing, nullcontext
from datetime import date, datetime
from functools import cache
from pathlib import Path
from sqlite3 import Connection

from aureus.common.sqlite import open_connection, write_transaction
from aureus.common.write_queue import WritePriority
from aureus.memory.expression_quality import (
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
from aureus.memory.expression_workbench import current_expressions
from aureus.memory.jargon_workbench import jargon_candidates, selected_jargon_current
from aureus.memory.language_import import (
    EXPRESSION_TABLE,
    ImportedLanguageRow,
    imported_frequencies,
    publish_rows,
)
from aureus.memory.language_matching import ExpressionReviewStatus as ExpressionReviewStatus
from aureus.memory.language_matching import (
    LanguageEntry,
    TermFrequency,
    format_language,
    is_reference,
    match_jargons,
    normalize,
    select_expressions,
)
from aureus.memory.language_online import (
    JargonInference,
    ready_inferences,
    save_jargon_group,
    save_online_term,
)
from aureus.memory.language_store import (
    _EXCLUDED_MARKERS,
    _FREQUENCY_LIMIT,
    _FREQUENCY_TOKEN,
    _LANGUAGE_PUBLISH_BUSY_TIMEOUT_SECONDS,
    _LANGUAGE_SCHEMA,
    _MEDIA_MARKERS,
    _MIN_TERM_COUNT,
    LanguageKind,
    LanguageProposal,
    LanguageSample,
    _local_key,
)
from aureus.memory.language_store import (
    BATCH_SIZE as BATCH_SIZE,
)
from aureus.memory.language_store import (
    MAX_DETAIL as MAX_DETAIL,
)
from aureus.memory.language_store import (
    MAX_EXAMPLE as MAX_EXAMPLE,
)
from aureus.memory.language_store import (
    MAX_REVIEW_REASON as MAX_REVIEW_REASON,
)
from aureus.memory.language_store import (
    MAX_TEXT as MAX_TEXT,
)
from aureus.memory.language_store import (
    ExpressionReview as ExpressionReview,
)
from aureus.memory.language_store import (
    LanguageContent as LanguageContent,
)
from aureus.memory.language_store import (
    LanguagePackageRow as LanguagePackageRow,
)
from aureus.memory.language_store import (
    LanguageTargetError as LanguageTargetError,
)
from aureus.memory.language_workbench_store import LanguageWorkbenchStore
from aureus.memory.learning_workbench_ids import identify as identify_workbench_ids
from aureus.memory.sqlite import execute_script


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


class LanguageStore(LanguageWorkbenchStore):
    """使用证据和授权规则决定观察、学习与引用哪些语言材料。"""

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
        return self.partition_learning_samples(scope, samples)[0]

    def partition_learning_samples(
        self, scope: str, samples: Sequence[LanguageSample], kind: LanguageKind | None = None
    ) -> tuple[list[LanguageSample], list[LanguageSample]]:
        """Select eligible samples and retire only permanently invalid evidence (D401)."""
        if not self.learning_source_allowed(scope):
            return [], []
        current = self.learning_evidence_current
        check = self.learning_evidence_available or current
        available, retired = [], []
        with closing(open_connection(self._path, read_only=True)) as connection:
            connection.execute("BEGIN")
            consumed, deferred = (
                self._unavailable_sources(connection, kind, samples) if kind else (set(), set())
            )
            for sample in samples:
                if (
                    sample.source_key in consumed
                    or not _is_learnable(sample)
                    or (
                        self.learning_input_current
                        and not self.learning_input_current(
                            scope, sample.source_key, sample.record_id, connection
                        )
                    )
                ):
                    retired.append(sample)
                elif sample.source_key in deferred:
                    continue
                elif check is None or check(scope, sample.source_key, sample.record_id, connection):
                    if kind and self._inbox_extracted(connection, scope, kind, sample):
                        retired.append(sample)
                    else:
                        available.append(sample)
                elif current and not current(
                    scope, sample.source_key, sample.record_id, connection
                ):
                    retired.append(sample)
        # A legacy original can be queued alongside its inbox wrapper. Keep the original,
        # regardless of their order or numeric IDs, and count the evidence only once.
        originals = {item.source_key for item in available if item.scope == scope}
        selected = []
        for sample in available:
            if sample.scope == scope and sample.previous_source_key in originals:
                retired.append(sample)
            else:
                selected.append(sample)
        return selected, retired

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
                check = self.learning_input_current or self.learning_evidence_current
                if check is not None and not check(
                    scope, sample.source_key, sample.record_id, connection
                ):
                    continue
                if self._inbox_extracted(connection, scope, "frequency", sample):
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
            observations = []
            for sample in pending:
                if (
                    scope
                    and self.learning_input_current
                    and not self.learning_input_current(
                        scope, sample.source_key, sample.record_id, connection
                    )
                ):
                    continue
                cursor = connection.execute(
                    "INSERT OR IGNORE INTO language_observations VALUES (?, ?, ?)",
                    (sample.source_key, sample.record_id, sample.speaker),
                )
                if cursor.rowcount:
                    observations.append(sample)
            if observations:
                self._observe_existing(connection, observations)
            if observations and proposals:
                accepted = {sample.record_id: sample for sample in observations}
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
        samples: Mapping[int, LanguageSample],
        presented: Mapping[int, str],
    ) -> list[tuple[int, str, str]]:
        """Resolve proposal labels to stable evidence keys before the write (D210)."""
        with closing(open_connection(self._path, read_only=True)) as connection:
            prepared: list[tuple[int, str, str]] = []
            for label, sample in samples.items():
                fragment = presented.get(label, "")
                if (
                    not fragment
                    or not sample.content.startswith(fragment)
                    or not _is_learnable(sample)
                ):
                    continue
                observation = self._observation(connection, sample)
                if observation is None or observation[1] != sample.record_id:
                    continue
                prepared.append((label, observation[0], fragment))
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
        records = {sample.record_id: sample for sample in samples}
        change = self._prepare_extractions(kind, scope, records, presented, proposals, quality)
        if change is None:
            return []
        attempts, _ = self._write_observation("memory.language.observe_extractions", change)
        return attempts

    async def observe_learning_extraction(
        self,
        kind: LanguageKind,
        scope: str,
        samples: Sequence[LanguageSample] | Mapping[int, LanguageSample],
        presented: Mapping[int, str],
        proposals: Sequence[LanguageProposal],
        *,
        quality: Mapping[LanguageProposal, ExpressionQualityDecision] | None = None,
    ) -> tuple[list[JargonInference], bool]:
        """Keep prompt labels separate from persisted IDs across inbox and timeline sources."""
        records = samples if isinstance(samples, Mapping) else {s.record_id: s for s in samples}
        change = await asyncio.to_thread(
            self._prepare_extractions, kind, scope, records, presented, proposals, quality
        )
        if change is None:
            return [], self.learning_source_allowed(scope)
        return await self._async_write_observation("memory.language.observe_extractions", change)

    def _prepare_extractions(
        self,
        kind: LanguageKind,
        scope: str,
        samples: Mapping[int, LanguageSample],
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
            for label, source_key, fragment in pending:
                record_id = samples[label].record_id
                check = self.learning_input_current or self.learning_evidence_current
                if check is not None and not check(scope, source_key, record_id, connection):
                    continue
                changed = connection.execute(
                    "INSERT OR IGNORE INTO language_extractions VALUES (?, ?)", (kind, source_key)
                )
                if changed.rowcount:
                    accepted[label] = (source_key, fragment)
            if kind == LanguageKind.EXPRESSION:
                self._save_expressions(connection, scope, samples, accepted, proposals, quality)
                return [], True
            return self._save_jargons(connection, scope, accepted, proposals), True

        return observe

    def _save_expressions(
        self,
        connection: Connection,
        scope: str,
        samples: Mapping[int, LanguageSample],
        accepted: Mapping[int, tuple[str, str]],
        proposals: Sequence[LanguageProposal],
        quality: Mapping[LanguageProposal, ExpressionQualityDecision] | None,
    ) -> None:
        candidates = expression_proposals(
            proposals, {record_id: fragment for record_id, (_, fragment) in accepted.items()}
        )
        check = cache(self.learning_evidence_current) if self.learning_evidence_current else None
        for candidate in candidates:
            label = candidate.record_ids[0]
            source_key, fragment = accepted[label]
            if quality is None:
                save_online_term(
                    connection,
                    candidate.kind,
                    scope,
                    candidate.text,
                    candidate.detail,
                    ((source_key, fragment),),
                    check,
                )
                continue
            decision = quality.get(candidate)
            if decision is None:
                continue
            save_quality_decision(
                connection,
                scope,
                source_key,
                samples[label].record_id,
                candidate.text,
                candidate.detail,
                decision,
            )
            if decision.status == ExpressionQualityStatus.PASSED:
                save_quality_term(
                    connection,
                    scope,
                    candidate.text,
                    candidate.detail,
                    source_key,
                    check=check,
                )

    def _save_jargons(
        self,
        connection: Connection,
        scope: str,
        accepted: Mapping[int, tuple[str, str]],
        proposals: Sequence[LanguageProposal],
    ) -> list[JargonInference]:
        groups: dict[tuple[str, str], dict[str, tuple[str, str]]] = {}
        for proposal in proposals:
            text, detail = proposal.text.strip(), proposal.detail.strip()
            if proposal.kind != LanguageKind.JARGON or not _online_text(text, MAX_TEXT):
                continue
            normalized = normalize(text)
            for label in proposal.record_ids:
                if label not in accepted:
                    continue
                key, fragment = accepted[label]
                if normalized in normalize(fragment):
                    group = groups.setdefault((normalized, detail), {})
                    group.setdefault(key, (text, fragment))
        terms: dict[int, str] = {}
        # Capacity and threshold checks share this write snapshot. Later model
        # calls and publication still perform their own fresh validations.
        current = self.learning_input_current or self.learning_evidence_current
        check = cache(current) if current else None
        for (_, detail), sources in groups.items():
            term = save_jargon_group(connection, scope, detail, sources, check)
            if term is not None:
                terms[term[0]] = term[1]
        return ready_inferences(connection, terms, check)

    def jargon_inference_current(
        self, attempt: JargonInference, connection: Connection | None = None
    ) -> bool:
        """Revalidate the exact proposal before each call and inside the final transaction."""
        if connection is None:
            with closing(open_connection(self._path, read_only=True)) as database:
                database.execute("BEGIN")
                return self.jargon_inference_current(attempt, database)
        row = connection.execute(
            "SELECT scope FROM language_online_terms WHERE id = ? AND kind = 'jargon'",
            (attempt.term_id,),
        ).fetchone()
        if row is None or not self.learning_source_allowed(row["scope"]):
            return False
        return ready_inferences(
            connection,
            {attempt.term_id: attempt.text},
            self.learning_input_current or self.learning_evidence_current,
        ) == [attempt]

    def record_jargon_inference(
        self, attempt: JargonInference, outcome: str, meaning: str = ""
    ) -> None:
        """追加本档的有效判定；未能推断不改变此前生效的释义。"""
        if outcome == "accepted" and (
            not _online_text(meaning, MAX_DETAIL) or normalize(attempt.text) == normalize(meaning)
        ):
            outcome, meaning = "insufficient", ""

        def publish(connection: Connection) -> None:
            if not self.jargon_inference_current(attempt, connection):
                return
            connection.execute(
                "INSERT INTO language_jargon_decisions VALUES (?, ?, ?, ?)",
                (attempt.term_id, attempt.evidence_count, outcome, meaning),
            )
            connection.execute(
                "INSERT INTO language_jargon_support VALUES (?, ?, ?)",
                (attempt.term_id, attempt.evidence_count, json.dumps(attempt.source_keys)),
            )

        self._write_observation("memory.language.jargon_inference", publish)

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
    def _observe_existing(connection: Connection, samples: Sequence[LanguageSample]) -> None:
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
        for sample in samples:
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
        timestamp = now.isoformat()
        with write_transaction(self._path, operation="memory.language.record_usage") as connection:
            connection.executemany(
                """INSERT INTO language_usage(entry_key, first_used_at, last_used_at, use_count)
                   SELECT :key, :now, :now, 1 WHERE EXISTS (
                       SELECT 1 FROM language_entries WHERE id = json_extract(
                           CASE WHEN json_valid(:key) THEN :key END, '$[1]')
                           AND json_array('observed', id) = :key AND kind = :kind
                       UNION ALL
                       SELECT 1 FROM language_online_terms WHERE id = CAST(substr(:key, 8) AS INT)
                           AND 'online:' || id = :key AND kind = :kind
                   ) ON CONFLICT(entry_key) DO UPDATE SET
                       use_count = language_usage.use_count + 1,
                       last_used_at = excluded.last_used_at""",
                ({"key": key, "now": timestamp, "kind": kind} for key in dict.fromkeys(keys)),
            )

    @property
    def database_path(self) -> Path:
        """供同库策展报告使用。"""
        return self._path

    def jargon_reference(
        self,
        texts: Sequence[str],
        *,
        conversation_key: str | None = None,
        selected_keys: list[str] | None = None,
        selected_entries: list[LanguageEntry] | None = None,
    ) -> str:
        """生成规划与回复的黑话参考，按统一库的高频词加权。"""
        with closing(open_connection(self._path, read_only=True)) as connection:
            entries = jargon_candidates(connection, texts, self.learning_evidence_current)
            if not entries:
                return ""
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
        matches = match_jargons(texts, entries, frequencies)
        reference = format_language(matches, jargon=True)
        if reference and selected_keys is not None:
            selected_keys.extend(entry.entry_key for entry in matches)
        if reference and selected_entries is not None:
            selected_entries.extend(matches)
        return reference

    def jargon_current(self, selected: Sequence[LanguageEntry]) -> bool:
        """Recheck only the terms supplied to this conversation."""
        with closing(open_connection(self._path, read_only=True)) as connection:
            return selected_jargon_current(connection, selected, self.learning_evidence_current)

    def expression_reference(
        self,
        topic: str,
        intent: str,
        avoid: tuple[str, ...],
        speaker: str,
        *,
        conversation_key: str | None = None,
        selected_keys: list[str] | None = None,
        selected_entries: list[LanguageEntry] | None = None,
    ) -> str:
        """生成 Replyer 的情景表达参考。"""
        entries = self.expression_candidates(conversation_key)
        matches = select_expressions(entries, topic, intent, avoid, None)
        reference = format_language(matches, jargon=False)
        if reference and selected_keys is not None:
            selected_keys.extend(entry.entry_key for entry in matches)
        if reference and selected_entries is not None:
            selected_entries.extend(matches)
        return reference

    def current_expressions(self, selected: Sequence[LanguageEntry]) -> list[LanguageEntry]:
        """Recheck the displayed choices against one current read snapshot (D415)."""
        if not selected:
            return []
        with closing(open_connection(self._path, read_only=True)) as connection:
            connection.execute("BEGIN")
            return current_expressions(connection, selected, self.learning_evidence_current)

    def expression_candidates(self, conversation_key: str | None) -> list[LanguageEntry]:
        """返回全局表达候选；兼容旧调用传入的会话参数。"""
        return self.expression_pool()
