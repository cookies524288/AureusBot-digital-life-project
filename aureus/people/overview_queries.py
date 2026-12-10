"""人际概览在同一读取快照中使用的批量查询。"""

import sqlite3
from collections.abc import Mapping, Sequence

from aureus.people import history
from aureus.people.profile_refresh import RefreshVisible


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
