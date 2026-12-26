"""记忆检索与召回排序（D80）。"""

import asyncio
import json
import re
import sqlite3
from collections.abc import Callable, Collection, Iterable, Sequence
from contextlib import closing
from datetime import UTC, datetime
from typing import Literal

from aureus.common.sqlite import (
    open_connection,
    write_transaction,
)
from aureus.common.write_queue import WritePriority
from aureus.memory.consolidation import (
    feedback_weight,
    reinforced_retention_weight,
)
from aureus.memory.edits import (
    effective_keyword_conditions,
    effective_ranked_matches,
)
from aureus.memory.history import (
    MemoryEvidence,
    MemorySource,
    search_history,
)
from aureus.memory.index_store import (
    MAX_HIT_CHARS as MAX_HIT_CHARS,
)
from aureus.memory.index_store import (
    MemoryEntry as MemoryEntry,
)
from aureus.memory.index_store import (
    MemoryHit as MemoryHit,
)
from aureus.memory.index_store import _clipped_fingerprint, interest_event_text
from aureus.memory.index_summary import MemorySummaryIndex
from aureus.memory.knowledge_vectors import (
    vector_available,
)
from aureus.memory.lived import episode_evidence, episode_text
from aureus.memory.message_boundary import (
    LIVED_SQL,
    MESSAGE_EVENT_TYPE,
    eligible_event,
    has_knowledge_text,
    is_message_excerpt,
    is_non_memory_event,
)
from aureus.memory.sparse import keyword_conditions, relevance_expression
from aureus.memory.summary_protocol import SummaryScope
from aureus.memory.summary_store import (
    ScopeCheck,
    search_authorized_summaries,
    search_summaries,
    search_summary_paragraphs,
)
from aureus.memory.summary_work import (
    StaleWorkError,
    WorkItem,
    WorkPage,
    get_work,
    resume_work,
    work_page,
)


def _search_extracted(
    conn: sqlite3.Connection,
    keywords: Sequence[str],
    filters: Sequence[str],
    filter_parameters: Sequence[str | int | float],
    limit: int,
) -> list[MemoryHit]:
    """查询旧版已提取的事实正文；时间线只判定来源资格并提供定位。"""
    aliases, terms = keyword_conditions(keywords, "memory_extracted_fts", "rowid")
    conn.create_function("is_message_excerpt", 2, is_message_excerpt, deterministic=True)
    rows = conn.execute(
        "WITH matches AS (SELECT rowid, "
        + relevance_expression(aliases)
        + " AS words FROM memory_extracted_fts WHERE "
        + " OR ".join(aliases)
        + f"""), eligible AS (
            SELECT c.content, c.fingerprint, c.last_seen, matches.words,
                   t.id AS record_id, t.timestamp AS recorded_at,
                   CASE WHEN json_type(t.metadata, '$.person_id') = 'integer'
                        THEN 'aureus:' || json_extract(t.metadata, '$.person_id') END AS person_key
            FROM matches JOIN memory_candidates c ON c.rowid = matches.rowid
            JOIN memory_candidate_evidence e ON e.fingerprint = c.fingerprint
            JOIN timeline t ON t.id = CAST(substr(e.reference, 10) AS INTEGER)
            WHERE e.reference = 'timeline:' || t.id AND t.actor_type = 'user'
              AND t.visibility = 'user_only' AND t.event_type = '{MESSAGE_EVENT_TYPE}'
              AND c.kind IN ('fact', 'preference') AND has_knowledge_text(c.content)
              AND NOT is_message_excerpt(c.content, t.content)
        )
        SELECT eligible.*, words AS relevance
        FROM eligible LEFT JOIN memory_edits edit ON edit.kind = 'live'
             AND edit.entry_id = eligible.record_id
        WHERE edit.edited_content IS NULL AND """
        + " AND ".join(filters)
        + " ORDER BY relevance DESC, recorded_at DESC, record_id DESC, fingerprint",
        [*terms, *terms, *filter_parameters],
    )
    hits: dict[str, MemoryHit] = {}
    for row in rows:
        fingerprint = row["fingerprint"]
        if fingerprint in hits:
            continue
        hits[fingerprint] = MemoryHit(
            None,
            datetime.fromisoformat(row["recorded_at"]),
            "用户",
            row["content"][:MAX_HIT_CHARS],
            source=MemorySource("aureus", "memory", "extracted_facts", (fingerprint,)),
            evidence=(MemoryEvidence("platform_message", f"timeline:{row['record_id']}"),),
            relevance=row["relevance"],
            requires_resource_recheck=True,
            _source_fingerprint=_clipped_fingerprint(row["content"]),
        )
        if len(hits) == limit:
            break
    return list(hits.values())


def _live_hit(row: sqlite3.Row) -> MemoryHit:
    text = row["content"]
    if row["episode_meta"]:
        text = episode_text(text, row["is_edited"])
    if row["is_interest_change"]:
        text = interest_event_text(text, json.loads(row["interest_meta"]))
    return MemoryHit(
        int(row["record_id"]),
        datetime.fromisoformat(row["recorded_at"]),
        row["actor_label"],
        text[:MAX_HIT_CHARS],
        evidence=episode_evidence(row["record_id"], row["event_type"], row["episode_meta"]),
        relevance=row["relevance"],
        sparse_score=row["sparse_score"],
        requires_resource_recheck=True,
        _source_fingerprint=_clipped_fingerprint(text),
        _is_interest_change=bool(row["is_interest_change"]),
    )


def _reinforcement_kind(key: str) -> str:
    """沿用已部署的派生记录键，区分时间线与其他知识原件。"""
    if key.startswith("timeline:"):
        return "timeline"
    source = MemorySource.decode(key)
    if source.instance == "aureus":
        return {
            "summary_facts": "fact",
            "summary_deltas": "summary",
            "extracted_facts": "candidate",
        }.get(source.table, "history")
    return "history"


class MemoryIndex(MemorySummaryIndex):
    """用已授权的索引、会话和摘要证据计算召回结果。"""

    # Core's single thought slot and the console share this instance. A live
    # dispatch can outlast its retry delay, but never survives a process exit.
    active_summary_work: str | None = None

    def list_summary_work(
        self, *, offset: int, limit: int, state: str | None, allows: ScopeCheck
    ) -> WorkPage:
        """Return a consistent page and counts without changing the retry schedule."""
        with self.read_connection() as conn:
            conn.execute("BEGIN")
            return work_page(conn, offset=offset, limit=limit, state=state, allows=allows)

    async def resume_summary_work(
        self, key: str, revision: int, *, reviewed: bool, allows: ScopeCheck
    ) -> WorkItem:
        """Recheck authorization and grant one reviewed retry inside the single writer."""

        def write(conn: sqlite3.Connection) -> WorkItem:
            work = get_work(conn, key)
            if not allows(work.partition.scope):
                raise KeyError(key)
            if work.revision != revision or self.active_summary_work == key:
                raise StaleWorkError("Summary work changed or is running")
            return resume_work(conn, work, self._clock.now(), reviewed=reviewed)

        if self._write_queue is not None:
            return await asyncio.wrap_future(
                self._submit_write("memory.resume_summary_work", WritePriority.USER, write)
            )
        return await asyncio.to_thread(self.run_queued_write, "memory.resume_summary_work", write)

    def recall_reinforcement_change(
        self,
        sources: Iterable[str],
        *,
        rating: str | None = None,
        previous: str | None = None,
        feedback: bool = False,
    ) -> Callable[[sqlite3.Connection], None] | None:
        """记录进入规划器的来源或独立的人工评价。"""
        if not self._config.reinforcement_enabled and not feedback:
            return None
        keys = [(_reinforcement_kind(key), key) for key in dict.fromkeys(sources)]
        if not keys:
            return None
        count = int(not feedback)
        useful = int(rating == "useful") - int(previous == "useful")
        negative = int(rating == "not_useful") - int(previous == "not_useful")

        def record(conn: sqlite3.Connection) -> None:
            if not vector_available(conn):
                return
            when = self._clock.now().timestamp() if count else 0.0
            conn.executemany(
                """INSERT INTO memory_reinforcement VALUES (?, ?, ?, ?, max(0, ?), max(0, ?))
            ON CONFLICT(item_kind, item_key) DO UPDATE SET
            reinforce_count = reinforce_count + excluded.reinforce_count,
            last_reinforced_at = max(last_reinforced_at, excluded.last_reinforced_at),
            useful_votes = max(0, useful_votes + ?),
            not_useful_votes = max(0, not_useful_votes + ?)""",
                (
                    (kind, key, count, when, useful, negative, useful, negative)
                    for kind, key in keys
                ),
            )

        return record

    async def reinforce_recall(self, sources: Iterable[str]) -> None:
        """按实际输入规划器的来源强化长期记忆。"""
        record = self.recall_reinforcement_change(sources)
        if record is None:
            return
        if self._write_queue is not None:
            await asyncio.wrap_future(
                self._write_queue.submit(
                    "memory.reinforce_recall",
                    WritePriority.FOREGROUND,
                    record,
                )
            )
        else:

            def standalone() -> None:
                with write_transaction(self._db_path, operation="memory.reinforce_recall") as conn:
                    record(conn)

            await asyncio.to_thread(standalone)

    def _recall_weights(self, hits: dict[str, MemoryHit]) -> dict[str, float]:
        config = self._config
        if not hits or not (config.recall_feedback_enabled or config.reinforcement_enabled):
            return {}
        now = self._clock.now().timestamp()
        rows: dict[str, sqlite3.Row] = {}
        if self._db_path.is_file():
            with closing(open_connection(self._db_path, read_only=True)) as conn:
                if vector_available(conn):
                    # 用已有复合主键批读本次候选，避免按条往返。
                    keys = [(_reinforcement_kind(key), key) for key in hits]
                    rows = {
                        row["item_key"]: row
                        for row in conn.execute(
                            "SELECT * FROM memory_reinforcement WHERE (item_kind,item_key) IN "
                            "(SELECT json_extract(value,'$[0]'), json_extract(value,'$[1]') "
                            "FROM json_each(?))",
                            (json.dumps(keys),),
                        )
                    }
        result: dict[str, float] = {}
        for key, hit in hits.items():
            row = rows.get(key)
            weight = (
                feedback_weight(row["useful_votes"], row["not_useful_votes"])
                if row is not None and config.recall_feedback_enabled
                else 1.0
            )
            count = row["reinforce_count"] if row is not None else 0
            last_seen = hit.recorded_at.timestamp() if hit.recorded_at is not None else None
            if count and row is not None:
                reinforced = row["last_reinforced_at"]
                last_seen = max(last_seen, reinforced) if last_seen is not None else reinforced
            if config.reinforcement_enabled and last_seen is not None:
                weight *= reinforced_retention_weight(
                    now,
                    last_seen,
                    config.consolidation_half_life_days,
                    config.reinforcement_max_half_life_days,
                    count,
                )
            result[key] = weight
        return result

    def rank_recalled(self, hits: Sequence[MemoryHit]) -> list[MemoryHit]:
        """将精排顺序的倒数排名分与留存权重结合。"""
        weights = self._recall_weights({key: hit for hit in hits if (key := hit.recall_key)})
        ranked = sorted(
            enumerate(hits, 1),
            key=lambda item: (
                weights.get(item[1].recall_key or "", 1.0) / (self._config.rrf_k + item[0])
            ),
            reverse=True,
        )
        return [hit for _, hit in ranked]

    def fuse_recall(
        self,
        sparse: Sequence[MemoryHit],
        vector: Sequence[MemoryHit],
        graph: Sequence[MemoryHit],
        limit: int,
        *,
        apply_retention: bool = True,
    ) -> list[MemoryHit]:
        """按稳定来源聚合三路结果；贡献相同按来源键排序。"""
        results: dict[str, MemoryHit] = {}
        scores: dict[str, float] = {}
        config = self._config
        for weight, hits in (
            (config.rrf_sparse_weight, sparse),
            (config.rrf_vector_weight, vector),
            (config.rrf_graph_weight, graph),
        ):
            if not weight:
                continue
            seen: set[str] = set()
            for rank, hit in enumerate(hits, 1):
                key = hit.recall_key
                if key is None:
                    continue
                if key in seen:
                    continue
                seen.add(key)
                results.setdefault(key, hit)
                scores[key] = scores.get(key, 0.0) + weight / (config.rrf_k + rank)
        weights = self._recall_weights(results) if apply_retention else {}
        order = sorted(scores, key=lambda key: (-scores[key] * weights.get(key, 1.0), key))
        return [results[key] for key in order[:limit]]

    def search(
        self,
        keywords: Sequence[str],
        exclude_ids: Collection[int],
        limit: int,
        *,
        person_key: str | tuple[str, ...] | None = None,
        window_person_keys: Sequence[str] | None = None,
        since: datetime | None = None,
        before: datetime | None = None,
        include_user_extractions: bool = True,
        summary_scope: SummaryScope | None = None,
        fact_only: bool | None = None,
        apply_retention: bool = True,
        kind: Literal["lived"] | None = None,
    ) -> list[MemoryHit]:
        """在同一次查询内召回历史与新经历，按稳定人物键和时间过滤。"""
        clauses, terms = effective_keyword_conditions(
            keywords, "memory_index", "memory_index.rowid", "memory_index.content"
        )
        # A maintainer can change the annotation, but the verified action stays searchable.
        if clauses:
            labels = list(dict.fromkeys(word for word in keywords if len(word) >= 2))
            clauses = [
                f"({clause} OR (edit.edited_content IS NOT NULL AND {LIVED_SQL} "
                "AND instr(memory_index.actor_label, ?) > 0))"
                for clause in clauses
            ]
            terms = [
                v for i, label in enumerate(labels) for v in (*terms[2 * i : 2 * i + 2], label)
            ]
        if limit <= 0 or (
            not clauses and (keywords or (person_key is None and since is None and before is None))
        ):
            return []
        parameters: list[str | int | float] = list(terms)
        where = ["(" + " OR ".join(clauses) + ")"] if clauses else []
        where.append("coalesce(edit.is_enabled, 1) = 1 AND NOT coalesce(edit.is_removed, 0)")
        person_keys = (person_key,) if isinstance(person_key, str) else person_key
        summary_keys = person_keys if person_keys is not None else window_person_keys
        person_ids = (
            None
            if summary_keys is None
            else frozenset(
                int(key.removeprefix("aureus:"))
                for key in summary_keys
                if re.fullmatch(r"aureus:[+-]?[0-9]+", key)
            )
        )
        if person_keys is not None:
            where.append("person_key IN (" + ",".join("?" for _ in person_keys) + ")")
            parameters.extend(person_keys)
        if window_person_keys is not None:
            where.append(
                "(person_key IS NULL OR person_key IN ("
                + ",".join("?" for _ in window_person_keys)
                + "))"
            )
            parameters.extend(window_person_keys)
        if kind == "lived":
            # Local anchors are stored in UTC. Avoid julianday rounding across civil midnight.
            if since is not None:
                where.append("recorded_at >= ?")
                parameters.append(since.astimezone(UTC).isoformat())
            if before is not None:
                where.append("recorded_at < ?")
                parameters.append(before.astimezone(UTC).isoformat())
        elif since is not None:
            where.append("julianday(recorded_at) >= julianday(?)")
            parameters.append(since.isoformat())
        if before is not None and kind is None:
            where.append("julianday(recorded_at) < julianday(?)")
            parameters.append(before.isoformat())
        if exclude_ids:
            where.append("record_id NOT IN (" + ",".join("?" for _ in exclude_ids) + ")")
            parameters.extend(exclude_ids)
        evidence_where = where[1:] if clauses else where
        evidence_parameters = parameters[len(terms) :]
        candidate_limit = limit * 3 if apply_retention else limit
        parameters.append(candidate_limit)
        rank_prefix, score, rank_parameters = effective_ranked_matches(
            keywords, "memory_index", "memory_index.rowid"
        )
        conn = open_connection(self._db_path)
        try:
            conn.execute("BEGIN")
            conn.create_function("has_knowledge_text", 1, has_knowledge_text, deterministic=True)
            now = self._clock.now()
            has_timeline = conn.execute(
                "SELECT 1 FROM sqlite_schema WHERE name = 'timeline' AND type = 'table'"
            ).fetchone()
            live_text = "coalesce(edit.edited_content, memory_index.content)"
            interest = "event.event_type = 'interest_changed'"
            if fact_only is not None:
                where.append(interest if fact_only else f"NOT ({interest})")
            if kind == "lived":
                where.append(LIVED_SQL)
            rows = (
                conn.execute(
                    rank_prefix
                    + "SELECT record_id, recorded_at, actor_label, "
                    + f"{interest} AS is_interest_change, {live_text} AS content, "
                    + f"CASE WHEN {interest} THEN event.metadata END AS interest_meta, "
                    + "event.event_type, "
                    + f"CASE WHEN {LIVED_SQL} THEN event.metadata END AS episode_meta, "
                    + "edit.edited_content IS NOT NULL AS is_edited, "
                    + relevance_expression(clauses)
                    + f" AS relevance, {score} AS sparse_score "
                    + "FROM memory_index JOIN timeline event ON event.id = memory_index.record_id "
                    + "LEFT JOIN memory_edits AS edit "
                    + "ON edit.kind = 'live' AND edit.entry_id = memory_index.rowid "
                    + f"WHERE has_knowledge_text({live_text}) "
                    + f"AND {eligible_event(conn)} "
                    + f"AND NOT ({is_non_memory_event('event.event_type')}) AND "
                    + " AND ".join(where)
                    + " ORDER BY relevance DESC, recorded_at DESC, sparse_score, "
                    + "CAST(record_id AS INTEGER) DESC LIMIT ?",
                    [*rank_parameters, *terms, *parameters],
                ).fetchall()
                if has_timeline
                else []
            )
            hits = [_live_hit(row) for row in rows]
            if kind == "lived":
                if clauses and apply_retention:
                    hits = self.rank_recalled(hits)
                return hits[:limit]
            if has_timeline and clauses and fact_only is not False and include_user_extractions:
                hits.extend(
                    _search_extracted(
                        conn,
                        keywords,
                        evidence_where,
                        evidence_parameters,
                        candidate_limit,
                    )
                )
            if (
                clauses
                and fact_only is not False
                and summary_scope is not None
                and (
                    person_keys is None
                    or (person_ids and self.summary_person_for_claim is not None)
                )
                and self.summary_evidence is not None
            ):
                if self.summary_scope_allowed is not None and self.summary_scope_allowed(
                    summary_scope
                ):
                    facts = search_authorized_summaries(
                        conn,
                        keywords,
                        self.summary_evidence,
                        self.summary_scope_allowed,
                        candidate_limit,
                        since=since,
                        before=before,
                        person_ids=person_ids,
                        include_shared=person_keys is None,
                        person_for_claim=self.summary_person_for_claim,
                    )
                    if not self.summary_scope_allowed(summary_scope):
                        facts = []
                elif self.summary_scope_allowed is None:
                    facts = search_summaries(
                        conn,
                        summary_scope,
                        keywords,
                        self.summary_evidence,
                        candidate_limit,
                        since=since,
                        before=before,
                        person_ids=person_ids,
                        include_shared=person_keys is None,
                        person_for_claim=self.summary_person_for_claim,
                    )
                else:
                    facts = []
                hits.extend(
                    MemoryHit(
                        None,
                        item.recorded_at,
                        "会话事实",
                        item.text[:MAX_HIT_CHARS],
                        item.source,
                        evidence=item.evidence,
                        relevance=item.relevance,
                        _source_fingerprint=_clipped_fingerprint(item.text),
                    )
                    for item in facts
                )
            if (
                clauses
                and fact_only is not True
                and person_keys is None
                and summary_scope is not None
                and self.summary_evidence is not None
            ):
                allows = self.summary_scope_allowed or (lambda scope: scope == summary_scope)
                if allows(summary_scope):
                    matched_facts = {hit.text for hit in hits if hit.is_summary_fact}
                    paragraphs = []
                    for memory, relevance in search_summary_paragraphs(
                        conn, keywords, self.summary_evidence, allows, since=since, before=before
                    ):
                        text = memory.text[:MAX_HIT_CHARS]
                        if text in matched_facts:
                            continue
                        paragraphs.append(
                            MemoryHit(
                                None,
                                memory.recorded_at,
                                memory.actor_label,
                                text,
                                memory.source,
                                evidence=memory.evidence,
                                relevance=relevance,
                                _source_fingerprint=_clipped_fingerprint(memory.text),
                            )
                        )
                    if allows(summary_scope):
                        hits.extend(paragraphs)
            history = search_history(
                conn,
                keywords,
                candidate_limit,
                now=now,
                person_keys=person_keys,
                window_person_keys=window_person_keys,
                since=since,
                before=before,
                fact_only=fact_only,
            )
        finally:
            conn.close()
        hits.extend(
            MemoryHit.from_knowledge(record, score, sparse_score)
            for record, score, sparse_score in history
        )
        weights = (
            self._recall_weights({key: hit for hit in hits if (key := hit.recall_key)})
            if apply_retention
            else {}
        )
        hits.sort(
            key=lambda hit: (
                (hit.relevance or 1.0) * weights.get(hit.recall_key or "", 1.0),
                hit.recorded_at.timestamp() if hit.recorded_at else float("-inf"),
            ),
            reverse=True,
        )
        return hits[:limit]
