"""人际概览在同一读取快照中使用的批量查询。"""

import sqlite3
from collections.abc import Mapping, Sequence
from datetime import datetime

from aureus.people import history
from aureus.people.affinity import AffinityBook
from aureus.people.person import Person, PersonKind, PersonOverview, RobotMark
from aureus.people.profile_refresh import RefreshVisible


def read_overview(
    conn: sqlite3.Connection,
    *,
    limit: int | None,
    extra_ids: Sequence[int],
    affinity: AffinityBook | None,
    now: float,
    refresh_visible: RefreshVisible | None,
) -> list[PersonOverview]:
    """在目录已开启的快照中批量组装概览，关联成员只贡献账号和画像摘要。"""
    people = _overview_people(conn, limit, extra_ids)
    if not people:
        return []
    root_of, members_by_root = link_groups(conn)
    person_ids = [person.id for person, _ in people]
    member_ids = set(person_ids)
    for person_id in person_ids:
        root = root_of.get(person_id, person_id)
        member_ids.update(members_by_root.get(root, ()))
    person_accounts = accounts(conn, sorted(member_ids))
    history_ids = with_history(conn, person_ids)
    profile_summaries = summaries(conn, person_ids, root_of, members_by_root, now, refresh_visible)
    affinities, recorded = _overview_affinity(conn, people, affinity)
    result: list[PersonOverview] = []
    for person, robot in people:
        root = root_of.get(person.id, person.id)
        linked: set[tuple[str, str]] = set()
        for member in members_by_root.get(root, (person.id,)):
            linked.update(person_accounts.get(member, ()))
        result.append(
            PersonOverview(
                person=person,
                accounts=person_accounts.get(person.id, ()),
                linked_accounts=tuple(sorted(linked)),
                profile_summary=profile_summaries.get(person.id, ""),
                has_history=person.id in history_ids,
                affinity=affinities.get(person.id),
                affinity_recorded=person.id in recorded,
                robot=robot,
            )
        )
    return result


def _overview_people(
    conn: sqlite3.Connection, limit: int | None, extra_ids: Sequence[int]
) -> list[tuple[Person, RobotMark | None]]:
    """常规列表后追加未入选的机器人和特别指定的人物。"""
    placeholders = ", ".join("?" for _ in extra_ids)
    top_limit = "" if limit is None else "LIMIT ?"
    rows = conn.execute(
        f"""
        WITH top AS (
            SELECT id FROM people
            ORDER BY kind='user' DESC, first_seen DESC, id DESC
            {top_limit}
        )
        SELECT people.id, people.kind, people.name, people.first_seen,
               mark.marked_at, mark.marked_by, mark.verified, mark.reason
        FROM (
            SELECT id, 0 AS extra FROM top
            UNION ALL
            SELECT person_id, 1 FROM robot_marks
            WHERE person_id NOT IN (SELECT id FROM top)
            UNION ALL
            SELECT id, 2 FROM people
            WHERE id IN ({placeholders})
              AND id NOT IN (SELECT id FROM top)
              AND id NOT IN (SELECT person_id FROM robot_marks)
        ) chosen
        JOIN people ON people.id = chosen.id
        LEFT JOIN robot_marks mark ON mark.person_id = people.id
        ORDER BY chosen.extra, people.kind='user' DESC, people.first_seen DESC,
                 people.id DESC
        """,
        ((*extra_ids,) if limit is None else (limit, *extra_ids)),
    ).fetchall()
    result: list[tuple[Person, RobotMark | None]] = []
    for row in rows:
        mark = (
            RobotMark(
                int(row["id"]),
                datetime.fromisoformat(row["marked_at"]),
                str(row["marked_by"]),
                bool(row["verified"]),
                str(row["reason"]),
            )
            if row["marked_at"] is not None
            else None
        )
        result.append(
            (
                Person(
                    id=int(row["id"]),
                    kind=PersonKind(row["kind"]),
                    name=str(row["name"]),
                    first_seen=datetime.fromisoformat(row["first_seen"]),
                ),
                mark,
            )
        )
    return result


def _overview_affinity(
    conn: sqlite3.Connection,
    people: Sequence[tuple[Person, RobotMark | None]],
    affinity: AffinityBook | None,
) -> tuple[dict[int, float], set[int]]:
    """补足用户和联系人的初值，单独保留真实发生过好感变化的联系人。"""
    if affinity is None:
        return {}, set()
    values = affinity.current_many(conn, [person.id for person, _ in people])
    user_ids = {person.id for person, _ in people if person.is_user}
    recorded = set(values) - user_ids
    filled: dict[int, float] = {}
    for person, _ in people:
        value = values.get(person.id)
        if value is None:
            value = (
                affinity.config.user_initial_affinity
                if person.is_user
                else affinity.config.stranger_affinity
            )
        filled[person.id] = value
    return filled, recorded


def link_groups(
    conn: sqlite3.Connection,
) -> tuple[dict[int, int], dict[int, tuple[int, ...]]]:
    """一次读关联边，用并查集还原双向、传递、去重的联系人关联组。"""
    parent: dict[int, int] = {}

    def find(node: int) -> int:
        parent.setdefault(node, node)
        root = node
        while parent[root] != root:
            root = parent[root]
        while parent[node] != root:
            parent[node], node = root, parent[node]
        return root

    rows = conn.execute(
        """
        SELECT link.target_person_id, account.person_id
        FROM person_account_links link
        JOIN accounts account USING (platform, account_id)
        JOIN people target ON target.id = link.target_person_id AND target.kind = 'contact'
        JOIN people owner ON owner.id = account.person_id AND owner.kind = 'contact'
        """
    ).fetchall()
    for target, owner in rows:
        left, right = find(int(target)), find(int(owner))
        if left != right:
            parent[right] = left
    grouped: dict[int, list[int]] = {}
    for node in parent:
        grouped.setdefault(find(node), []).append(node)
    root_of = {node: find(node) for node in parent}
    return root_of, {root: tuple(sorted(nodes)) for root, nodes in grouped.items()}


def accounts(
    conn: sqlite3.Connection, person_ids: Sequence[int]
) -> dict[int, tuple[tuple[str, str], ...]]:
    """读取指定人物名下的平台账号。"""
    if not person_ids:
        return {}
    placeholders = ", ".join("?" for _ in person_ids)
    rows = conn.execute(
        "SELECT person_id, platform, account_id FROM accounts "
        f"WHERE person_id IN ({placeholders}) ORDER BY person_id, platform, account_id",
        tuple(person_ids),
    ).fetchall()
    grouped: dict[int, list[tuple[str, str]]] = {}
    for row in rows:
        grouped.setdefault(int(row["person_id"]), []).append(
            (str(row["platform"]), str(row["account_id"]))
        )
    return {person_id: tuple(values) for person_id, values in grouped.items()}


def with_history(conn: sqlite3.Connection, person_ids: Sequence[int]) -> set[int]:
    """找出拥有有效历史资料的人物。"""
    if not person_ids:
        return set()
    placeholders = ", ".join("?" for _ in person_ids)
    rows = conn.execute(
        f"""
        SELECT person_id AS hit FROM people_history
        WHERE person_id IN ({placeholders})
          AND pending_reason IS NULL AND NOT bundle_disabled
        UNION
        SELECT other_person_id FROM people_history
        WHERE other_person_id IN ({placeholders})
          AND pending_reason IS NULL AND NOT bundle_disabled
        """,
        (*person_ids, *person_ids),
    ).fetchall()
    return {int(row["hit"]) for row in rows}


def summaries(
    conn: sqlite3.Connection,
    person_ids: Sequence[int],
    root_of: Mapping[int, int],
    members_by_root: Mapping[int, tuple[int, ...]],
    now: float,
    refresh_visible: RefreshVisible | None,
) -> dict[int, str]:
    """按关联组取最新画像摘要后分配给组内人员。"""
    groups: dict[int, tuple[int, ...]] = {}
    for person_id in person_ids:
        root = root_of.get(person_id, person_id)
        groups.setdefault(root, members_by_root.get(root, (person_id,)))
    latest = history.latest_profile_summaries(
        conn, tuple(groups), now, groups=groups, refresh_visible=refresh_visible
    )
    return {
        person_id: latest.get(root_of.get(person_id, person_id), "") for person_id in person_ids
    }
