"""记忆全文索引：只管增量保存和检索，内容由调用方决定（D80）。"""

import asyncio
import sqlite3
from collections.abc import Callable, Collection, Iterable, Iterator, Sequence
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, BinaryIO

from aureus.common import Clock, MemoryConfig, SystemClock
from aureus.common.sqlite import (
    ReadOnlyConnectionPool,
    open_connection,
    write_connection,
    write_transaction,
)
from aureus.common.write_queue import DatabaseWriteQueue, WritePriority
from aureus.memory import bundles
from aureus.memory.bundle_closure import BundleProfileSource
from aureus.memory.bundle_export import export_knowledge, generate_bundle
from aureus.memory.bundle_format import BundleMode, ContentLevel
from aureus.memory.bundle_images import read_bundle_image
from aureus.memory.bundle_sources import (
    EXPORT_TABLES,
    BundleSource,
    list_bundle_sources,
    open_bundle_sources,
    register_bundle_source,
)
from aureus.memory.bundles import BundlePeople
from aureus.memory.consolidation import (
    CandidateKind,
    ConsolidationBatch,
    ConsolidationItem,
    DerivedCandidate,
    feedback_weight,
    open_consolidation,
    read_batch,
    read_candidates,
    reinforced_retention_weight,
    retention_weight,
    save_batch,
)
from aureus.memory.correction import (
    CorrectionOperation,
    may_view_correction,
    rollback_correction,
    visible_operations,
)
from aureus.memory.edits import (
    MemoryKind,
    effective_keyword_conditions,
    effective_ranked_matches,
    open_edits,
    write_edit,
)
from aureus.memory.flow import MemoryEvent, MemoryEventType, browse_flow, open_flow, publish_events
from aureus.memory.graph import (
    MemoryGraph,
    MemoryGraphSource,
    collect_graph_batch_members,
    put_graph_sources,
    read_graph,
)
from aureus.memory.graph_access import (
    GraphAccess,
    MemoryGraphDisplay,
    open_graph_access,
    save_graph_batch,
)
from aureus.memory.graph_query import (
    MAX_GRAPH_PAGE_SIZE,
    MemoryGraphItem,
    MemoryGraphPage,
    graph_detail,
    query_graph,
)
from aureus.memory.graph_recall import search_graph_relations
from aureus.memory.history import (
    HistoricalMemory,
    MemoryEvidence,
    MemorySource,
    browse_history,
    count_history_sources,
    decode_history_row,
    open_history,
    publish_history,
    read_history,
    search_history,
)
from aureus.memory.inspection import LiveMemoryInspection, inspect_live_memory
from aureus.memory.knowledge_vectors import (
    KnowledgeItem,
    find_vectors,
    missing_items,
    store_vectors,
    vector_available,
)
from aureus.memory.lifecycle import (
    LifecycleAction,
    LifecycleOperation,
    change_plan,
    open_lifecycle,
    operation_history,
    preview_change,
    recallable_summary_versions,
)
from aureus.memory.message_boundary import (
    MESSAGE_EVENT_TYPE,
    NON_INDEXED_EVENT_TYPES,
    is_message_event,
    is_message_excerpt,
)
from aureus.memory.removal_operations import (
    MemoryRemovalOperation,
    browse_removal_operations,
    open_removal_operations,
)
from aureus.memory.resources import (
    browse_text_resources,
    migrated_person_clues,
    set_resources_removed,
)
from aureus.memory.sparse import keyword_conditions, relevance_expression
from aureus.memory.summary_protocol import PreviousFact, SummaryDelta, SummaryScope, SummaryWindow
from aureus.memory.summary_store import (
    EvidenceCheck,
    PersonForClaim,
    ScopeCheck,
    WindowCheck,
    knowledge_summaries,
    open_summaries,
    previous_summary,
    profile_refresh_facts,
    save_summary,
    search_authorized_summaries,
    search_summaries,
    summary_cursor,
    summary_detail,
)
from aureus.memory.transfer import export_archive, import_archive
from aureus.timeline import TimelineDatabase, TimelineQuery, TimelineRecord, VisibilityScope

# D80 第 4 条：单条记忆交给回复器时的正文上限。
MAX_HIT_CHARS = 180
_MAX_GRAPH_REPLY_HITS = 2
_READ_CONNECTION_LIMIT = 2
_LIVE_INDEX_SCHEMA = """
    CREATE VIRTUAL TABLE IF NOT EXISTS memory_index USING fts5(
        content, actor_label UNINDEXED, record_id UNINDEXED,
        recorded_at UNINDEXED, visibility UNINDEXED, person_key UNINDEXED,
        tokenize = 'trigram'
    )
"""


def _open_live_index(conn: sqlite3.Connection) -> None:
    """让全文条目的行号等于时间线序号，整理游标可跨重建使用。"""
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(memory_index)")}
        state_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(memory_index_state)")
        }
        if "person_key" not in columns or not state_columns:
            # 派生表从时间线重建，已提交的整理游标随原件保留。
            conn.execute("DROP TABLE IF EXISTS memory_index")
            conn.execute("DROP TABLE IF EXISTS memory_index_state")
            conn.execute(_LIVE_INDEX_SCHEMA)
            conn.execute("""
                CREATE TABLE memory_index_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1), indexed_through INTEGER NOT NULL,
                    stable_rowid INTEGER NOT NULL DEFAULT 1
                )
            """)
        elif "stable_rowid" not in state_columns:
            conn.execute("ALTER TABLE memory_index RENAME TO memory_index_previous")
            conn.execute(_LIVE_INDEX_SCHEMA)
            conn.execute("""
                INSERT INTO memory_index(rowid, content, actor_label, record_id,
                                         recorded_at, visibility, person_key)
                SELECT record_id, content, actor_label, record_id,
                       recorded_at, visibility, person_key FROM memory_index_previous
            """)
            conn.execute("DROP TABLE memory_index_previous")
            conn.execute(
                "ALTER TABLE memory_index_state ADD COLUMN stable_rowid INTEGER NOT NULL DEFAULT 1"
            )
        conn.execute(
            "INSERT INTO memory_index_state(id, indexed_through) VALUES (1, 0) "
            "ON CONFLICT(id) DO NOTHING"
        )


@dataclass(frozen=True)
class MemoryEntry:
    """心跳决定要收进索引的正文和称呼。"""

    actor_label: str
    text: str
    person_key: str | None = None


@dataclass(frozen=True)
class MemoryHit:
    """带来源和时刻的检索结果；正文已按 D80 截短。"""

    record_id: int | None
    recorded_at: datetime | None
    actor_label: str
    text: str
    source: MemorySource | None = None
    time_precision: str | None = None
    evidence: tuple[MemoryEvidence, ...] = ()
    relevance: float = 0
    sparse_score: float = 0.0
    is_enabled: bool = True
    is_recallable: bool = True
    original_text: str | None = None

    @property
    def requires_summary_recheck(self) -> bool:
        """派生总结材料在发出前需重核其平台证据。"""
        return self.source is not None and self.source.table in ("summary_facts", "summary_deltas")

    @property
    def is_summary_fact(self) -> bool:
        """是否来自需要在对话消费时重验的增量事实。"""
        return self.source is not None and self.source.table == "summary_facts"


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
              AND c.kind IN ('fact', 'preference') AND NOT is_message_excerpt(c.content, t.content)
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


class MemoryIndex:
    """可重建的 FTS5 trigram 索引；不解释事件、不改时间线。"""

    def __init__(
        self,
        db_path: Path,
        timeline: TimelineDatabase,
        clock: Clock | None = None,
        *,
        config: MemoryConfig | None = None,
        bundle_attachment_root: Path | None = None,
        write_queue: DatabaseWriteQueue | None = None,
        profile_summaries: Callable[[], list[tuple[int, str, str]]] | None = None,
    ) -> None:
        self._db_path, self._timeline = db_path, timeline
        self._read_pool = ReadOnlyConnectionPool(db_path, max_connections=_READ_CONNECTION_LIMIT)
        self._clock = clock if clock is not None else SystemClock()
        self._config = config or MemoryConfig()
        self._bundle_attachment_root = bundle_attachment_root
        self._write_queue = write_queue
        self._profile_summaries = profile_summaries
        self._conn: sqlite3.Connection | None = None
        self.graph_display = MemoryGraphDisplay(db_path, self._clock)
        self.summary_evidence: EvidenceCheck | None = None
        self.summary_scope_allowed: ScopeCheck | None = None
        self.summary_person_for_claim: PersonForClaim | None = None

    def open(self) -> None:
        """创建派生表；SQLite 不支持 trigram 时抛 sqlite3.Error。"""
        if self._conn is not None:
            return
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with write_connection(self._db_path, operation="memory.index_schema") as conn:
            open_history(conn)
            _open_live_index(conn)
            open_edits(conn)
            open_graph_access(conn)
            bundles.open_bundles(conn)
            open_bundle_sources(conn)
            open_removal_operations(conn)
            open_consolidation(conn)
            open_summaries(conn)
            open_lifecycle(conn)
            open_flow(conn)
        connection = open_connection(self._db_path, read_only=True)
        try:
            self._read_pool.open()
        except BaseException:
            connection.close()
            raise
        self._conn = connection

    def close(self) -> None:
        """关闭本实例的只读连接池和常驻的记忆原件连接。"""
        try:
            self._read_pool.close()
        finally:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def index_more(
        self, limit: int, describe: Callable[[TimelineRecord], MemoryEntry | None]
    ) -> int:
        """最多看 limit 条；正文与进度同批提交，异常回滚并往外抛。"""
        if self._conn is None:
            raise RuntimeError("记忆索引还没有打开")
        with write_transaction(self._db_path, operation="memory.index_more") as conn:
            # 同步维护与拍内索引各用自己的连接；先拿写锁再读游标，避免重复索引。
            through = conn.execute("SELECT indexed_through FROM memory_index_state WHERE id = 1")
            records = self._timeline.query(
                TimelineQuery(since_id=through.fetchone()[0], limit=limit)
            )
            if not records:
                return 0
            for record in records:
                if record.event_type in NON_INDEXED_EVENT_TYPES:
                    continue
                entry = describe(record)
                if entry is not None:
                    conn.execute(
                        "INSERT INTO memory_index "
                        "(rowid, content, actor_label, record_id, recorded_at, "
                        "visibility, person_key) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (
                            record.id,
                            entry.text,
                            entry.actor_label,
                            record.id,
                            record.timestamp.isoformat(),
                            record.visibility.value,
                            entry.person_key,
                        ),
                    )
            conn.execute(
                "UPDATE memory_index_state SET indexed_through = ? WHERE id = 1",
                (records[-1].id,),
            )
        return len(records)

    async def async_index_more(
        self, limit: int, describe: Callable[[TimelineRecord], MemoryEntry | None]
    ) -> int:
        """在工作线程推进索引，描述函数也只能用该线程自己的连接。"""
        return await asyncio.to_thread(self.index_more, limit, describe)

    def publish(
        self,
        records: Iterable[HistoricalMemory],
        *,
        snapshot: tuple[str, str] | None = None,
        graph_sources: Iterable[MemoryGraphSource] = (),
        bundle_origin: str = "",
    ) -> int:
        """写入长期记忆原件及派生索引，保留归档记录。"""
        if self._conn is None:
            raise RuntimeError("记忆索引还没有打开")
        published: set[str] = set()
        portable: set[str] = set()

        def published_records() -> Iterator[HistoricalMemory]:
            for record in records:
                if snapshot is not None and record.source.role == "memory":
                    published.add(record.source.encode())
                    if (
                        record.source.instance == snapshot[0]
                        and record.source.table in EXPORT_TABLES
                    ):
                        portable.add(record.source.encode())
                yield record

        with write_transaction(self._db_path, operation="memory.publish") as conn:
            written = publish_history(conn, published_records(), snapshot)
            if snapshot is None:
                put_graph_sources(conn, graph_sources)
            else:
                projected = tuple(graph_sources)
                put_graph_sources(conn, projected)
                members = collect_graph_batch_members(snapshot[0], published, projected)
                save_graph_batch(conn, snapshot, members)
                register_bundle_source(conn, snapshot[0], portable, bundle_origin)
        return written

    def read_graph(self, *, allowed_sources: Collection[MemorySource] | GraphAccess) -> MemoryGraph:
        """显式获准的原件范围内读取图来源；不初始化、扩权或推测关系。"""
        return read_graph(self._db_path, allowed_sources=allowed_sources, now=self._clock.now())

    def query_graph(
        self,
        *,
        allowed_sources: Collection[MemorySource] | GraphAccess,
        query: str = "",
        neighbor_of: MemorySource | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> MemoryGraphPage:
        """只读查询获准的实体和关系；页参数越界时抛 ValueError。"""
        if offset < 0 or not 1 <= limit <= MAX_GRAPH_PAGE_SIZE:
            raise ValueError(f"关系图分页要求 offset 非负、limit 为 1 至 {MAX_GRAPH_PAGE_SIZE}")
        graph = self.read_graph(allowed_sources=allowed_sources)
        return query_graph(graph, query=query, neighbor_of=neighbor_of, offset=offset, limit=limit)

    def graph_detail(
        self, source: MemorySource, *, allowed_sources: Collection[MemorySource] | GraphAccess
    ) -> MemoryGraphItem | None:
        """只读获准原件的图详情；未授权、失效或未知来源均返回 None。"""
        return graph_detail(self.read_graph(allowed_sources=allowed_sources), source)

    def search_graph_recall(
        self,
        keywords: Sequence[str],
        limit: int,
        *,
        summary_scope: SummaryScope | None = None,
    ) -> list[MemoryHit]:
        """后台读取有限的内部关系和证据，不初始化任何图表。"""
        if not self._config.graph_recall_enabled or limit <= 0:
            return []
        with closing(open_connection(self._db_path)) as conn:
            conn.execute("BEGIN")
            records = search_graph_relations(
                conn,
                keywords,
                min(limit, _MAX_GRAPH_REPLY_HITS),
                now=self._clock.now(),
                max_chars=MAX_HIT_CHARS,
                check=self.summary_evidence,
                allows=(self.summary_scope_allowed or (lambda scope: scope == summary_scope))
                if summary_scope is not None
                and (
                    self.summary_scope_allowed is None or self.summary_scope_allowed(summary_scope)
                )
                else None,
            )
        return [
            MemoryHit(
                None,
                item.recorded_at,
                item.actor_label,
                item.text[:MAX_HIT_CHARS],
                item.source,
                evidence=item.evidence,
            )
            for item in records
        ]

    @staticmethod
    def _reinforce_kind(source: MemorySource) -> str | None:
        return (
            {
                "summary_facts": "fact",
                "summary_deltas": "summary",
                "extracted_facts": "candidate",
            }.get(source.table)
            if source.instance == "aureus"
            else None
        )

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

    def _knowledge_items(
        self,
        conn: sqlite3.Connection,
        summary_scope: SummaryScope | None,
    ) -> Iterator[KnowledgeItem]:
        point = self._clock.now().timestamp()
        rows = conn.execute(
            """SELECT h.*, coalesce(edit.edited_content, h.content) AS effective_content
            FROM memory_history h LEFT JOIN memory_edits edit
                ON edit.kind='history' AND edit.entry_id=h.id
            WHERE json_extract(h.source_key, '$[2]') = 'paragraphs'
                AND h.status = 'active'
                AND (h.valid_from IS NULL OR h.valid_from <= ?)
                AND (h.valid_to IS NULL OR h.valid_to > ?)
                AND coalesce(edit.is_enabled, 1) AND NOT coalesce(edit.is_removed, 0)
                AND NOT coalesce(edit.is_bundle_removed, 0) ORDER BY h.id""",
            (point, point),
        )
        for row in rows:
            yield KnowledgeItem(
                "history", replace(decode_history_row(row), text=row["effective_content"])
            )
        allows, check = self.summary_scope_allowed, self.summary_evidence
        if check is not None and (allows is not None or summary_scope is not None):
            for kind, memory in knowledge_summaries(
                conn,
                check,
                allows or (lambda source_scope: source_scope == summary_scope),
            ):
                yield KnowledgeItem(kind, memory)
        if (
            self._config.consolidation_enabled
            and conn.execute("SELECT 1 FROM sqlite_schema WHERE name='timeline'").fetchone()
            is not None
        ):
            for candidate in read_candidates(
                conn, point, self._config.consolidation_half_life_days, -1
            ):
                timestamp = (
                    datetime.fromtimestamp(candidate.last_seen, UTC)
                    if candidate.last_seen is not None
                    else None
                )
                yield KnowledgeItem(
                    "candidate",
                    HistoricalMemory(
                        MemorySource(
                            "aureus", "memory", "extracted_facts", (candidate.fingerprint,)
                        ),
                        candidate.text,
                        "整理记忆",
                        recorded_at=timestamp,
                        evidence=tuple(
                            MemoryEvidence("derived_source", source)
                            for source in candidate.evidence
                        ),
                    ),
                )

        if self._profile_summaries is not None:
            for person_id, name, summary in self._profile_summaries():
                yield KnowledgeItem(
                    "profile",
                    HistoricalMemory(
                        MemorySource("aureus", "people", "profile_summary", (person_id,)),
                        summary,
                        name,
                        person_key=f"aureus:{person_id}",
                    ),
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
                self._knowledge_items(conn, None),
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
        summary_scope: SummaryScope | None = None,
        fact_only: bool | None = None,
        include_user_extractions: bool = True,
    ) -> list[MemoryHit]:
        """只召回所选空间中当前内容和启用状态仍匹配的知识。"""
        if not self._config.knowledge_vector_enabled or limit <= 0:
            return []
        with closing(open_connection(self._db_path, read_only=True)) as conn:
            conn.execute("BEGIN")
            if not vector_available(conn):
                return []
            items = (
                item
                for item in self._knowledge_items(conn, summary_scope)
                if (fact_only is None or (item.kind in ("fact", "candidate")) == fact_only)
                and (include_user_extractions or item.kind != "candidate")
                and (summary_scope is not None or item.kind not in ("summary", "fact"))
            )
            matches = find_vectors(conn, space, query, items, limit)
        return [
            MemoryHit(
                None,
                item.recorded_at,
                item.actor_label,
                item.text[:MAX_HIT_CHARS],
                item.source,
                item.time_precision,
                item.evidence,
                score,
            )
            for item, score in matches
        ]

    def get_history(self, source: MemorySource) -> HistoricalMemory | None:
        """读指定记忆原件及证据，包括归档记录但不读取平台消息。"""
        if self._conn is None:
            raise RuntimeError("记忆索引还没有打开")
        return read_history(self._conn, source)

    def consolidation_batch(self, size: int) -> ConsolidationBatch | None:
        """在后台连接中查是否累积满一批待整理的原件。"""
        with closing(open_connection(self._db_path)) as conn:
            return read_batch(conn, size)

    def summary_reference(
        self, scope: SummaryScope
    ) -> tuple[int, tuple[str, ...], tuple[PreviousFact, ...]]:
        """在同一只读快照获取会话游标与当前已采纳参考。"""
        check = self.summary_evidence
        with closing(open_connection(self._db_path)) as conn:
            conn.execute("BEGIN")
            cursor = summary_cursor(conn, scope)
            summaries, facts = previous_summary(conn, scope, check) if check else ((), ())
            return cursor, summaries, facts

    def _commit_summary(
        self,
        conn: sqlite3.Connection,
        window: SummaryWindow,
        delta: SummaryDelta,
        check_window: WindowCheck,
    ) -> bool:
        check = self.summary_evidence
        return check is not None and save_summary(
            conn,
            window,
            delta,
            self._clock.now(),
            check_window,
            check,
            audit_corrections=self._config.auto_correction_enabled,
            person_for_claim=self.summary_person_for_claim,
        )

    def commit_summary(
        self, window: SummaryWindow, delta: SummaryDelta, check_window: WindowCheck
    ) -> bool:
        """整批写入派生事实及来源；没有授权读取器时不推进游标。"""
        with write_transaction(self._db_path, operation="memory.commit_summary") as conn:
            return self._commit_summary(conn, window, delta, check_window)

    async def async_commit_summary(
        self,
        window: SummaryWindow,
        delta: SummaryDelta,
        check_window: WindowCheck,
    ) -> bool:
        """生产运行的记忆总结经专用写队列提交。"""
        if self._write_queue is None:
            return await asyncio.to_thread(self.commit_summary, window, delta, check_window)
        return await asyncio.wrap_future(
            self._write_queue.submit(
                "memory.commit_summary",
                WritePriority.BACKGROUND,
                lambda conn: self._commit_summary(conn, window, delta, check_window),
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

    def browse_history(
        self,
        query: str,
        status: str,
        offset: int,
        limit: int,
        *,
        recall: str = "",
        source_table: str = "",
        omit_image_type: str = "",
    ) -> list[HistoricalMemory]:
        """按入库顺序浏览历史原件，保留原记录与证据。"""
        rows, _total = self.browse_history_page(
            query,
            status,
            offset,
            limit,
            recall=recall,
            source_table=source_table,
            omit_image_type=omit_image_type,
        )
        return rows

    def browse_history_page(
        self,
        query: str,
        status: str,
        offset: int,
        limit: int,
        *,
        recall: str = "",
        source_table: str = "",
        omit_image_type: str = "",
    ) -> tuple[list[HistoricalMemory], int]:
        """返回历史原件当前页和筛选后的总条数。"""
        with self._read_pool.connection() as conn:
            return browse_history(
                conn,
                query,
                status,
                offset,
                limit,
                now=self._clock.now(),
                recall=recall,
                source_table=source_table,
                omit_image_type=omit_image_type,
            )

    def count_history_sources(self) -> dict[str, int]:
        """按原来源统计已迁入的记忆。"""
        with self._read_pool.connection() as conn:
            return count_history_sources(conn)

    def inspect_live(self, visibility: VisibilityScope) -> LiveMemoryInspection:
        """核对指定可见范围内、原件仍在的本地文字索引。"""
        return inspect_live_memory(self._db_path, visibility)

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
            )

    def migrated_person_clues(self, subjects: Sequence[tuple[str, str]]) -> list[str]:
        """取维护接口可展示的已绑定迁入事实；不走正文搜索或召回。"""
        if not subjects:
            return []
        with self._read_pool.connection() as conn:
            return migrated_person_clues(conn, subjects, self._clock.now())

    @property
    def database_path(self) -> Path:
        """返回与纠错审计共用的本地数据库路径。"""
        return self._db_path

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
        return profile_refresh_facts(
            connection, person_id, *access, resolve, fact_ids, historical=historical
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

    def recent_reflection_material(self) -> tuple[HistoricalMemory, ...]:
        """取近 24 小时内当前获准、仍有原件的摘要和事实正文。"""
        allows, check = self.summary_scope_allowed, self.summary_evidence
        if allows is None or check is None:
            return ()
        now = self._clock.now().astimezone(UTC)
        with self._read_pool.connection() as conn:
            conn.execute("BEGIN")
            return tuple(
                memory
                for _, memory in knowledge_summaries(
                    conn, check, allows, since=now - timedelta(hours=24), through=now
                )
            )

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
                    for hit in search_authorized_summaries(
                        conn, terms, check, allows, limit, since=None, before=None
                    )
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
        self, hits: Sequence[MemoryHit], target: SummaryScope | None
    ) -> list[MemoryHit]:
        """规划之后再次核对已选会话事实，不把撤权的材料送给回复器。"""
        if not any(hit.requires_summary_recheck for hit in hits):
            return list(hits)
        allows, check = self.summary_scope_allowed, self.summary_evidence
        if allows is None or check is None or target is None or not allows(target):
            return [hit for hit in hits if not hit.requires_summary_recheck]
        with closing(open_connection(self._db_path)) as conn:
            conn.execute("BEGIN")
            verified = []
            for hit in hits:
                if not hit.requires_summary_recheck or hit.source is None:
                    verified.append(hit)
                    continue
                if hit.is_summary_fact:
                    row = summary_detail(conn, hit.source, allows, check)
                    valid = (
                        row is not None
                        and row.is_recallable
                        and row.text[:MAX_HIT_CHARS] == hit.text
                    )
                else:
                    valid = any(
                        candidate.source == hit.source
                        and candidate.text[:MAX_HIT_CHARS] == hit.text
                        for kind, candidate in knowledge_summaries(conn, check, allows)
                        if kind == "summary"
                    )
                if valid:
                    verified.append(hit)
            if not allows(target):
                return [hit for hit in verified if not hit.requires_summary_recheck]
            return verified

    def set_resources_removed(
        self, targets: Sequence[tuple[MemoryKind, int]], removed: bool
    ) -> bool:
        """原子移除或恢复所选文字记忆，不修改正文覆盖或原召回状态。"""
        return set_resources_removed(
            self._db_path,
            targets,
            removed,
            self._clock.now(),
            record_operation=self._config.removal_operations_enabled,
        )

    def browse_removal_operations(
        self, visibility: VisibilityScope, offset: int, limit: int
    ) -> tuple[list[MemoryRemovalOperation], int] | None:
        """查询可见的操作摘要；关闭记录时不读库。"""
        if not self._config.removal_operations_enabled:
            return None
        return browse_removal_operations(self._db_path, visibility, offset, limit)

    def publish_events(self, events: Iterable[MemoryEvent], snapshot: tuple[str, str]) -> int:
        """从相同迁入快照追加缺失的事件，保留原记忆。"""
        with write_transaction(self._db_path, operation="memory.publish_events") as conn:
            return publish_events(conn, events, snapshot)

    def browse_flow(
        self,
        offset: int,
        limit: int,
        *,
        event_type: MemoryEventType | None = None,
        conversation: str = "",
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> tuple[list[MemoryEvent], list[str]]:
        """读取按原发生时间排序的长期记忆事件和有依据的会话。"""
        rows, conversations, _total = self.browse_flow_page(
            offset, limit, event_type=event_type, conversation=conversation, start=start, end=end
        )
        return rows, conversations

    def browse_flow_page(
        self,
        offset: int,
        limit: int,
        *,
        event_type: MemoryEventType | None = None,
        conversation: str = "",
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> tuple[list[MemoryEvent], list[str], int]:
        """返回记忆流当前页、会话选项和筛选后的总条数。"""
        with self._read_pool.connection() as conn:
            return browse_flow(
                conn,
                offset,
                limit,
                event_type=event_type,
                conversation=conversation,
                start=start,
                end=end,
            )

    def export_archive(self, output: BinaryIO) -> None:
        """将此运行库的长期记忆原件和维护覆盖写入文件。"""
        export_archive(self._db_path, output)

    def preview_bundle(self, file: BinaryIO, people: BundlePeople | None = None) -> dict[str, Any]:
        """校验上传包并检查当前安装条件。"""
        with self._read_pool.connection() as connection:
            return bundles.preview_bundle(connection, file, people)

    def install_bundle(
        self, file: BinaryIO, mode: BundleMode, people: BundlePeople | None = None
    ) -> dict[str, Any]:
        """将兼容的包安装到实际记忆原件和索引。"""
        return bundles.install_bundle(self._db_path, file, mode, self._clock.now(), people)

    def read_bundle_image(self, digest: str) -> tuple[bytes, str] | None:
        """按摘要读取当前仍有有效包归属的图片。"""
        with self._read_pool.connection() as connection:
            return read_bundle_image(connection, digest)

    def list_bundles(self, offset: int, limit: int) -> list[dict[str, Any]]:
        """浏览包安装记录。"""
        with self._read_pool.connection() as connection:
            return bundles.list_bundles(connection, offset, limit)

    def set_bundle_installed(
        self, installation_id: str, installed: bool, people: BundlePeople | None = None
    ) -> bool:
        """可逆停用或恢复该包的独占资料。"""
        return bundles.set_bundle_installed(
            self._db_path, installation_id, installed, self._clock.now(), people
        )

    def export_bundle(self, installation_id: str, output: BinaryIO) -> bool:
        """下载保存的原包资料。"""
        with closing(open_connection(self._db_path)) as connection:
            return bundles.export_bundle(connection, installation_id, output)

    def export_knowledge(self, output: BinaryIO) -> None:
        """把当前可用知识段落和证据关系打包。"""
        with closing(open_connection(self._db_path)) as connection:
            export_knowledge(connection, output, self._clock.now())

    def list_bundle_sources(self) -> list[BundleSource]:
        """列出已可信登记、可供明确选择的资料包来源。"""
        with self._read_pool.connection() as connection:
            return list_bundle_sources(connection)

    def generate_bundle(
        self,
        source_ids: Sequence[str],
        level: ContentLevel,
        people: BundleProfileSource | None,
        *,
        output: BinaryIO | None = None,
        expected_digest: str | None = None,
        include_images: bool = False,
    ) -> dict[str, Any]:
        """预检或下载从此库当前可重建语义生成的新包。"""
        with closing(open_connection(self._db_path, read_only=True)) as connection:
            return generate_bundle(
                connection,
                source_ids,
                level,
                self._clock.now(),
                people,
                output=output,
                expected_digest=expected_digest,
                include_images=include_images,
                attachment_root=self._bundle_attachment_root,
            )

    def import_archive(self, file: BinaryIO) -> tuple[int, int]:
        """将文件追加到此运行库，返回新增和跳过条数。"""
        return import_archive(self._db_path, file)

    def browse_live(
        self, query: str, offset: int, limit: int, *, recall: str = ""
    ) -> list[MemoryHit]:
        """浏览已经索引的本地经历，返回时间线来源。"""
        rows, _total = self.browse_live_page(query, offset, limit, recall=recall)
        return rows

    def browse_live_page(
        self, query: str, offset: int, limit: int, *, recall: str = ""
    ) -> tuple[list[MemoryHit], int]:
        """浏览已索引的本地经历，返回时间线来源和筛选总条数。"""
        with self._read_pool.connection() as conn:
            conn.execute("BEGIN")
            filtered = f"""FROM memory_index
                   LEFT JOIN memory_edits AS edit
                     ON edit.kind = 'live' AND edit.entry_id = memory_index.rowid
                   WHERE NOT coalesce(edit.is_removed, 0)
                     AND EXISTS (SELECT 1 FROM timeline event
                                 WHERE event.id = memory_index.record_id
                                   AND NOT ({is_message_event("event.event_type")}))
                     AND (? = '' OR coalesce(edit.is_enabled, 1) = (? = 'enabled'))
                     AND (? = '' OR instr(lower(edit.edited_content), lower(?)) > 0
                                   OR instr(lower(content), lower(?)) > 0
                                   OR instr(lower(actor_label), lower(?)) > 0)"""
            params = (recall, recall, query, query, query, query)
            total = conn.execute(f"SELECT count(*) {filtered}", params).fetchone()[0]
            rows = conn.execute(
                f"""SELECT record_id, content, actor_label, recorded_at, edit.edited_content,
                           coalesce(edit.is_enabled, 1) AS is_recallable {filtered}
                    ORDER BY record_id DESC LIMIT ? OFFSET ?""",
                (*params, limit, offset),
            ).fetchall()
        return [
            MemoryHit(
                row["record_id"],
                datetime.fromisoformat(row["recorded_at"]),
                row["actor_label"],
                row["edited_content"] or row["content"],
                is_enabled=bool(row["is_recallable"]),
                is_recallable=bool(row["is_recallable"]),
                original_text=row["content"] if row["edited_content"] is not None else None,
            )
            for row in rows
        ], total

    def update_resource(
        self,
        kind: MemoryKind,
        entry_id: int,
        text: str | None,
        is_enabled: bool | None,
    ) -> bool:
        """修订召回正文或设置召回开关，保留关联原件。"""
        return write_edit(self._db_path, kind, entry_id, text, is_enabled)

    def save_consolidation(
        self,
        batch: ConsolidationBatch,
        extracted: Iterable[tuple[CandidateKind, str, ConsolidationItem]],
    ) -> bool:
        """在后台连接中原子提交整理结果。"""
        with write_transaction(self._db_path, operation="memory.save_consolidation") as conn:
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

    def search(
        self,
        keywords: Sequence[str],
        exclude_ids: Collection[int],
        limit: int,
        *,
        person_key: str | tuple[str, ...] | None = None,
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
        if person_keys is not None:
            where.append("person_key IN (" + ",".join("?" for _ in person_keys) + ")")
            parameters.extend(person_keys)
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
            now = self._clock.now()
            has_timeline = conn.execute(
                "SELECT 1 FROM sqlite_schema WHERE name = 'timeline' AND type = 'table'"
            ).fetchone()
            rows = (
                conn.execute(
                    rank_prefix
                    + "SELECT record_id, recorded_at, actor_label, "
                    + "coalesce(edit.edited_content, content) AS content, "
                    + relevance_expression(clauses)
                    + f" AS relevance, {score} AS sparse_score "
                    + "FROM memory_index LEFT JOIN memory_edits AS edit "
                    + "ON edit.kind = 'live' AND edit.entry_id = memory_index.rowid WHERE "
                    + "EXISTS (SELECT 1 FROM timeline event "
                    + "WHERE event.id = memory_index.record_id "
                    + f"AND NOT ({is_message_event('event.event_type')})) AND "
                    + " AND ".join(where)
                    + " ORDER BY relevance DESC, recorded_at DESC, sparse_score, "
                    + "CAST(record_id AS INTEGER) DESC LIMIT ?",
                    [*rank_parameters, *terms, *parameters],
                ).fetchall()
                if has_timeline and fact_only is not True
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
                and person_keys is None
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
            history = search_history(
                conn,
                keywords,
                limit,
                now=now,
                person_keys=person_keys,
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
