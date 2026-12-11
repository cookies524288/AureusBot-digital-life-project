"""D301 的人物自动画像版本与审核历史。"""

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from sqlite3 import Connection, Row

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
    from aureus.people.history import HistoricalKind, _base_profile, _latest_profiles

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
        "SELECT * FROM people_profile_refresh_versions WHERE person_id=? AND id=? "
        "AND trim(summary) <> ''",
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


type RefreshVisible = Callable[[Connection, Row], bool]


@dataclass(frozen=True)
class ActiveRefreshProfile:
    """已通过当前来源复核的生效版本。"""

    version_id: int
    summary: str
    recorded_at: str


def active_summaries(
    conn: Connection,
    person_ids: Sequence[int],
    *,
    groups: Mapping[int, Sequence[int]] | None = None,
    visible: RefreshVisible | None = None,
) -> dict[int, ActiveRefreshProfile]:
    """在同一快照下选择每组最新且仍有权读取的生效版本。"""
    if visible is None or not available(conn):
        return {}
    if groups is None:
        groups = {pid: (pid,) for pid in person_ids}
    member_pairs = [(root, pid) for root, group in groups.items() for pid in group]
    if not member_pairs:
        return {}
    rows = conn.execute(
        """WITH members(root, pid) AS (SELECT value->>0, value->>1 FROM json_each(?)),
           live AS (SELECT members.root, e.*, row_number() OVER (
               PARTITION BY members.root, e.person_id ORDER BY e.id DESC) AS rank
               FROM members JOIN people_profile_refresh_events e ON e.person_id=members.pid
               WHERE e.action IN ('publish','adopt','rollback'))
           SELECT live.root, v.* FROM live JOIN people_profile_refresh_versions v
           ON v.person_id=live.person_id AND v.id=CASE live.action WHEN 'rollback'
               THEN live.previous_id ELSE live.version_id END
           WHERE live.rank=1 AND trim(v.summary) <> '' ORDER BY v.recorded_at DESC, v.id DESC""",
        (json.dumps(member_pairs),),
    )
    result = {}
    for row in rows:
        if row["root"] not in result and visible(conn, row):
            result[row["root"]] = ActiveRefreshProfile(
                row["id"], row["summary"], row["recorded_at"]
            )
    return result


def active_profile(
    conn: Connection,
    person_id: int,
    *,
    visible: RefreshVisible | None = None,
) -> ActiveRefreshProfile | None:
    """读取单人的当前生效画像。"""
    return active_summaries(conn, (person_id,), visible=visible).get(person_id)
