"""语言库所持有的 MaiBot 发布记录与逐表对账（D89）。"""

import json
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import groupby
from sqlite3 import Connection
from typing import Literal

from aureus.memory.language_matching import (
    ExpressionReviewStatus,
    JargonStatus,
    LanguageEntry,
    TermFrequency,
    normalize,
)
from aureus.memory.learning_workbench_ids import identify as identify_workbench_ids

EXPRESSION_TABLE = "expressions"
JARGON_TABLE = "jargons"
FREQUENCY_TABLE = "high_frequency_terms"
LANGUAGE_TABLES = (EXPRESSION_TABLE, JARGON_TABLE, FREQUENCY_TABLE)
_PROMPT_EXAMPLES = frozenset({"我嘞个xxxx", "对对对", "这么强！"})
_LEGACY_EVIDENCE_REASONS = {
    EXPRESSION_TABLE: frozenset({"missing_example"}),
    JARGON_TABLE: frozenset({"missing_evidence", "evidence_unresolved"}),
}
# 完整正文是旧证据缺失行重新进入目录的前提。全量目录与分页共用这些条件。
_COMPLETE_CONTENT = "trim(text) <> '' AND trim(detail) <> ''"
LEGACY_IMPORT_EXPRESSION = f"""(status = 'pending' AND reason = 'missing_example'
                                AND {_COMPLETE_CONTENT})"""
LEGACY_IMPORT_JARGON = f"""(status = 'pending'
                            AND reason IN ('missing_evidence', 'evidence_unresolved')
                            AND {_COMPLETE_CONTENT})"""
VISIBLE_IMPORT_EXPRESSION = f"(status = 'received' OR {LEGACY_IMPORT_EXPRESSION})"
VISIBLE_IMPORT_JARGON = f"""(status = 'received'
                            OR reason IN ('classified_non_jargon', 'missing_word_or_meaning')
                            OR {LEGACY_IMPORT_JARGON})"""
IMPORT_JARGON_CLASSIFICATION = f"""CASE
    WHEN reason = 'classified_non_jargon' THEN 'non_jargon'
    WHEN status = 'received' OR {LEGACY_IMPORT_JARGON}
      OR lower(trim(CAST(json_extract(raw_values, '$.is_jargon') AS TEXT))) IN ('1', 'true')
        THEN 'confirmed' ELSE 'candidate' END"""


def imported_checked_sql(document: str) -> str:
    """统一识别导入快照和资料包保留的 MaiBot 审核字段。"""
    return f"""CASE WHEN json_valid({document}) THEN
                  lower(trim(CAST(json_extract({document}, '$.checked') AS TEXT)))
                    IN ('1', 'true') END"""


def imported_author_sql(document: str) -> str:
    """从保留的原始 JSON 还原黑话作者。"""
    return f"""CASE WHEN json_valid({document}) THEN
                  CASE WHEN upper(json_extract({document}, '$.created_by')) = 'MANUAL'
                       THEN 'MANUAL' ELSE 'AI' END
                ELSE 'AI' END"""


def _timestamp_sql(column: str, field: str) -> str:
    return f"""CASE WHEN json_type({column}, '$.{field}') IN ('integer', 'real')
                     THEN json_extract({column}, '$.{field}') END"""


IMPORT_JARGON_TIMESTAMP = _timestamp_sql("raw_values", "created_timestamp")
IMPORT_JARGON_ACTIVITY = _timestamp_sql("raw_values", "updated_timestamp")
IMPORT_EXPRESSION_ACTIVITY = _timestamp_sql("raw_values", "last_active_time")
IMPORT_EXPRESSION_TIMESTAMP = (
    f"coalesce({_timestamp_sql('raw_values', 'create_time')}, {IMPORT_EXPRESSION_ACTIVITY})"
)

IMPORT_SCHEMA = """
CREATE TABLE IF NOT EXISTS language_imports (
    instance TEXT PRIMARY KEY,
    manifest TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS language_import_rows (
    instance TEXT NOT NULL REFERENCES language_imports(instance),
    table_name TEXT NOT NULL,
    source_key TEXT NOT NULL,
    raw_values TEXT NOT NULL,
    status TEXT NOT NULL,
    reason TEXT NOT NULL,
    text TEXT NOT NULL,
    detail TEXT NOT NULL,
    example TEXT NOT NULL,
    count INTEGER NOT NULL,
    rank INTEGER NOT NULL,
    evidence TEXT NOT NULL,
    PRIMARY KEY (instance, table_name, source_key)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS language_import_candidates
ON language_import_rows(table_name, status);
CREATE TABLE IF NOT EXISTS language_import_observations (
    instance TEXT NOT NULL,
    table_name TEXT NOT NULL,
    source_key TEXT NOT NULL,
    observation_key TEXT NOT NULL REFERENCES language_observations(source_key),
    FOREIGN KEY(instance, table_name, source_key)
        REFERENCES language_import_rows(instance, table_name, source_key),
    PRIMARY KEY(instance, table_name, source_key, observation_key)
) WITHOUT ROWID;
"""


class LanguageSnapshotConflictError(ValueError):
    """该实例已发布过另一份主库快照。"""


@dataclass(frozen=True)
class ImportedLanguageRow:
    """原始行、可查询的字段和已解析的来源证据。"""

    table: str
    key: str
    values: dict[str, object]
    status: Literal["received", "pending", "skipped"]
    reason: str = ""
    text: str = ""
    detail: str = ""
    example: str = ""
    count: int = 0
    rank: int = 0
    evidence: tuple[str, ...] = ()
    unresolved: int = 0


def _encode(value: object) -> str:
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"))


def packaged_jargon_status(original: str) -> JargonStatus:
    """按资料包原有的定性字段还原黑话状态。"""
    fields = json.loads(original)
    if fields.get("aureus_jargon_status") == JargonStatus.CANDIDATE:
        return JargonStatus.CANDIDATE
    return JargonStatus.CONFIRMED if fields.get("is_jargon", True) else JargonStatus.NON_JARGON


def import_entry_key(table: str, instance: str, source_key: str) -> str:
    """生成管理目录和存量编号共同使用的历史导入键。"""
    return _encode((table, instance, source_key))


def expression_fields(values: dict[str, object]) -> tuple[str, str, int, str]:
    """按 MaiBot 发布规则提取措辞、场景和次数，并给出不能采用的原因。"""
    style, situation, count = values.get("style"), values.get("situation"), values.get("count")
    text = style.strip().removeprefix("使用").strip() if isinstance(style, str) else ""
    detail = situation.strip() if isinstance(situation, str) else ""
    if any(values.get(field) == 1 for field in ("disabled", "deleted", "is_deleted")):
        reason = "inactive"
    elif text in _PROMPT_EXAMPLES:
        reason = "prompt_example"
    else:
        reason = "" if text and detail else "missing_example"
    return text, detail, max(0, count) if isinstance(count, int) else 0, reason


def restore_legacy_expression_fields(connection: Connection) -> None:
    """D364：从旧快照补齐可召回字段，保留原始发布状态与人工修改。"""
    rows = connection.execute(
        """SELECT instance, source_key, raw_values FROM language_import_rows
           WHERE table_name = ? AND status = 'pending' AND reason = 'missing_example'
             AND (text = '' OR detail = '')""",
        (EXPRESSION_TABLE,),
    ).fetchall()
    for row in rows:
        text, detail, count, reason = expression_fields(json.loads(row["raw_values"]))
        if not reason:
            connection.execute(
                """UPDATE language_import_rows SET text = coalesce(nullif(text, ''), ?),
                       detail = coalesce(nullif(detail, ''), ?), count = iif(count = 0, ?, count)
                   WHERE instance = ? AND table_name = ? AND source_key = ?""",
                (text, detail, count, row["instance"], EXPRESSION_TABLE, row["source_key"]),
            )


def _promote_legacy_row(connection: Connection, instance: str, row: ImportedLanguageRow) -> bool:
    if row.reason not in _LEGACY_EVIDENCE_REASONS.get(row.table, ()):
        return False
    # 旧表达未写入可召回字段。旧黑话已有这些字段，应保留目标库中的值。
    expression = row.table == EXPRESSION_TABLE
    return (
        connection.execute(
            """UPDATE language_import_rows
               SET status = 'received',
                   text = CASE WHEN ? AND text = '' THEN ? ELSE text END,
                   detail = CASE WHEN ? AND detail = '' THEN ? ELSE detail END,
                   count = CASE WHEN ? AND count = 0 THEN ? ELSE count END
               WHERE instance = ? AND table_name = ? AND source_key = ?
                 AND status = 'pending' AND reason = ?""",
            (
                expression,
                row.text,
                expression,
                row.detail,
                expression,
                row.count,
                instance,
                row.table,
                row.key,
                row.reason,
            ),
        ).rowcount
        == 1
    )


def publish_rows(
    connection: Connection,
    instance: str,
    manifest: str,
    source_counts: dict[str, int],
    rows: Iterable[ImportedLanguageRow],
) -> dict[str, object]:
    """事务内发布一份快照，并按 D92 提升已有快照中仅缺证据的行。"""
    previous = connection.execute(
        "SELECT manifest FROM language_imports WHERE instance = ?", (instance,)
    ).fetchone()
    if previous is not None and previous["manifest"] != manifest:
        raise LanguageSnapshotConflictError("language_snapshot_conflict")
    if previous is None:
        connection.execute("INSERT INTO language_imports VALUES (?, ?)", (instance, manifest))

    counts = {table: Counter[str]() for table in LANGUAGE_TABLES}
    reasons = {table: Counter[str]() for table in LANGUAGE_TABLES}
    workbench_keys: dict[str, set[str]] = {}
    for row in rows:
        status = row.status
        if previous is None:
            connection.execute(
                """INSERT INTO language_import_rows VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    instance,
                    row.table,
                    row.key,
                    _encode(row.values),
                    row.status,
                    row.reason,
                    row.text,
                    row.detail,
                    row.example,
                    row.count,
                    row.rank,
                    _encode(row.evidence),
                ),
            )
            if row.table == EXPRESSION_TABLE:
                workbench_keys.setdefault("expression", set()).add(
                    import_entry_key(row.table, instance, row.key)
                )
            elif row.table == JARGON_TABLE:
                workbench_keys.setdefault("jargon", set()).add(
                    import_entry_key(row.table, instance, row.key)
                )
        elif row.status == "received" and not _promote_legacy_row(connection, instance, row):
            status = "already_exists"
        counts[row.table][status] += 1
        counts[row.table]["unresolved_evidence"] += row.unresolved
        if row.reason:
            reasons[row.table][row.reason] += 1
    for kind, keys in workbench_keys.items():
        identify_workbench_ids(connection, kind, keys)
    tables: dict[str, object] = {}
    for table, count in counts.items():
        source = source_counts.get(table, 0)
        missing = source - sum(
            count[key] for key in ("received", "already_exists", "pending", "skipped")
        )
        if missing < 0:
            raise ValueError("language_staging_count_mismatch")
        if missing:
            reasons[table]["stage_not_exported"] += missing
        tables[table] = {
            "source": source,
            "received": count["received"],
            "already_exists": count["already_exists"],
            "pending": count["pending"] + missing,
            "skipped": count["skipped"],
            "unresolved_evidence": count["unresolved_evidence"],
            "reasons": dict(reasons[table]),
        }
    return {"operation": "publish-language", "role": "main", "tables": tables}


def imported_entries(connection: Connection, table: str) -> list[LanguageEntry]:
    """读取导入语言和黑话候选，来源引用与本地时间线编号分别保留。"""
    references: list[LanguageEntry] = []
    jargon = table == JARGON_TABLE
    visible = VISIBLE_IMPORT_JARGON if jargon else VISIBLE_IMPORT_EXPRESSION
    timestamp = IMPORT_JARGON_TIMESTAMP if jargon else IMPORT_EXPRESSION_TIMESTAMP
    classification = IMPORT_JARGON_CLASSIFICATION if jargon else "NULL"
    author = imported_author_sql("raw_values") if jargon else "NULL"
    checked = "NULL" if jargon else imported_checked_sql("raw_values")
    rows = connection.execute(
        f"""SELECT entry.instance, entry.source_key, entry.text, entry.detail, entry.example,
                  entry.raw_values,
                  entry.count, entry.evidence, sample.record_id, sample.speaker,
                  entry.created_at, entry.classification, entry.created_by, entry.checked
           FROM (SELECT *, {timestamp} AS created_at, {classification} AS classification,
                        {author} AS created_by, {checked} AS checked
                 FROM language_import_rows WHERE table_name = ? AND {visible}) AS entry
           LEFT JOIN language_import_observations AS observed
               USING (instance, table_name, source_key)
           LEFT JOIN language_observations AS sample ON sample.source_key = observed.observation_key
           ORDER BY entry.instance, entry.source_key, sample.record_id""",
        (table,),
    )
    for (instance, source_key), group in groupby(
        rows, key=lambda row: (row["instance"], row["source_key"])
    ):
        records = list(group)
        first = records[0]
        evidence = records if first["record_id"] is not None else []
        status = None
        text, detail = first["text"], first["detail"]
        if jargon:
            raw = json.loads(first["raw_values"])
            text = text or str(raw.get("content") or "").strip()
            detail = detail or str(raw.get("meaning") or "").strip()
            if not text:
                continue
            status = JargonStatus(first["classification"])
        references.append(
            LanguageEntry(
                text,
                detail,
                first["example"],
                first["count"] + len(evidence),
                tuple(row["record_id"] for row in evidence),
                frozenset(row["speaker"] for row in evidence),
                source_refs=(first["source_key"], *json.loads(first["evidence"])),
                entry_key=import_entry_key(table, instance, source_key),
                jargon_status=status,
                review_status=ExpressionReviewStatus.APPROVED
                if not jargon and first["checked"]
                else None,
                created_at=first["created_at"],
                created_by=first["created_by"] if jargon else None,
            )
        )
    return references


def imported_frequencies(connection: Connection) -> dict[str, TermFrequency]:
    """合计词频，取最靠前的正排名。"""
    result: dict[str, TermFrequency] = {}
    for row in connection.execute(
        """SELECT text, rank, count FROM language_import_rows
           WHERE table_name = ? AND status = 'received'""",
        (FREQUENCY_TABLE,),
    ):
        key, rank = normalize(row["text"]), row["rank"]
        existing = result.get(key, TermFrequency(0, 0))
        ranks = [number for number in (rank, existing.rank) if number > 0]
        result[key] = TermFrequency(min(ranks, default=0), existing.count + row["count"])
    return result
