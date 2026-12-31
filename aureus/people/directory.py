"""人际 people：人物档案，按账号建（路线图 1.8，05 号文档第 3 节、第 8 节）。

只认平台账号 ID，不认昵称：没见过的账号就是新的人，维护员确认的跨平台关联不替换账号归属。
显示名只用来称呼，不参与认人；没有显示名时用「平台 + 账号」作临时称呼（D130）。
用户的账号来自 identity.toml，由 ensure_user 登记。表 people 和 accounts 只属于这个子系统，
放在 aureus.db 里。
"""

import sqlite3
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from aureus.common import Clock
from aureus.common.sqlite import open_connection, read_only_connection, write_transaction
from aureus.people import (
    bundle_profiles,
    history,
    history_keys,
    overview_queries,
    profile_aliases,
)
from aureus.people.account_ownership import AccountOwnership
from aureus.people.affinity import AffinityBook
from aureus.people.history import (
    HistoricalEntry,
    HistoricalKind,
    HistoricalPublication,
    HistoricalRecord,
    PeopleError,
)
from aureus.people.person import Person, PersonKind, PersonOverview
from aureus.people.profile_recall import ProfileRecall
from aureus.people.profile_refresh import RefreshVisible
from aureus.people.profiles import Profiles
from aureus.people.robot_marks import RobotMarks

_LINK_PLATFORM_MAX_CHARS = 64
_LINK_ACCOUNT_MAX_CHARS = 200


def _temporary_name(platform: str, account_id: str) -> str:
    """没有显示名时的临时称呼：平台名加账号，如「QQ 12345」；平台未知时只用账号（D130）。"""
    label = platform.strip()
    return f"{label.upper()} {account_id}" if label else account_id


@dataclass(frozen=True)
class PersonAccountLink:
    """当前仍然有效的直接人物关联。"""

    target_person_id: int
    platform: str
    account_id: str
    owner_person_id: int
    owner_name: str


class PeopleDirectory(AccountOwnership):
    """人物档案：按（平台，账号 ID）找人，没见过的账号自动建档。"""

    def __init__(self, db_path: Path, clock: Clock) -> None:
        super().__init__(db_path, clock)
        self.profile_refresh_visible: RefreshVisible | None = None
        self.profiles = Profiles(self)
        self.robots = RobotMarks(self)
        self.profile_recall = ProfileRecall(self)

    def open(self) -> None:
        """打开数据库连接并建表。已经打开时什么也不做。"""
        if self._conn is not None:
            return
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with write_transaction(self._db_path, operation="people.open") as conn:
            self._init_schema(conn)
        self._conn = open_connection(self._db_path, read_only=True, shared_reader=True)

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
        AccountOwnership._init_owner_grants(conn)
        history.init_schema(conn)
        history.open_flow(conn)
        profile_aliases.init_schema(conn)

    def imported_memory_person_id(self, instance: str, memory_key: str) -> int | None:
        """按迁入实例及记忆人物键反查已映射的本机人物。"""
        prefix = f"maibot:{instance}:"
        if not memory_key.startswith(prefix):
            return None
        with read_only_connection(self._db_path, opener=open_connection) as conn:
            return history_keys.person_id(conn, instance, memory_key.removeprefix(prefix))

    def memory_person_keys(self, person_id: int) -> tuple[str, ...]:
        """返回本机人物键及已归属该人物的迁入来源键，供按说话人检索。"""
        with read_only_connection(self._db_path, opener=open_connection) as conn:
            conn.execute("BEGIN")
            group = self.linked_person_ids(person_id, connection=conn) or (person_id,)
            return history_keys.memory_keys(conn, group)

    def window_memory_person_keys(self, person_ids: Sequence[int]) -> tuple[str, ...]:
        """群聊窗口只取在场人物本人名下的本机键和迁入键。"""
        with read_only_connection(self._db_path, opener=open_connection) as conn:
            return history_keys.memory_keys(conn, person_ids)

    def mapped_memory_subjects(self, person_id: int) -> tuple[tuple[str, str], ...]:
        """按当前账号及 D192 关联组读取明确归属的迁入实例与主体键。"""
        with read_only_connection(self._db_path, opener=open_connection) as conn:
            conn.execute("BEGIN")
            group = self.linked_person_ids(person_id, connection=conn)
            return history_keys.mapped_subjects(conn, group)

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
        """返回详情中可见的双向直接关联，不展示维护员账号上的失效关联。"""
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
            raise PeopleError("维护员账号只能通过验证码绑定。")
        return owner

    def link_person_account(
        self,
        target_person_id: int,
        platform: str,
        account_id: str,
        *,
        check_access: Callable[[], None] | None = None,
    ) -> bool:
        """为维护员建立一条关联，不转移账号或历史资料。"""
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

    def account_bindings(
        self, platform: str, account_ids: Sequence[str]
    ) -> dict[str, tuple[int, bool]]:
        """Resolve one incoming batch without loading profiles or issuing per-row queries."""
        if not account_ids:
            return {}
        placeholders = ",".join("?" for _ in account_ids)
        with read_only_connection(self._db_path, opener=open_connection) as conn:
            rows = conn.execute(
                "SELECT account_id, person_id, people.kind FROM accounts "
                "JOIN people ON people.id = accounts.person_id "
                f"WHERE platform = ? AND account_id IN ({placeholders})",
                (platform, *account_ids),
            )
            return {
                account: (identifier, kind == PersonKind.USER) for account, identifier, kind in rows
            }

    def contact_ids_for_accounts(self, platform: str, account_ids: Sequence[str]) -> dict[str, int]:
        """按真实平台账号复核当前联系人归属，不读取画像或展开关联。"""
        if not account_ids:
            return {}
        placeholders = ",".join("?" for _ in account_ids)
        with read_only_connection(self._db_path, opener=open_connection) as conn:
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

    def meet_robot_account(self, conn: sqlite3.Connection, platform: str, account_id: str) -> int:
        """手动登记账号和标记属于同一事务。"""
        return self._meet_id(conn, platform, account_id)

    def browse_people(self, *, limit: int = 500) -> list[tuple[Person, list[tuple[str, str]]]]:
        """查询人物与账号，维护员优先，然后按首次记录倒序。"""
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
        with read_only_connection(self._db_path, opener=open_connection) as conn:
            conn.execute("BEGIN")
            return overview_queries.read_overview(
                conn,
                limit=limit,
                extra_ids=extras,
                affinity=affinity,
                now=now,
                refresh_visible=refresh_visible or self.profile_refresh_visible,
            )
