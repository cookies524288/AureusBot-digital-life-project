"""在权威语言库分页查询工作台表达方式，不加载每条表达的学习证据。"""

import json
from collections.abc import Collection
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from sqlite3 import Connection

from aureus.common.sqlite import write_transaction
from aureus.memory.language_import import EXPRESSION_TABLE, import_entry_key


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


_CATALOG = """
WITH sources(entry_key, text, detail, source_scope, term_id, digest) AS (
    SELECT json_array('observed', entry.id), entry.text, entry.detail, NULL, NULL, NULL
    FROM language_entries AS entry
    WHERE entry.kind = 'expression' AND EXISTS (
        SELECT 1 FROM language_evidence AS evidence
        JOIN language_observations USING (source_key) WHERE evidence.entry_id = entry.id
    )
    UNION ALL
    SELECT 'online:' || term.id, term.text, term.detail, term.scope, term.id, NULL
    FROM language_online_terms AS term
    WHERE term.kind = 'expression' AND EXISTS (
        SELECT 1 FROM language_online_evidence AS evidence
        JOIN language_observations USING (source_key) WHERE evidence.term_id = term.id
    )
    UNION ALL
    SELECT expression_import_key(instance, source_key), text, detail, NULL, NULL, NULL
    FROM language_import_rows WHERE table_name = :import_table AND status = 'received'
    UNION ALL
    SELECT 'package:' || digest, text, detail, NULL, NULL, digest
    FROM language_package_rows WHERE kind = 'expression'
    UNION ALL
    SELECT json_array('manual', id), text, detail, NULL, NULL, NULL
    FROM language_manual WHERE kind = 'expression'
),
packages AS (
    SELECT digest, min(conversation_key) AS source_scope
    FROM language_package_scopes
    WHERE conversation_key <> '' GROUP BY digest
),
catalog AS (
    SELECT sources.entry_key,
           coalesce(edit.text, sources.text) AS text,
           CASE WHEN edit.text IS NULL THEN sources.detail ELSE edit.detail END AS detail,
           CASE WHEN meta.entry_key IS NULL THEN sources.source_scope ELSE meta.origin_scope END
               AS origin_scope,
           packages.source_scope AS package_scope,
           meta.created_at, package.original AS package_original,
           edit.is_enabled IS NOT 0 AND (sources.digest IS NULL OR reusable.digest IS NOT NULL)
               AS enabled,
           removed.entry_key IS NOT NULL OR (quality.term_id IS NOT NULL AND EXISTS (
               SELECT 1 FROM language_expression_quality_actions
               WHERE term_id = quality.term_id AND action = 'withdrawn'
           )) AS removed
    FROM sources
    LEFT JOIN language_edits AS edit USING (entry_key)
    LEFT JOIN language_removed AS removed USING (entry_key)
    LEFT JOIN language_expression_quality_terms AS quality USING (term_id)
    LEFT JOIN learning_workbench_metadata AS meta
        ON meta.kind = 'expression' AND meta.entry_key = sources.entry_key
    LEFT JOIN packages USING (digest)
    LEFT JOIN language_package_rows AS package USING (digest)
    LEFT JOIN language_reusable_packages AS reusable USING (digest)
),
visible AS (
    SELECT *, coalesce(nullif(origin_scope, ''), package_scope, '') AS scope
    FROM catalog WHERE removed = :removed
),
unidentified AS (
    SELECT visible.entry_key FROM visible
    WHERE NOT EXISTS (SELECT 1 FROM learning_workbench_ids AS identifiers
        WHERE identifiers.kind = 'expression' AND identifiers.entry_key = visible.entry_key)
),
matched AS (
    SELECT * FROM visible
    WHERE (:targets = '[]' OR scope IN (SELECT value FROM json_each(:targets))
       OR EXISTS (SELECT 1 FROM language_package_scopes AS source
           WHERE 'package:' || source.digest = visible.entry_key
           AND source.conversation_key IN (SELECT value FROM json_each(:targets))))
        AND (:search = '' OR instr(language_casefold(text || ' ' || detail || '  '), :search) > 0)
)
"""


def read_expression_page(
    connection: Connection,
    database: Path,
    targets: Collection[str],
    search: str,
    offset: int,
    limit: int,
    *,
    ascending: bool,
    removed: bool,
) -> tuple[list[WorkbenchExpression], int]:
    """在同一事务分配缺失编号、统计并分页；热路径只读，旧编号不更改。"""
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
    if connection.execute(_CATALOG + "SELECT 1 FROM unidentified LIMIT 1", params).fetchone():
        connection.rollback()
        with write_transaction(
            database, operation="memory.language.workbench_expression_ids"
        ) as writer:
            writer.create_function(
                "expression_import_key",
                2,
                partial(import_entry_key, EXPRESSION_TABLE),
                deterministic=True,
            )
            writer.create_function("language_casefold", 1, str.casefold, deterministic=True)
            writer.execute(
                _CATALOG
                + """INSERT INTO learning_workbench_ids(kind, entry_key)
                     SELECT 'expression', entry_key FROM unidentified ORDER BY entry_key""",
                params,
            )
        connection.execute("BEGIN")
    total = connection.execute(_CATALOG + "SELECT count(*) FROM matched", params).fetchone()[0]
    if offset >= total:
        return [], total
    direction = "ASC" if ascending else "DESC"
    rows = connection.execute(
        _CATALOG
        + f"""SELECT identifiers.id, matched.entry_key, matched.text, matched.detail,
              matched.scope, matched.created_at, matched.enabled,
              coalesce((SELECT status = 'approved' FROM language_expression_reviews AS review
                  WHERE review.entry_key = matched.entry_key ORDER BY review.id DESC LIMIT 1),
                  CASE WHEN json_valid(package_original) THEN
                    json_type(package_original, '$.checked') = 'true' END) AS approved
              FROM matched JOIN learning_workbench_ids AS identifiers USING (entry_key)
              WHERE identifiers.kind = 'expression'
              ORDER BY identifiers.id {direction} LIMIT :limit OFFSET :offset""",
        params,
    )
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
    ], total
