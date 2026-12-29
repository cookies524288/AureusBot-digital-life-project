"""长期总结的增量、同域游标与来源检查；只存派生内容及证据定位。"""

import json
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import groupby
from sqlite3 import Connection, Cursor, Row
from typing import Literal

from aureus.common.conversation_episode_schema import open_conversation_episodes
from aureus.common.fact_support_schema import open_fact_supports
from aureus.common.fact_version_schema import open_fact_versions
from aureus.common.history_job_schema import open_history_jobs
from aureus.common.image_memory_schema import open_image_memory
from aureus.common.summary_work_schema import open_summary_work
from aureus.memory.correction import correction_available
from aureus.memory.episode_sources import queue_inputs
from aureus.memory.episode_store import visible_episodes
from aureus.memory.fact_paragraphs import bound_edges, bound_paragraphs, publish_units
from aureus.memory.fact_publication import (
    current_targets,
    plan_exact,
    publish_exact,
    record_possible,
    resolved_targets,
)
from aureus.memory.fact_publication import mark_profile_fact as mark_profile_fact
from aureus.memory.fact_supports import (
    RESOURCE_ROWS as _RESOURCE_ROWS,
)
from aureus.memory.fact_supports import (
    EvidenceCheck as EvidenceCheck,
)
from aureus.memory.fact_supports import (
    Observation,
    current_at,
    disputed,
    observations,
    previous_fact,
    valid_groups,
)
from aureus.memory.fact_supports import (
    PersonForClaim as PersonForClaim,
)
from aureus.memory.fact_supports import (
    ScopeCheck as ScopeCheck,
)
from aureus.memory.fact_supports import (
    scope_of as _scope,
)
from aureus.memory.fact_versions import (
    correction_history,
    hold_ambiguous,
    update_disputes,
    visible_links,
)
from aureus.memory.history import HistoricalMemory, MemoryEvidence, MemorySource
from aureus.memory.history_jobs import history_current
from aureus.memory.image_links import publish_window_links
from aureus.memory.image_targets import ImageCheck, LinkAccess
from aureus.memory.profile_sources import (
    profile_backfill_page as profile_backfill_page,
)
from aureus.memory.profile_sources import (
    profile_refresh_facts as profile_refresh_facts,
)
from aureus.memory.profile_sources import (
    profile_source_withdrawn as profile_source_withdrawn,
)
from aureus.memory.recall_constraints import RecallConstraints
from aureus.memory.sparse import graph_seed_deltas, ranked_matches
from aureus.memory.summary_protocol import (
    PreviousFact,
    SummaryDelta,
    SummaryScope,
    SummaryWindow,
    correction_parts,
    new_fact_delta,
    resolve_corrections,
    validate_delta,
)
from aureus.memory.summary_work import (
    WorkOutcome,
    require_window,
    settle_partial,
    settle_work,
    summary_cursor,
)

_REFERENCE_LIMIT = 16
type WindowCheck = Callable[[Connection, SummaryWindow], bool]


@dataclass(frozen=True)
class SummaryHit:
    """仅返回经实时授权验证的事实，附证据定位而非消息正文。"""

    source: MemorySource
    recorded_at: datetime | None
    text: str
    evidence: tuple[MemoryEvidence, ...]
    relevance: float
    sparse_score: float
    owner_key: str | None
    is_shared_fact: bool
    has_independent_support: bool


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
        open_fact_versions(connection)
        open_conversation_episodes(connection)
        open_history_jobs(connection)
        open_image_memory(connection)


def _current(
    conn: Connection,
    scope: SummaryScope,
    row: Row,
    check: EvidenceCheck,
    eligible: Callable[[Observation], bool] | None = None,
) -> Observation | None:
    return next(
        valid_groups(conn, row, check, lambda candidate: candidate == scope, eligible=eligible),
        None,
    )


class SummaryVisibilityChangedError(RuntimeError):
    """管理查询期间授权变化，不能披露本次统计。"""


def authorized_summary_scopes(connection: Connection, allows: ScopeCheck) -> set[SummaryScope]:
    """从同一数据库快照复核目前管理或召回可见的完整来源范围。"""
    rows = connection.execute(
        """SELECT route, visibility FROM memory_summary_deltas
           UNION SELECT route, visibility FROM memory_fact_supports"""
    )
    return {scope for row in rows if allows(scope := _scope(row))}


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
    constraints: RecallConstraints | None = None,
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

    def eligible(group: Observation) -> bool:
        return constraints is None or constraints.check_observation(
            connection, group, person_for_claim
        )

    for episode in visible_episodes(
        connection,
        (allows, check),
        delta_ids if sources is not None else None,
        constraints=constraints,
        include_inactive=include_inactive_paragraphs,
    ):
        if (
            since is None
            or through is None
            or (episode.recorded_at and since <= episode.recorded_at <= through)
        ):
            yield "summary", episode
    dated = bool(constraints and constraints.dated)
    for paragraph in bound_paragraphs(
        connection,
        check,
        allows,
        delta_ids if sources is not None else None,
        since,
        through,
        include_inactive_paragraphs,
        eligible if constraints else None,
    ):
        yield "summary", paragraph
    where = " WHERE " + " AND ".join(filters) if filters else ""
    order = " ORDER BY fact.delta_id, fact.id"
    rows = connection.execute(_RESOURCE_ROWS + where + order, arguments)
    for delta_id, group in groupby(rows, key=lambda row: row["delta_id"]):
        facts = tuple(group)
        scope = _scope(facts[0])
        timestamp = datetime.fromisoformat(facts[0]["recorded_at"])
        active: dict[int, Observation] = {}
        for row in facts:
            if (
                (
                    row["superseded_by"] is not None
                    and (not dated or not row["valid_to"] or row["superseded_by"] == row["id"])
                )
                or not row["is_enabled"]
                or row["is_removed"]
                or row["is_bundle_removed"]
            ):
                continue
            groups = valid_groups(connection, row, check, allows, eligible=eligible)
            group = next(groups, None)
            if group is None:
                continue
            if group.scope == scope and row["superseded_by"] is None:
                active[row["id"]] = group
            elif row["superseded_by"] is None and (
                local := _current(connection, scope, row, check, eligible)
            ):
                active[row["id"]] = local
            if sources is not None and row["id"] not in fact_ids:
                continue
            sender = group.assertion.sender_id
            if constraints:
                person_id = constraints.owner_id(connection, group, person_for_claim)
            else:
                person_id = (
                    person_for_claim(connection, group.scope, sender)
                    if person_for_claim is not None and sender
                    else None
                )
            yield (
                "fact",
                HistoricalMemory(
                    _summary_source(row["id"]),
                    row["edited_content"] or row["text"],
                    "过往会话事实" if dated else "会话事实",
                    recorded_at=group.observed_at if constraints else timestamp,
                    evidence=group.evidence(),
                    person_key=f"aureus:{person_id}" if person_id is not None else None,
                    is_shared_fact=not group.assertion.sender_id,
                    has_independent_support=next(groups, None) is not None,
                ),
            )
        if not allows(scope):
            continue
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
                recorded_at=(
                    max((g.observed_at for g in active.values() if g.observed_at), default=None)
                    if constraints
                    else timestamp
                ),
                entry_id=delta_id,
                evidence=tuple(item for fact in facts for item in active[fact["id"]].evidence()),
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
    limit: int,
    constraints: RecallConstraints,
    person_for_claim: PersonForClaim | None,
) -> Iterator[tuple[HistoricalMemory, int, float]]:
    """Resolve just the selected IDs and constrain every supporting fact."""
    matches = ranked_matches(keywords, "summary_delta")
    if not matches.prefix and constraints.since is None and constraints.before is None:
        return
    source = matches.source("memory_summary_deltas delta", "delta.id")
    order = "relevance DESC,sparse_score," if matches.prefix else ""
    rows = connection.execute(
        matches.prefix
        + f"""SELECT delta.id,{matches.scores} FROM {source}
        LEFT JOIN memory_edits edit ON edit.kind='summary_delta' AND edit.entry_id=delta.id
        WHERE delta.summary<>'' AND coalesce(edit.is_enabled,1) AND NOT coalesce(edit.is_removed,0)
            AND NOT coalesce(edit.is_bundle_removed,0)
        ORDER BY {order}delta.id DESC""",
        matches.parameters,
    )
    for row in rows:
        key = MemorySource("aureus", "memory", "summary_deltas", (row["id"],))
        for _, memory in knowledge_summaries(
            connection,
            check,
            allows,
            sources=(key,),
            constraints=constraints,
            person_for_claim=person_for_claim,
        ):
            yield memory, row["relevance"], row["sparse_score"]
            limit -= 1
            if limit <= 0:
                return


def runtime_graph_facts(
    connection: Connection,
    check: EvidenceCheck,
    allows: ScopeCheck,
    potential_seed: Callable[[str], bool],
    *,
    keywords: Sequence[str],
    eligible: Callable[[Observation], bool] | None = None,
    owner_key_of: Callable[[Observation], str | None] | None = None,
) -> list[tuple[SummaryScope, tuple[str, str, str], HistoricalMemory]]:
    """Verify originals for edges incident to a possible seed, before final seed ranking."""
    delta_ids = graph_seed_deltas(connection, keywords)
    if not delta_ids:
        return []
    rows = connection.execute(
        _RESOURCE_ROWS
        + """ WHERE fact.delta_id IN (SELECT value FROM json_each(?))
          AND delta.relations <> '[]' AND fact.superseded_by IS NULL
          AND coalesce(edit.is_enabled, 1) AND NOT coalesce(edit.is_removed, 0)
          AND NOT coalesce(edit.is_bundle_removed, 0)
          AND edit.edited_content IS NULL ORDER BY fact.id DESC""",
        (json.dumps(delta_ids),),
    )
    deltas: dict[int, list[tuple[str, str, str]]] = {}
    result = list(
        bound_edges(connection, check, allows, potential_seed, delta_ids, eligible, owner_key_of)
    )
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
        if not edges or not (group := _current(connection, scope, row, check, eligible)):
            continue
        memory = HistoricalMemory(
            _summary_source(row["id"]),
            row["text"],
            "会话事实",
            recorded_at=group.observed_at,
            person_key=owner_key_of(group) if owner_key_of else None,
            is_shared_fact=not group.assertion.sender_id,
            evidence=group.evidence(),
        )
        result.extend((scope, edge, memory) for edge in edges)
    return result


def summary_catalog(
    connection: Connection,
    scopes: set[SummaryScope],
    check: EvidenceCheck,
    *,
    recallable_only: bool = False,
    now: datetime | None = None,
    historical: set[int] | None = None,
) -> list[tuple[int, str]]:
    """列出当前管理者可知的键与状态；授权范围外不返回键或计数。"""
    result = []
    for row in connection.execute(_RESOURCE_ROWS):
        if recallable_only and (
            not row["is_enabled"] or row["is_removed"] or row["is_bundle_removed"]
        ):
            continue
        if not any(group.scope in scopes for group in observations(connection, row)):
            continue
        if row["superseded_by"] is not None:
            status = "superseded"
        elif disputed(connection, row, check, scopes.__contains__):
            status = "conflicted"
        else:
            groups = valid_groups(connection, row, check, scopes.__contains__)
            group = next(groups, None)
            status = "active" if group else "missing"
            if group and not current_at(group, now) and not any(current_at(g, now) for g in groups):
                if recallable_only:
                    continue
                if historical is not None:
                    historical.add(row["id"])
        if not recallable_only or status == "active":
            result.append((row["id"], status))
    return result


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
    connection: Connection,
    source: MemorySource,
    allow_scope: ScopeCheck,
    check: EvidenceCheck,
    *,
    now: datetime | None = None,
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
    if row is None:
        return None
    supports = []
    available = False
    conflict = disputed(connection, row, check, allow_scope)
    hidden_conflict = not conflict and disputed(connection, row, check)
    for group in observations(connection, row):
        if not allow_scope(group.scope):
            continue
        if row["superseded_by"] is not None:
            supports.append(group.detail("superseded"))
        elif conflict:
            supports.append(group.detail("conflicted"))
        elif (
            not hidden_conflict
            and group.assertion.locations
            and check(connection, group.scope, group.assertion)
        ):
            available = available or current_at(group, now)
            supports.append(group.detail("active"))
        else:
            supports.append(group.detail("missing"))
        if not allow_scope(group.scope):
            return None
    if not supports:
        return None
    evidence = tuple(dict.fromkeys(e for support in supports for e in support.evidence))
    status = (
        "conflicted"
        if conflict
        else (
            "superseded"
            if row["superseded_by"] is not None
            else ("active" if evidence else "missing")
        )
    )
    possible, successor = visible_links(connection, row, allow_scope)
    return HistoricalMemory(
        source,
        (row["edited_content"] or row["text"]) if status == "active" else "",
        "会话事实",
        recorded_at=datetime.fromisoformat(row["recorded_at"]),
        status=status,
        valid_from=datetime.fromisoformat(row["valid_from"]) if row["valid_from"] else None,
        valid_to=datetime.fromisoformat(row["valid_to"]) if row["valid_to"] else None,
        possible_duplicates=possible,
        superseded_by=successor,
        evidence=evidence,
        supports=tuple(supports),
        entry_id=row["id"],
        is_enabled=bool(row["is_enabled"]),
        is_recallable=available and bool(row["is_enabled"]) and not row["is_removed"],
        is_removed=bool(row["is_removed"]),
    )


def _facts(connection: Connection, scope: SummaryScope, limit: int = -1) -> Cursor:
    return connection.execute(
        _RESOURCE_ROWS
        + """ WHERE ((delta.route=? AND delta.visibility=?) OR fact.id IN (
               SELECT fact_id FROM memory_fact_supports WHERE route=? AND visibility=?))
        AND fact.superseded_by IS NULL ORDER BY fact.id DESC LIMIT ?""",
        (*scope, *scope, limit),
    )


def previous_summary(
    connection: Connection,
    scope: SummaryScope,
    check: EvidenceCheck,
    *,
    when: datetime | None = None,
) -> tuple[tuple[str, ...], tuple[PreviousFact, ...]]:
    """取最近被采纳的有效摘要；失去证据或包含旧结论的整条摘要不重读。"""

    def eligible(g: Observation) -> bool:
        return current_at(g, when)

    deltas = connection.execute(
        """SELECT delta.id, coalesce(de.edited_content, delta.summary) AS summary
        FROM memory_summary_deltas delta
        LEFT JOIN memory_edits de ON de.kind='summary_delta' AND de.entry_id=delta.id
        WHERE delta.route=? AND delta.visibility=? AND delta.summary!=''
          AND NOT EXISTS(SELECT 1 FROM memory_conversation_episodes WHERE delta_id=delta.id)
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
    bound = {
        item.entry_id
        for item in bound_paragraphs(
            connection,
            check,
            lambda s: s == scope,
            {delta["id"] for delta in deltas},
            eligible=eligible,
        )
    }
    for delta in reversed(deltas):
        evidence = connection.execute(
            _RESOURCE_ROWS + " WHERE fact.delta_id=?", (delta["id"],)
        ).fetchall()
        if delta["id"] in bound or (
            evidence and all(_current(connection, scope, row, check, eligible) for row in evidence)
        ):
            summaries.append(delta["summary"])
    # 修正过的事实以修订正文进入参考，值也取修订正文，不把旧值交回总结器（3.15 自检）。
    facts = [
        previous_fact(row, group)
        for row in _facts(connection, scope, _REFERENCE_LIMIT)
        if row["is_enabled"]
        and not row["is_removed"]
        and not row["is_bundle_removed"]
        and (group := _current(connection, scope, row, check, eligible))
    ]
    return tuple(summaries), tuple(facts)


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
    allows: ScopeCheck | None = None,
    image_learning: ImageCheck | None = None,
) -> int | None:
    """Return a count only after atomically validating sources and advancing the cursor."""
    if (
        not window.messages
        or (window.pending and window.work is None)
        or (window.work is None and summary_cursor(connection, window.scope) != window.start)
        or not check_window(connection, window)
    ):
        return None
    result = publish_summary(
        connection,
        window,
        delta,
        timestamp,
        check_evidence,
        audit_corrections=audit_corrections,
        person_for_claim=person_for_claim,
        allows=allows,
        image_learning=image_learning,
    )
    if result is None:
        return None
    window, identifiers = result
    if window.work is None:
        connection.execute(
            """INSERT INTO memory_summary_cursors VALUES (?, ?, ?)
            ON CONFLICT(route, visibility) DO UPDATE SET sequence=excluded.sequence""",
            (*window.scope, window.messages[-1].sequence),
        )
    elif window.pending:
        settle_partial(connection, window.work, window.pending, len(identifiers), timestamp)
    else:
        settle_work(
            connection,
            window.work.key,
            window.work.revision,
            WorkOutcome(committed_ids=identifiers),
            timestamp,
        )
    return len(identifiers)


def publish_summary(
    connection: Connection,
    window: SummaryWindow,
    delta: SummaryDelta,
    timestamp: datetime,
    check_evidence: EvidenceCheck,
    *,
    audit_corrections: bool,
    person_for_claim: PersonForClaim | None,
    allows: ScopeCheck | None,
    image_learning: ImageCheck | None = None,
) -> tuple[SummaryWindow, tuple[int, ...]] | None:
    """Publish checked proposals. Each caller owns its source checks and work receipt."""
    if not current_targets(connection, window, person_for_claim):
        return None
    if window.work is not None:
        require_window(connection, window.work, window)
    if window.history is not None:
        if not window.work or not history_current(connection, window.work):
            return None
        summary, previous_facts = (), ()
    else:
        summary, previous_facts = previous_summary(
            connection, window.scope, check_evidence, when=timestamp
        )
    if (summary, previous_facts) != (window.previous_summaries, window.previous_facts):
        return None
    entity_groups = validate_delta(delta, window)
    if changes := correction_parts(delta, window):
        window = correction_history(
            connection,
            window,
            delta,
            changes,
            check_evidence,
            allows or (lambda scope: scope == window.scope),
            person_for_claim,
        )
        try:
            delta = resolve_corrections(delta, window, changes)
            entity_groups = validate_delta(delta, window)
        except ValueError:
            if not (held := hold_ambiguous(window, delta, changes)):
                return None
            window, delta = held
            entity_groups = validate_delta(delta, window)
    plan = plan_exact(
        connection,
        window,
        delta,
        timestamp,
        person_for_claim,
        check_evidence,
        allows or (lambda scope: scope == window.scope),
    )
    if plan is None:
        return None
    accepted = delta
    if delta.facts:
        repeated = {f.fact_id for f in delta.facts if f.fact_id not in plan.new}
        if any(
            fact.replaces is not None and (not audit_corrections or fact.fact_id in repeated)
            for fact in delta.facts
        ):
            return None
        filtered = new_fact_delta(delta, entity_groups, repeated, window)
        if filtered is None:
            return None
        delta = filtered
    last_delta = connection.execute(
        "SELECT coalesce(max(id),0) FROM memory_summary_deltas"
    ).fetchone()[0]
    identifiers = publish_exact(
        connection,
        window,
        delta,
        plan,
        timestamp,
        audit_corrections and correction_available(connection),
    )
    update_disputes(connection, window, person_for_claim)
    targets = resolved_targets(plan, identifiers)
    record_possible(connection, window.decisions, targets)
    publish_units(connection, window, accepted, targets, timestamp, check_evidence)
    if window.work is None or window.work.partition.lane == "new":
        published = dict(zip(plan.new, identifiers, strict=True))
        additions = [(published[label], group) for label, group in plan.new.items()]
        additions.extend(
            (published[key] if isinstance(key, str) else key, group)
            for key, group in plan.additions
        )
        queue_inputs(connection, window.scope, last_delta, additions, check_evidence, timestamp)
        if image_learning and allows:
            publish_window_links(
                connection,
                window,
                targets.values(),
                LinkAccess(allows, check_evidence, image_learning, timestamp),
            )
    return window, identifiers


def recall_scope(
    allows: ScopeCheck | None, target: SummaryScope | ScopeCheck | None
) -> ScopeCheck | None:
    """Intersect a console grant with runtime access, or validate the conversation target."""
    if target is None:
        return None
    if callable(target):
        if allows is None:
            return None
        return lambda scope: allows(scope) and target(scope)
    if allows is None:
        return lambda scope: scope == target
    return allows if allows(target) else None


def search_authorized_summaries(
    connection: Connection,
    keywords: Sequence[str],
    check: EvidenceCheck,
    allow_scope: ScopeCheck,
    limit: int,
    *,
    constraints: RecallConstraints | None = None,
    person_for_claim: PersonForClaim | None = None,
) -> list[SummaryHit]:
    """Resolve each allowed support separately, prior to clipping the ranked stream."""
    matches = ranked_matches(keywords, "summary")
    if not matches.prefix and (
        keywords
        or constraints is None
        or (
            constraints.person_keys is None
            and constraints.since is None
            and constraints.before is None
        )
    ):
        return []
    criteria = constraints or RecallConstraints()

    def eligible(group: Observation) -> bool:
        return criteria.check_observation(connection, group, person_for_claim)

    source = matches.source(f"({_RESOURCE_ROWS}) candidate", "candidate.id")
    order = "relevance DESC,sparse_score," if matches.prefix else ""
    rows = connection.execute(
        matches.prefix
        + f"""SELECT candidate.*,{matches.scores}
        FROM {source} WHERE (candidate.superseded_by IS NULL OR
            ({int(criteria.dated)} AND candidate.superseded_by<>candidate.id
              AND candidate.valid_to IS NOT NULL)) AND candidate.is_enabled
            AND NOT candidate.is_removed AND NOT candidate.is_bundle_removed
        ORDER BY {order}candidate.id DESC""",
        matches.parameters,
    )
    hits = []
    selected: set[SummaryScope] = set()
    for row in rows:
        groups = valid_groups(connection, row, check, allow_scope, eligible=eligible)
        group = next(groups, None)
        if not group:
            continue
        selected.add(group.scope)
        owner = criteria.owner_id(connection, group, person_for_claim)
        hits.append(
            SummaryHit(
                _summary_source(row["id"]),
                group.observed_at,
                row["edited_content"] or row["text"],
                group.evidence(),
                row["relevance"],
                row["sparse_score"],
                f"aureus:{owner}" if owner is not None else None,
                not group.assertion.sender_id,
                next(groups, None) is not None,
            )
        )
        if len(hits) >= limit:
            break
    return hits if all(allow_scope(scope) for scope in selected) else []
