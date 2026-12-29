"""记忆检索与召回排序（D80）。"""

import asyncio
import json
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
from aureus.memory.episode_search import episode_branches
from aureus.memory.history import (
    MemoryEvidence,
    MemorySource,
    search_history,
)
from aureus.memory.index_history import MemoryHistoryIndex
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
from aureus.memory.recall_constraints import RecallConstraints
from aureus.memory.recall_ranking import lexical_order, preferred_explanation, unique_narratives
from aureus.memory.sparse import ranked_matches, search_terms
from aureus.memory.summary_protocol import SummaryScope
from aureus.memory.summary_store import (
    ScopeCheck,
    recall_scope,
    search_authorized_summaries,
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
from aureus.memory.token_index import TokenCoverage, token_coverage


def _search_extracted(
    conn: sqlite3.Connection,
    keywords: Sequence[str],
    filters: Sequence[str],
    filter_parameters: Sequence[str | int | float],
    limit: int,
) -> list[MemoryHit]:
    """查询旧版已提取的事实正文；时间线只判定来源资格并提供定位。"""
    matches = ranked_matches(keywords, "candidate")
    conn.create_function("is_message_excerpt", 2, is_message_excerpt, deterministic=True)
    rows = conn.execute(
        matches.prefix
        + f""", eligible AS (
            SELECT c.content,c.fingerprint,c.last_seen,matches.relevance,matches.sparse_score,
                   t.id AS record_id, t.timestamp AS recorded_at,
                   CASE WHEN json_type(t.metadata, '$.person_id') = 'integer'
                        THEN 'aureus:' || json_extract(t.metadata, '$.person_id') END AS person_key
            FROM matches CROSS JOIN memory_candidates c ON c.rowid = matches.entry_id
            JOIN memory_candidate_evidence e ON e.fingerprint = c.fingerprint
            JOIN timeline t ON t.id = CAST(substr(e.reference, 10) AS INTEGER)
            WHERE e.reference = 'timeline:' || t.id AND t.actor_type = 'user'
              AND t.visibility = 'user_only' AND t.event_type = '{MESSAGE_EVENT_TYPE}'
              AND c.kind IN ('fact', 'preference') AND has_knowledge_text(c.content)
              AND NOT is_message_excerpt(c.content, t.content)
        )
        SELECT eligible.*
        FROM eligible LEFT JOIN memory_edits edit ON edit.kind = 'live'
             AND edit.entry_id = eligible.record_id
        WHERE edit.edited_content IS NULL AND """
        + " AND ".join(filters)
        + " ORDER BY relevance DESC, recorded_at DESC, record_id DESC, fingerprint",
        [*matches.parameters, *filter_parameters],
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
            sparse_score=row["sparse_score"],
            owner_key=row["person_key"],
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
        owner_key=row["person_key"],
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


def _retained_source(conn: sqlite3.Connection, kind: str, key: str) -> bool:
    """A deferred reinforcement must not recreate an image removed since dispatch."""
    if kind != "history":
        return True
    source = MemorySource.decode(key)
    if (source.instance, source.role, source.table) != ("aureus", "memory", "image_occurrences"):
        return True
    return (
        conn.execute(
            "SELECT 1 FROM memory_image_occurrences WHERE id=? AND state IN ('active','pending')",
            source.key,
        ).fetchone()
        is not None
    )


class MemoryIndex(MemoryHistoryIndex):
    """用已授权的索引、会话和摘要证据计算召回结果。"""

    # Core's single thought slot and the console share this instance. A live
    # dispatch can outlast its retry delay, but never survives a process exit.
    active_summary_work: str | None = None
    on_duplicate: Callable[[MemoryHit], None] | None = None

    def token_coverage(self) -> TokenCoverage:
        """Inspect the active generation in a read-only transaction."""
        with self.read_connection() as conn:
            conn.execute("BEGIN")
            return token_coverage(conn)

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
                    if _retained_source(conn, kind, key)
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
                # Corroboration grants one bounded half-life step while it remains valid.
                # It never creates a dispatch, moves the clock or accumulates per index pass.
                weight *= reinforced_retention_weight(
                    now,
                    last_seen,
                    config.consolidation_half_life_days,
                    config.reinforcement_max_half_life_days,
                    count + int(hit.has_independent_support),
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
                results[key] = preferred_explanation(results[key], hit) if key in results else hit
                if key in seen:
                    continue
                seen.add(key)
                scores[key] = scores.get(key, 0.0) + weight / (config.rrf_k + rank)
        weights = self._recall_weights(results) if apply_retention else {}
        order = sorted(scores, key=lambda key: (-scores[key] * weights.get(key, 1.0), key))
        return unique_narratives((results[key] for key in order), limit, self.on_duplicate)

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
        summary_scope: SummaryScope | ScopeCheck | None = None,
        fact_only: bool | None = None,
        apply_retention: bool = True,
        kind: Literal["lived", "episode"] | None = None,
    ) -> list[MemoryHit]:
        """在同一次查询内召回历史与新经历，按稳定人物键和时间过滤。"""
        terms = search_terms(keywords)
        if limit <= 0 or (
            not terms and (keywords or (person_key is None and since is None and before is None))
        ):
            return []
        parameters: list[str | int | float] = []
        where: list[str] = []
        where.append("coalesce(edit.is_enabled, 1) = 1 AND NOT coalesce(edit.is_removed, 0)")
        person_keys = (person_key,) if isinstance(person_key, str) else person_key
        constraints = RecallConstraints(
            person_keys,
            window_person_keys,
            since,
            before,
            when=self._clock.now(),
            is_history=kind == "episode",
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
        elif since is not None or before is not None:
            where.append("in_source_interval(recorded_at)")
        if exclude_ids:
            where.append("record_id NOT IN (" + ",".join("?" for _ in exclude_ids) + ")")
            parameters.extend(exclude_ids)
        evidence_where = where.copy()
        evidence_parameters = parameters.copy()
        candidate_limit = limit * 3 if apply_retention else limit
        parameters.append(candidate_limit)
        matches = ranked_matches(terms, "live")
        conn = open_connection(self._db_path)
        try:
            conn.execute("BEGIN")
            conn.create_function("has_knowledge_text", 1, has_knowledge_text, deterministic=True)
            if since is not None or before is not None:
                conn.create_function(
                    "in_source_interval",
                    1,
                    lambda text: constraints.in_interval(
                        datetime.fromisoformat(text) if text else None
                    ),
                    deterministic=True,
                )
            now = self._clock.now()
            if kind == "episode":
                allows = recall_scope(self.summary_scope_allowed, summary_scope)
                branches = episode_branches(
                    conn,
                    terms,
                    constraints,
                    candidate_limit,
                    now=now,
                    check=self.summary_evidence,
                    allows=allows,
                    resolve=self.summary_person_for_claim,
                    graph_enabled=self._config.graph_recall_enabled,
                )
                if allows and recall_scope(self.summary_scope_allowed, summary_scope) is None:
                    return []
                return self.fuse_recall(*branches, limit, apply_retention=apply_retention)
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
                    matches.prefix
                    + "SELECT record_id, recorded_at, actor_label, person_key, "
                    + f"{interest} AS is_interest_change, {live_text} AS content, "
                    + f"CASE WHEN {interest} THEN event.metadata END AS interest_meta, "
                    + "event.event_type, "
                    + f"CASE WHEN {LIVED_SQL} THEN event.metadata END AS episode_meta, "
                    + "edit.edited_content IS NOT NULL AS is_edited, "
                    + matches.scores
                    + " FROM "
                    + matches.source("memory_index", "memory_index.rowid")
                    + " JOIN timeline event ON event.id = memory_index.record_id "
                    + "LEFT JOIN memory_edits AS edit "
                    + "ON edit.kind = 'live' AND edit.entry_id = memory_index.rowid "
                    + f"WHERE has_knowledge_text({live_text}) "
                    + f"AND {eligible_event(conn)} "
                    + f"AND NOT ({is_non_memory_event('event.event_type')}) AND "
                    + " AND ".join(where)
                    + " ORDER BY relevance DESC, recorded_at DESC, sparse_score, "
                    + "CAST(record_id AS INTEGER) DESC LIMIT ?",
                    [*matches.parameters, *parameters],
                ).fetchall()
                if has_timeline
                else []
            )
            hits = [_live_hit(row) for row in rows]
            if kind == "lived":
                if terms and apply_retention:
                    hits = self.rank_recalled(hits)
                return hits[:limit]
            if has_timeline and terms and fact_only is not False and include_user_extractions:
                hits.extend(
                    _search_extracted(
                        conn,
                        keywords,
                        evidence_where,
                        evidence_parameters,
                        candidate_limit,
                    )
                )
            allows = recall_scope(self.summary_scope_allowed, summary_scope)
            if (
                fact_only is not False
                and allows is not None
                and (person_keys is None or (person_keys and self.summary_person_for_claim))
                and self.summary_evidence is not None
            ):
                facts = search_authorized_summaries(
                    conn,
                    terms,
                    self.summary_evidence,
                    allows,
                    candidate_limit,
                    constraints=constraints,
                    person_for_claim=self.summary_person_for_claim,
                )
                if recall_scope(self.summary_scope_allowed, summary_scope) is None:
                    facts = []
                hits.extend(
                    MemoryHit(
                        None,
                        item.recorded_at,
                        "过往会话事实" if constraints.dated else "会话事实",
                        item.text[:MAX_HIT_CHARS],
                        item.source,
                        evidence=item.evidence,
                        relevance=item.relevance,
                        sparse_score=item.sparse_score,
                        owner_key=item.owner_key,
                        is_shared_fact=item.is_shared_fact,
                        has_independent_support=item.has_independent_support,
                        _source_fingerprint=_clipped_fingerprint(item.text),
                    )
                    for item in facts
                )
            if (
                fact_only is not True
                and person_keys is None
                and allows is not None
                and self.summary_evidence is not None
            ):
                paragraphs = []
                for memory, relevance, sparse_score in search_summary_paragraphs(
                    conn,
                    terms,
                    self.summary_evidence,
                    allows,
                    limit=candidate_limit,
                    constraints=constraints,
                    person_for_claim=self.summary_person_for_claim,
                ):
                    text = memory.text[:MAX_HIT_CHARS]
                    paragraphs.append(
                        MemoryHit(
                            None,
                            memory.recorded_at,
                            memory.actor_label,
                            text,
                            memory.source,
                            evidence=memory.evidence,
                            relevance=relevance,
                            sparse_score=sparse_score,
                            _source_fingerprint=_clipped_fingerprint(memory.text),
                        )
                    )
                if recall_scope(self.summary_scope_allowed, summary_scope) is not None:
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
        lexical_order(hits, weights)
        return unique_narratives(hits, limit, self.on_duplicate)
