"""在权威语言库分页查询工作台表达方式，不加载每条表达的学习证据。"""

import json
from collections.abc import Collection
from dataclasses import dataclass
from functools import partial
from sqlite3 import Connection

from aureus.memory.language_import import (
    EXPRESSION_TABLE,
    IMPORT_EXPRESSION_TIMESTAMP,
    VISIBLE_IMPORT_EXPRESSION,
    import_entry_key,
    imported_checked_sql,
)
from aureus.memory.learning_workbench_ids import report_missing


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


_CATALOG = f"""
WITH sources(entry_key, text, detail, source_scope, term_id, digest, created_at, raw_values) AS (
    SELECT json_array('observed', entry.id), entry.text, entry.detail, NULL, NULL, NULL, NULL, NULL
    FROM language_entries AS entry
    WHERE entry.kind = 'expression' AND EXISTS (
        SELECT 1 FROM language_evidence AS evidence
        JOIN language_observations USING (source_key) WHERE evidence.entry_id = entry.id
    )
    UNION ALL
    SELECT 'online:' || term.id, term.text, term.detail, term.scope, term.id, NULL, NULL, NULL
    FROM language_online_terms AS term
    WHERE term.kind = 'expression' AND EXISTS (
        SELECT 1 FROM language_online_evidence AS evidence
        JOIN language_observations USING (source_key) WHERE evidence.term_id = term.id
    )
    UNION ALL
    SELECT expression_import_key(instance, source_key), text, detail, NULL, NULL, NULL,
           {IMPORT_EXPRESSION_TIMESTAMP}, raw_values
    FROM language_import_rows WHERE table_name = :import_table AND {VISIBLE_IMPORT_EXPRESSION}
    UNION ALL
    SELECT 'package:' || digest, text, detail, NULL, NULL, digest, NULL, original
    FROM language_package_rows WHERE kind = 'expression'
    UNION ALL
    SELECT json_array('manual', id), text, detail, NULL, NULL, NULL, NULL, NULL
    FROM language_manual WHERE kind = 'expression'
),
packages AS (
    SELECT digest, min(conversation_key) AS source_scope
    FROM language_package_scopes
    WHERE conversation_key <> '' GROUP BY digest
),
catalog AS (
    SELECT identifiers.id, sources.entry_key, sources.digest,
           coalesce(edit.text, sources.text) AS text,
           CASE WHEN edit.text IS NULL THEN sources.detail ELSE edit.detail END AS detail,
           CASE WHEN meta.entry_key IS NULL THEN sources.source_scope ELSE meta.origin_scope END
               AS origin_scope,
           packages.source_scope AS package_scope,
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
    LEFT JOIN packages USING (digest)
    LEFT JOIN language_reusable_packages AS reusable USING (digest)
),
visible AS (
    SELECT *, coalesce(nullif(origin_scope, ''), package_scope, '') AS scope
    FROM catalog WHERE removed = :removed
),
matches AS MATERIALIZED (
    SELECT id, entry_key, text, detail, scope, created_at, enabled, raw_values,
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
    SELECT * FROM matches WHERE matched ORDER BY id {{direction}} LIMIT :limit OFFSET :offset
)
SELECT page.id, page.entry_key, page.text, page.detail, page.scope, page.created_at, page.enabled,
       coalesce((SELECT status = 'approved' FROM language_expression_reviews AS review
           WHERE review.entry_key = page.entry_key ORDER BY review.id DESC LIMIT 1),
           {imported_checked_sql("page.raw_values")}) AS approved,
       counts.total, counts.unidentified
FROM counts LEFT JOIN page ON TRUE ORDER BY page.id {{direction}}
"""


def read_expression_page(
    connection: Connection,
    targets: Collection[str],
    search: str,
    offset: int,
    limit: int,
    *,
    ascending: bool,
    removed: bool,
) -> tuple[list[WorkbenchExpression], int]:
    """在同一只读事务统计并分页；缺编号的条目不显示（D208 第二、五条）。"""
    # Page numbers can exceed SQLite's signed integer range. Only the counts can match then.
    if offset >= 2**63:
        offset, limit = 0, 0
    params = {
        "targets": json.dumps(list(targets)),
        "search": search.casefold(),
        "offset": offset,
        "limit": limit,
        "removed": removed,
        "import_table": EXPRESSION_TABLE,
    }
    connection.create_function(
        "expression_import_key",
        2,
        partial(import_entry_key, EXPRESSION_TABLE),
        deterministic=True,
    )
    connection.create_function("language_casefold", 1, str.casefold, deterministic=True)
    connection.execute("BEGIN")
    direction = "ASC" if ascending else "DESC"
    rows = connection.execute(_CATALOG.format(direction=direction), params).fetchall()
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
        )
        for row in rows
        if row["id"] is not None
    ], rows[0]["total"]
