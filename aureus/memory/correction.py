"""带原件指针的记忆更正、标脏与原子回滚（D294）。"""

import json
from datetime import datetime
from sqlite3 import Connection
from uuid import uuid4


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
    old = connection.execute(
        "SELECT delta_id FROM memory_summary_facts WHERE id=?",
        (older,),
    ).fetchone()
    summary_id = old["delta_id"]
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
            json.dumps([str(summary_id)]),
            json.dumps(identifiers),
            marked,
        ),
    )
    connection.executemany(
        """INSERT INTO memory_stale_marks (target_kind,target_key,reason,operation_id,marked_at)
        VALUES (?, ?, 'superseded_fact', ?, ?)""",
        [
            ("summary", str(summary_id), operation, marked),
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
    return True
