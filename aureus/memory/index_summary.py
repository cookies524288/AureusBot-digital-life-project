"""总结记忆、知识向量及生命周期操作。"""

import asyncio
import sqlite3
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import closing
from datetime import UTC, datetime, timedelta
from functools import cache
from random import Random
from typing import Any

from aureus.common.sqlite import (
    open_connection,
    write_transaction,
)
from aureus.common.write_queue import WritePriority
from aureus.memory.consolidation import (
    CandidateKind,
    ConsolidationBatch,
    ConsolidationItem,
    DerivedCandidate,
    read_batch,
    read_candidates,
    save_batch,
)
from aureus.memory.correction import (
    CorrectionOperation,
    may_view_correction,
    rollback_correction,
    visible_operations,
)
from aureus.memory.history import (
    HistoricalMemory,
    MemoryEvidence,
    MemorySource,
    active_history_knowledge,
)
from aureus.memory.index_store import (
    MAX_HIT_CHARS,
    MemoryHit,
    MemoryIndexStore,
    _clipped_fingerprint,
)
from aureus.memory.knowledge_vectors import (
    KnowledgeItem,
    KnowledgeKind,
    find_vectors,
    knowledge_coverage,
    missing_items,
    store_vectors,
    vector_available,
)
from aureus.memory.lifecycle import (
    LifecycleAction,
    LifecycleOperation,
    change_plan,
    operation_history,
    preview_change,
    recallable_summary_versions,
)
from aureus.memory.permanent_removal import RemovalTarget, permanently_remove
from aureus.memory.recall_constraints import RecallConstraints, candidate_observation
from aureus.memory.resources import (
    browse_text_resources,
)
from aureus.memory.summary_protocol import PreviousFact, SummaryDelta, SummaryScope, SummaryWindow
from aureus.memory.summary_store import (
    EvidenceCheck,
    ScopeCheck,
    WindowCheck,
    knowledge_summaries,
    previous_summary,
    profile_backfill_page,
    profile_refresh_facts,
    profile_source_withdrawn,
    recall_scope,
    save_summary,
    search_authorized_summaries,
    summary_cursor,
    summary_detail,
)


class MemorySummaryIndex(MemoryIndexStore):
    """管理总结与知识向量的证据和可见范围。"""

    summary_person_accounts: Callable[[sqlite3.Connection, int], Sequence[str]] | None = None

    def _summary_items(
        self,
        conn: sqlite3.Connection,
        summary_scope: SummaryScope | ScopeCheck | None,
        sources: Sequence[MemorySource] | None = None,
        constraints: RecallConstraints | None = None,
    ) -> Iterator[KnowledgeItem]:
        check = self.summary_evidence
        allows = (
            self.summary_scope_allowed
            if summary_scope is None
            else recall_scope(self.summary_scope_allowed, summary_scope)
        )
        if check is not None and allows is not None:
            for kind, memory in knowledge_summaries(
                conn,
                check,
                allows,
                person_for_claim=self.summary_person_for_claim,
                sources=sources,
                constraints=constraints,
            ):
                yield KnowledgeItem(kind, memory)

    def _knowledge_items(
        self,
        conn: sqlite3.Connection,
        *,
        include_summaries: bool,
        sources: Sequence[MemorySource] | None = None,
        constraints: RecallConstraints | None = None,
    ) -> Iterator[KnowledgeItem]:
        now = self._clock.now()
        selected = sources if sources is not None else ()
        candidates = (
            None
            if sources is None
            else tuple(
                str(source.key[0])
                for source in selected
                if source.table == "extracted_facts" and len(source.key) == 1
            )
        )
        point = now.timestamp()
        for record in active_history_knowledge(conn, now, source=sources):
            yield KnowledgeItem("history", record)
        if include_summaries:
            yield from self._summary_items(conn, None)
        if (candidates is None or candidates) and conn.execute(
            "SELECT 1 FROM sqlite_schema WHERE name='timeline'"
        ).fetchone():
            for candidate in read_candidates(
                conn, point, self._config.consolidation_half_life_days, -1, fingerprints=candidates
            ):
                timestamp = (
                    datetime.fromtimestamp(candidate.last_seen, UTC)
                    if candidate.last_seen is not None
                    else None
                )
                owner = None
                evidence = candidate.evidence
                if constraints:
                    original = candidate_observation(conn, constraints, candidate.evidence)
                    if original is None:
                        continue
                    owner, timestamp, reference = original
                    evidence = (reference,)
                yield KnowledgeItem(
                    "candidate",
                    HistoricalMemory(
                        MemorySource(
                            "aureus", "memory", "extracted_facts", (candidate.fingerprint,)
                        ),
                        candidate.text,
                        "整理记忆",
                        recorded_at=timestamp,
                        person_key=owner,
                        evidence=tuple(
                            MemoryEvidence("derived_source", source) for source in evidence
                        ),
                    ),
                )

        if sources is None:
            yield from self._profile_items(None)

    def _profile_items(self, profile_person_ids: Sequence[int] | None) -> Iterator[KnowledgeItem]:
        if self._profile_summaries is not None:
            for person_id, name, summary in self._profile_summaries(profile_person_ids):
                yield KnowledgeItem(
                    "profile",
                    HistoricalMemory(
                        MemorySource("aureus", "people", "profile_summary", (person_id,)),
                        summary,
                        name,
                        person_key=f"aureus:{person_id}",
                    ),
                )

    def knowledge_coverage(self, space: str) -> tuple[int, int] | None:
        """Read the same corpus as the backfill worker, without scheduling a batch."""
        with closing(open_connection(self._db_path, read_only=True)) as conn:
            conn.execute("BEGIN")
            if not vector_available(conn):
                return None
            return knowledge_coverage(
                conn, space, self._knowledge_items(conn, include_summaries=True)
            )

    def knowledge_missing(self, space: str) -> list[KnowledgeItem]:
        """后台读取当前空间的一批待嵌入内容。"""
        with closing(open_connection(self._db_path, read_only=True)) as conn:
            conn.execute("BEGIN")
            if not vector_available(conn):
                return []
            return missing_items(
                conn,
                space,
                self._knowledge_items(conn, include_summaries=True),
                self._config.knowledge_vector_backfill_batch,
            )

    async def publish_knowledge_vectors(
        self,
        space: str,
        items: Sequence[KnowledgeItem],
        vectors: Sequence[Sequence[float]],
    ) -> None:
        """通过专用写队列短事务保存派生向量。"""

        def write(conn: sqlite3.Connection) -> None:
            store_vectors(conn, space, items, vectors, self._clock.now().timestamp())

        if self._write_queue is not None:
            await asyncio.wrap_future(
                self._write_queue.submit(
                    "memory.knowledge_vectors",
                    WritePriority.BACKGROUND,
                    write,
                )
            )
        else:

            def write_standalone() -> None:
                with write_transaction(self._db_path, operation="memory.knowledge_vectors") as conn:
                    write(conn)

            await asyncio.to_thread(write_standalone)

    def search_knowledge_vectors(
        self,
        space: str,
        query: Sequence[float],
        limit: int,
        *,
        summary_scope: SummaryScope | ScopeCheck | None = None,
        fact_only: bool | None = None,
        since: datetime | None = None,
        before: datetime | None = None,
        include_user_extractions: bool = True,
        person_keys: Sequence[str] | None = None,
        window_person_keys: Sequence[str] | None = None,
    ) -> list[MemoryHit]:
        """只召回所选空间中当前内容和启用状态仍匹配的知识。"""
        if not self._config.knowledge_vector_enabled or limit <= 0:
            return []
        constraints = RecallConstraints(person_keys, window_person_keys, since, before)
        profile_person_ids = constraints.profile_ids()
        with closing(open_connection(self._db_path, read_only=True)) as conn:
            conn.execute("BEGIN")
            if not vector_available(conn):
                return []

            def eligible(items: Iterable[KnowledgeItem]) -> Iterator[KnowledgeItem]:
                for item in items:
                    person = item.memory.person_key
                    if not constraints.check_history(person, item.memory.recorded_at):
                        continue
                    fact = (
                        item.kind in ("fact", "candidate")
                        or item.memory.source.table == "fact_claims"
                    )
                    if fact_only is not None and fact != fact_only:
                        continue
                    if include_user_extractions or item.kind != "candidate":
                        yield item

            summary_kinds: set[KnowledgeKind] = set()
            allows = recall_scope(self.summary_scope_allowed, summary_scope)
            if self.summary_evidence is not None and allows is not None:
                if fact_only is not True and person_keys is None:
                    summary_kinds.add("summary")
                if fact_only is not False and (
                    person_keys is None
                    or (profile_person_ids and self.summary_person_for_claim is not None)
                ):
                    summary_kinds.add("fact")

            load_kinds: set[KnowledgeKind] = {"history", *summary_kinds}
            if include_user_extractions and fact_only is not False:
                load_kinds.add("candidate")
            profiles = (
                eligible(self._profile_items(profile_person_ids))
                if fact_only is not True and constraints.in_interval(None)
                else ()
            )

            def load_batch(sources: Sequence[MemorySource]) -> Iterator[KnowledgeItem]:
                summaries = tuple(
                    s for s in sources if s.table in ("summary_facts", "summary_deltas")
                )
                if summary_kinds and summaries:
                    yield from eligible(
                        self._summary_items(conn, summary_scope, summaries, constraints)
                    )
                if len(summaries) != len(sources):
                    yield from eligible(
                        self._knowledge_items(
                            conn, include_summaries=False, sources=sources, constraints=constraints
                        )
                    )

            matches = find_vectors(
                conn,
                space,
                query,
                profiles,
                limit,
                load_batch=load_batch,
                load_kinds=load_kinds,
            )
            if summary_kinds and recall_scope(self.summary_scope_allowed, summary_scope) is None:
                matches = [
                    (item, score)
                    for item, score in matches
                    if item.source.table not in ("summary_facts", "summary_deltas")
                ]
        return [MemoryHit.from_knowledge(item, score) for item, score in matches]

    def consolidation_batch(self, size: int) -> ConsolidationBatch | None:
        """在后台连接中查是否累积满一批待整理的原件。"""
        with closing(open_connection(self._db_path)) as conn:
            return read_batch(conn, size)

    def save_consolidation(
        self,
        batch: ConsolidationBatch,
        extracted: Iterable[tuple[CandidateKind, str, ConsolidationItem]],
    ) -> bool:
        """在后台连接中原子提交整理结果。"""
        with write_transaction(self._db_path, operation="memory.save_consolidation") as conn:
            return self.save_consolidation_in_transaction(conn, batch, extracted)

    def save_consolidation_in_transaction(
        self,
        conn: sqlite3.Connection,
        batch: ConsolidationBatch,
        extracted: Iterable[tuple[CandidateKind, str, ConsolidationItem]],
    ) -> bool:
        """Advance a full non-conversation batch inside an audited write."""
        return save_batch(conn, batch, extracted, self._clock.now().timestamp())

    def consolidated_candidates(self, limit: int) -> list[DerivedCandidate]:
        """读取带原件指针的派生候选及当前权重。"""
        with closing(open_connection(self._db_path)) as conn:
            return read_candidates(
                conn,
                self._clock.now().timestamp(),
                self._config.consolidation_half_life_days,
                limit,
            )

    @staticmethod
    def summary_cursor(connection: sqlite3.Connection, scope: SummaryScope) -> int:
        """Read only the scoped cursor on an existing read connection during selection."""
        return summary_cursor(connection, scope)

    def summary_reference(
        self, scope: SummaryScope, *, connection: sqlite3.Connection | None = None
    ) -> tuple[int, tuple[str, ...], tuple[PreviousFact, ...]]:
        """在同一只读快照获取会话游标与当前已采纳参考。"""
        if connection is None:
            with closing(open_connection(self._db_path)) as conn:
                conn.execute("BEGIN")
                return self.summary_reference(scope, connection=conn)
        check = self.summary_evidence
        cursor = summary_cursor(connection, scope)
        summaries, facts = previous_summary(connection, scope, check) if check else ((), ())
        return cursor, summaries, facts

    def commit_summary_in_transaction(
        self,
        conn: sqlite3.Connection,
        window: SummaryWindow,
        delta: SummaryDelta,
        check_window: WindowCheck,
    ) -> int | None:
        """Revalidate and advance one window in the caller's transaction."""
        check = self.summary_evidence
        if check is None:
            return None
        return save_summary(
            conn,
            window,
            delta,
            self._clock.now(),
            check_window,
            check,
            audit_corrections=self._config.auto_correction_enabled,
            person_for_claim=self.summary_person_for_claim,
            allows=self.summary_scope_allowed,
        )

    def _write_summary(
        self, window: SummaryWindow, delta: SummaryDelta, check_window: WindowCheck
    ) -> int | None:
        with write_transaction(self._db_path, operation="memory.commit_summary") as conn:
            return self.commit_summary_in_transaction(conn, window, delta, check_window)

    def commit_summary(
        self, window: SummaryWindow, delta: SummaryDelta, check_window: WindowCheck
    ) -> bool:
        """Return whether the window advanced, even if every fact was already known."""
        return self._write_summary(window, delta, check_window) is not None

    async def async_commit_summary(
        self,
        window: SummaryWindow,
        delta: SummaryDelta,
        check_window: WindowCheck,
    ) -> bool:
        """Retain cursor-advance semantics for callers that only need a success flag."""
        return await self.async_commit_summary_count(window, delta, check_window) is not None

    async def async_commit_summary_count(
        self, window: SummaryWindow, delta: SummaryDelta, check_window: WindowCheck
    ) -> int | None:
        """Return newly written facts, or None when the window did not advance."""
        if self._write_queue is None:
            return await asyncio.to_thread(self._write_summary, window, delta, check_window)
        return await asyncio.wrap_future(
            self._write_queue.submit(
                "memory.commit_summary",
                WritePriority.BACKGROUND,
                lambda conn: self.commit_summary_in_transaction(conn, window, delta, check_window),
            )
        )

    def list_memory_corrections(
        self,
        allows: ScopeCheck,
        active: Callable[[], bool],
        offset: int,
        limit: int,
    ) -> tuple[list[CorrectionOperation], int] | None:
        """只返回当前授权的纠错元数据以及分页总数。"""
        if not active():
            return None
        with self._read_pool.connection() as conn:
            items = list(visible_operations(conn, allows))
        return (items[offset : offset + limit], len(items)) if active() else None

    async def rollback_memory_correction(
        self,
        operation_id: str,
        *,
        allows: ScopeCheck | None = None,
        active: Callable[[], bool] | None = None,
    ) -> bool | None:
        """按操作 ID 原子回滚最新有效更正，保留发生记录。"""

        def write(conn: sqlite3.Connection) -> bool | None:
            if (active is not None and not active()) or (
                allows is not None and not may_view_correction(conn, operation_id, allows)
            ):
                return None
            return rollback_correction(conn, operation_id, self._clock.now())

        if self._write_queue is not None:
            return await asyncio.wrap_future(
                self._write_queue.submit(
                    "memory.rollback_correction",
                    WritePriority.USER,
                    write,
                )
            )

        def write_standalone() -> bool | None:
            with write_transaction(self._db_path, operation="memory.rollback_correction") as conn:
                return write(conn)

        return await asyncio.to_thread(write_standalone)

    def browse_text_resources(
        self,
        query: str,
        category: str,
        status: str,
        recall: str,
        offset: int,
        limit: int,
        *,
        removed: bool = False,
        can_show_summary: ScopeCheck | None = None,
        summary_only: bool = False,
        include_legacy_count: bool = False,
    ) -> tuple[list[dict[str, Any]], int, dict[str, int]]:
        """浏览同一目录下的新旧文字原件，保留各自的维护定位键。"""
        with self._read_pool.connection() as conn:
            return browse_text_resources(
                conn,
                query,
                category,
                status,
                recall,
                offset,
                limit,
                self._clock.now(),
                removed=removed,
                summary_access=self._summary_access(can_show_summary),
                summary_only=summary_only,
                include_legacy_count=include_legacy_count,
            )

    def permanently_remove(
        self, targets: Sequence[RemovalTarget], can_show_summary: ScopeCheck | None = None
    ) -> bool:
        """Permanently remove only the confirmed catalog versions."""
        return permanently_remove(
            self._db_path, targets, self._clock.now(), self._summary_access(can_show_summary)
        )

    def profile_backfill_page(
        self, connection: sqlite3.Connection, before: int | None, limit: int
    ) -> tuple[int, dict[int, list[int]]]:
        """Find potential owners only. Publication must revalidate each person's facts."""
        allows, resolve = self.summary_scope_allowed, self.summary_person_for_claim
        if not self._config.auto_correction_enabled or allows is None or resolve is None:
            return 0, {}
        return profile_backfill_page(connection, before, limit, allows, resolve)

    def profile_source_withdrawn(
        self, connection: sqlite3.Connection, fact_ids: tuple[int, ...]
    ) -> bool:
        """Inspect only the sources named in one generated profile."""
        allows, check = self.summary_scope_allowed, self.summary_evidence
        return (
            self._config.auto_correction_enabled
            and allows is not None
            and check is not None
            and profile_source_withdrawn(connection, fact_ids, allows, check)
        )

    def profile_refresh_facts(
        self,
        connection: sqlite3.Connection,
        person_id: int,
        permission: ScopeCheck,
        fact_ids: tuple[int, ...] | None = None,
        *,
        historical: bool = False,
    ) -> tuple[tuple[int, str], ...]:
        """按当前人物归属和证据授权读取画像材料。"""
        access = self._summary_access(permission)
        resolve = self.summary_person_for_claim
        if access is None or resolve is None:
            return ()
        accounts = self.summary_person_accounts
        return profile_refresh_facts(
            connection,
            person_id,
            *access,
            resolve,
            fact_ids,
            historical=historical,
            accounts=accounts(connection, person_id) if accounts and fact_ids is None else None,
        )

    async def write_profile_refresh(
        self, write: Callable[[sqlite3.Connection], bool], *, review: bool = False
    ) -> bool:
        """画像版本和标脏一起进入共享写队列，审核按用户写入优先级。"""
        operation = "people.review_profile_refresh" if review else "people.profile_refresh"
        if self._write_queue is not None:
            priority = WritePriority.USER if review else WritePriority.BACKGROUND
            return await asyncio.wrap_future(self._write_queue.submit(operation, priority, write))

        def standalone() -> bool:
            with write_transaction(self._db_path, operation=operation) as conn:
                return write(conn)

        return await asyncio.to_thread(standalone)

    def _summary_access(
        self, permission: ScopeCheck | None
    ) -> tuple[ScopeCheck, EvidenceCheck] | None:
        allows, check = self.summary_scope_allowed, self.summary_evidence
        if allows is None or check is None or permission is None:
            return None
        return lambda scope: allows(scope) and permission(scope), check

    def summary_resource(
        self, source: MemorySource, can_show_summary: ScopeCheck
    ) -> HistoricalMemory | None:
        """读取当前管理者可知的派生事实详情，不查原文正文。"""
        access = self._summary_access(can_show_summary)
        if access is None:
            return None
        with self._read_pool.connection() as conn:
            conn.execute("BEGIN")
            return summary_detail(conn, source, *access)

    def recent_reflection_material(
        self, *, hours: int = 24, encoded: Sequence[str] | None = None
    ) -> tuple[HistoricalMemory, ...]:
        """Read authorized recent material or recheck the specified originals after use."""
        allows, check = self.summary_scope_allowed, self.summary_evidence
        if allows is None or check is None:
            return ()
        now = self._clock.now().astimezone(UTC)
        with self._read_pool.connection() as conn:
            conn.execute("BEGIN")
            return tuple(
                memory
                for _, memory in knowledge_summaries(
                    conn,
                    check,
                    allows,
                    since=now - timedelta(hours=hours) if encoded is None else None,
                    through=now,
                    sources=tuple(MemorySource.decode(item) for item in encoded)
                    if encoded is not None
                    else None,
                    person_for_claim=self.summary_person_for_claim,
                )
            )

    def association_material(self, random: Random, limit: int) -> tuple[HistoricalMemory, ...]:
        """在有限的随机事实窗口内核验证据、会话授权及人物归属。"""
        allows, check = self.summary_scope_allowed, self.summary_evidence
        with self._read_pool.connection() as conn:
            conn.execute("BEGIN")
            latest = conn.execute("SELECT max(id) FROM memory_history").fetchone()[0]
            imported = (
                tuple(
                    active_history_knowledge(
                        conn,
                        self._clock.now(),
                        start_id=random.randint(1, max(1, latest - limit + 1)),
                        limit=limit,
                    )
                )
                if latest
                else ()
            )
            if allows is None or check is None:
                return imported
            last = conn.execute("SELECT max(id) FROM memory_summary_facts").fetchone()[0]
            if not last:
                return imported
            start = random.randint(1, max(1, last - limit + 1))
            sources = tuple(
                MemorySource("aureus", "memory", "summary_facts", (row[0],))
                for row in conn.execute(
                    "SELECT id FROM memory_summary_facts WHERE id>=? ORDER BY id LIMIT ?",
                    (start, limit),
                )
            )
            selected = {source.encode() for source in sources}
            facts = (
                tuple(
                    fact
                    for _, fact in knowledge_summaries(
                        conn,
                        check,
                        allows,
                        sources=sources,
                        person_for_claim=self.summary_person_for_claim,
                    )
                    if fact.source.encode() in selected
                )
                if selected
                else ()
            )
            return tuple(random.sample((*imported, *facts), min(limit, len(imported) + len(facts))))

    def association_history_record(self, source: MemorySource) -> HistoricalMemory | None:
        """按来源复核迁入素材的当前可用状态与编辑后的正文。"""
        with self._read_pool.connection() as conn:
            return next(active_history_knowledge(conn, self._clock.now(), source=source), None)

    def reflection_sources_current(self, encoded: Sequence[str]) -> bool:
        """原取材窗口已经结束，只复核所引来源是否至少有一个仍可用。"""
        allows, check = self.summary_scope_allowed, self.summary_evidence
        if allows is None or check is None:
            return False
        sources = tuple(MemorySource.decode(item) for item in encoded)
        with self._read_pool.connection() as conn:
            conn.execute("BEGIN")
            return any(
                memory.source in sources
                for _, memory in knowledge_summaries(conn, check, allows, sources=sources)
            )

    def compare_summary_recall(
        self,
        cases: Sequence[tuple[Sequence[str], Sequence[MemorySource]]],
        limit: int,
        permission: ScopeCheck,
    ) -> tuple[list[list[str]], dict[MemorySource, str]] | None:
        """只比较管理域中当前获准的派生事实，不返回证据或正文。"""
        access = self._summary_access(permission)
        if access is None:
            return None
        with self._read_pool.connection() as conn:
            conn.execute("BEGIN")
            expected = tuple(dict.fromkeys(source for _, sources in cases for source in sources))
            if recallable_summary_versions(conn, expected, self._clock.now(), access) is None:
                return None
            allows, check = access
            rankings = [
                [
                    hit.source
                    for hit in search_authorized_summaries(conn, terms, check, allows, limit)
                ]
                for terms, _ in cases
            ]
            sources = tuple(dict.fromkeys([*expected, *(item for row in rankings for item in row)]))
            versions = recallable_summary_versions(conn, sources, self._clock.now(), access)
            if versions is None:
                return None
            return (
                [[source.encode() for source in row] for row in rankings],
                dict(zip(sources, versions, strict=True)),
            )

    def confirm_summary_recall(
        self,
        versions: dict[MemorySource, str],
        permission: ScopeCheck,
    ) -> bool:
        """通过现有只读检修规则，重新核对授权会话事实及原件版本。"""
        access = self._summary_access(permission)
        if access is None:
            return False
        with self._read_pool.connection() as conn:
            conn.execute("BEGIN")
            current = recallable_summary_versions(conn, tuple(versions), self._clock.now(), access)
            return current == tuple(versions.values())

    def preview_lifecycle(
        self,
        source: MemorySource,
        action: LifecycleAction,
        text: str | None,
        can_show_summary: ScopeCheck | None,
        session_active: Callable[[], bool],
    ) -> dict[str, object] | None:
        """预览可信事实、关系或情景的单项变更。"""
        return preview_change(
            self._db_path,
            source,
            action,
            text,
            self._clock.now(),
            self._summary_access(can_show_summary),
            session_active,
        )

    def lifecycle_history(
        self,
        source: MemorySource,
        can_show_summary: ScopeCheck | None,
        session_active: Callable[[], bool],
        offset: int,
        limit: int,
    ) -> tuple[list[LifecycleOperation], int] | None:
        """查询可追溯的检修历史，不公开已替代正文。"""
        with self._read_pool.connection() as conn:
            return operation_history(
                conn,
                source,
                self._clock.now(),
                self._summary_access(can_show_summary),
                session_active,
                offset,
                limit,
            )

    def apply_lifecycle(
        self,
        plan: str,
        can_show_summary: ScopeCheck | None,
        session_active: Callable[[], bool],
        *,
        undo: bool,
    ) -> dict[str, object] | None:
        """应用或撤销服务端计划，原子复核有效来源和版本。"""
        return change_plan(
            self._db_path,
            plan,
            self._clock.now(),
            self._summary_access(can_show_summary),
            session_active,
            undo=undo,
        )

    def recheck_summary_hits(
        self, hits: Sequence[MemoryHit], target: SummaryScope | ScopeCheck | None
    ) -> list[MemoryHit]:
        """规划之后再次核对已选会话事实，不把撤权的材料送给回复器。"""
        if not any(hit.requires_summary_recheck for hit in hits):
            return list(hits)
        allows = recall_scope(self.summary_scope_allowed, target)
        check = self.summary_evidence
        if self.summary_scope_allowed is None or allows is None or check is None:
            return [hit for hit in hits if not hit.requires_summary_recheck]
        with closing(open_connection(self._db_path)) as conn:
            conn.execute("BEGIN")
            # The same scoped proof may support more than one selected unit.
            verified = cache(check)
            proofs: dict[tuple[MemoryEvidence, ...], list[MemorySource]] = {}
            for hit in hits:
                if hit.requires_summary_recheck and hit.source:
                    proofs.setdefault(hit.evidence, []).append(hit.source)
            current = {
                (item.source.encode(), item.evidence): MemoryHit.from_knowledge(item, 0)
                for evidence, sources in proofs.items()
                for _, item in knowledge_summaries(
                    conn,
                    verified,
                    allows,
                    sources=sources,
                    person_for_claim=self.summary_person_for_claim,
                    constraints=RecallConstraints(required=evidence),
                )
            }
            if recall_scope(self.summary_scope_allowed, target) is None:
                current.clear()
            return [
                hit
                for hit in hits
                if not hit.requires_summary_recheck
                or (
                    hit.source is not None
                    and (live := current.get((hit.source.encode(), hit.evidence))) is not None
                    and live.text == hit.text
                    and live._source_fingerprint == hit._source_fingerprint
                    and live.owner_key == hit.owner_key
                    and live.is_shared_fact == hit.is_shared_fact
                    and live.recorded_at == hit.recorded_at
                )
            ]

    def search_named_profiles(self, names: dict[str, int]) -> list[MemoryHit]:
        """Read only the profiles of exact name matches, using the vector source identity."""
        if not names or self._profile_summaries is None:
            return []
        return [
            MemoryHit(
                None,
                None,
                name,
                text[:MAX_HIT_CHARS],
                MemorySource("aureus", "people", "profile_summary", (person_id,)),
                _source_fingerprint=_clipped_fingerprint(text),
                matched_by_name=True,
            )
            for person_id, name, text in self._profile_summaries(tuple(names.values()))
            if names.get(name) == person_id
        ]

    def recheck_profile_hits(self, hits: Sequence[MemoryHit]) -> list[MemoryHit]:
        """重新查询画像提供器，只保留仍可见且正文未变的自动画像。"""
        if not any(hit.requires_profile_recheck for hit in hits):
            return list(hits)
        person_ids = tuple(
            dict.fromkeys(
                hit.source.key[0]
                for hit in hits
                if hit.requires_profile_recheck
                and hit.source is not None
                and type(hit.source.key[0]) is int
            )
        )
        current = {
            (person_id, name, text[:MAX_HIT_CHARS], _clipped_fingerprint(text))
            for person_id, name, text in (
                self._profile_summaries(person_ids) if self._profile_summaries else ()
            )
        }
        return [
            hit
            for hit in hits
            if not hit.requires_profile_recheck
            or (
                hit.source is not None
                and type(hit.source.key[0]) is int
                and (hit.source.key[0], hit.actor_label, hit.text, hit._source_fingerprint)
                in current
            )
        ]
