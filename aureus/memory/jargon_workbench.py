"""在权威语言库分页查询工作台黑话，不水合页外条目的证据。"""

import json
from collections.abc import Callable, Collection
from dataclasses import dataclass
from functools import partial
from sqlite3 import Connection

from aureus.memory.language_import import JARGON_TABLE, import_entry_key
from aureus.memory.language_matching import MIN_JARGON_EVIDENCE, JargonStatus
from aureus.memory.learning_workbench_ids import report_missing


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


_CATALOG = """
WITH observed AS (
    SELECT entry.id, entry.text, entry.detail, (
        SELECT count(*) FROM language_evidence AS evidence
        JOIN language_observations USING (source_key) WHERE evidence.entry_id = entry.id
    ) AS count
    FROM language_entries AS entry WHERE entry.kind = 'jargon'
), online AS (
    SELECT term.id, term.text, term.scope, (
        SELECT count(*) FROM language_online_evidence AS evidence
        JOIN language_observations USING (source_key) WHERE evidence.term_id = term.id
    ) AS count
    FROM language_online_terms AS term WHERE term.kind = 'jargon'
), imported AS (
    SELECT instance, source_key, count,
           coalesce(nullif(text, ''), jargon_import_text(raw_values, 'content')) AS text,
           coalesce(nullif(detail, ''), jargon_import_text(raw_values, 'meaning')) AS detail,
           CASE WHEN reason = 'classified_non_jargon' THEN 'non_jargon'
                WHEN status = 'received' OR json_extract(raw_values, '$.is_jargon') = 1
                    THEN 'confirmed' ELSE 'candidate' END AS classification
    FROM language_import_rows WHERE table_name = :import_table
      AND (status = 'received' OR reason IN ('classified_non_jargon', 'missing_word_or_meaning'))
), sources(entry_key, text, detail, count, origin, digest, pending, classification) AS (
    SELECT json_array('observed', id), text, detail, count, NULL, NULL, 0, 'confirmed'
    FROM observed WHERE count >= :minimum_evidence
    UNION ALL
    SELECT 'online:' || term.id, term.text, coalesce(decision.meaning, ''), term.count,
           term.scope, NULL, 0, CASE decision.outcome WHEN 'accepted' THEN 'confirmed'
               WHEN 'similar' THEN 'non_jargon' ELSE 'candidate' END
    FROM online AS term LEFT JOIN language_jargon_decisions AS decision
        ON decision.term_id = term.id AND decision.evidence_count = (
            SELECT max(evidence_count) FROM language_jargon_decisions WHERE term_id = term.id
            AND outcome IN ('accepted', 'similar')
        )
    WHERE term.count > 0
    UNION ALL
    SELECT jargon_import_key(instance, source_key), text, detail, count + (
        SELECT count(*) FROM language_import_observations AS evidence
        JOIN language_observations AS sample ON sample.source_key = evidence.observation_key
        WHERE evidence.instance = imported.instance AND evidence.table_name = :import_table
          AND evidence.source_key = imported.source_key
    ), NULL, NULL, 0, classification
    FROM imported WHERE text <> ''
    UNION ALL
    SELECT 'package:' || package.digest, package.text, package.detail, package.count, NULL,
           package.digest, NOT EXISTS (
               SELECT 1 FROM language_reusable_packages AS reusable
               WHERE reusable.digest = package.digest
           ), jargon_package_status(package.original)
    FROM language_package_rows AS package
    WHERE package.kind = 'jargon'
    UNION ALL
    SELECT json_array('manual', id), text, detail, 0, NULL, NULL, 0,
           CASE WHEN detail <> '' THEN 'confirmed' ELSE 'candidate' END
    FROM language_manual WHERE kind = 'jargon'
), visible AS (
    SELECT identifier.id, sources.entry_key, sources.digest, sources.count, sources.pending,
           coalesce(edit.text, sources.text) AS text,
           CASE WHEN edit.text IS NULL THEN sources.detail ELSE edit.detail END AS detail,
           CASE WHEN meta.entry_key IS NULL THEN sources.origin ELSE meta.origin_scope END
               AS origin,
           meta.created_at,
           NOT :removed AND NOT sources.pending AND edit.is_enabled IS NOT 0 AS enabled,
           coalesce((SELECT status FROM language_jargon_reviews
                    WHERE entry_key = sources.entry_key ORDER BY id DESC LIMIT 1),
                    sources.classification) AS classification
    FROM sources
    LEFT JOIN learning_workbench_ids AS identifier
        ON identifier.kind = 'jargon' AND identifier.entry_key = sources.entry_key
    LEFT JOIN learning_workbench_metadata AS meta
        ON meta.kind = 'jargon' AND meta.entry_key = sources.entry_key
    LEFT JOIN language_edits AS edit ON edit.entry_key = sources.entry_key
    LEFT JOIN language_removed AS removal ON removal.entry_key = sources.entry_key
    WHERE (removal.entry_key IS NOT NULL) = :removed
), matches AS MATERIALIZED (
    SELECT *, id IS NOT NULL
        AND (:targets = '[]' OR origin IN (SELECT value FROM json_each(:targets)) OR EXISTS (
            SELECT 1 FROM language_package_scopes AS source
            WHERE source.digest = visible.digest AND source.conversation_key IN (
                SELECT value FROM json_each(:targets)
            )
        ))
        AND (:search = '' OR instr(language_casefold('  ' || text || ' ' || detail), :search) > 0)
        AND (:is_jargon IS NULL OR (classification = 'confirmed') = :is_jargon)
        AND (:is_global IS NULL OR (NOT pending) = :is_global)
        AND (:is_complete IS NULL OR (detail <> '') = :is_complete)
        AND (:classification IS NULL OR classification = :classification) AS matched
    FROM visible
), counts AS (
    SELECT count(*) FILTER (WHERE id IS NULL) AS unidentified,
           count(*) FILTER (WHERE matched) AS total FROM matches
), page AS (
    SELECT * FROM matches WHERE matched ORDER BY id {direction} LIMIT :limit OFFSET :offset
)
SELECT page.*, counts.total, counts.unidentified,
       (SELECT json_group_array(conversation_key ORDER BY conversation_key)
        FROM language_package_scopes WHERE digest = page.digest AND conversation_key <> ''
       ) AS scopes
FROM counts LEFT JOIN page ON TRUE ORDER BY page.id {direction}
"""


def _import_text(raw: str, field: str) -> str:
    return str(json.loads(raw).get(field) or "").strip()


def read_jargon_page(
    connection: Connection,
    targets: Collection[str],
    search: str,
    offset: int,
    limit: int,
    *,
    package_status: Callable[[str], JargonStatus],
    jargon_status: str | None = None,
    is_jargon: bool | None = None,
    is_global: bool | None = None,
    is_complete: bool | None = None,
    removed: bool = False,
    ascending: bool = False,
) -> tuple[list[WorkbenchJargon], int]:
    """只读筛选与分页；缺编号照常报告但不显示。"""
    connection.create_function(
        "jargon_import_key", 2, partial(import_entry_key, JARGON_TABLE), deterministic=True
    )
    connection.create_function("jargon_import_text", 2, _import_text, deterministic=True)
    connection.create_function("jargon_package_status", 1, package_status, deterministic=True)
    connection.create_function("language_casefold", 1, str.casefold, deterministic=True)
    connection.execute("BEGIN")
    rows = connection.execute(
        _CATALOG.format(direction="ASC" if ascending else "DESC"),
        {
            "targets": json.dumps(sorted(targets)),
            "search": search.casefold(),
            "offset": offset,
            "limit": limit,
            "classification": jargon_status,
            "is_jargon": is_jargon,
            "is_global": is_global,
            "is_complete": is_complete,
            "removed": removed,
            "import_table": JARGON_TABLE,
            "minimum_evidence": MIN_JARGON_EVIDENCE,
        },
    ).fetchall()
    report_missing("jargon", rows[0]["unidentified"])
    entries = []
    for row in rows:
        if row["id"] is None:
            continue
        scopes = tuple(json.loads(row["scopes"]))
        entries.append(
            WorkbenchJargon(
                row["id"],
                row["entry_key"],
                row["text"],
                row["detail"],
                row["count"],
                row["origin"] or next(iter(scopes), ""),
                scopes,
                bool(row["enabled"]),
                removed,
                bool(row["pending"]),
                JargonStatus(row["classification"]),
                row["created_at"],
            )
        )
    return entries, rows[0]["total"]
