"""带原件指针的记忆更正、标脏与原子回滚（D294）。"""

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime
from sqlite3 import Connection, Row
from uuid import uuid4

from aureus.memory.image_link_changes import supersede_assertions
from aureus.memory.token_index import refresh_tokens


@dataclass(frozen=True)
class CorrectionOperation:
    """维护页展示的纠错元数据，不包含任何记忆正文。"""

    operation_id: str
    status: str
    created_at: str
    rolled_back_at: str | None
    can_rollback: bool


_CORRECTION_ROWS = """
SELECT audit.operation_id, audit.status, audit.created_at, audit.rolled_back_at,
       old_delta.route AS old_route, old_delta.visibility AS old_visibility,
       new_delta.route AS new_route, new_delta.visibility AS new_visibility,
       audit.status='applied' AND old.superseded_by IS new.id
           AND new.superseded_by IS NULL AS can_rollback
FROM memory_correction_audits audit
JOIN memory_summary_facts old ON old.id=CAST(audit.old_fact_key AS INTEGER)
JOIN memory_summary_facts new ON new.id=CAST(audit.new_fact_key AS INTEGER)
JOIN memory_summary_deltas old_delta ON old_delta.id=old.delta_id
JOIN memory_summary_deltas new_delta ON new_delta.id=new.delta_id
"""


def _allowed(row: Row, allows: Callable[[tuple[str, str]], bool]) -> bool:
    return allows((row["old_route"], row["old_visibility"])) and allows(
        (row["new_route"], row["new_visibility"])
    )


def visible_operations(
    connection: Connection,
    allows: Callable[[tuple[str, str]], bool],
) -> Iterator[CorrectionOperation]:
    """列出同时获准查看两端事实的纠错，最新操作在前。"""
    if not correction_available(connection):
        return
    for row in connection.execute(_CORRECTION_ROWS + " ORDER BY audit.id DESC"):
        if _allowed(row, allows):
            yield CorrectionOperation(
                row["operation_id"],
                row["status"],
                row["created_at"],
                row["rolled_back_at"],
                bool(row["can_rollback"]),
            )


def may_view_correction(
    connection: Connection,
    operation: str,
    allows: Callable[[tuple[str, str]], bool],
) -> bool:
    """在回滚事务内重查操作存在性与当前权限。"""
    if not correction_available(connection):
        return False
    row = connection.execute(
        _CORRECTION_ROWS + " WHERE audit.operation_id=?", (operation,)
    ).fetchone()
    return row is not None and _allowed(row, allows)


def correction_available(connection: Connection) -> bool:
    """检查数据库是否已经安装 0004 的审计状态。"""
    return (
        connection.execute(
            "SELECT 1 FROM sqlite_schema WHERE name='memory_correction_audits'"
        ).fetchone()
        is not None
    )


def record_correction(
    connection: Connection,
    older: int,
    newer: int,
    timestamp: datetime,
    person_id: int | None,
) -> None:
    """在提交更正事实的同一写事务标记确定受影响的派生记录。"""
    summaries = [
        str(row[0])
        for row in connection.execute(
            """SELECT delta_id FROM memory_summary_facts WHERE id=?1
           UNION SELECT delta_id FROM memory_fact_dependencies WHERE fact_id=?1 AND unit=-1""",
            (older,),
        )
    ]
    identifiers = [person_id] if person_id is not None else []
    operation = uuid4().hex
    marked = timestamp.isoformat()
    connection.execute(
        """INSERT INTO memory_correction_audits
        (operation_id, old_fact_key, new_fact_key, affected_summary_keys, affected_person_ids,
         status, created_at) VALUES (?, ?, ?, ?, ?, 'applied', ?)""",
        (
            operation,
            str(older),
            str(newer),
            json.dumps(summaries),
            json.dumps(identifiers),
            marked,
        ),
    )
    connection.executemany(
        """INSERT INTO memory_stale_marks (target_kind,target_key,reason,operation_id,marked_at)
        VALUES (?, ?, 'superseded_fact', ?, ?)""",
        [
            *(("summary", key, operation, marked) for key in summaries),
            *(("profile", str(identifier), operation, marked) for identifier in identifiers),
        ],
    )


def rollback_correction(connection: Connection, operation: str, timestamp: datetime) -> bool:
    """保留事实原件和审计链，只回滚尚无后续更正的操作。"""
    audit = connection.execute(
        """SELECT old_fact_key, new_fact_key FROM memory_correction_audits
        WHERE operation_id=? AND status='applied'""",
        (operation,),
    ).fetchone()
    if audit is None:
        return False
    older, newer = int(audit["old_fact_key"]), int(audit["new_fact_key"])
    changed = connection.execute(
        """UPDATE memory_summary_facts SET superseded_by=NULL
        WHERE id=? AND superseded_by=? AND EXISTS (
            SELECT 1 FROM memory_summary_facts WHERE id=? AND superseded_by IS NULL
        )""",
        (older, newer, newer),
    ).rowcount
    if not changed:
        return False
    # 回滚失效的事实仍保留原件，用指向自身的值表示终止分支。
    connection.execute("UPDATE memory_summary_facts SET superseded_by=id WHERE id=?", (newer,))
    refresh_tokens(connection, "summary", older)
    refresh_tokens(connection, "summary", newer)
    supersede_assertions(connection, older, undo=True)
    supersede_assertions(connection, newer)
    connection.execute("UPDATE memory_fact_versions SET valid_to=NULL WHERE fact_id=?", (older,))
    connection.execute(
        "UPDATE memory_fact_versions SET valid_to=valid_from WHERE fact_id=?", (newer,)
    )
    when = timestamp.isoformat()
    connection.execute(
        "UPDATE memory_stale_marks SET resolved_at=? WHERE operation_id=? AND resolved_at IS NULL",
        (when, operation),
    )
    connection.execute(
        "UPDATE memory_correction_audits SET status='rolled_back', rolled_back_at=? "
        "WHERE operation_id=?",
        (when, operation),
    )
    if connection.execute(
        "SELECT 1 FROM sqlite_schema WHERE name='people_profile_refresh_versions'"
    ).fetchone():
        connection.execute(
            """UPDATE memory_stale_marks
               SET reason='correction_rollback', marked_at=?, resolved_at=NULL
               WHERE operation_id=? AND target_kind='profile'""",
            (when, operation),
        )
    return True
