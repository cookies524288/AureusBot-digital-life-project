"""Project the effective jargon catalog for recall and workbench pagination."""

import json
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from functools import cache, partial
from sqlite3 import Connection, Cursor

from aureus.memory.language_import import (
    IMPORT_JARGON_ACTIVITY,
    IMPORT_JARGON_CLASSIFICATION,
    IMPORT_JARGON_TIMESTAMP,
    JARGON_TABLE,
    VISIBLE_IMPORT_JARGON,
    import_entry_key,
    imported_author_sql,
    packaged_jargon_status,
)
from aureus.memory.language_matching import (
    MIN_JARGON_EVIDENCE,
    JargonStatus,
    LanguageAuthor,
    LanguageEntry,
    message_text,
    normalize,
)
from aureus.memory.language_online import (
    EvidenceCheck,
    ObservationCheck,
    jargon_support,
    observed_support,
)
from aureus.memory.learning_workbench_ids import (
    WorkbenchOrder,
    _page_parameters,
    activity_sql,
    page_order,
    report_missing,
    selected_parameters,
)


@dataclass(frozen=True)
class WorkbenchJargon:
    """黑话列表一行所需的编号、正文、来源与定性。"""

    identifier: int
    entry_key: str
    text: str
    detail: str
    count: int
    scope: str
    scope_keys: tuple[str, ...]
    enabled: bool
    removed: bool
    pending_scope: bool
    jargon_status: JargonStatus
    created_at: float | None
    active_at: float | None
    created_by: LanguageAuthor = "AI"


@dataclass(frozen=True)
class JargonFilters:
    """Apply the same filters to the result count and the requested page."""

    jargon_status: str | None = None
    is_jargon: bool | None = None
    is_global: bool | None = None
    is_complete: bool | None = None
    removed: bool = False
    created_by: LanguageAuthor | None = None


def _sources(*, selected: bool = False) -> str:
    # Drive each recheck from the selected primary keys, even when SQLite would
    # otherwise prefer scanning every jargon row through an index on kind.
    def source(table: str, keys: str, match: str) -> str:
        if not selected:
            return table
        return f"json_each(:{keys}) AS chosen CROSS JOIN {table} ON {match}"

    imported = source(
        "language_import_rows",
        JARGON_TABLE,
        "instance = json_extract(chosen.value, '$[0]') "
        "AND source_key = json_extract(chosen.value, '$[1]')",
    )
    # Preserve _read_entries' tie order. Online decisions are provisional
    # until the matching row's originals have been checked.
    return f"""
WITH observed AS (
    SELECT entry.id, entry.text, entry.detail, (
        SELECT count(*) FROM language_evidence AS evidence
        JOIN language_observations USING (source_key) WHERE evidence.entry_id = entry.id
    ) AS count
    FROM {source("language_entries AS entry", "observed", "entry.id = chosen.value")}
    WHERE entry.kind = 'jargon'
), imported AS (
    SELECT instance, source_key, count,
           coalesce(nullif(text, ''), jargon_import_text(raw_values, 'content')) AS text,
           coalesce(nullif(detail, ''), jargon_import_text(raw_values, 'meaning')) AS detail,
           {IMPORT_JARGON_CLASSIFICATION} AS classification,
           {IMPORT_JARGON_TIMESTAMP} AS created_at,
           {IMPORT_JARGON_ACTIVITY} AS import_activity,
           {imported_author_sql("raw_values")} AS created_by
    FROM {imported} WHERE table_name = :import_table AND {VISIBLE_IMPORT_JARGON}
), sources(entry_key, text, detail, count, origin, digest, pending, classification,
           created_at, import_activity, created_by, source_order, item_order, suborder) AS (
    SELECT json_array('observed', id), text, detail, count, NULL, NULL, 0, 'confirmed',
           NULL, NULL, 'AI', 1, id, NULL
    FROM observed WHERE count >= :minimum_evidence
    UNION ALL
    SELECT 'online:' || term.id, term.text, coalesce(decision.meaning, ''),
           NULL,
           term.scope, NULL, 0, CASE decision.outcome WHEN 'accepted' THEN 'confirmed'
               WHEN 'similar' THEN 'non_jargon' ELSE 'candidate' END,
           NULL, NULL, 'AI', 2, term.id, NULL
    FROM {source("language_online_terms AS term", "online", "term.id = chosen.value")}
    LEFT JOIN language_jargon_decisions AS decision
        ON decision.term_id = term.id AND decision.evidence_count = (
            SELECT max(evidence_count) FROM language_jargon_decisions WHERE term_id = term.id
            AND outcome IN ('accepted', 'similar')
        )
    WHERE term.kind = 'jargon' AND EXISTS (
        SELECT 1 FROM language_online_evidence AS evidence
        JOIN language_observations USING (source_key) WHERE evidence.term_id = term.id
    )
    UNION ALL
    SELECT jargon_import_key(instance, source_key), text, detail, count + (
        SELECT count(*) FROM language_import_observations AS evidence
        JOIN language_observations AS sample ON sample.source_key = evidence.observation_key
        WHERE evidence.instance = imported.instance AND evidence.table_name = :import_table
          AND evidence.source_key = imported.source_key
    ), NULL, NULL, 0, classification, created_at, import_activity, created_by,
       3, instance, source_key
    FROM imported WHERE text <> ''
    UNION ALL
    SELECT 'package:' || package.digest, package.text, package.detail, package.count, NULL,
           package.digest, NOT EXISTS (
               SELECT 1 FROM language_reusable_packages AS reusable
               WHERE reusable.digest = package.digest
           ), jargon_package_status(package.original), NULL, NULL,
           {imported_author_sql("package.original")}, 4, package.digest, NULL
    FROM {source("language_package_rows AS package", "package", "package.digest = chosen.value")}
    WHERE package.kind = 'jargon'
    UNION ALL
    SELECT json_array('manual', manual.id), text, detail, 0, NULL, NULL, 0,
           CASE WHEN detail <> '' THEN 'confirmed' ELSE 'candidate' END,
           NULL, NULL, 'MANUAL', 5, -manual.id, NULL
    FROM {source("language_manual AS manual", "manual", "manual.id = chosen.value")}
    WHERE kind = 'jargon'
), effective AS (
    SELECT sources.*, edit.text IS NOT NULL AS edited,
           coalesce(edit.text, sources.text) AS current_text,
           CASE WHEN edit.text IS NULL THEN sources.detail ELSE edit.detail END AS current_detail,
           NOT :removed AND NOT sources.pending AND edit.is_enabled IS NOT 0 AS enabled
    FROM sources
    LEFT JOIN language_edits AS edit ON edit.entry_key = sources.entry_key
    LEFT JOIN language_removed AS removal ON removal.entry_key = sources.entry_key
    WHERE (removal.entry_key IS NOT NULL) = :removed
)
"""


_AVAILABLE = """
SELECT entry_key, current_text, current_detail, count, edited
FROM effective WHERE enabled AND current_detail <> ''
"""
_SELECTED = _sources(selected=True) + _AVAILABLE
_REFERENCE = (
    _sources() + _AVAILABLE + " AND jargon_hit(current_text) "
    "ORDER BY source_order, item_order, suborder"
)

_CATALOG = (
    _sources()
    + f"""
, visible AS (
    SELECT identifier.id, effective.entry_key, effective.digest, effective.count, effective.pending,
           current_text AS text, current_detail AS detail, edited,
           CASE WHEN meta.entry_key IS NULL THEN effective.origin ELSE meta.origin_scope END
               AS origin,
           coalesce(meta.created_at, effective.created_at) AS created_at, effective.created_by,
           effective.import_activity,
           enabled, classification, (SELECT status FROM language_jargon_reviews
                    WHERE entry_key = effective.entry_key ORDER BY id DESC LIMIT 1) AS review
    FROM effective
    LEFT JOIN learning_workbench_ids AS identifier
        ON identifier.kind = 'jargon' AND identifier.entry_key = effective.entry_key
    LEFT JOIN learning_workbench_metadata AS meta
        ON meta.kind = 'jargon' AND meta.entry_key = effective.entry_key
), matches AS MATERIALIZED (
    SELECT *, {activity_sql("jargon")} AS active_at, CASE WHEN id IS NOT NULL
        AND (:targets = '[]' OR origin IN (SELECT value FROM json_each(:targets)) OR EXISTS (
            SELECT 1 FROM language_package_scopes AS source
            WHERE source.digest = visible.digest AND source.conversation_key IN (
                SELECT value FROM json_each(:targets)
            )
        ))
        AND (:is_global IS NULL OR (NOT pending) = :is_global)
        AND (:created_by IS NULL OR created_by = :created_by)
        THEN CASE WHEN :match_all THEN 1
            ELSE jargon_matches(entry_key, text, detail, classification, edited, review) END
        ELSE 0 END AS matched
    FROM visible
), counts AS (
    SELECT count(*) FILTER (WHERE id IS NULL) AS unidentified,
           count(*) FILTER (WHERE matched) AS total FROM matches
), page AS (
    SELECT * FROM matches WHERE matched ORDER BY {{order}} LIMIT :limit OFFSET :offset
)
SELECT page.*, counts.total, counts.unidentified,
       (SELECT json_group_array(conversation_key ORDER BY conversation_key)
        FROM language_package_scopes WHERE digest = page.digest AND conversation_key <> ''
       ) AS scopes
FROM counts LEFT JOIN page ON TRUE ORDER BY {{order}}
"""
)


def _import_text(raw: str, field: str) -> str:
    return str(json.loads(raw).get(field) or "").strip()


def _prepare_catalog(connection: Connection) -> None:
    connection.create_function(
        "jargon_import_key", 2, partial(import_entry_key, JARGON_TABLE), deterministic=True
    )
    connection.create_function("jargon_import_text", 2, _import_text, deterministic=True)
    connection.create_function(
        "jargon_package_status", 1, packaged_jargon_status, deterministic=True
    )
    connection.execute("BEGIN")


def jargon_candidates(
    connection: Connection,
    texts: Sequence[str],
    check: EvidenceCheck | None,
    observed: ObservationCheck | None = None,
) -> list[LanguageEntry]:
    """Load only fields used in ranking and rendering matching, available terms."""
    messages = [normalize(message_text(text)) for text in texts]
    if not any(messages):
        return []

    def hit(text: str) -> bool:
        term = normalize(text)
        return bool(term) and any(term in message for message in messages)

    _prepare_catalog(connection)
    connection.create_function("jargon_hit", 1, hit, deterministic=True)
    rows = connection.execute(
        _REFERENCE,
        {"import_table": JARGON_TABLE, "minimum_evidence": MIN_JARGON_EVIDENCE, "removed": False},
    )
    return _available_entries(connection, rows, check, observed)


def selected_jargon_current(
    connection: Connection,
    selected: Sequence[LanguageEntry],
    check: EvidenceCheck | None,
    observed: ObservationCheck | None = None,
) -> bool:
    """Check each exact displayed term and meaning, independently of later ranking."""
    expected = {(entry.entry_key, entry.text, entry.detail) for entry in selected}
    _prepare_catalog(connection)
    rows = connection.execute(
        _SELECTED,
        {
            "import_table": JARGON_TABLE,
            "minimum_evidence": MIN_JARGON_EVIDENCE,
            "removed": False,
            **selected_parameters((entry.entry_key for entry in selected), JARGON_TABLE),
        },
    )
    current = _available_entries(connection, rows, check, observed)
    return expected == {(entry.entry_key, entry.text, entry.detail) for entry in current}


def _available_entries(
    connection: Connection,
    rows: Cursor,
    check: EvidenceCheck | None,
    observed: ObservationCheck | None,
) -> list[LanguageEntry]:
    entries = []
    for row in rows:
        key = row["entry_key"]
        count = row["count"]
        if key.startswith('["observed",') and observed:
            count = observed_support(connection, key, observed)
            if count < MIN_JARGON_EVIDENCE:
                continue
        if key.startswith("online:"):
            count, supported = jargon_support(connection, int(key[7:]), check)
            if not supported and not row["edited"]:
                continue
        entries.append(
            LanguageEntry(
                row["current_text"],
                row["current_detail"],
                "",
                count,
                (),
                frozenset(),
                entry_key=key,
            )
        )
    return entries


def read_jargon_page(
    connection: Connection,
    targets: Collection[str],
    search: str,
    offset: int,
    limit: int,
    *,
    check: EvidenceCheck | None = None,
    filters: JargonFilters = JargonFilters(),
    ascending: bool = False,
    order_by: WorkbenchOrder = "id",
) -> tuple[list[WorkbenchJargon], int]:
    """Apply filters and report missing identifiers without displaying them."""
    search = search.casefold()

    @cache
    def support(key: str) -> tuple[int, bool]:
        return jargon_support(connection, int(key[7:]), check)

    def matches(text: str, detail: str, status: str) -> bool:
        return (
            (not search or search in f"  {text} {detail}".casefold())
            and (filters.is_complete is None or filters.is_complete == bool(detail))
            and (filters.is_jargon is None or filters.is_jargon == (status == "confirmed"))
            and (filters.jargon_status is None or filters.jargon_status == status)
        )

    def eligible(
        key: str, text: str, detail: str, status: str, edited: bool, review: str | None
    ) -> bool:
        # Only check off-page originals if withdrawal could change the filtered total.
        published = matches(text, detail, review or status)
        if not key.startswith("online:"):
            return published
        withdrawn = matches(text, detail if edited else "", review or "candidate")
        if published == withdrawn:
            return published
        return published if support(key)[1] else withdrawn

    _prepare_catalog(connection)
    connection.create_function("jargon_matches", 6, eligible, deterministic=True)
    rows = connection.execute(
        _CATALOG.format(order=page_order(order_by, ascending)),
        {
            "targets": json.dumps(sorted(targets)),
            **_page_parameters(offset, limit),
            "created_by": filters.created_by,
            "is_global": filters.is_global,
            "removed": filters.removed,
            # Avoid a Python call per catalog row. Displayed terms still recheck support below.
            "match_all": not search
            and filters.is_jargon is None
            and filters.is_complete is None
            and filters.jargon_status is None,
            "import_table": JARGON_TABLE,
            "minimum_evidence": MIN_JARGON_EVIDENCE,
        },
    ).fetchall()
    report_missing("jargon", rows[0]["unidentified"])
    entries = []
    for row in rows:
        if row["id"] is None:
            continue
        key = row["entry_key"]
        count, detail, status = row["count"], row["detail"], row["classification"]
        if key.startswith("online:"):
            count, supported = support(key)
            if not supported:
                status = "candidate"
                if not row["edited"]:
                    detail = ""
        scopes = tuple(json.loads(row["scopes"]))
        entries.append(
            WorkbenchJargon(
                row["id"],
                key,
                row["text"],
                detail,
                count,
                row["origin"] or next(iter(scopes), ""),
                scopes,
                bool(row["enabled"]),
                filters.removed,
                bool(row["pending"]),
                JargonStatus(row["review"] or status),
                row["created_at"],
                row["active_at"],
                row["created_by"],
            )
        )
    return entries, rows[0]["total"]
