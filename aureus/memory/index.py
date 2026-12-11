"""记忆检索与召回排序（D80）。"""

import asyncio
import re
import sqlite3
from collections.abc import Callable, Collection, Iterable, Sequence
from contextlib import closing
from datetime import datetime

from aureus.common.sqlite import (
    open_connection,
    write_transaction,
)
from aureus.common.write_queue import WritePriority
from aureus.memory.consolidation import (
    feedback_weight,
    reinforced_retention_weight,
    retention_weight,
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
from aureus.memory.index_summary import MemorySummaryIndex
from aureus.memory.knowledge_vectors import (
    vector_available,
)
from aureus.memory.message_boundary import (
    MESSAGE_EVENT_TYPE,
    has_knowledge_text,
    is_message_excerpt,
    is_non_memory_event,
)
from aureus.memory.sparse import keyword_conditions, relevance_expression
from aureus.memory.summary_protocol import SummaryScope
from aureus.memory.summary_store import (
    knowledge_summaries,
    search_authorized_summaries,
    search_summaries,
)


def _search_extracted(
    conn: sqlite3.Connection,
    keywords: Sequence[str],
    filters: Sequence[str],
    filter_parameters: Sequence[str | int | float],
    now: datetime,
    half_life_days: float,
    limit: int,
) -> list[MemoryHit]:
    """查询旧版已提取的事实正文；时间线只判定来源资格并提供定位。"""
    aliases, terms = keyword_conditions(keywords, "memory_extracted_fts", "rowid")
    conn.create_function("retention_weight", 3, retention_weight, deterministic=True)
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
        SELECT eligible.*, words * retention_weight(?, last_seen, ?) AS relevance
        FROM eligible LEFT JOIN memory_edits edit ON edit.kind = 'live'
             AND edit.entry_id = eligible.record_id
        WHERE edit.edited_content IS NULL AND """
        + " AND ".join(filters)
        + " ORDER BY relevance DESC, recorded_at DESC, record_id DESC, fingerprint",
        [*terms, *terms, now.timestamp(), half_life_days, *filter_parameters],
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
        )
        if len(hits) == limit:
            break
    return list(hits.values())


class MemoryIndex(MemorySummaryIndex):
    """用已授权的索引、会话和摘要证据计算召回结果。"""

    def recall_reinforcement_change(
        self,
        sources: Iterable[str],
        *,
        rating: str | None = None,
        previous: str | None = None,
        feedback: bool = False,
    ) -> Callable[[sqlite3.Connection], None] | None:
        """记录真实投递或人工评价，撤销时恢复票数。"""
        if not self._config.reinforcement_enabled and not feedback:
            return None
        keys = [
            (kind, key)
            for key in dict.fromkeys(sources)
            if (kind := self._reinforce_kind(MemorySource.decode(key))) is not None
        ]
        if not keys:
            return None
        count = int(self._config.reinforcement_enabled and (not feedback or rating == "useful"))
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
        """按已投递回复引用强化派生记忆。"""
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
        keys = {
            key: kind
            for key, hit in hits.items()
            if hit.source is not None and (kind := self._reinforce_kind(hit.source)) is not None
        }
        if not keys or not (config.recall_feedback_enabled or config.reinforcement_enabled):
            return {}
        now = self._clock.now().timestamp()
        result: dict[str, float] = {}
        with closing(open_connection(self._db_path, read_only=True)) as conn:
            if not vector_available(conn):
                return {}
            for key, kind in keys.items():
                row = conn.execute(
                    "SELECT * FROM memory_reinforcement WHERE item_kind=? AND item_key=?",
                    (kind, key),
                ).fetchone()
                weight = (
                    feedback_weight(row["useful_votes"], row["not_useful_votes"])
                    if (row is not None and config.recall_feedback_enabled)
                    else 1.0
                )
                timestamp = hits[key].recorded_at
                if config.reinforcement_enabled and timestamp is not None:
                    weight *= reinforced_retention_weight(
                        now,
                        max(timestamp.timestamp(), row["last_reinforced_at"] if row else 0),
                        config.consolidation_half_life_days,
                        config.reinforcement_max_half_life_days,
                        row["reinforce_count"] if row else 0,
                    )
                result[key] = weight
        return result

    def fuse_recall(
        self,
        sparse: Sequence[MemoryHit],
        vector: Sequence[MemoryHit],
        graph: Sequence[MemoryHit],
        limit: int,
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
                key = hit.source.encode() if hit.source else f"timeline:{hit.record_id}"
                if key in seen:
                    continue
                seen.add(key)
                results.setdefault(key, hit)
                scores[key] = scores.get(key, 0.0) + weight / (config.rrf_k + rank)
        weights = self._recall_weights(results)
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
    ) -> list[MemoryHit]:
        """在同一次查询内召回历史与新经历，按稳定人物键和时间过滤。"""
        clauses, terms = effective_keyword_conditions(
            keywords, "memory_index", "memory_index.rowid", "memory_index.content"
        )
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
        if since is not None:
            where.append("julianday(recorded_at) >= julianday(?)")
            parameters.append(since.isoformat())
        if before is not None:
            where.append("julianday(recorded_at) < julianday(?)")
            parameters.append(before.isoformat())
        if exclude_ids:
            where.append("record_id NOT IN (" + ",".join("?" for _ in exclude_ids) + ")")
            parameters.extend(exclude_ids)
        evidence_where = where[1:] if clauses else where
        evidence_parameters = parameters[len(terms) :]
        parameters.append(limit)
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
            live_kind = ""
            if fact_only is not None:
                live_kind = (
                    "AND event.event_type = 'interest_changed' "
                    if fact_only
                    else "AND event.event_type <> 'interest_changed' "
                )
            rows = (
                conn.execute(
                    rank_prefix
                    + "SELECT record_id, recorded_at, actor_label, "
                    + "coalesce(edit.edited_content, content) AS content, "
                    + relevance_expression(clauses)
                    + f" AS relevance, {score} AS sparse_score "
                    + "FROM memory_index LEFT JOIN memory_edits AS edit "
                    + "ON edit.kind = 'live' AND edit.entry_id = memory_index.rowid WHERE "
                    + "has_knowledge_text(coalesce(edit.edited_content, content)) AND "
                    + "EXISTS (SELECT 1 FROM timeline event "
                    + "WHERE event.id = memory_index.record_id "
                    + live_kind
                    + f"AND NOT ({is_non_memory_event('event.event_type')})) AND "
                    + " AND ".join(where)
                    + " ORDER BY relevance DESC, recorded_at DESC, sparse_score, "
                    + "CAST(record_id AS INTEGER) DESC LIMIT ?",
                    [*rank_parameters, *terms, *parameters],
                ).fetchall()
                if has_timeline
                else []
            )
            hits = [
                MemoryHit(
                    int(row["record_id"]),
                    datetime.fromisoformat(row["recorded_at"]),
                    row["actor_label"],
                    row["content"][:MAX_HIT_CHARS],
                    relevance=row["relevance"],
                    sparse_score=row["sparse_score"],
                )
                for row in rows
            ]
            if (
                has_timeline
                and clauses
                and fact_only is not False
                and include_user_extractions
                and self._config.consolidation_enabled
                and self._config.consolidation_extract_enabled
            ):
                hits.extend(
                    _search_extracted(
                        conn,
                        keywords,
                        evidence_where,
                        evidence_parameters,
                        now,
                        self._config.consolidation_half_life_days,
                        limit,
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
                and self._config.consolidation_enabled
                and self._config.consolidation_extract_enabled
            ):
                if self.summary_scope_allowed is not None and self.summary_scope_allowed(
                    summary_scope
                ):
                    facts = search_authorized_summaries(
                        conn,
                        keywords,
                        self.summary_evidence,
                        self.summary_scope_allowed,
                        limit,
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
                        limit,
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
                    )
                    for item in facts
                )
            if (
                clauses
                and fact_only is not True
                and person_keys is None
                and summary_scope is not None
                and self.summary_evidence is not None
                and self._config.consolidation_enabled
                and self._config.consolidation_extract_enabled
            ):
                allows = self.summary_scope_allowed or (lambda scope: scope == summary_scope)
                if allows(summary_scope):
                    matched_facts = {hit.text for hit in hits if hit.is_summary_fact}
                    paragraphs = []
                    for kind, memory in knowledge_summaries(conn, self.summary_evidence, allows):
                        stamp = memory.recorded_at
                        text = memory.text[:MAX_HIT_CHARS]
                        if kind != "summary" or text in matched_facts or stamp is None:
                            continue
                        if (since and stamp < since) or (before and stamp >= before):
                            continue
                        relevance = sum(
                            word.casefold() in memory.text.casefold() for word in keywords
                        )
                        if relevance:
                            paragraphs.append(
                                MemoryHit(
                                    None,
                                    stamp,
                                    memory.actor_label,
                                    text,
                                    memory.source,
                                    evidence=memory.evidence,
                                    relevance=relevance,
                                )
                            )
                    if allows(summary_scope):
                        hits.extend(paragraphs)
            history = search_history(
                conn,
                keywords,
                limit,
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
            MemoryHit(
                None,
                record.recorded_at,
                record.actor_label,
                record.text[:MAX_HIT_CHARS],
                record.source,
                record.time_precision,
                record.evidence,
                score,
                sparse_score,
            )
            for record, score, sparse_score in history
        )
        hits.sort(
            key=lambda hit: (
                hit.relevance,
                hit.recorded_at.timestamp() if hit.recorded_at else float("-inf"),
            ),
            reverse=True,
        )
        return hits[:limit]
