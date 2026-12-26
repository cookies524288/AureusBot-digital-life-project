"""长期总结的增量、同域游标与来源检查；只存派生内容及证据定位。"""

import json
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from itertools import groupby
from sqlite3 import Connection, Cursor, Row
from typing import Literal

from aureus.common.fact_support_schema import open_fact_supports
from aureus.common.summary_work_schema import open_summary_work
from aureus.memory.correction import correction_available, record_correction
from aureus.memory.history import HistoricalMemory, MemoryEvidence, MemorySource
from aureus.memory.summary_exclusions import excluded_facts, paragraph_text
from aureus.memory.summary_protocol import (
    PreviousFact,
    SummaryDelta,
    SummaryEvidence,
    SummaryScope,
    SummaryWindow,
    claim_subject,
    correction_parts,
    new_fact_delta,
    resolve_corrections,
    shared_subject,
    validate_delta,
)
from aureus.memory.summary_work import WorkOutcome, require_window, settle_work, summary_cursor

_REFERENCE_LIMIT = 16
type WindowCheck = Callable[[Connection, SummaryWindow], bool]
type EvidenceCheck = Callable[[Connection, SummaryScope, SummaryEvidence], bool]
type ScopeCheck = Callable[[SummaryScope], bool]
type PersonForClaim = Callable[[Connection, SummaryScope, str], int | None]


@dataclass(frozen=True)
class SummaryHit:
    """仅返回经实时授权验证的事实，附证据定位而非消息正文。"""

    source: MemorySource
    recorded_at: datetime
    text: str
    evidence: tuple[MemoryEvidence, ...]
    relevance: float


def _summary_source(identifier: int) -> MemorySource:
    return MemorySource("aureus", "memory", "summary_facts", (identifier,))


def open_summaries(connection: Connection) -> None:
    """建立总结的范围游标、不可改写的批次和可被替代的事实。"""
    connection.executescript("""
        CREATE TABLE IF NOT EXISTS memory_summary_cursors (
            route TEXT NOT NULL, visibility TEXT NOT NULL, sequence INTEGER NOT NULL,
            PRIMARY KEY (route, visibility)
        );
        CREATE TABLE IF NOT EXISTS memory_summary_deltas (
            id INTEGER PRIMARY KEY, route TEXT NOT NULL, visibility TEXT NOT NULL,
            summary TEXT NOT NULL, entities TEXT NOT NULL, relations TEXT NOT NULL,
            recorded_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS memory_summary_facts (
            id INTEGER PRIMARY KEY, delta_id INTEGER NOT NULL, local_id TEXT NOT NULL,
            text TEXT NOT NULL, predicate TEXT NOT NULL, value TEXT NOT NULL,
            sender_id TEXT NOT NULL, evidence TEXT NOT NULL, superseded_by INTEGER
        );
        CREATE INDEX IF NOT EXISTS memory_summary_delta_scope
            ON memory_summary_deltas (route, visibility, id);
        CREATE INDEX IF NOT EXISTS memory_summary_fact_delta
            ON memory_summary_facts (delta_id, id);
    """)

    with connection:
        open_summary_work(connection)
        open_fact_supports(connection)


def _locations(row: Row) -> list[tuple[int, str, list[str]]]:
    return json.loads(row["evidence"])


def _source_exists(
    connection: Connection, scope: SummaryScope, row: Row, check: EvidenceCheck
) -> bool:
    locations = tuple((seq, key, tuple(paths)) for seq, key, paths in _locations(row))
    return bool(locations) and check(
        connection, scope, SummaryEvidence(locations, row["value"], row["sender_id"])
    )


def _evidence(scope: SummaryScope, row: Row) -> tuple[MemoryEvidence, ...]:
    evidence: list[MemoryEvidence] = []
    for sequence, identifier, paths in _locations(row):
        table = "timeline" if scope[0].startswith("web:") else "inbox_messages"
        location = MemorySource("aureus", "platform", table, (*scope, sequence, identifier))
        evidence.append(MemoryEvidence("platform_message", identifier, location))
        evidence.extend(MemoryEvidence("platform_image", path, location) for path in paths)
    return tuple(evidence)


def _scope(row: Row) -> SummaryScope:
    return row["route"], row["visibility"]


class SummaryVisibilityChangedError(RuntimeError):
    """管理查询期间授权变化，不能披露本次统计。"""


def authorized_summary_scopes(connection: Connection, allows: ScopeCheck) -> set[SummaryScope]:
    """从同一数据库快照复核目前管理或召回可见的完整来源范围。"""
    rows = connection.execute("SELECT DISTINCT route, visibility FROM memory_summary_deltas")
    return {scope for row in rows if allows(scope := _scope(row))}


_RESOURCE_ROWS = """SELECT fact.*, delta.route, delta.visibility, delta.recorded_at,
    delta.relations, delta.entities, delta.summary,
    edit.edited_content, coalesce(edit.is_enabled, 1) AS is_enabled,
    coalesce(edit.is_removed, 0) AS is_removed,
    coalesce(edit.is_bundle_removed, 0) AS is_bundle_removed,
    delta_edit.edited_content AS summary_edited_content,
    coalesce(delta_edit.is_enabled, 1) AS summary_is_enabled,
    coalesce(delta_edit.is_removed, 0) AS summary_is_removed,
    coalesce(delta_edit.is_bundle_removed, 0) AS summary_is_bundle_removed
    FROM memory_summary_facts fact JOIN memory_summary_deltas delta ON delta.id=fact.delta_id
    LEFT JOIN memory_edits edit ON edit.kind='summary' AND edit.entry_id=fact.id
    LEFT JOIN memory_edits delta_edit
      ON delta_edit.kind='summary_delta' AND delta_edit.entry_id=delta.id"""


def knowledge_summaries(
    connection: Connection,
    check: EvidenceCheck,
    allows: ScopeCheck,
    *,
    since: datetime | None = None,
    through: datetime | None = None,
    sources: Sequence[MemorySource] | None = None,
    person_for_claim: PersonForClaim | None = None,
    include_inactive_paragraphs: bool = False,
) -> Iterator[tuple[Literal["summary", "fact"], HistoricalMemory]]:
    """读取仍具活跃原件和有效平台证据的摘要与事实。"""
    filters = []
    arguments: list[int | str] = []
    if since is not None and through is not None:
        filters.append("delta.recorded_at BETWEEN ? AND ?")
        arguments.extend((since.isoformat(), through.isoformat()))
    fact_ids: set[int] = set()
    delta_ids: set[int] = set()
    if sources is not None:
        # A paragraph needs every supporting fact. A standalone fact needs only itself.
        for source in sources:
            if (
                (source.instance, source.role) != ("aureus", "memory")
                or len(source.key) != 1
                or type(identifier := source.key[0]) is not int
                or not 0 < identifier < 2**63
            ):
                continue
            if source.table == "summary_deltas":
                delta_ids.add(identifier)
            elif source.table == "summary_facts":
                fact_ids.add(identifier)
        source_filters = []
        for column, ids in (("fact.delta_id", delta_ids), ("fact.id", fact_ids)):
            if ids:
                source_filters.append(f"{column} IN (SELECT value FROM json_each(?))")
                arguments.append(json.dumps(tuple(ids)))
        if not source_filters:
            return
        filters.append("(" + " OR ".join(source_filters) + ")")
    where = " WHERE " + " AND ".join(filters) if filters else ""
    order = " ORDER BY fact.delta_id, fact.id"
    rows = connection.execute(_RESOURCE_ROWS + where + order, arguments)
    for delta_id, group in groupby(rows, key=lambda row: row["delta_id"]):
        facts = tuple(group)
        scope = _scope(facts[0])
        if not allows(scope):
            continue
        timestamp = datetime.fromisoformat(facts[0]["recorded_at"])
        active = [
            row
            for row in facts
            if row["superseded_by"] is None
            and row["is_enabled"]
            and not row["is_removed"]
            and not row["is_bundle_removed"]
            and _source_exists(connection, scope, row, check)
        ]
        if not allows(scope):
            continue
        for row in active:
            if sources is not None and row["id"] not in fact_ids:
                continue
            person_id = (
                person_for_claim(connection, scope, row["sender_id"])
                if person_for_claim is not None and row["sender_id"]
                else None
            )
            yield (
                "fact",
                HistoricalMemory(
                    _summary_source(row["id"]),
                    row["edited_content"] or row["text"],
                    "会话事实",
                    recorded_at=timestamp,
                    evidence=_evidence(scope, row),
                    person_key=f"aureus:{person_id}" if person_id is not None else None,
                ),
            )
        if sources is not None and delta_id not in delta_ids:
            continue
        row = facts[0]
        if len(active) != len(facts) or any(item["edited_content"] is not None for item in facts):
            continue
        enabled = bool(row["summary_is_enabled"])
        removed = bool(row["summary_is_removed"])
        if (
            not row["summary"]
            or row["summary_is_bundle_removed"]
            or (not include_inactive_paragraphs and (removed or not enabled))
        ):
            continue
        if (
            correction_available(connection)
            and connection.execute(
                "SELECT 1 FROM memory_stale_marks WHERE target_kind='summary' AND target_key=? "
                "AND resolved_at IS NULL",
                (str(delta_id),),
            ).fetchone()
        ):
            continue
        yield (
            "summary",
            HistoricalMemory(
                MemorySource("aureus", "memory", "summary_deltas", (delta_id,)),
                row["summary_edited_content"] or row["summary"],
                "会话摘要",
                recorded_at=timestamp,
                entry_id=delta_id,
                evidence=tuple(item for fact in facts for item in _evidence(scope, fact)),
                is_enabled=enabled,
                is_recallable=enabled and not removed,
                is_removed=removed,
                original_text=row["summary"] if row["summary_edited_content"] is not None else None,
            ),
        )


def search_summary_paragraphs(
    connection: Connection,
    keywords: Sequence[str],
    check: EvidenceCheck,
    allows: ScopeCheck,
    *,
    since: datetime | None,
    before: datetime | None,
) -> Iterator[tuple[HistoricalMemory, int]]:
    """Score the effective paragraph before reading its supporting facts and originals."""
    terms = [word.casefold() for word in keywords]
    scores: dict[MemorySource, int] = {}
    for row in connection.execute(
        """SELECT delta.id, delta.recorded_at, coalesce(edit.edited_content, delta.summary) AS text
        FROM memory_summary_deltas delta
        LEFT JOIN memory_edits edit ON edit.kind='summary_delta' AND edit.entry_id=delta.id
        WHERE coalesce(edit.is_enabled, 1) AND NOT coalesce(edit.is_removed, 0)
          AND NOT coalesce(edit.is_bundle_removed, 0)"""
    ):
        text = row["text"].casefold()
        relevance = sum(term in text for term in terms)
        if not relevance:
            continue
        stamp = datetime.fromisoformat(row["recorded_at"])
        if (since and stamp < since) or (before and stamp >= before):
            continue
        scores[MemorySource("aureus", "memory", "summary_deltas", (row["id"],))] = relevance
    for _, memory in knowledge_summaries(connection, check, allows, sources=tuple(scores)):
        yield memory, scores[memory.source]


def runtime_graph_facts(
    connection: Connection,
    check: EvidenceCheck,
    allows: ScopeCheck,
    potential_seed: Callable[[str], bool],
) -> list[tuple[SummaryScope, tuple[str, str, str], HistoricalMemory]]:
    """Verify originals for edges incident to a possible seed, before final seed ranking."""
    rows = connection.execute(
        _RESOURCE_ROWS
        + """ WHERE delta.relations <> '[]' AND fact.superseded_by IS NULL
          AND coalesce(edit.is_enabled, 1) AND NOT coalesce(edit.is_removed, 0)
          AND NOT coalesce(edit.is_bundle_removed, 0)
          AND edit.edited_content IS NULL ORDER BY fact.id DESC"""
    )
    deltas: dict[int, list[tuple[str, str, str]]] = {}
    result = []
    for row in rows:
        scope = _scope(row)
        if not allows(scope):
            continue
        delta_id = row["delta_id"]
        if delta_id not in deltas:
            # Both legs of a two-hop path touch a seed. Keep all possible seeds
            # until withdrawal checks have removed any unsupported endpoints.
            deltas[delta_id] = [
                (relation["subject"], relation["predicate"], relation["object"])
                for relation in json.loads(row["relations"])
                if potential_seed(relation["subject"]) or potential_seed(relation["object"])
            ]
        edges = [
            edge for edge in deltas[delta_id] if edge[0] in row["text"] and edge[2] in row["text"]
        ]
        if not edges or not _source_exists(connection, scope, row, check):
            continue
        memory = HistoricalMemory(
            _summary_source(row["id"]),
            row["text"],
            "会话事实",
            recorded_at=datetime.fromisoformat(row["recorded_at"]),
            evidence=_evidence(scope, row),
        )
        result.extend((scope, edge, memory) for edge in edges)
    return result


def summary_catalog(
    connection: Connection,
    scopes: set[SummaryScope],
    check: EvidenceCheck,
    *,
    recallable_only: bool = False,
) -> list[tuple[int, str]]:
    """列出当前管理者可知的键与状态；授权范围外不返回键或计数。"""
    return [
        (row["id"], status)
        for row in connection.execute(_RESOURCE_ROWS)
        if _scope(row) in scopes
        and (
            not recallable_only
            or (row["is_enabled"] and not row["is_removed"] and not row["is_bundle_removed"])
        )
        and (
            (status := _resource_status(connection, row, check)) == "active" or not recallable_only
        )
    ]


def profile_refresh_facts(
    connection: Connection,
    person_id: int,
    allows: ScopeCheck,
    evidence: EvidenceCheck,
    person_for_claim: PersonForClaim,
    fact_ids: tuple[int, ...] | None = None,
    *,
    historical: bool = False,
    accounts: Sequence[str] | None = None,
) -> tuple[tuple[int, str], ...]:
    """读取同一人物当前仍获准、有效且有证据的派生事实。"""
    where = """ WHERE fact.sender_id <> ''
        AND coalesce(edit.is_enabled, 1) AND NOT coalesce(edit.is_removed, 0)
        AND NOT coalesce(edit.is_bundle_removed, 0)"""
    if historical and fact_ids is not None:
        where += " AND (fact.superseded_by IS NULL OR fact.superseded_by <> fact.id)"
    else:
        where += " AND fact.superseded_by IS NULL"
    arguments: tuple[int | str, ...] = ()
    if fact_ids is not None:
        if not fact_ids:
            return ()
        where += " AND fact.id IN (" + ",".join("?" for _ in fact_ids) + ")"
        arguments = fact_ids
    elif accounts is not None:
        if not accounts:
            return ()
        # Filter in SQLite before translating the matching account on its actual platform.
        where += " AND fact.sender_id IN (SELECT value FROM json_each(?))"
        arguments = (json.dumps(accounts),)
    rows = connection.execute(_RESOURCE_ROWS + where + " ORDER BY fact.id DESC", arguments)
    facts = []
    for row in rows:
        scope = _scope(row)
        if (
            allows(scope)
            and person_for_claim(connection, scope, row["sender_id"]) == person_id
            and _source_exists(connection, scope, row, evidence)
        ):
            facts.append((row["id"], row["edited_content"] or row["text"]))
            if len(facts) == _REFERENCE_LIMIT:
                break
    return tuple(facts)


def profile_source_withdrawn(
    connection: Connection,
    fact_ids: tuple[int, ...],
    allows: ScopeCheck,
    check: EvidenceCheck,
) -> bool:
    """Distinguish unavailable originals from temporary route restrictions and manual edits."""
    rows = connection.execute(
        _RESOURCE_ROWS + " WHERE fact.id IN (SELECT value FROM json_each(?))"
        " AND fact.superseded_by IS NULL",
        (json.dumps(fact_ids),),
    )
    for row in rows:
        scope = _scope(row)
        if (
            row["is_enabled"]
            and not row["is_removed"]
            and not row["is_bundle_removed"]
            and allows(scope)
            and not _source_exists(connection, scope, row, check)
            and allows(scope)
        ):
            return True
    return False


def profile_backfill_page(
    connection: Connection,
    before: int | None,
    limit: int,
    allows: ScopeCheck,
    person_for_claim: PersonForClaim,
) -> tuple[int, dict[int, list[int]]]:
    """Page legacy facts by primary key, including skipped rows in the scan limit."""
    rows = connection.execute(
        """SELECT fact.id, fact.sender_id, fact.superseded_by, delta.route, delta.visibility
           FROM memory_summary_facts fact JOIN memory_summary_deltas delta ON delta.id=fact.delta_id
           WHERE fact.id < ? ORDER BY fact.id DESC LIMIT ?""",
        (before if before is not None else 2**63 - 1, limit),
    ).fetchall()
    candidates: dict[int, list[int]] = {}
    for row in rows:
        if row["sender_id"] and row["superseded_by"] is None and allows(scope := _scope(row)):
            owner = person_for_claim(connection, scope, row["sender_id"])
            if owner is not None:
                candidates.setdefault(owner, []).append(row["id"])
    return (rows[-1]["id"] if len(rows) == limit else 0), candidates


def mark_profile_fact(connection: Connection, owner: int, timestamp: datetime) -> None:
    """D414 keeps one pending ordinary refresh per owner, outside correction audit IDs."""
    connection.execute(
        """INSERT INTO memory_stale_marks (target_kind,target_key,reason,operation_id,marked_at)
           VALUES ('profile',?,'new_personal_fact','personal_facts',?)
           ON CONFLICT(target_kind,target_key,operation_id) DO UPDATE SET
           marked_at=excluded.marked_at,resolved_at=NULL""",
        (str(owner), timestamp.isoformat()),
    )


def _resource_status(
    connection: Connection, row: Row, check: EvidenceCheck
) -> Literal["active", "missing", "superseded"]:
    if row["superseded_by"] is not None:
        return "superseded"
    return "active" if _source_exists(connection, _scope(row), row, check) else "missing"


def delta_detail(
    connection: Connection,
    source: MemorySource,
    allow_scope: ScopeCheck,
    check: EvidenceCheck,
) -> HistoricalMemory | None:
    """返回经同一范围及当前事实证据复核的摘要段落，不读取聊天原文。"""
    return next(
        (
            memory
            for kind, memory in knowledge_summaries(
                connection,
                check,
                allow_scope,
                sources=(source,),
                include_inactive_paragraphs=True,
            )
            if kind == "summary" and memory.source == source
        ),
        None,
    )


def summary_detail(
    connection: Connection, source: MemorySource, allow_scope: ScopeCheck, check: EvidenceCheck
) -> HistoricalMemory | None:
    """只返回对当前管理者可知的派生值，绝不返回平台证据正文。"""
    if source.table == "summary_deltas":
        return delta_detail(connection, source, allow_scope, check)
    if (
        len(source.key) != 1
        or type(source.key[0]) is not int
        or not 0 < source.key[0] < 2**63
        or source != _summary_source(source.key[0])
    ):
        return None
    row = connection.execute(_RESOURCE_ROWS + " WHERE fact.id=?", source.key).fetchone()
    if row is None or not allow_scope(_scope(row)):
        return None
    status = _resource_status(connection, row, check)
    if not allow_scope(_scope(row)):
        return None
    evidence = _evidence(_scope(row), row) if status == "active" else ()
    return HistoricalMemory(
        source,
        (row["edited_content"] or row["text"]) if status == "active" else "",
        "会话事实",
        recorded_at=datetime.fromisoformat(row["recorded_at"]),
        status=status,
        evidence=evidence,
        entry_id=row["id"],
        is_enabled=bool(row["is_enabled"]),
        is_recallable=status == "active" and bool(row["is_enabled"]) and not row["is_removed"],
        is_removed=bool(row["is_removed"]),
    )


def _facts(connection: Connection, scope: SummaryScope, limit: int = -1) -> Cursor:
    return connection.execute(
        _RESOURCE_ROWS
        + """ WHERE delta.route=? AND delta.visibility=?
        AND fact.superseded_by IS NULL ORDER BY fact.id DESC LIMIT ?""",
        (*scope, limit),
    )


def _subject(row: Row) -> str:
    if row["sender_id"]:
        return ""
    return shared_subject(
        row["text"],
        row["value"],
        json.loads(row["entities"]),
        ((edge["subject"], edge["object"]) for edge in json.loads(row["relations"])),
    )


def _previous_fact(row: Row) -> PreviousFact:
    return PreviousFact(
        row["id"],
        row["edited_content"] or row["text"],
        row["sender_id"],
        row["predicate"],
        row["edited_content"] or row["value"],
        _subject(row),
    )


def previous_summary(
    connection: Connection, scope: SummaryScope, check: EvidenceCheck
) -> tuple[tuple[str, ...], tuple[PreviousFact, ...]]:
    """取最近被采纳的有效摘要；失去证据或包含旧结论的整条摘要不重读。"""
    deltas = connection.execute(
        """SELECT delta.id, coalesce(de.edited_content, delta.summary) AS summary
        FROM memory_summary_deltas delta
        LEFT JOIN memory_edits de ON de.kind='summary_delta' AND de.entry_id=delta.id
        WHERE delta.route=? AND delta.visibility=? AND delta.summary!=''
          AND coalesce(de.is_enabled, 1) AND NOT coalesce(de.is_removed, 0)
          AND NOT coalesce(de.is_bundle_removed, 0)
        AND NOT EXISTS (
            SELECT 1 FROM memory_summary_facts fact
            LEFT JOIN memory_edits edit ON edit.kind='summary' AND edit.entry_id=fact.id
            WHERE fact.delta_id=delta.id AND (fact.superseded_by IS NOT NULL
                OR NOT coalesce(edit.is_enabled, 1) OR coalesce(edit.is_removed, 0)
                OR coalesce(edit.is_bundle_removed, 0) OR edit.edited_content IS NOT NULL)
        ) ORDER BY delta.id DESC LIMIT ?""",
        (*scope, _REFERENCE_LIMIT),
    ).fetchall()
    summaries: list[str] = []
    for delta in reversed(deltas):
        evidence = connection.execute(
            "SELECT * FROM memory_summary_facts WHERE delta_id=?", (delta["id"],)
        )
        if all(_source_exists(connection, scope, row, check) for row in evidence):
            summaries.append(delta["summary"])
    # 修正过的事实以修订正文进入参考，值也取修订正文，不把旧值交回总结器（3.15 自检）。
    facts = [
        _previous_fact(row)
        for row in _facts(connection, scope, _REFERENCE_LIMIT)
        if row["is_enabled"]
        and not row["is_removed"]
        and not row["is_bundle_removed"]
        and _source_exists(connection, scope, row, check)
    ]
    return tuple(summaries), tuple(facts)


def _write_delta(
    connection: Connection,
    window: SummaryWindow,
    delta: SummaryDelta,
    timestamp: datetime,
    audit: bool,
    person_for_claim: PersonForClaim | None,
) -> tuple[int, ...]:
    material = {item.message_id: item for item in window.messages}
    delta_id = connection.execute(
        """INSERT INTO memory_summary_deltas (route, visibility, summary, entities, relations,
        recorded_at) VALUES (?, ?, ?, ?, ?, ?) RETURNING id""",
        (
            *window.scope,
            paragraph_text(connection, window, delta),
            json.dumps(delta.entities, ensure_ascii=False),
            json.dumps([relation.model_dump() for relation in delta.relations], ensure_ascii=False),
            timestamp.isoformat(),
        ),
    ).fetchone()["id"]
    identifiers: list[int] = []
    changed_people: set[int] = set()
    for fact in delta.facts:
        locations = [
            (
                material[item.message_id].sequence,
                item.message_id,
                [
                    image.component_path
                    for image in fact.image_evidence
                    if image.message_id == item.message_id
                ],
            )
            for item in (fact.source, fact.context)
            if item is not None
        ]
        identifier = connection.execute(
            """INSERT INTO memory_summary_facts (id, delta_id, local_id, text, predicate, value,
            sender_id, evidence)
            VALUES (max(coalesce((SELECT max(id) FROM memory_summary_facts),0),
              coalesce((SELECT max(entry_id) FROM memory_exclusions WHERE kind='summary'),0))+1,
              ?, ?, ?, ?, ?, ?, ?) RETURNING id""",
            (
                delta_id,
                fact.fact_id,
                fact.text,
                fact.predicate,
                fact.value,
                fact.claim_owner,
                json.dumps(locations, ensure_ascii=False),
            ),
        ).fetchone()["id"]
        identifiers.append(identifier)
        person = (
            person_for_claim(connection, window.scope, fact.claim_owner)
            if audit and person_for_claim is not None and fact.claim_owner
            else None
        )
        if fact.replaces is not None:
            connection.execute(
                "UPDATE memory_summary_facts SET superseded_by=? WHERE id=?",
                (identifier, fact.replaces),
            )
            if audit:
                record_correction(connection, fact.replaces, identifier, timestamp, person)
        elif person is not None:
            changed_people.add(person)
    if (
        changed_people
        and connection.execute(
            "SELECT 1 FROM sqlite_schema WHERE name='people_profile_refresh_versions'"
        ).fetchone()
    ):
        for owner in changed_people:
            mark_profile_fact(connection, owner, timestamp)
    return tuple(identifiers)


def _repeated_facts(
    connection: Connection, scope: SummaryScope, delta: SummaryDelta, check: EvidenceCheck
) -> set[str]:
    """Check every proposed identity beyond the limited model reference window."""
    proposals = {
        (fact.claim_owner, fact.predicate, fact.value, claim_subject(fact, delta)): fact.fact_id
        for fact in delta.facts
    }
    slots = ",".join("(?,?,?)" for _ in proposals)
    # Suppression and manual edits survive loss of evidence. Otherwise a genuinely
    # independent confirmation can re-establish a fact whose original was withdrawn.
    rows = connection.execute(
        _RESOURCE_ROWS
        + f""" WHERE delta.route=? AND delta.visibility=? AND fact.superseded_by IS NULL
              AND (fact.sender_id, fact.predicate, fact.value) IN ({slots})""",
        (*scope, *(part for claim in proposals for part in claim[:3])),
    )
    return {
        identifier
        for row in rows
        if (
            identifier := proposals.get(
                (row["sender_id"], row["predicate"], row["value"], _subject(row))
            )
        )
        is not None
        and (
            not row["is_enabled"]
            or row["is_removed"]
            or row["is_bundle_removed"]
            or row["edited_content"] is not None
            or _source_exists(connection, scope, row, check)
        )
    }


def _correction_history(
    connection: Connection,
    window: SummaryWindow,
    delta: SummaryDelta,
    changes: dict[str, tuple[str, ...]],
    check: EvidenceCheck,
) -> SummaryWindow:
    """Expand local validation only. Do not expose older facts in the prompt."""
    pairs = {(fact.claim_owner, fact.predicate) for fact in delta.facts if fact.fact_id in changes}
    slots = ",".join("(?,?)" for _ in pairs)
    rows = connection.execute(
        _RESOURCE_ROWS
        + f""" WHERE delta.route=? AND delta.visibility=? AND fact.superseded_by IS NULL
              AND (fact.sender_id, fact.predicate) IN ({slots})""",
        (*window.scope, *(part for pair in pairs for part in pair)),
    )
    known = {item.identifier for item in window.previous_facts}
    history = tuple(
        _previous_fact(row)
        for row in rows
        if row["id"] not in known
        and row["is_enabled"]
        and not row["is_removed"]
        and not row["is_bundle_removed"]
        and _source_exists(connection, window.scope, row, check)
    )
    return replace(window, previous_facts=window.previous_facts + history)


def save_summary(
    connection: Connection,
    window: SummaryWindow,
    delta: SummaryDelta,
    timestamp: datetime,
    check_window: WindowCheck,
    check_evidence: EvidenceCheck,
    *,
    audit_corrections: bool = True,
    person_for_claim: PersonForClaim | None = None,
) -> int | None:
    """Return a count only after atomically validating sources and advancing the cursor."""
    if (
        not window.messages
        or (window.work is None and summary_cursor(connection, window.scope) != window.start)
        or not check_window(connection, window)
    ):
        return None
    if window.work is not None:
        require_window(connection, window.work, window)
    summary, previous_facts = previous_summary(connection, window.scope, check_evidence)
    if (summary, previous_facts) != (window.previous_summaries, window.previous_facts):
        return None
    entity_groups = validate_delta(delta, window)
    if changes := correction_parts(delta, window):
        window = _correction_history(connection, window, delta, changes, check_evidence)
        try:
            delta = resolve_corrections(delta, window, changes)
            entity_groups = validate_delta(delta, window)
        except ValueError:
            # A conflict discovered outside the model window cannot advance the cursor.
            return None
    if delta.facts:
        repeated = _repeated_facts(connection, window.scope, delta, check_evidence)
        if any(
            fact.replaces is not None and (not audit_corrections or fact.fact_id in repeated)
            for fact in delta.facts
        ):
            return None
        repeated.update(excluded_facts(connection, window, delta))
        filtered = new_fact_delta(delta, entity_groups, repeated, window)
        if filtered is None:
            return None
        delta = filtered
    identifiers = ()
    if delta.facts:
        identifiers = _write_delta(
            connection,
            window,
            delta,
            timestamp,
            audit_corrections and correction_available(connection),
            person_for_claim,
        )
    if window.work is None:
        connection.execute(
            """INSERT INTO memory_summary_cursors VALUES (?, ?, ?)
            ON CONFLICT(route, visibility) DO UPDATE SET sequence=excluded.sequence""",
            (*window.scope, window.messages[-1].sequence),
        )
    else:
        settle_work(
            connection,
            window.work.key,
            window.work.revision,
            WorkOutcome(committed_ids=identifiers),
            timestamp,
        )
    return len(delta.facts)


def search_summaries(
    connection: Connection,
    scope: SummaryScope,
    keywords: Sequence[str],
    check: EvidenceCheck,
    limit: int,
    *,
    since: datetime | None,
    before: datetime | None,
    person_ids: frozenset[int] | None = None,
    person_for_claim: PersonForClaim | None = None,
    include_shared: bool = False,
) -> list[SummaryHit]:
    """只召回本范围仍有真实来源的事实，不召回自由叙述或旧值。"""
    terms = {word.strip().casefold() for word in keywords if word.strip()}
    if not terms:
        return []
    hits = []
    for row in _facts(connection, scope):
        text = row["edited_content"] or row["text"]
        folded = text.casefold()
        relevance = sum(word in folded for word in terms)
        if not relevance or not row["is_enabled"] or row["is_removed"] or row["is_bundle_removed"]:
            continue
        timestamp = datetime.fromisoformat(row["recorded_at"])
        if (since is not None and timestamp < since) or (
            before is not None and timestamp >= before
        ):
            continue
        if person_ids is not None and (row["sender_id"] or not include_shared):
            person_id = (
                person_for_claim(connection, scope, row["sender_id"])
                if person_for_claim is not None and row["sender_id"]
                else None
            )
            if person_id not in person_ids:
                continue
        if not _source_exists(connection, scope, row, check):
            continue
        hits.append(
            SummaryHit(
                _summary_source(row["id"]), timestamp, text, _evidence(scope, row), relevance
            )
        )
    hits.sort(key=lambda hit: (hit.relevance, hit.recorded_at), reverse=True)
    return hits[:limit]


def search_authorized_summaries(
    connection: Connection,
    keywords: Sequence[str],
    check: EvidenceCheck,
    allow_scope: ScopeCheck,
    limit: int,
    *,
    since: datetime | None,
    before: datetime | None,
    person_ids: frozenset[int] | None = None,
    person_for_claim: PersonForClaim | None = None,
    include_shared: bool = False,
) -> list[SummaryHit]:
    """跨会话读取获准的派生事实，不开放平台原文。"""
    scopes = authorized_summary_scopes(connection, allow_scope)
    hits: list[SummaryHit] = []
    for scope in scopes:
        if allow_scope(scope):
            hits.extend(
                search_summaries(
                    connection,
                    scope,
                    keywords,
                    check,
                    limit,
                    since=since,
                    before=before,
                    person_ids=person_ids,
                    person_for_claim=person_for_claim,
                    include_shared=include_shared,
                )
            )
    current = authorized_summary_scopes(connection, allow_scope)
    if scopes != current:
        return []
    hits.sort(key=lambda hit: (hit.relevance, hit.recorded_at, hit.source.key), reverse=True)
    return hits[:limit]
