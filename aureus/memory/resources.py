"""文字记忆的统一维护目录；按业务类型浏览，不区分写入原件的路径。"""

import json
import sqlite3
from collections.abc import Sequence
from dataclasses import asdict, replace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

from aureus.memory.bundle_sources import MIGRATED_RECORD_SIGNATURE
from aureus.memory.edits import MemoryKind
from aureus.memory.fact_versions import dependent_revision
from aureus.memory.history import MemorySource, decode_history_row
from aureus.memory.message_boundary import (
    LIVED_SQL,
    eligible_event,
    has_knowledge_text,
    is_knowledge_source,
    is_message_source,
    is_non_memory_event,
)
from aureus.memory.removal_operations import append_removal_operation
from aureus.memory.resource_changes import resource_transaction
from aureus.memory.summary_store import (
    EvidenceCheck,
    ScopeCheck,
    SummaryVisibilityChangedError,
    authorized_summary_scopes,
    knowledge_summaries,
    summary_catalog,
    summary_detail,
)
from aureus.memory.token_index import refresh_tokens

PICTURE_ARCHIVE = """
    SELECT 'archive', history.id, history.recorded_at, history.content, history.source_key,
           history.status, NULL, NULL, NULL, NULL,
           (SELECT substr(value ->> '$.reference', 13)
            FROM json_each(history.evidence)
            WHERE value ->> '$.kind' = 'attachment_archived'
              AND length(value ->> '$.reference') = 76
              AND substr(value ->> '$.reference', 1, 12) = 'attachments/'
              AND substr(value ->> '$.reference', 13) NOT GLOB '*[^0-9a-f]*'
            LIMIT 1)
    FROM memory_history history
    LEFT JOIN memory_edits edit ON edit.kind = 'history' AND edit.entry_id = history.id
    WHERE json_extract(history.source_key, '$[2]') = 'image_assets'
      AND coalesce(edit.is_enabled, 1) AND NOT coalesce(edit.is_removed, 0)
      AND NOT coalesce(edit.is_bundle_removed, 0)
"""

_HISTORY_VALID = """original.status = 'active'
    AND (original.valid_from IS NULL OR original.valid_from <= :now)
    AND (original.valid_to IS NULL OR original.valid_to > :now)"""
_HISTORY_CURRENT = f"""{_HISTORY_VALID}
    AND coalesce(edit.is_enabled, 1) AND NOT coalesce(edit.is_removed, 0)"""
_HISTORY_IN_CATALOG = f"""NOT coalesce(edit.is_bundle_removed, 0)
    AND NOT ({is_message_source("original.source_key")})"""
PERSON_CLUE_LIMIT = 10

_TEXT_CATALOG = f"""
WITH catalog AS (
    SELECT 'history' AS kind, original.id AS entry_id, original.content, original.actor_label,
           original.recorded_at, original.source_key,
           CASE
               WHEN {is_knowledge_source("original.source_key")}
               THEN json_extract(original.source_key, '$[2]')
           END AS category,
           original.status, edit.edited_content, coalesce(edit.is_enabled, 1) AS is_enabled,
           coalesce(edit.is_removed, 0) AS is_removed, NULL AS original_id,
           ({_HISTORY_CURRENT}) AS is_recallable, 0 AS lived_episode
    FROM memory_history original
    LEFT JOIN memory_edits edit ON edit.kind = 'history' AND edit.entry_id = original.id
    WHERE {_HISTORY_IN_CATALOG}
    UNION ALL
    SELECT 'live', live.rowid, live.content, live.actor_label,
           unixepoch(live.recorded_at, 'subsec'), NULL,
           CASE WHEN event.event_type='agenda_added' OR {LIVED_SQL} THEN 'episodes'
                WHEN event.event_type='interest_changed' THEN 'fact_claims' ELSE 'paragraphs' END,
           'active', edit.edited_content, coalesce(edit.is_enabled, 1),
           coalesce(edit.is_removed, 0), CASE WHEN live.rowid = event.id THEN event.id END,
           (coalesce(edit.is_enabled, 1) AND NOT coalesce(edit.is_removed, 0)), {LIVED_SQL}
    FROM memory_index live
    JOIN timeline event ON event.id = live.record_id
    LEFT JOIN memory_edits edit ON edit.kind = 'live' AND edit.entry_id = live.rowid
    WHERE NOT ({is_non_memory_event("event.event_type")}) AND {{eligible_event}}
    UNION ALL
    SELECT 'summary_delta', d.id, d.summary,
           CASE WHEN ep.delta_id IS NULL THEN '会话摘要' ELSE '会话事件' END,
           coalesce(ep.starts_at,unixepoch(d.recorded_at, 'subsec')),
           json_array('aureus', 'memory', 'summary_deltas', json_array(d.id)),
           CASE WHEN ep.delta_id IS NULL THEN 'paragraphs' ELSE 'episodes' END,
           'active', edit.edited_content, coalesce(edit.is_enabled, 1),
           coalesce(edit.is_removed, 0),
           NULL, (coalesce(edit.is_enabled, 1) AND NOT coalesce(edit.is_removed, 0)), 0
    FROM json_each(:paragraphs) current JOIN memory_summary_deltas d ON d.id=current.value
    LEFT JOIN memory_edits edit ON edit.kind='summary_delta' AND edit.entry_id=d.id
    LEFT JOIN memory_conversation_episodes ep ON ep.delta_id=d.id
    UNION ALL
    SELECT 'summary', fact.id,
           CASE WHEN current.value ->> '$[1]' = 'active' THEN fact.text ELSE '' END,
           '会话事实', unixepoch(delta.recorded_at, 'subsec'),
           json_array('aureus', 'memory', 'summary_facts', json_array(fact.id)),
           'fact_claims', current.value ->> '$[1]',
           CASE WHEN current.value ->> '$[1]' = 'active' THEN edit.edited_content END,
           coalesce(edit.is_enabled, 1), coalesce(edit.is_removed, 0), NULL,
           (current.value ->> '$[1]' = 'active' AND coalesce(edit.is_enabled, 1)
            AND NOT coalesce(edit.is_removed, 0)
            AND fact.id NOT IN (SELECT value FROM json_each(:historical))), 0
    FROM json_each(:summaries) current JOIN memory_summary_facts fact
        ON fact.id = current.value ->> '$[0]'
    JOIN memory_summary_deltas delta ON delta.id = fact.delta_id
    LEFT JOIN memory_edits edit ON edit.kind = 'summary' AND edit.entry_id = fact.id
)
"""
_MATCHING = (
    _TEXT_CATALOG
    + f"""
, matching AS (
    SELECT * FROM catalog
    WHERE category IN ('paragraphs', 'fact_claims', 'episodes')
      AND (kind = 'summary' OR has_knowledge_text(coalesce(edited_content, content)))
      AND (:category = '' OR category = :category)
      AND (:summary_only = 0 OR kind = 'summary')
      AND (:status = '' OR status = :status)
      AND ((is_removed = :removed AND (:recall = '' OR is_recallable = (:recall = 'enabled')))
           OR (:count_legacy AND is_removed))
      AND (NOT :recoverable_only OR NOT is_removed OR (
           (kind != 'summary' OR status = 'active')
           AND (kind != 'history' OR category = 'paragraphs' OR EXISTS (
               SELECT 1 FROM memory_history original
               WHERE original.id = catalog.entry_id AND {_HISTORY_VALID}
           ))
      ))
      AND (:query = '' OR instr(lower(coalesce(edited_content, content)), lower(:query)) > 0
                      OR instr(lower(actor_label), lower(:query)) > 0
                      OR instr(lower(source_key), lower(:query)) > 0)
)
"""
)


def migrated_person_clues(
    connection: sqlite3.Connection, subjects: Sequence[tuple[str, str]], now: datetime
) -> list[str]:
    """只投影文字目录内仍可用、已登记迁入的近期个人事实。"""
    rows = connection.execute(
        f"""SELECT coalesce(edit.edited_content, original.content) AS text
            FROM json_each(:subjects) subject
            JOIN memory_history original ON original.person_key = (
                'maibot:' || (subject.value ->> '$[0]') || ':' || (subject.value ->> '$[1]')
            ) AND json_extract(original.source_key, '$[0]') = subject.value ->> '$[0]'
            JOIN memory_bundle_sources member ON member.source_key = original.source_key
                AND member.instance = subject.value ->> '$[0]'
            LEFT JOIN memory_edits edit ON edit.kind = 'history' AND edit.entry_id = original.id
            WHERE json_extract(original.source_key, '$[1]') = 'memory'
              AND json_extract(original.source_key, '$[2]') = 'fact_claims'
              AND member.signature = {MIGRATED_RECORD_SIGNATURE}
              AND {_HISTORY_IN_CATALOG} AND {_HISTORY_CURRENT}
              AND original.recorded_at IS NOT NULL
              AND trim(coalesce(edit.edited_content, original.content)) != ''
            ORDER BY original.recorded_at DESC, original.id DESC LIMIT :limit""",
        {"subjects": json.dumps(subjects), "now": now.timestamp(), "limit": PERSON_CLUE_LIMIT},
    )
    return [row["text"] for row in rows]


def browse_text_resources(
    connection: sqlite3.Connection,
    query: str,
    category: str,
    status: str,
    recall: str,
    offset: int,
    limit: int,
    now: datetime,
    *,
    removed: bool = False,
    summary_access: tuple[ScopeCheck, EvidenceCheck] | None = None,
    summary_only: bool = False,
    include_legacy_count: bool = False,
) -> tuple[list[dict[str, Any]], int, dict[str, int]]:
    """同一数据库快照返回文字目录、准确总数和当前匹配的类型计数。"""
    connection.create_function("has_knowledge_text", 1, has_knowledge_text, deterministic=True)
    params = {
        "query": query,
        "category": category,
        "status": status,
        "recall": recall,
        "offset": offset,
        "limit": limit,
        "now": now.timestamp(),
        "removed": removed,
        "summary_only": summary_only,
        "count_legacy": False,
        "recoverable_only": include_legacy_count,
    }
    with connection:
        connection.execute("BEGIN")
        access = (
            summary_access if category in ("", "paragraphs", "fact_claims", "episodes") else None
        )
        scopes = authorized_summary_scopes(connection, access[0]) if access else set()
        historical: set[int] = set()
        summaries = (
            summary_catalog(
                connection,
                scopes,
                access[1],
                recallable_only=summary_only,
                now=now,
                historical=historical,
            )
            if access
            else []
        )

        def paragraph_ids() -> list[int | None]:
            if not access or category == "fact_claims" or summary_only:
                return []
            return [
                memory.entry_id
                for kind, memory in knowledge_summaries(
                    connection, access[1], access[0], include_inactive_paragraphs=True
                )
                if kind == "summary"
            ]

        paragraphs = paragraph_ids()
        matching = _MATCHING.format(eligible_event=eligible_event(connection))
        params["paragraphs"] = json.dumps(paragraphs)
        params["summaries"] = json.dumps(summaries)
        params["historical"] = json.dumps(tuple(historical))
        # Only advertise old-client removals that still qualify for restoration.
        # Keep their text off ordinary pages and exclude them from category totals.
        counts = dict(
            connection.execute(
                matching + "SELECT CASE WHEN is_removed AND :count_legacy THEN 'legacy_removed' "
                "ELSE category END, count(*) FROM matching GROUP BY 1",
                {**params, "count_legacy": include_legacy_count and not removed},
            )
        )
        rows = connection.execute(
            matching
            + "SELECT * FROM matching ORDER BY recorded_at DESC NULLS LAST, kind, entry_id DESC"
            + " LIMIT :limit OFFSET :offset",
            params,
        ).fetchall()
        resources = [
            resource
            for row in rows
            if (resource := _text_resource(connection, row, summary_access)) is not None
        ]
        if access and (
            paragraph_ids() != paragraphs
            or len(resources) != len(rows)
            or authorized_summary_scopes(connection, access[0]) != scopes
            or (
                summary_only
                and summary_catalog(connection, scopes, access[1], recallable_only=True, now=now)
                != summaries
            )
        ):
            raise SummaryVisibilityChangedError
        return resources, sum(counts.values()) - counts.get("legacy_removed", 0), counts


def _text_resource(
    connection: sqlite3.Connection,
    row: sqlite3.Row,
    summary_access: tuple[ScopeCheck, EvidenceCheck] | None,
) -> dict[str, Any] | None:
    entry_id = row["entry_id"]
    text = row["edited_content"] if row["edited_content"] is not None else row["content"]
    original = row["content"] if row["edited_content"] is not None else None
    if row["kind"] == "history":
        stored = connection.execute(
            "SELECT * FROM memory_history WHERE id = ?", (entry_id,)
        ).fetchone()
        resource = asdict(replace(decode_history_row(stored), text=text, original_text=original))
        if row["category"] == "relations":
            flags = connection.execute(
                "SELECT is_frozen, is_protected FROM memory_lifecycle_relations WHERE source_key=?",
                (row["source_key"],),
            ).fetchone()
            resource.update(
                is_frozen=bool(flags and flags[0]), is_protected=bool(flags and flags[1])
            )
    elif row["kind"] in ("summary", "summary_delta"):
        detail = (
            summary_detail(connection, MemorySource.decode(row["source_key"]), *summary_access)
            if summary_access
            else None
        )
        if detail is None or detail.status != row["status"]:
            return None
        resource = asdict(detail)
    else:
        stamp = row["recorded_at"]
        resource = {
            "record_id": entry_id,
            "recorded_at": datetime.fromtimestamp(stamp, UTC) if stamp is not None else None,
            "actor_label": row["actor_label"],
            "text": text,
            "original_text": original,
            **({"lived_episode": True} if row["lived_episode"] else {}),
        }
    # Evidence groups belong to the authorized detail endpoint only.
    for key in (
        "supports",
        "possible_duplicates",
        "superseded_by",
        "has_independent_support",
        "is_shared_fact",
    ):
        resource.pop(key, None)
    revision = connection.execute(
        "SELECT revision FROM memory_edits WHERE kind=? AND entry_id=?", (row["kind"], entry_id)
    ).fetchone()
    version = sha256(
        json.dumps(
            [
                dict(row),
                resource,
                revision[0] if revision else None,
                dependent_revision(connection, row["kind"], entry_id),
            ],
            default=str,
            sort_keys=True,
        ).encode()
    ).hexdigest()
    return resource | {
        "removal_version": version,
        "kind": row["kind"],
        "entry_id": entry_id,
        "labels": [row["category"]],
        "is_enabled": bool(row["is_enabled"]),
        "is_removed": bool(row["is_removed"]),
        "is_recallable": bool(row["is_recallable"]),
    }


def set_resources_removed(
    db_path: Path,
    targets: Sequence[tuple[MemoryKind, int]],
    removed: bool,
    now: datetime,
) -> bool:
    """仅更改找到且仍在预期列表中的条目；选中内容已变化则整批不写。"""
    if not targets or len(set(targets)) != len(targets):
        raise ValueError("请选择不重复的文字记忆。")
    pairs = ", ".join(f"(:kind{index}, :entry{index})" for index in range(len(targets)))
    params: dict[str, str | int | float] = {
        "now": now.timestamp(),
        "prior": not removed,
        "summaries": "[]",
        "historical": "[]",
        "paragraphs": "[]",
    }
    for index, (kind, entry_id) in enumerate(targets):
        params[f"kind{index}"] = kind
        params[f"entry{index}"] = entry_id
    with resource_transaction(db_path, operation="memory.set_resources_removed") as connection:
        matched = connection.execute(
            _TEXT_CATALOG.format(eligible_event=eligible_event(connection))
            + "SELECT original_id FROM catalog WHERE category IS NOT NULL "
            + "AND category != 'relations' "
            + "AND NOT EXISTS (SELECT 1 FROM memory_lifecycle_relations flags "
            + "WHERE flags.source_key = catalog.source_key "
            + "AND (flags.is_frozen OR flags.is_protected)) "
            + f"AND is_removed = :prior AND (kind, entry_id) IN (VALUES {pairs})",
            params,
        ).fetchall()
        if len(matched) != len(targets):
            return False
        connection.executemany(
            """INSERT INTO memory_edits(kind, entry_id, is_removed) VALUES (?, ?, ?)
               ON CONFLICT(kind, entry_id) DO UPDATE SET is_removed = excluded.is_removed,
                   revision = revision + 1""",
            [(kind, entry_id, removed) for kind, entry_id in targets],
        )
        for kind, entry_id in targets:
            refresh_tokens(connection, kind, entry_id)
        append_removal_operation(
            connection, removed, now, [row[0] for row in matched if row[0] is not None]
        )
    return True


def confirmed_resource(
    conn: sqlite3.Connection,
    kind: str,
    entry_id: int,
    version: str,
    now: datetime,
    access: tuple[ScopeCheck, EvidenceCheck] | None,
) -> sqlite3.Row | None:
    """Recheck the displayed record, permissions and protection inside the write lock."""
    historical = []
    if kind == "summary" and access:
        source = MemorySource("aureus", "memory", "summary_facts", (entry_id,))
        detail = summary_detail(conn, source, *access, now=now)
        if detail and not detail.is_recallable:
            historical.append(entry_id)
    row = conn.execute(
        _TEXT_CATALOG.format(eligible_event=eligible_event(conn))
        + """
        SELECT * FROM catalog
        WHERE kind=:kind AND entry_id=:entry AND category IN ('paragraphs','fact_claims','episodes')
          AND (kind!='live' OR original_id IS NOT NULL)
          AND NOT EXISTS (SELECT 1 FROM memory_lifecycle_relations flags
              WHERE flags.source_key = catalog.source_key
              AND (flags.is_frozen OR flags.is_protected))
        """,
        {
            "kind": kind,
            "entry": entry_id,
            "now": now.timestamp(),
            "historical": json.dumps(historical),
            "paragraphs": json.dumps([entry_id]) if kind == "summary_delta" else "[]",
            "summaries": json.dumps([[entry_id, "active"]]) if kind == "summary" else "[]",
        },
    ).fetchone()
    if row is None:
        return None
    item = _text_resource(conn, row, access)
    return row if item and item["removal_version"] == version else None
