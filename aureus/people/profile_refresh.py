"""D301 的人物自动画像版本与审核历史。"""

import json
from datetime import datetime
from hashlib import sha256
from sqlite3 import Connection, Row

from aureus.people.history import HistoricalKind, _base_profile, _latest_profiles
from aureus.people.profile_maintenance import content


def available(conn: Connection) -> bool:
    """检查是否已安装自动画像版本表。"""
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_schema WHERE name='people_profile_refresh_versions'"
        ).fetchone()
        is not None
    )


def manual_version(conn: Connection, person_id: int, now: datetime) -> str:
    """仅取生效的人工正文指纹，别名和证据覆盖不拦截自动发布。"""
    summaries = []
    for key, group in _latest_profiles(conn, person_id).items():
        primary, _, _ = _base_profile(group, now.timestamp())
        if primary is None or key[1] is None:
            continue
        summary, _, anchor = content(conn, (key[0], key[1]))
        if summary is not None and anchor == primary.id:
            summaries.append((primary.id, summary))
        elif primary.record.kind is HistoricalKind.PROFILE_OVERRIDE:
            summaries.append((primary.id, primary.record.summary))
    return sha256(json.dumps(sorted(summaries)).encode()).hexdigest() if summaries else ""


def state(conn: Connection, person_id: int) -> tuple[Row | None, Row | None]:
    """取当前发布事件，以及最新尚未处理的草稿事件。"""
    live = conn.execute(
        """SELECT * FROM people_profile_refresh_events WHERE person_id=?
           AND action IN ('publish','adopt','rollback') ORDER BY id DESC LIMIT 1""",
        (person_id,),
    ).fetchone()
    latest = conn.execute(
        """SELECT * FROM people_profile_refresh_events WHERE person_id=?
           AND action <> 'rollback' ORDER BY id DESC LIMIT 1""",
        (person_id,),
    ).fetchone()
    return live, latest if latest is not None and latest["action"] == "draft" else None


def active_id(event: Row | None) -> int | None:
    """回退事件恢复其指向的旧版本。"""
    if event is None:
        return None
    return event["previous_id"] if event["action"] == "rollback" else event["version_id"]


def version(conn: Connection, person_id: int, version_id: int | None) -> Row | None:
    """按人物与版本双键读取生成结果。"""
    return conn.execute(
        "SELECT * FROM people_profile_refresh_versions WHERE person_id=? AND id=?",
        (person_id, version_id),
    ).fetchone()


def event(
    conn: Connection,
    person_id: int,
    version_id: int,
    previous_id: int | None,
    action: str,
    now: datetime,
) -> None:
    """追加发布、审核或回退事件。"""
    conn.execute(
        """INSERT INTO people_profile_refresh_events
           (person_id,version_id,previous_id,action,recorded_at) VALUES (?,?,?,?,?)""",
        (person_id, version_id, previous_id, action, now.isoformat()),
    )
