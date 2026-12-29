"""记忆索引的连接生命周期、派生表与资源持久化。"""

import asyncio
import json
import sqlite3
from collections.abc import Callable, Collection, Iterable, Sequence
from contextlib import AbstractAsyncContextManager, closing
from dataclasses import dataclass, field, replace
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import Any, BinaryIO

from aureus.common import Clock, MemoryConfig, SqliteStoreBase, SystemClock
from aureus.common.sqlite import (
    ReadOnlyConnectionPool,
    open_connection,
    write_connection,
    write_transaction,
)
from aureus.common.write_queue import DatabaseWriteQueue
from aureus.memory import bundles
from aureus.memory.bundle_closure import BundleProfileSource
from aureus.memory.bundle_export import export_knowledge, generate_bundle
from aureus.memory.bundle_format import BundleMode, ContentLevel
from aureus.memory.bundle_images import read_bundle_image
from aureus.memory.bundle_sources import (
    BundleSource,
    collect_sources,
    list_bundle_sources,
    open_bundle_sources,
    register_bundle_source,
)
from aureus.memory.bundles import BundlePeople
from aureus.memory.consolidation import DerivedCandidate, open_consolidation, read_candidates
from aureus.memory.edits import MemoryKind, open_edits, write_edit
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
from aureus.memory.graph_recall import current_graph_relations, search_graph_relations
from aureus.memory.history import (
    HistoricalMemory,
    MemoryEvidence,
    MemorySource,
    active_history_knowledge,
    browse_history,
    count_history_sources,
    open_history,
    publish_history,
    read_history,
)
from aureus.memory.image_imports import ImageImport
from aureus.memory.inspection import LiveMemoryInspection, inspect_live_memory
from aureus.memory.lifecycle import open_lifecycle
from aureus.memory.lived import episode_evidence, episode_text, project_episodes
from aureus.memory.message_boundary import (
    EPISODE_ONLY,
    KNOWLEDGE_SOURCE_TABLES,
    LIVED_SQL,
    NON_INDEXED_EVENT_TYPES,
    eligible_event,
    has_knowledge_text,
    is_non_memory_event,
)
from aureus.memory.recall_constraints import RecallConstraints
from aureus.memory.removal_operations import (
    MemoryRemovalOperation,
    browse_removal_operations,
    open_removal_operations,
)
from aureus.memory.resource_changes import ResourceWatch, resource_transaction, watch_resources
from aureus.memory.resources import migrated_person_clues, set_resources_removed
from aureus.memory.summary_protocol import SummaryScope
from aureus.memory.summary_store import (
    EvidenceCheck,
    PersonForClaim,
    ScopeCheck,
    open_summaries,
    recall_scope,
)
from aureus.memory.token_index import open_token_index, rebuild_tokens, refresh_tokens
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
class IndexSources:
    """Inject batched finding reads without a memory-to-agenda dependency."""

    describe: Callable[[TimelineRecord], MemoryEntry | None]
    findings: Callable[[Sequence[TimelineRecord]], dict[int, MemoryEntry]]


type EntryReader = Callable[[TimelineRecord], MemoryEntry | None] | IndexSources


def _index_entries(
    timeline: TimelineDatabase, records: Sequence[TimelineRecord], reader: EntryReader
) -> dict[int, MemoryEntry]:
    eligible = [r for r in records if r.event_type not in NON_INDEXED_EVENT_TYPES]
    entries: dict[int, MemoryEntry] = {}
    if isinstance(reader, IndexSources):
        results = [
            r
            for r in eligible
            if r.event_type == "exploration_result"
            and r.metadata.get("outcome") == "found"
            and type(r.metadata.get("finding_id")) is int
        ]
        if results:
            entries.update(reader.findings(results))
    for record in eligible:
        if record.event_type in EPISODE_ONLY:
            continue
        if isinstance(reader, IndexSources) and record.event_type == "exploration_result":
            continue
        describe = reader.describe if isinstance(reader, IndexSources) else reader
        if entry := describe(record):
            entries[record.id] = entry
    projected = project_episodes(timeline, eligible, {k: v.text for k, v in entries.items()})
    entries.update({key: MemoryEntry(*item) for key, item in projected.items()})
    return entries


def _clipped_fingerprint(text: str) -> bytes | None:
    """Only clipped hits need a version for the text omitted from display (D401)."""
    return sha256(text.encode()).digest() if len(text) > MAX_HIT_CHARS else None


def interest_event_text(text: str, metadata: dict[str, Any]) -> str:
    """Render the recorded change without inferring the origin of historical bare IDs."""
    action = metadata.get("action")
    labels = {"add": "新增兴趣", "remove": "移除兴趣", "replace": "替换兴趣"}
    label = labels.get(str(action), "兴趣改动方向不明")
    original = metadata.get("interest_id")
    if action == "replace" and type(original) is int:
        label += f" #{original} 为"
    kind, identifier = metadata.get("source_record_kind"), metadata.get("source_record_id")
    source = (
        f"{kind}:{identifier}"
        if kind in ("inbox", "timeline") and type(identifier) is int
        else "来源不明"
    )
    prefix = f"{label}（{source}）："
    return text if text.startswith(prefix) else prefix + text.removeprefix("兴趣改动：")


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
    # Keep the source version separate from the display text and the stable source key.
    _source_fingerprint: bytes | None = field(default=None, kw_only=True, repr=False)
    _is_interest_change: bool = field(default=False, kw_only=True, repr=False)
    first_person: tuple[int, tuple[str, ...]] | None = field(default=None, kw_only=True, repr=False)
    candidate_speaker: tuple[str, tuple[int, ...]] | None = field(
        default=None, kw_only=True, repr=False
    )
    matched_by_name: bool = field(default=False, kw_only=True, repr=False)
    requires_resource_recheck: bool = field(default=False, kw_only=True, repr=False)
    owner_key: str | None = field(default=None, kw_only=True, repr=False)
    is_shared_fact: bool = field(default=False, kw_only=True, repr=False)
    has_independent_support: bool = field(default=False, kw_only=True, repr=False)

    @classmethod
    def from_knowledge(
        cls, item: HistoricalMemory, relevance: float, sparse_score: float = 0.0
    ) -> "MemoryHit":
        """Keep the same source version for lexical and vector matches."""
        return cls(
            None,
            item.recorded_at,
            item.actor_label,
            item.text[:MAX_HIT_CHARS],
            item.source,
            item.time_precision,
            item.evidence,
            relevance,
            sparse_score,
            _source_fingerprint=_clipped_fingerprint(item.text),
            owner_key=item.person_key,
            has_independent_support=item.has_independent_support,
            is_shared_fact=item.source.table == "summary_facts" and item.is_shared_fact,
            requires_resource_recheck=item.source.table
            in (*KNOWLEDGE_SOURCE_TABLES, "relations", "extracted_facts", "image_observations"),
        )

    @property
    def clipped(self) -> bool:
        """Whether this hit omits part of the original source text."""
        return self._source_fingerprint is not None

    @property
    def recall_key(self) -> str | None:
        """各路候选和规划器共用的稳定来源键。"""
        if self.source is not None:
            return self.source.encode()
        return f"timeline:{self.record_id}" if self.record_id is not None else None

    @property
    def requires_summary_recheck(self) -> bool:
        """派生总结材料在发出前需重核其平台证据。"""
        return self.source is not None and self.source.table in ("summary_facts", "summary_deltas")

    @property
    def requires_profile_recheck(self) -> bool:
        """自动刷新画像在送给回复器前需重核当前来源授权。"""
        return self.source is not None and self.source.table == "profile_summary"

    @property
    def is_summary_fact(self) -> bool:
        """是否来自需要在对话消费时重验的增量事实。"""
        return self.source is not None and self.source.table == "summary_facts"

    @property
    def is_fact(self) -> bool:
        """Classify mixed search results independently of their retrieval channel."""
        if self.source is None:
            return self._is_interest_change
        return self.source.table in ("fact_claims", "summary_facts", "extracted_facts")


class MemoryIndexStore(SqliteStoreBase):
    """保存并查询时间线派生的全文、图谱和资源。"""

    def __init__(
        self,
        db_path: Path,
        timeline: TimelineDatabase,
        clock: Clock | None = None,
        *,
        config: MemoryConfig | None = None,
        bundle_attachment_root: Path | None = None,
        write_queue: DatabaseWriteQueue | None = None,
        profile_summaries: Callable[[Sequence[int] | None], list[tuple[int, str, str]]]
        | None = None,
    ) -> None:
        super().__init__(db_path, write_queue=write_queue)
        self._db_path, self._timeline = self.db_path, timeline
        self._read_pool = ReadOnlyConnectionPool(db_path, max_connections=_READ_CONNECTION_LIMIT)
        self._clock = clock if clock is not None else SystemClock()
        self._config = config or MemoryConfig()
        self._bundle_attachment_root = bundle_attachment_root
        self.image_vector_compatible: bundles.ImageCompatibility | None = None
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
            open_token_index(conn)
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

    def index_more(self, limit: int, describe: EntryReader) -> int:
        """最多看 limit 条；正文与进度同批提交，异常回滚并往外抛。"""
        if self._conn is None:
            raise RuntimeError("记忆索引还没有打开")
        with write_transaction(self._db_path, operation="memory.index_more") as conn:
            # 同步维护与拍内索引各用自己的连接；先拿写锁再读游标，避免重复索引。
            through = conn.execute("SELECT indexed_through FROM memory_index_state WHERE id = 1")
            records = self._timeline.query(
                TimelineQuery(since_id=through.fetchone()[0], limit=limit)
            )
            rebuild_tokens(conn, limit)
            if not records:
                return 0
            entries = _index_entries(self._timeline, records, describe)
            for record in records:
                entry = entries.get(record.id)
                if entry is not None and has_knowledge_text(entry.text):
                    conn.execute(
                        "INSERT INTO memory_index "
                        "(rowid, content, actor_label, record_id, recorded_at, "
                        "visibility, person_key) "
                        "SELECT ?, ?, ?, ?, ?, ?, ? WHERE NOT EXISTS "
                        "(SELECT 1 FROM memory_exclusions WHERE kind='live' AND entry_id=?)",
                        (
                            record.id,
                            entry.text,
                            entry.actor_label,
                            record.id,
                            record.timestamp.isoformat(),
                            record.visibility.value,
                            entry.person_key,
                            record.id,
                        ),
                    )
                    refresh_tokens(conn, "live", record.id)
            conn.execute(
                "UPDATE memory_index_state SET indexed_through = ? WHERE id = 1",
                (records[-1].id,),
            )
        return len(records)

    async def async_index_more(self, limit: int, describe: EntryReader) -> int:
        """在工作线程推进索引，描述函数也只能用该线程自己的连接。"""
        return await asyncio.to_thread(self.index_more, limit, describe)

    def publish(
        self,
        records: Iterable[HistoricalMemory],
        *,
        snapshot: tuple[str, str] | None = None,
        graph_sources: Iterable[MemoryGraphSource] = (),
        bundle_origin: str = "",
        images: ImageImport | None = None,
    ) -> int:
        """写入长期记忆原件及派生索引，保留归档记录。"""
        if self._conn is None:
            raise RuntimeError("记忆索引还没有打开")
        published: set[str] = set()
        portable: set[str] = set()

        with resource_transaction(self._db_path, operation="memory.publish") as conn:
            batch = collect_sources(records, snapshot, published, portable)
            written = publish_history(conn, batch, snapshot)
            if snapshot is None:
                put_graph_sources(conn, graph_sources)
            else:
                projected = tuple(graph_sources)
                put_graph_sources(conn, projected)
                members = collect_graph_batch_members(snapshot[0], published, projected)
                save_graph_batch(conn, snapshot, members)
                register_bundle_source(conn, snapshot[0], portable, bundle_origin)
                if images is not None:
                    images.publish(conn, self._clock.now())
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
        summary_scope: SummaryScope | ScopeCheck | None = None,
        person_keys: Sequence[str] | None = None,
        window_person_keys: Sequence[str] | None = None,
        since: datetime | None = None,
        before: datetime | None = None,
        display_keys: Sequence[str] | None = None,
    ) -> list[MemoryHit]:
        """后台读取有限的内部关系和证据，不初始化任何图表。"""
        if not self._config.graph_recall_enabled or limit <= 0:
            return []
        with self._read_pool.connection() as conn:
            conn.execute("BEGIN")
            records = search_graph_relations(
                conn,
                keywords,
                min(limit, _MAX_GRAPH_REPLY_HITS),
                now=self._clock.now(),
                max_chars=MAX_HIT_CHARS,
                check=self.summary_evidence,
                allows=recall_scope(self.summary_scope_allowed, summary_scope),
                constraints=RecallConstraints(
                    person_keys, window_person_keys, since, before, when=self._clock.now()
                ),
                person_for_claim=self.summary_person_for_claim,
                display_keys=display_keys,
            )
        return [MemoryHit.from_knowledge(item, 0) for item in records]

    def watch_resource_hits(
        self, hits: Sequence[MemoryHit]
    ) -> AbstractAsyncContextManager[ResourceWatch]:
        """Check only this draft's selected resources on overlapping maintenance writes."""
        selected = tuple(dict.fromkeys(hits))

        def current(conn: sqlite3.Connection) -> bool:
            return len(self._current_resource_hits(conn, selected)) == len(selected)

        return watch_resources(self._db_path, current)

    def recheck_resource_hits(
        self, hits: Sequence[MemoryHit], *, display_keys: Sequence[str] | None = None
    ) -> list[MemoryHit]:
        """Revalidate only selected text resources in one read snapshot (D99, D100)."""
        if not any(hit.requires_resource_recheck for hit in hits):
            return list(hits)
        with self._read_pool.connection() as conn:
            conn.execute("BEGIN")
            return self._current_resource_hits(conn, hits, display_keys)

    def _current_resource_hits(
        self,
        conn: sqlite3.Connection,
        hits: Sequence[MemoryHit],
        display_keys: Sequence[str] | None = None,
    ) -> list[MemoryHit]:
        selected = [hit for hit in hits if hit.requires_resource_recheck]
        live = [hit.record_id for hit in selected if hit.record_id is not None]
        sources = [hit.source for hit in selected if hit.source is not None]
        history = [source for source in sources if source.table in KNOWLEDGE_SOURCE_TABLES]
        graph = [source.encode() for source in sources if source.table == "relations"]
        extracted = [str(source.key[0]) for source in sources if source.table == "extracted_facts"]
        candidates: dict[str, DerivedCandidate] = {}
        current_live: dict[int, tuple[str, str, tuple[MemoryEvidence, ...]]] = {}
        current_history: dict[str, HistoricalMemory] = {}
        if live:
            rows = conn.execute(
                f"""SELECT m.record_id, m.actor_label, coalesce(edit.edited_content, m.content),
                           event.event_type, CASE WHEN event.event_type = 'interest_changed'
                                OR {LIVED_SQL} THEN event.metadata END,
                           edit.edited_content IS NOT NULL
                    FROM memory_index m JOIN timeline event ON event.id = m.record_id
                    LEFT JOIN memory_edits edit
                      ON edit.kind = 'live' AND edit.entry_id = m.rowid
                    WHERE m.rowid IN (SELECT value FROM json_each(?))
                      AND NOT ({is_non_memory_event("event.event_type")})
                      AND {eligible_event(conn)}
                      AND coalesce(edit.is_enabled, 1) = 1
                      AND NOT coalesce(edit.is_removed, 0)""",
                (json.dumps(live),),
            )
            for record_id, actor, text, kind, metadata, edited in rows:
                if has_knowledge_text(text):
                    if kind == "interest_changed":
                        text = interest_event_text(text, json.loads(metadata))
                        metadata = None
                    evidence = episode_evidence(record_id, kind, metadata)
                    if evidence:
                        text = episode_text(text, edited)
                    current_live[int(record_id)] = (actor, text, evidence)
        if history:
            for item in active_history_knowledge(conn, self._clock.now(), source=history):
                current_history[item.source.encode()] = item
        if graph:
            current_history.update(
                current_graph_relations(conn, graph, self._clock.now(), MAX_HIT_CHARS, display_keys)
            )
        if extracted:
            candidates = {
                item.fingerprint: item
                for item in read_candidates(
                    conn,
                    self._clock.now().timestamp(),
                    self._config.consolidation_half_life_days,
                    -1,
                    fingerprints=extracted,
                )
            }

        def matches(hit: MemoryHit) -> bool:
            if not hit.requires_resource_recheck:
                return True
            if hit.source is not None and hit.source.table == "extracted_facts":
                candidate = candidates.get(str(hit.source.key[0]))
                return (
                    candidate is not None
                    and candidate.text[:MAX_HIT_CHARS] == hit.text
                    and _clipped_fingerprint(candidate.text) == hit._source_fingerprint
                    and bool(hit.evidence)
                    and all(origin.reference in candidate.evidence for origin in hit.evidence)
                )
            if hit.source is not None:
                item = current_history.get(hit.source.encode())
                # Ownership belongs to the query, not the stored original. Keep it on the hit.
                if (
                    hit.candidate_speaker
                    and hit.first_person
                    and (item is None or item.person_key not in hit.first_person[1])
                ):
                    return False
                return item is not None and MemoryHit.from_knowledge(
                    item, hit.relevance, hit.sparse_score
                ) == replace(hit, first_person=None, candidate_speaker=None)
            if hit.record_id is None:
                return False
            record = current_live.get(hit.record_id)
            if record is None:
                return False
            actor, text, evidence = record
            return (
                actor == hit.actor_label
                and evidence == hit.evidence
                and text[:MAX_HIT_CHARS] == hit.text
                and _clipped_fingerprint(text) == hit._source_fingerprint
            )

        return [hit for hit in hits if matches(hit)]

    def get_history(self, source: MemorySource) -> HistoricalMemory | None:
        """读指定记忆原件及证据，包括归档记录但不读取平台消息。"""
        if self._conn is None:
            raise RuntimeError("记忆索引还没有打开")
        return read_history(self._conn, source)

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

    def set_resources_removed(
        self, targets: Sequence[tuple[MemoryKind, int]], removed: bool
    ) -> bool:
        """原子移除或恢复所选文字记忆，不修改正文覆盖或原召回状态。"""
        return set_resources_removed(
            self._db_path,
            targets,
            removed,
            self._clock.now(),
        )

    def browse_removal_operations(
        self, visibility: VisibilityScope, offset: int, limit: int
    ) -> tuple[list[MemoryRemovalOperation], int]:
        """Read visible local maintenance history independently of old flags."""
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
        key_only: bool = False,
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
                key_only=key_only,
            )

    def export_archive(self, output: BinaryIO) -> None:
        """将此运行库的长期记忆原件和维护覆盖写入文件。"""
        export_archive(self._db_path, output)

    def preview_bundle(self, file: BinaryIO, people: BundlePeople | None = None) -> dict[str, Any]:
        """校验上传包并检查当前安装条件。"""
        with self._read_pool.connection() as connection:
            return bundles.preview_bundle(connection, file, people, self.image_vector_compatible)

    def install_bundle(
        self, file: BinaryIO, mode: BundleMode, people: BundlePeople | None = None
    ) -> dict[str, Any]:
        """将兼容的包安装到实际记忆原件和索引。"""
        return bundles.install_bundle(
            self._db_path, file, mode, self._clock.now(), people, self.image_vector_compatible
        )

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
        compatible = self.image_vector_compatible
        return bundles.set_bundle_installed(
            self._db_path, installation_id, installed, self._clock.now(), people, compatible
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
            conn.create_function("has_knowledge_text", 1, has_knowledge_text, deterministic=True)
            filtered = f"""FROM memory_index
                   LEFT JOIN memory_edits AS edit
                     ON edit.kind = 'live' AND edit.entry_id = memory_index.rowid
                   WHERE has_knowledge_text(coalesce(edit.edited_content, content))
                     AND NOT coalesce(edit.is_removed, 0)
                     AND EXISTS (SELECT 1 FROM timeline event
                                 WHERE event.id = memory_index.record_id
                                   AND NOT ({is_non_memory_event("event.event_type")})
                                   AND {eligible_event(conn)})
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
        return write_edit(self._db_path, kind, entry_id, text, is_enabled, self._clock.now())
