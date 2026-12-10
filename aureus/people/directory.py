"""人际 people：人物档案，按账号建（路线图 1.8，05 号文档第 3 节、第 8 节）。

只认平台账号 ID，不认昵称：没见过的账号就是新的人，维护者确认的跨平台关联不替换账号归属。
显示名只用来称呼，不参与认人；没有显示名时用「平台 + 账号」作临时称呼（D130）。
用户的账号来自 identity.toml，由 ensure_user 登记。表 people 和 accounts 只属于这个子系统，
放在 aureus.db 里。
"""

import sqlite3
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Literal

from aureus.common import Clock
from aureus.common.sqlite import open_connection, write_transaction
from aureus.people import bundle_profiles, history, profile_aliases
from aureus.people.affinity import AffinityBook
from aureus.people.history import (
    HistoricalEntry,
    HistoricalKind,
    HistoricalPublication,
    HistoricalRecord,
    PeopleError,
)
from aureus.people.profile_aliases import ProfileAliases
from aureus.people.profile_maintenance import ProfileEdit, ProfileSource
from aureus.people.profile_refresh import RefreshVisible

_TIMESTAMP_PRECISION = "microseconds"
_LINK_PLATFORM_MAX_CHARS = 64
_LINK_ACCOUNT_MAX_CHARS = 200


def _temporary_name(platform: str, account_id: str) -> str:
    """没有显示名时的临时称呼：平台名加账号，如「QQ 12345」；平台未知时只用账号（D130）。"""
    label = platform.strip()
    return f"{label.upper()} {account_id}" if label else account_id


class PersonKind(StrEnum):
    """这个人是谁。"""

    USER = "user"  # 用户本人，只有一个
    CONTACT = "contact"  # 其他人


MarkSource = Literal["planner", "maintainer"]


@dataclass(frozen=True)
class RobotMark:
    """当前人物级机器人标记（D167）。"""

    person_id: int
    marked_at: datetime
    marked_by: str
    verified: bool
    reason: str


@dataclass(frozen=True)
class PersonAccountLink:
    """当前仍然有效的直接人物关联。"""

    target_person_id: int
    platform: str
    account_id: str
    owner_person_id: int
    owner_name: str


@dataclass(frozen=True)
class Person:
    """一份人物档案。"""

    id: int
    kind: PersonKind
    # 用户是身份配置里的称呼；其他人优先用来信显示名，没有时是临时称呼（D130）。
    name: str
    first_seen: datetime

    @property
    def is_user(self) -> bool:
        """是不是用户本人。"""
        return self.kind is PersonKind.USER


@dataclass(frozen=True)
class PersonOverview:
    """人物概览一行需要的资料；不包含完整分平台画像（3.131）。

    ``affinity`` 与旧卡片一致：用户没有变化时是用户初值，联系人没有变化时是陌生人
    初值；``affinity_recorded`` 只表示该联系人有没有真实的好感变化记录，用来决定
    是否进入「其他用户」分组。``linked_accounts`` 是关联组内全部账号的并集，
    只用于计算账号数和平台数，不把别人的字段带到卡片上。
    """

    person: Person
    accounts: tuple[tuple[str, str], ...]
    linked_accounts: tuple[tuple[str, str], ...]
    profile_summary: str
    has_history: bool
    affinity: float | None
    affinity_recorded: bool
    robot: RobotMark | None


class PeopleDirectory:
    """人物档案：按（平台，账号 ID）找人，没见过的账号自动建档。"""

    def __init__(self, db_path: Path, clock: Clock) -> None:
        self._db_path = db_path
        self._clock = clock
        self.profile_refresh_visible: RefreshVisible | None = None
        self._conn: sqlite3.Connection | None = None

    def open(self) -> None:
        """打开数据库连接并建表。已经打开时什么也不做。"""
        if self._conn is not None:
            return
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with write_transaction(self._db_path, operation="people.open") as conn:
            self._init_schema(conn)
        self._conn = open_connection(self._db_path, read_only=True)

    def close(self) -> None:
        """关闭数据库连接。"""
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    @staticmethod
    def _init_schema(conn: sqlite3.Connection) -> None:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS people (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL CHECK (kind IN ('user', 'contact')),
                name TEXT NOT NULL DEFAULT '',
                first_seen TEXT NOT NULL
            )
            """
        )
        # 数据库层面保证用户只有一个：多一个「用户」，就等于多一个能看到私聊的人。
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS one_user ON people(kind) WHERE kind = 'user'"
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS accounts (
                platform TEXT NOT NULL,
                account_id TEXT NOT NULL,
                person_id INTEGER NOT NULL REFERENCES people(id),
                PRIMARY KEY (platform, account_id)
            )
            """
        )
        conn.execute("""
            CREATE TABLE IF NOT EXISTS person_account_links (
                target_person_id INTEGER NOT NULL REFERENCES people(id),
                platform TEXT NOT NULL,
                account_id TEXT NOT NULL,
                linked_at TEXT NOT NULL,
                linked_by TEXT NOT NULL CHECK (linked_by = 'maintainer'),
                reason TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (target_person_id, platform, account_id),
                FOREIGN KEY (platform, account_id) REFERENCES accounts(platform, account_id)
            )
            """)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS robot_marks ("
            "person_id INTEGER PRIMARY KEY REFERENCES people(id), marked_at TEXT NOT NULL, "
            "marked_by TEXT NOT NULL CHECK(marked_by IN ('planner','maintainer')), "
            "verified INTEGER NOT NULL CHECK(verified IN (0,1)), reason TEXT NOT NULL)"
        )
        history.init_schema(conn)
        history.open_flow(conn)
        profile_aliases.init_schema(conn)

    def _require_open(self) -> sqlite3.Connection:
        if self._conn is None:
            raise RuntimeError("人物档案还没有打开")
        return self._conn

    def _now(self) -> str:
        return self._clock.now().isoformat(timespec=_TIMESTAMP_PRECISION)

    def _new_person(self, conn: sqlite3.Connection, kind: PersonKind, name: str) -> int:
        cursor = conn.execute(
            "INSERT INTO people (kind, name, first_seen) VALUES (?, ?, ?)",
            (kind.value, name, self._now()),
        )
        if cursor.lastrowid is None:
            raise PeopleError("人物档案没能建出来")
        return cursor.lastrowid

    def _load(self, conn: sqlite3.Connection, person_id: int) -> Person:
        row = conn.execute(
            "SELECT id, kind, name, first_seen FROM people WHERE id = ?", (person_id,)
        ).fetchone()
        return Person(
            id=int(row["id"]),
            kind=PersonKind(row["kind"]),
            name=str(row["name"]),
            first_seen=datetime.fromisoformat(row["first_seen"]),
        )

    def ensure_user(self, name: str, accounts: Sequence[tuple[str, str]]) -> Person:
        """登记用户和用户的账号（来自 identity.toml）。可以反复调用，已有的不重复建。

        Args:
            name: 它怎么称呼用户。
            accounts: 用户的（平台，账号 ID）。

        Raises:
            PeopleError: 某个账号已经登记在别人名下。不自动改过去：账号是认人的唯一依据，
                悄悄换主人，别人就可能被当成用户。
        """
        self._require_open()
        with write_transaction(self._db_path, operation="people.ensure_user") as conn:
            row = conn.execute("SELECT id FROM people WHERE kind = 'user'").fetchone()
            if row is None:
                user_id = self._new_person(conn, PersonKind.USER, name)
            else:
                user_id = int(row["id"])
                conn.execute("UPDATE people SET name = ? WHERE id = ?", (name, user_id))
            for platform, account_id in accounts:
                owner = conn.execute(
                    "SELECT person_id FROM accounts WHERE platform = ? AND account_id = ?",
                    (platform, account_id),
                ).fetchone()
                if owner is None:
                    conn.execute(
                        "INSERT INTO accounts (platform, account_id, person_id) VALUES (?, ?, ?)",
                        (platform, account_id, user_id),
                    )
                elif int(owner["person_id"]) != user_id:
                    raise PeopleError(
                        f"{platform} 平台的账号 {account_id} 已经登记在别人名下，"
                        "不能同时是用户的账号。"
                    )
            return self._load(conn, user_id)

    def memory_person_keys(self, person_id: int) -> tuple[str, ...]:
        """返回本机人物键及已归属该人物的迁入来源键，供按说话人检索。"""
        with closing(open_connection(self._db_path, read_only=True)) as conn:
            conn.execute("BEGIN")
            group = self.linked_person_ids(person_id, connection=conn) or (person_id,)
            return self._memory_keys(conn, group)

    def window_memory_person_keys(self, person_ids: Sequence[int]) -> tuple[str, ...]:
        """群聊窗口只取在场人物本人名下的本机键和迁入键。"""
        with closing(open_connection(self._db_path, read_only=True)) as conn:
            return self._memory_keys(conn, person_ids)

    @staticmethod
    def _memory_keys(conn: sqlite3.Connection, person_ids: Sequence[int]) -> tuple[str, ...]:
        placeholders = ",".join("?" for _ in person_ids)
        rows = conn.execute(
            "SELECT instance, person_key FROM historical_person_keys "
            f"WHERE person_id IN ({placeholders}) ORDER BY person_id, instance, person_key",
            person_ids,
        )
        keys = [f"aureus:{member}" for member in person_ids]
        keys.extend(f"maibot:{instance}:{key}" for instance, key in rows)
        return tuple(dict.fromkeys(keys))

    def mapped_memory_subjects(self, person_id: int) -> tuple[tuple[str, str], ...]:
        """按当前账号及 D192 关联组读取明确归属的迁入实例与主体键。"""
        with closing(open_connection(self._db_path, read_only=True)) as conn:
            conn.execute("BEGIN")
            group = self.linked_person_ids(person_id, connection=conn)
            if not group:
                return ()
            placeholders = ",".join("?" for _ in group)
            return tuple(
                (row["instance"], row["person_key"])
                for row in conn.execute(
                    f"""SELECT instance, person_key FROM historical_person_keys mapping
                    WHERE person_id IN ({placeholders}) AND EXISTS (
                        SELECT 1 FROM accounts WHERE accounts.person_id = mapping.person_id
                    ) ORDER BY instance, person_key""",
                    group,
                )
            )

    def linked_person_ids(
        self, person_id: int, *, connection: sqlite3.Connection | None = None
    ) -> tuple[int, ...]:
        """取双方均为联系人的关联组，双向展开、去重并按编号排序（D192）。"""
        conn = self._require_open() if connection is None else connection
        rows = conn.execute(
            """
            WITH RECURSIVE edges(target, owner) AS (
                SELECT link.target_person_id, account.person_id
                FROM person_account_links link
                JOIN accounts account USING (platform, account_id)
                JOIN people target ON target.id = link.target_person_id AND target.kind = 'contact'
                JOIN people owner ON owner.id = account.person_id AND owner.kind = 'contact'
            ), linked(person_id) AS (
                SELECT ?
                UNION
                SELECT edge.owner FROM edges edge JOIN linked ON edge.target = linked.person_id
                UNION
                SELECT edge.target FROM edges edge JOIN linked ON edge.owner = linked.person_id
            )
            SELECT person_id FROM linked ORDER BY person_id
            """,
            (person_id,),
        )
        return tuple(int(row[0]) for row in rows)

    def person_account_links(self, person_id: int) -> list[PersonAccountLink]:
        """返回详情中可见的双向直接关联，不展示主人账号上的失效关联。"""
        rows = self._require_open().execute(
            """
            SELECT link.target_person_id, link.platform, link.account_id, owner.id, owner.name
            FROM person_account_links link
            JOIN accounts account USING (platform, account_id)
            JOIN people target ON target.id = link.target_person_id AND target.kind = 'contact'
            JOIN people owner ON owner.id = account.person_id AND owner.kind = 'contact'
            WHERE link.target_person_id = ? OR owner.id = ?
            ORDER BY link.platform, link.account_id, link.target_person_id
            """,
            (person_id, person_id),
        )
        return [PersonAccountLink(*row) for row in rows]

    @staticmethod
    def _link_account_key(platform: str, account_id: str) -> tuple[str, str]:
        platform, account_id = platform.strip(), account_id.strip()
        if not (0 < len(platform) <= _LINK_PLATFORM_MAX_CHARS):
            raise PeopleError("平台不能为空或超过 64 个字符。")
        if not (0 < len(account_id) <= _LINK_ACCOUNT_MAX_CHARS):
            raise PeopleError("账号不能为空或超过 200 个字符。")
        return platform, account_id

    def _link_owner(
        self, conn: sqlite3.Connection, target_person_id: int, platform: str, account_id: str
    ) -> Person | None:
        target = self.get(target_person_id, connection=conn)
        if target is None:
            raise PeopleError("未找到目标人物。")
        owner = self.find(platform, account_id, connection=conn)
        if target.is_user or (owner is not None and owner.is_user):
            raise PeopleError("主人账号只能通过验证码绑定。")
        return owner

    def _audit_person_link(
        self, conn: sqlite3.Connection, action: str, target_person_id: int, owner_person_id: int
    ) -> None:
        conn.execute(
            "INSERT INTO people_account_merges (happened, summary) VALUES (?, ?)",
            (
                self._clock.now().timestamp(),
                f"维护者{action}人物关联：#{target_person_id} 与 #{owner_person_id}",
            ),
        )

    def link_person_account(
        self,
        target_person_id: int,
        platform: str,
        account_id: str,
        *,
        check_access: Callable[[], None] | None = None,
    ) -> bool:
        """为维护者建立一条关联，不转移账号或历史资料。"""
        self._require_open()
        platform, account_id = self._link_account_key(platform, account_id)
        with write_transaction(self._db_path, operation="people.link_person_account") as conn:
            if check_access is not None:
                check_access()
            owner = self._link_owner(conn, target_person_id, platform, account_id)
            owner_id = owner.id if owner is not None else self._meet_id(conn, platform, account_id)
            if owner_id == target_person_id:
                return False
            inserted = conn.execute(
                """
                INSERT INTO person_account_links
                    (target_person_id, platform, account_id, linked_at, linked_by)
                VALUES (?, ?, ?, ?, 'maintainer')
                ON CONFLICT (target_person_id, platform, account_id) DO NOTHING
                """,
                (target_person_id, platform, account_id, self._now()),
            )
            if not inserted.rowcount:
                return False
            self._audit_person_link(conn, "建立", target_person_id, owner_id)
            return True

    def unlink_person_account(self, target_person_id: int, platform: str, account_id: str) -> bool:
        """按关联主键拆分一条边，保留双方档案和账号。"""
        self._require_open()
        platform, account_id = self._link_account_key(platform, account_id)
        with write_transaction(self._db_path, operation="people.unlink_person_account") as conn:
            owner = self._link_owner(conn, target_person_id, platform, account_id)
            if owner is None:
                return False
            return self._remove_person_link(conn, target_person_id, platform, account_id, owner.id)

    def unlink_single_person_account(
        self,
        person_id: int,
        platform: str,
        account_id: str,
        *,
        check_access: Callable[[], None],
    ) -> bool:
        """仅拆分当前人物参与的唯一匹配边；不猜测多条匹配的入边。"""
        self._require_open()
        platform, account_id = self._link_account_key(platform, account_id)
        with write_transaction(self._db_path, operation="people.unlink_person_account") as conn:
            check_access()
            owner = self._link_owner(conn, person_id, platform, account_id)
            if owner is None:
                return False
            candidates = conn.execute(
                """
                SELECT target.id FROM person_account_links link
                JOIN people target ON target.id = link.target_person_id AND target.kind = 'contact'
                WHERE link.platform = ? AND link.account_id = ? AND (target.id = ? OR ? = ?)
                LIMIT 2
                """,
                (platform, account_id, person_id, person_id, owner.id),
            ).fetchall()
            if len(candidates) > 1:
                raise PeopleError("同一账号有多条关联，无法确定要拆分哪一条。")
            if not candidates:
                return False
            return self._remove_person_link(conn, candidates[0][0], platform, account_id, owner.id)

    def _remove_person_link(
        self,
        conn: sqlite3.Connection,
        target_person_id: int,
        platform: str,
        account_id: str,
        owner_person_id: int,
    ) -> bool:
        removed = conn.execute(
            "DELETE FROM person_account_links "
            "WHERE target_person_id = ? AND platform = ? AND account_id = ?",
            (target_person_id, platform, account_id),
        )
        if not removed.rowcount:
            return False
        self._audit_person_link(conn, "拆分", target_person_id, owner_person_id)
        return True

    def imported_contact(self, platform: str, account_id: str) -> int | None:
        """只有来源人物键和唯一平台账号同时明确时，允许验证已有联系人。"""
        conn = self._require_open()
        row = conn.execute(
            "SELECT a.person_id FROM accounts a JOIN people p ON p.id = a.person_id "
            "WHERE a.platform = ? AND a.account_id = ? AND p.kind = 'contact' "
            "AND EXISTS (SELECT 1 FROM historical_person_keys k WHERE k.person_id = p.id) "
            "AND (SELECT count(*) FROM accounts WHERE person_id = p.id) = 1",
            (platform, account_id),
        ).fetchone()
        return int(row[0]) if row else None

    def bind_verified_account(
        self, user: Person, platform: str, account_id: str, original_contact: int | None
    ) -> None:
        """验证完成后原子关联账号与迁入资料，原联系人编号留给既有时间线。"""
        self._require_open()
        with write_transaction(self._db_path, operation="people.bind_account") as conn:
            if not user.is_user:
                raise PeopleError("绑定目标须为本机用户。")
            if original_contact is None:
                if self.find(platform, account_id) is not None:
                    raise PeopleError("验证期间账号归属已变更。")
                conn.execute(
                    "INSERT INTO accounts VALUES (?, ?, ?)", (platform, account_id, user.id)
                )
                return
            if self.imported_contact(platform, account_id) != original_contact:
                raise PeopleError("验证期间账号归属已变更。")
            conn.execute(
                "UPDATE accounts SET person_id = ? WHERE platform = ? AND account_id = ?",
                (user.id, platform, account_id),
            )
            for statement in (
                "UPDATE historical_person_keys SET person_id = ? WHERE person_id = ?",
                "UPDATE people_history SET person_id = ? WHERE person_id = ?",
                "UPDATE people_history SET other_person_id = ? WHERE other_person_id = ?",
            ):
                conn.execute(statement, (user.id, original_contact))
            conn.execute(
                "INSERT INTO people_account_merges (happened, summary) VALUES (?, ?)",
                (
                    self._clock.now().timestamp(),
                    f"联系人 #{original_contact} 的迁入人物资料已归入用户 #{user.id}",
                ),
            )

    def find(
        self, platform: str, account_id: str, *, connection: sqlite3.Connection | None = None
    ) -> Person | None:
        """按账号找人；没见过的账号返回 None。"""
        conn = self._require_open() if connection is None else connection
        row = conn.execute(
            "SELECT person_id FROM accounts WHERE platform = ? AND account_id = ?",
            (platform, account_id),
        ).fetchone()
        return None if row is None else self._load(conn, int(row["person_id"]))

    def get(self, person_id: int, *, connection: sqlite3.Connection | None = None) -> Person | None:
        """按人物编号取档案；不存在返回 None，供经历中的称呼查询（D80）。"""
        conn = self._require_open() if connection is None else connection
        row = conn.execute("SELECT id FROM people WHERE id = ?", (person_id,)).fetchone()
        return self._load(conn, person_id) if row is not None else None

    def meet(self, platform: str, account_id: str, display_name: str | None = None) -> Person:
        """按账号找人；没见过的账号建一份新的联系人档案（新账号就是新的人）。

        Args:
            platform: 平台或通道名。
            account_id: 账号在这个平台上的 ID。
            display_name: 来信显示的名字；没有时用「平台 + 账号」作临时称呼（D130）。
        """
        self._require_open()
        with write_transaction(self._db_path, operation="people.meet") as conn:
            return self._load(conn, self._meet_id(conn, platform, account_id, display_name))

    def _meet_id(
        self,
        conn: sqlite3.Connection,
        platform: str,
        account_id: str,
        display_name: str | None = None,
    ) -> int:
        display = "" if display_name is None else display_name.strip()
        row = conn.execute(
            "SELECT person_id FROM accounts WHERE platform = ? AND account_id = ?",
            (platform, account_id),
        ).fetchone()
        if row is not None:
            person_id = int(row["person_id"])
            if display:
                self._fill_display_name(conn, person_id, display)
            return person_id
        name = display or _temporary_name(platform, account_id)
        person_id = self._new_person(conn, PersonKind.CONTACT, name)
        conn.execute(
            "INSERT INTO accounts (platform, account_id, person_id) VALUES (?, ?, ?)",
            (platform, account_id, person_id),
        )
        return person_id

    def _fill_display_name(
        self, conn: sqlite3.Connection, person_id: int, display_name: str
    ) -> None:
        """只补空名字或临时称呼，不覆盖用户或资料包设过的名字（D130）。"""
        row = conn.execute("SELECT name FROM people WHERE id = ?", (person_id,)).fetchone()
        current = "" if row is None else str(row["name"])
        if current == display_name:
            return
        if current and not self._is_temporary_name(conn, person_id, current):
            return
        conn.execute("UPDATE people SET name = ? WHERE id = ?", (display_name, person_id))

    @staticmethod
    def _is_temporary_name(conn: sqlite3.Connection, person_id: int, name: str) -> bool:
        rows = conn.execute(
            "SELECT platform, account_id FROM accounts WHERE person_id = ?", (person_id,)
        ).fetchall()
        return any(
            name == _temporary_name(str(row["platform"]), str(row["account_id"])) for row in rows
        )

    def publish_history(self, records: Sequence[HistoricalRecord]) -> list[HistoricalPublication]:
        """发布历史资料，按来源键对账，已有账号保持原有身份。"""
        self._require_open()
        with write_transaction(self._db_path, operation="people.publish_history") as conn:
            return history.publish_in_transaction(
                conn,
                records,
                lambda platform, account, name: self._meet_id(conn, platform, account, name),
            )

    prepare_bundle_profiles = staticmethod(bundle_profiles.prepare)
    bundle_profiles_occupied = staticmethod(bundle_profiles.occupied)
    publish_bundle_profiles = staticmethod(bundle_profiles.publish)
    set_bundle_profiles_installed = staticmethod(bundle_profiles.set_installed)
    bundle_person_key = staticmethod(bundle_profiles.person_key)
    bundle_profile_candidates = staticmethod(history.bundle_profile_candidates)

    def history_for(
        self,
        person_id: int,
        *,
        limit: int | None = None,
        use_local_aliases: bool = True,
        use_local_content: bool = True,
        connection: sqlite3.Connection | None = None,
    ) -> list[HistoricalEntry]:
        """按人物取历史资料，可使用当前发言人账号查到的人物编号。"""
        conn = self._require_open() if connection is None else connection
        if limit is None:
            return history.for_person(conn, person_id)
        return history.for_recall(
            conn,
            person_id,
            limit,
            self._clock.now().timestamp(),
            use_local_aliases=use_local_aliases,
            use_local_content=use_local_content,
        )

    def profile_for_account(
        self,
        platform: str,
        account_id: str,
        *,
        use_local_aliases: bool,
        use_local_content: bool,
    ) -> tuple[Person, HistoricalEntry] | None:
        """用独立只读连接，按当前账号读取已经生效的一条回复画像。"""
        with closing(open_connection(self._db_path, read_only=True)) as conn:
            conn.execute("BEGIN")
            person = self.find(platform, account_id, connection=conn)
            if person is None or person.is_user:
                return None
            entries = history.for_recall(
                conn,
                person.id,
                1,
                self._clock.now().timestamp(),
                use_local_aliases=use_local_aliases,
                use_local_content=use_local_content,
            )
            return (person, entries[0]) if entries else None

    def contact_ids_for_accounts(self, platform: str, account_ids: Sequence[str]) -> dict[str, int]:
        """按真实平台账号复核当前联系人归属，不读取画像或展开关联。"""
        if not account_ids:
            return {}
        placeholders = ",".join("?" for _ in account_ids)
        with closing(open_connection(self._db_path, read_only=True)) as conn:
            return dict(
                conn.execute(
                    "SELECT account_id, person_id FROM accounts "
                    "JOIN people ON people.id = accounts.person_id AND people.kind = 'contact' "
                    f"WHERE platform = ? AND account_id IN ({placeholders})",
                    (platform, *account_ids),
                ).fetchall()
            )

    def historical_record(
        self, instance: str, kind: HistoricalKind, source_key: str
    ) -> HistoricalEntry | None:
        """按来源取资料原值和解析结果，包括尚未关联的人物与关系。"""
        return history.get_record(self._require_open(), instance, kind, source_key)

    def browse_profiles(self, query: str, offset: int, limit: int) -> list[HistoricalEntry]:
        """使用独立连接分页浏览迁入人物画像。"""
        rows, _total = self.browse_profiles_page(query, offset, limit)
        return rows

    def browse_profiles_page(
        self, query: str, offset: int, limit: int
    ) -> tuple[list[HistoricalEntry], int]:
        """使用独立连接分页浏览迁入人物画像，并返回筛选总数。"""
        with closing(open_connection(self._db_path, read_only=True)) as conn:
            return history.browse_profiles(conn, query, offset, limit)

    def browse_profile_resources(
        self,
        query: str,
        offset: int,
        limit: int,
        *,
        include_versions: bool = False,
        refresh_visible: RefreshVisible | None = None,
    ) -> tuple[list[dict[str, object]], int]:
        """在同一个目录中浏览人物和画像，不合并同名档案。

        人物条目附带账号，网页在旧档案没有名字时按账号显示（D130）。
        """
        with closing(open_connection(self._db_path, read_only=True)) as conn:
            items, total = history.browse_profile_resources(
                conn,
                query,
                offset,
                limit,
                include_versions=include_versions,
                refresh_visible=refresh_visible or self.profile_refresh_visible,
            )
            for item in items:
                if item.get("entry_type") == "person":
                    item["accounts"] = [
                        [str(row["platform"]), str(row["account_id"])]
                        for row in conn.execute(
                            "SELECT platform, account_id FROM accounts WHERE person_id = ? "
                            "ORDER BY platform, account_id",
                            (item["person_id"],),
                        )
                    ]
            return items, total

    def profile_alias_details(self, profile_id: int) -> ProfileAliases | None:
        """按画像原件读取别名；未经账号关联的原件没有维护入口。"""
        with closing(open_connection(self._db_path, read_only=True)) as conn:
            conn.execute("BEGIN")
            return history.profile_alias_details(conn, profile_id, self._clock.now().timestamp())

    def profile_details(
        self, source: ProfileSource, active: Callable[[], bool]
    ) -> dict[str, object] | None:
        """查询已绑定来源组的有效画像。"""
        with closing(open_connection(self._db_path, read_only=True)) as conn:
            return history.profile_details(conn, source, self._clock.now(), active)

    def preview_profile(
        self,
        source: ProfileSource,
        edit: ProfileEdit,
        active: Callable[[], bool],
    ) -> dict[str, object] | None:
        """为可信画像生成带版本的本机覆盖计划。"""
        with write_transaction(self._db_path, operation="people.profile_preview") as conn:
            return history.preview_profile(conn, source, edit, self._clock.now(), active)

    def change_profile(self, plan: str, active: Callable[[], bool], *, undo: bool) -> bool:
        """确认或撤销画像覆盖。"""
        with write_transaction(self._db_path, operation="people.profile_change") as conn:
            return history.change_profile(conn, plan, self._clock.now(), active, undo=undo)

    def set_profile_aliases(
        self, profile_id: int, aliases: list[str] | None
    ) -> ProfileAliases | None:
        """保存校验后的完整本机覆盖，或用 None 只撤销本机覆盖。"""
        normalized = None if aliases is None else profile_aliases.normalize_aliases(aliases)
        with write_transaction(self._db_path, operation="people.profile_aliases") as conn:
            return history.profile_alias_details(
                conn, profile_id, self._clock.now().timestamp(), write=True, aliases=normalized
            )

    def accounts_of(self, person_id: int) -> list[tuple[str, str]]:
        """这个人的全部（平台，账号 ID），按平台和账号排序。"""
        conn = self._require_open()
        rows = conn.execute(
            "SELECT platform, account_id FROM accounts WHERE person_id = ? "
            "ORDER BY platform, account_id",
            (person_id,),
        ).fetchall()
        return [(str(row["platform"]), str(row["account_id"])) for row in rows]

    def user_accounts(self) -> list[tuple[str, str]]:
        """取得当前已绑定的用户账号，包括启动后验证通过的账号。"""
        conn = self._require_open()
        row = conn.execute("SELECT id FROM people WHERE kind = 'user'").fetchone()
        return [] if row is None else self.accounts_of(int(row["id"]))

    def is_robot(self, person_id: int) -> bool:
        """人物是否已有机器人标记。"""
        return (
            self._require_open()
            .execute("SELECT 1 FROM robot_marks WHERE person_id = ?", (person_id,))
            .fetchone()
            is not None
        )

    def is_robot_account(self, platform: str, account_id: str) -> bool:
        """仅按平台账号识别，不按昵称归类。"""
        return (
            self._require_open()
            .execute(
                "SELECT 1 FROM accounts JOIN robot_marks USING(person_id) "
                "WHERE platform = ? AND account_id = ?",
                (platform, account_id),
            )
            .fetchone()
            is not None
        )

    def robot_marks(self) -> dict[int, RobotMark]:
        """读取标记来源与验证状态。"""
        return {
            row[0]: RobotMark(row[0], datetime.fromisoformat(row[1]), row[2], bool(row[3]), row[4])
            for row in self._require_open().execute(
                "SELECT person_id, marked_at, marked_by, verified, reason FROM robot_marks"
            )
        }

    def mark_robot(self, person_id: int, *, by: MarkSource, verified: bool, reason: str) -> bool:
        """只有维护者可验证；规划器不得覆盖维护者的验证。"""
        self._require_open()
        with write_transaction(self._db_path, operation="people.mark_robot") as conn:
            return self.change_robot(
                conn, person_id, robot=True, by=by, verified=verified, reason=reason
            )

    def change_robot(
        self,
        conn: sqlite3.Connection,
        person_id: int,
        *,
        robot: bool,
        by: MarkSource,
        verified: bool,
        reason: str,
    ) -> bool:
        """在调用方持有的同库事务内改变标记，不单独提交。"""
        if not robot:
            return (
                conn.execute(
                    "DELETE FROM robot_marks WHERE person_id = ? "
                    "AND (verified = 0 OR ? = 'maintainer')",
                    (person_id, by),
                ).rowcount
                == 1
            )
        if verified and by != "maintainer":
            return False
        changed = conn.execute(
            "INSERT INTO robot_marks(person_id, marked_at, marked_by, verified, reason) "
            "SELECT id, ?, ?, ?, ? FROM people WHERE id = ? AND kind = 'contact' "
            "ON CONFLICT(person_id) DO UPDATE SET marked_at=excluded.marked_at, "
            "marked_by=excluded.marked_by, verified=excluded.verified, reason=excluded.reason "
            "WHERE excluded.marked_by='maintainer' AND "
            "(marked_by != excluded.marked_by OR verified != excluded.verified)",
            (self._now(), by, int(verified), reason, person_id),
        )
        return changed.rowcount == 1

    def unmark_robot(self, person_id: int, *, by: MarkSource) -> bool:
        """规划器只可撤销未验证标记。"""
        self._require_open()
        with write_transaction(self._db_path, operation="people.unmark_robot") as conn:
            return self.change_robot(conn, person_id, robot=False, by=by, verified=False, reason="")

    def meet_robot_account(self, conn: sqlite3.Connection, platform: str, account_id: str) -> int:
        """手动登记账号和标记属于同一事务。"""
        return self._meet_id(conn, platform, account_id)

    def robot_is_verified(self, conn: sqlite3.Connection, person_id: int) -> bool:
        """在标记事务里核对维护者是否已验证该机器人。"""
        return (
            conn.execute(
                "SELECT 1 FROM robot_marks WHERE person_id = ? AND verified = 1", (person_id,)
            ).fetchone()
            is not None
        )

    def browse_people(self, *, limit: int = 500) -> list[tuple[Person, list[tuple[str, str]]]]:
        """查询人物与账号，主人优先，然后按首次记录倒序。"""
        conn = self._require_open()
        rows = conn.execute(
            "SELECT id FROM people ORDER BY kind='user' DESC, first_seen DESC, id DESC LIMIT ?",
            (limit,),
        )
        return [(self._load(conn, row[0]), self.accounts_of(row[0])) for row in rows]

    def has_profile_or_history(self, person_id: int) -> bool:
        """是否有发布到该人物的历史资料。"""
        return (
            self._require_open()
            .execute(
                "SELECT 1 FROM people_history WHERE (person_id = ? OR other_person_id = ?) "
                "AND pending_reason IS NULL AND NOT bundle_disabled LIMIT 1",
                (person_id, person_id),
            )
            .fetchone()
            is not None
        )

    def overview(
        self,
        *,
        limit: int | None = 500,
        extra_ids: Iterable[int] = (),
        affinity: AffinityBook | None = None,
        refresh_visible: RefreshVisible | None = None,
    ) -> list[PersonOverview]:
        """一个只读快照内批量读取概览；查询条数与人数无关（3.131）。

        Args:
            limit: 常规联系人上限；为 None 时返回全部联系人。
            extra_ids: 特别关心等必须出现、但可能不在前 ``limit`` 名里的人物编号。
            affinity: 好感账；为 None 时不读好感，概览保持「好感记录未启用」。
            refresh_visible: 自动画像生成来源当前仍可用时返回真。

        Returns:
            按人物列表顺序排列的概览行。
        """
        self._require_open()
        extras = tuple(dict.fromkeys(int(person_id) for person_id in extra_ids))
        now = self._clock.now().timestamp()
        with closing(open_connection(self._db_path, read_only=True)) as conn:
            conn.execute("BEGIN")
            people = self._overview_people(conn, limit, extras)
            if not people:
                return []
            root_of, members_by_root = self._overview_link_groups(conn)
            person_ids = [person.id for person, _ in people]
            member_ids = set(person_ids)
            for person_id in person_ids:
                root = root_of.get(person_id, person_id)
                member_ids.update(members_by_root.get(root, ()))
            accounts = self._overview_accounts(conn, sorted(member_ids))
            with_history = self._overview_history(conn, person_ids)
            summaries = self._overview_summaries(
                conn,
                person_ids,
                root_of,
                members_by_root,
                now,
                refresh_visible or self.profile_refresh_visible,
            )
            affinities, recorded = self._overview_affinity(conn, people, affinity)
            result: list[PersonOverview] = []
            for person, robot in people:
                root = root_of.get(person.id, person.id)
                linked: set[tuple[str, str]] = set()
                for member in members_by_root.get(root, (person.id,)):
                    linked.update(accounts.get(member, ()))
                result.append(
                    PersonOverview(
                        person=person,
                        accounts=accounts.get(person.id, ()),
                        linked_accounts=tuple(sorted(linked)),
                        profile_summary=summaries.get(person.id, ""),
                        has_history=person.id in with_history,
                        affinity=affinities.get(person.id),
                        affinity_recorded=person.id in recorded,
                        robot=robot,
                    )
                )
            return result

    @staticmethod
    def _overview_people(
        conn: sqlite3.Connection, limit: int | None, extra_ids: Sequence[int]
    ) -> list[tuple[Person, RobotMark | None]]:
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

    @staticmethod
    def _overview_link_groups(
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

    @staticmethod
    def _overview_accounts(
        conn: sqlite3.Connection, person_ids: Sequence[int]
    ) -> dict[int, tuple[tuple[str, str], ...]]:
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

    @staticmethod
    def _overview_history(conn: sqlite3.Connection, person_ids: Sequence[int]) -> set[int]:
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

    def _overview_summaries(
        self,
        conn: sqlite3.Connection,
        person_ids: Sequence[int],
        root_of: Mapping[int, int],
        members_by_root: Mapping[int, tuple[int, ...]],
        now: float,
        refresh_visible: RefreshVisible | None,
    ) -> dict[int, str]:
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

    @staticmethod
    def _overview_affinity(
        conn: sqlite3.Connection,
        people: Sequence[tuple[Person, RobotMark | None]],
        affinity: AffinityBook | None,
    ) -> tuple[dict[int, float], set[int]]:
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

    def visible_profile_sections(
        self, person_id: int, *, refresh_visible: RefreshVisible | None = None
    ) -> list[str]:
        """按长期记忆人物维护的同一读模型取生效摘要，绝不回传原件或证据。"""
        with closing(open_connection(self._db_path, read_only=True)) as conn:
            return history.visible_profile_sections(
                conn, person_id, self._clock.now(), refresh_visible or self.profile_refresh_visible
            )

    def recall_profile_summaries(
        self, person_ids: Sequence[int] | None = None
    ) -> list[tuple[int, str, str]]:
        """读取生效的人物画像摘要，供长期记忆建立派生索引。"""
        if person_ids is not None and not person_ids:
            return []
        with closing(open_connection(self._db_path, read_only=True)) as conn:
            condition = ""
            if person_ids is not None:
                condition = f" AND id IN ({','.join('?' for _ in person_ids)})"
            people = conn.execute(
                f"SELECT id, name FROM people WHERE kind='contact'{condition} ORDER BY id",
                () if person_ids is None else person_ids,
            ).fetchall()
            sections = history.visible_profile_sections_many(
                conn, [row["id"] for row in people], self._clock.now(), self.profile_refresh_visible
            )
        return [
            (row["id"], row["name"], summary)
            for row in people
            if (summary := "；".join(sections[row["id"]]))
        ]

    def platform_profiles(
        self,
        person_id: int,
        *,
        use_local_aliases: bool = True,
        use_local_content: bool = True,
        refresh_visible: RefreshVisible | None = None,
    ) -> tuple[history.PersonPlatformProfile, ...]:
        """在同一只读快照中解析关联组和已授权的最新画像。"""
        self._require_open()
        with closing(open_connection(self._db_path, read_only=True)) as conn:
            conn.execute("BEGIN")
            return history.platform_profiles(
                conn,
                self.linked_person_ids(person_id, connection=conn),
                self._clock.now().timestamp(),
                use_local_aliases=use_local_aliases,
                use_local_content=use_local_content,
                refresh_visible=refresh_visible or self.profile_refresh_visible,
            )

    def recall_group(
        self,
        person_id: int,
        *,
        limit: int,
        current_platform: str | None = None,
        use_local_aliases: bool = True,
        use_local_content: bool = True,
        refresh_visible: RefreshVisible | None = None,
        include_linked: bool = True,
    ) -> history.PersonRecallGroup:
        """在同一只读快照中读取关联组资料。"""
        self._require_open()
        with closing(open_connection(self._db_path, read_only=True)) as conn:
            conn.execute("BEGIN")
            person_ids = (
                self.linked_person_ids(person_id, connection=conn)
                if include_linked else (person_id,)
            )
            refresh_visible = refresh_visible or self.profile_refresh_visible
            if len(person_ids) > 1 or (
                refresh_visible is not None
                and history.profile_refresh.active_profile(conn, person_id, visible=refresh_visible)
                is not None
            ):
                return history.recall_group(
                    conn,
                    person_id,
                    person_ids,
                    limit,
                    self._clock.now().timestamp(),
                    current_platform=current_platform,
                    use_local_aliases=use_local_aliases,
                    use_local_content=use_local_content,
                    refresh_visible=refresh_visible,
                )
            return history.PersonRecallGroup(
                person_ids,
                {},
                (),
                tuple(
                    self.history_for(
                        person_id,
                        limit=limit,
                        use_local_aliases=use_local_aliases,
                        use_local_content=use_local_content,
                        connection=conn,
                    )
                ),
            )

    def recall_group_for_account(
        self,
        platform: str,
        account_id: str,
        *,
        use_local_aliases: bool = True,
        use_local_content: bool = True,
        include_linked: bool = True,
    ) -> tuple[Person, history.PersonRecallGroup] | None:
        """在同一只读快照中核对联系人账号并读取其当前授权画像组。"""
        self._require_open()
        with closing(open_connection(self._db_path, read_only=True)) as conn:
            conn.execute("BEGIN")
            person = self.find(platform, account_id, connection=conn)
            if person is None or person.is_user:
                return None
            person_ids = (
                self.linked_person_ids(person.id, connection=conn)
                if include_linked else (person.id,)
            )
            return person, history.recall_group(
                conn,
                person.id,
                person_ids,
                1,
                self._clock.now().timestamp(),
                current_platform=platform,
                use_local_aliases=use_local_aliases,
                use_local_content=use_local_content,
                refresh_visible=self.profile_refresh_visible,
            )
