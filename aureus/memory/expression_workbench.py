"""在权威语言库分页查询工作台表达方式，不加载每条表达的学习证据。"""

import json
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from functools import partial
from sqlite3 import Connection

from aureus.memory.language_import import (
    EXPRESSION_TABLE,
    IMPORT_EXPRESSION_ACTIVITY,
    IMPORT_EXPRESSION_TIMESTAMP,
    VISIBLE_IMPORT_EXPRESSION,
    import_entry_key,
    imported_checked_sql,
)
from aureus.memory.language_matching import LanguageEntry
from aureus.memory.language_online import EvidenceCheck, ObservationCheck, observed_support
from aureus.memory.learning_workbench_ids import (
    WorkbenchOrder,
    _page_parameters,
    activity_sql,
    page_order,
    report_missing,
    selected_parameters,
)


@dataclass(frozen=True)
class WorkbenchExpression:
    """表达列表一行需要的稳定编号、正文和管理状态。"""

    identifier: int
    entry_key: str
    text: str
    detail: str
    scope: str
    created_at: float | None
    enabled: bool
    removed: bool
    approved: bool
    active_at: float | None


def _catalog(*, selected: bool) -> str:
    def source(table: str, keys: str, match: str) -> str:
        if not selected:
            return table
        return f"json_each(:{keys}) AS chosen CROSS JOIN {table} ON {match}"

    imported = source(
        "language_import_rows",
        EXPRESSION_TABLE,
        "instance = json_extract(chosen.value, '$[0]') "
        "AND source_key = json_extract(chosen.value, '$[1]')",
    )
    return f"""
WITH sources(entry_key, text, detail, source_scope, term_id, digest, created_at, raw_values) AS (
    SELECT json_array('observed', entry.id), entry.text, entry.detail, NULL, NULL, NULL, NULL, NULL
    FROM {source("language_entries AS entry", "observed", "entry.id = chosen.value")}
    WHERE entry.kind = 'expression' AND EXISTS (
        SELECT 1 FROM language_evidence AS evidence
        JOIN language_observations USING (source_key) WHERE evidence.entry_id = entry.id
    )
    UNION ALL
    SELECT 'online:' || term.id, term.text, term.detail, term.scope, term.id, NULL, NULL, NULL
    FROM {source("language_online_terms AS term", "online", "term.id = chosen.value")}
    WHERE term.kind = 'expression' AND EXISTS (
        SELECT 1 FROM language_online_evidence AS evidence
        JOIN language_observations USING (source_key) WHERE evidence.term_id = term.id
    )
    UNION ALL
    SELECT expression_import_key(instance, source_key), text, detail, NULL, NULL, NULL,
           {IMPORT_EXPRESSION_TIMESTAMP}, raw_values
    FROM {imported} WHERE table_name = :import_table AND {VISIBLE_IMPORT_EXPRESSION}
    UNION ALL
    SELECT 'package:' || digest, text, detail, NULL, NULL, digest, NULL, original
    FROM {source("language_package_rows AS package", "package", "package.digest = chosen.value")}
    WHERE kind = 'expression'
    UNION ALL
    SELECT json_array('manual', manual.id), text, detail, NULL, NULL, NULL, NULL, NULL
    FROM {source("language_manual AS manual", "manual", "manual.id = chosen.value")}
    WHERE kind = 'expression'
),
catalog AS (
    SELECT identifiers.id, sources.entry_key, sources.digest,
           coalesce(edit.text, sources.text) AS text,
           CASE WHEN edit.text IS NULL THEN sources.detail ELSE edit.detail END AS detail,
           CASE WHEN meta.entry_key IS NULL THEN sources.source_scope ELSE meta.origin_scope END
               AS origin_scope,
           (SELECT min(conversation_key) FROM language_package_scopes AS package
               WHERE package.digest = sources.digest AND conversation_key <> '') AS package_scope,
           coalesce(meta.created_at, sources.created_at) AS created_at, sources.raw_values,
           edit.is_enabled IS NOT 0 AND (sources.digest IS NULL OR reusable.digest IS NOT NULL)
               AS enabled,
           removed.entry_key IS NOT NULL OR (quality.term_id IS NOT NULL AND EXISTS (
               SELECT 1 FROM language_expression_quality_actions
               WHERE term_id = quality.term_id AND action = 'withdrawn'
           )) AS removed
    FROM sources
    LEFT JOIN learning_workbench_ids AS identifiers
        ON identifiers.kind = 'expression' AND identifiers.entry_key = sources.entry_key
    LEFT JOIN language_edits AS edit USING (entry_key)
    LEFT JOIN language_removed AS removed USING (entry_key)
    LEFT JOIN language_expression_quality_terms AS quality USING (term_id)
    LEFT JOIN learning_workbench_metadata AS meta
        ON meta.kind = 'expression' AND meta.entry_key = sources.entry_key
    LEFT JOIN language_reusable_packages AS reusable USING (digest)
)
"""


_SELECTED = (
    _catalog(selected=True)
    + """
SELECT entry_key, text, detail FROM catalog WHERE enabled AND NOT removed
"""
)
_CATALOG = (
    _catalog(selected=False)
    + f""",
visible AS (
    SELECT *, coalesce(nullif(origin_scope, ''), package_scope, '') AS scope,
           {IMPORT_EXPRESSION_ACTIVITY} AS import_activity
    FROM catalog WHERE removed = :removed
),
matches AS MATERIALIZED (
    SELECT id, entry_key, text, detail, scope, created_at, enabled, raw_values,
        {activity_sql("expression")} AS active_at,
        CASE WHEN id IS NOT NULL
        AND (:targets = '[]' OR scope IN (SELECT value FROM json_each(:targets))
            OR EXISTS (SELECT 1 FROM language_package_scopes AS source
                WHERE source.digest = visible.digest
                AND source.conversation_key IN (SELECT value FROM json_each(:targets))))
        AND (:search = '' OR instr(language_casefold(text || ' ' || detail || '  '), :search) > 0)
        THEN 1 ELSE 0 END AS matched
    FROM visible
),
counts AS (
    SELECT count(*) FILTER (WHERE id IS NULL) AS unidentified,
           count(*) FILTER (WHERE matched) AS total FROM matches
),
page AS (
    SELECT * FROM matches WHERE matched ORDER BY {{order}} LIMIT :limit OFFSET :offset
)
SELECT page.id, page.entry_key, page.text, page.detail, page.scope, page.created_at, page.enabled,
       page.active_at,
       coalesce((SELECT status = 'approved' FROM language_expression_reviews AS review
           WHERE review.entry_key = page.entry_key ORDER BY review.id DESC LIMIT 1),
           {imported_checked_sql("page.raw_values")}) AS approved,
       counts.total, counts.unidentified
FROM counts LEFT JOIN page ON TRUE ORDER BY {{order}}
"""
)


def _prepare_catalog(connection: Connection) -> None:
    connection.create_function(
        "expression_import_key",
        2,
        partial(import_entry_key, EXPRESSION_TABLE),
        deterministic=True,
    )


def current_expressions(
    connection: Connection,
    selected: Sequence[LanguageEntry],
    check: EvidenceCheck | None,
    observed: ObservationCheck | None = None,
) -> list[LanguageEntry]:
    """Return only exact, still usable choices, preserving their original ranking."""
    _prepare_catalog(connection)
    params = selected_parameters((entry.entry_key for entry in selected), EXPRESSION_TABLE)
    params["import_table"] = EXPRESSION_TABLE
    rows = connection.execute(_SELECTED, params)
    current = set()
    for row in rows:
        key = row["entry_key"]
        if (
            key.startswith('["observed",')
            and observed
            and not observed_support(connection, key, observed)
        ):
            continue
        if key.startswith("online:") and check is not None:
            sources = connection.execute(
                """SELECT scope, source_key, record_id FROM language_online_evidence
                   JOIN language_online_terms ON id = term_id
                   JOIN language_observations USING (source_key) WHERE term_id = ?""",
                (int(key[7:]),),
            )
            if not any(
                check(scope, source, number, connection) for scope, source, number in sources
            ):
                continue
        current.add((key, row["text"], row["detail"]))
    return [entry for entry in selected if (entry.entry_key, entry.text, entry.detail) in current]


def read_expression_page(
    connection: Connection,
    targets: Collection[str],
    search: str,
    offset: int,
    limit: int,
    *,
    ascending: bool,
    removed: bool,
    order_by: WorkbenchOrder = "id",
) -> tuple[list[WorkbenchExpression], int]:
    """在同一只读事务统计并分页；缺编号的条目不显示（D208 第二、五条）。"""
    params = {
        "targets": json.dumps(list(targets)),
        "search": search.casefold(),
        **_page_parameters(offset, limit),
        "removed": removed,
        "import_table": EXPRESSION_TABLE,
    }
    _prepare_catalog(connection)
    connection.create_function("language_casefold", 1, str.casefold, deterministic=True)
    connection.execute("BEGIN")
    rows = connection.execute(
        _CATALOG.format(order=page_order(order_by, ascending)), params
    ).fetchall()
    # The left join preserves both counts even when the requested page is empty.
    report_missing("expression", rows[0]["unidentified"])
    return [
        WorkbenchExpression(
            row["id"],
            row["entry_key"],
            row["text"],
            row["detail"],
            row["scope"],
            row["created_at"],
            bool(row["enabled"]) and not removed,
            removed,
            bool(row["approved"]),
            row["active_at"],
        )
        for row in rows
        if row["id"] is not None
    ], rows[0]["total"]
