"""Account ownership, independent owner grants and verified transfers (D455)."""

import sqlite3
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from aureus.common import Clock
from aureus.common.owner_grants_schema import OWNER_GRANTS_SCHEMA, VERIFIED_OWNER_LINKS
from aureus.common.sqlite import write_transaction
from aureus.common.web_identity import INTERNAL_ACCOUNTS
from aureus.people.history import PeopleError
from aureus.people.person import Person, PersonKind

_TIMESTAMP_PRECISION = "microseconds"


class AccountOwnership:
    """Shared account operations on the directory's connection and caller-owned transactions."""

    def __init__(self, db_path: Path, clock: Clock) -> None:
        self._db_path = db_path
        self._clock = clock
        self._conn: sqlite3.Connection | None = None

    @staticmethod
    def _init_owner_grants(conn: sqlite3.Connection) -> None:
        if not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='owner_grants'"
        ).fetchone():
            conn.execute(OWNER_GRANTS_SCHEMA)
            if conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='timeline'"
            ).fetchone():
                conn.execute(VERIFIED_OWNER_LINKS)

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

    def find(
        self, platform: str, account_id: str, *, connection: sqlite3.Connection | None = None
    ) -> Person | None:
        """Find a registered person by account, or None for an unseen account."""
        conn = self._require_open() if connection is None else connection
        row = conn.execute(
            "SELECT person_id FROM accounts WHERE platform = ? AND account_id = ?",
            (platform, account_id),
        ).fetchone()
        return None if row is None else self._load(conn, int(row["person_id"]))

    def accounts_of(
        self, person_id: int, *, connection: sqlite3.Connection | None = None
    ) -> list[tuple[str, str]]:
        """Read the person's platform accounts in the caller's snapshot when supplied."""
        conn = self._require_open() if connection is None else connection
        rows = conn.execute(
            "SELECT platform, account_id FROM accounts WHERE person_id = ? "
            "ORDER BY platform, account_id",
            (person_id,),
        ).fetchall()
        return [(str(row["platform"]), str(row["account_id"])) for row in rows]

    def user_accounts(self) -> list[tuple[str, str]]:
        """Include accounts verified after startup."""
        conn = self._require_open()
        row = conn.execute("SELECT id FROM people WHERE kind = 'user'").fetchone()
        return [] if row is None else self.accounts_of(int(row["id"]))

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

    def ensure_user(
        self,
        name: str,
        accounts: Sequence[tuple[str, str]],
        *,
        internal: Sequence[tuple[str, str]] = (),
    ) -> Person:
        """Reconcile the complete profile and retain independent grants."""
        self._require_open()
        with write_transaction(self._db_path, operation="people.ensure_user") as conn:
            return self.sync_user(conn, name, accounts, internal=internal)

    def owner_grants(self) -> list[dict[str, str]]:
        """Return effective sources and explicitly untrusted legacy rows for review."""
        return [
            {"platform": row[0], "id": row[1], "source": row[2]}
            for row in self._require_open().execute(
                "SELECT platform, account_id, source FROM owner_grants ORDER BY 1, 2, 3"
            )
        ]

    def sync_user(
        self,
        conn: sqlite3.Connection,
        name: str,
        accounts: Sequence[tuple[str, str]],
        *,
        internal: Sequence[tuple[str, str]] = (),
        revoke: Sequence[tuple[str, str]] = (),
    ) -> Person:
        """Change ownership and grants in the same transaction as identity versions."""
        row = conn.execute("SELECT id FROM people WHERE kind = 'user'").fetchone()
        if row is None:
            user_id = self._new_person(conn, PersonKind.USER, name)
        else:
            user_id = int(row["id"])
            conn.execute("UPDATE people SET name = ? WHERE id = ?", (name, user_id))

        current = set(self.accounts_of(user_id, connection=conn))
        grants: dict[tuple[str, str], set[str]] = {}
        for platform, account, source in conn.execute(
            "SELECT platform, account_id, source FROM owner_grants"
        ):
            grants.setdefault((platform, account), set()).add(source)
        # Only previously untracked accounts are uncertain. A known profile removal
        # must not become a fresh legacy review request on every restart.
        previous = {key: sources.copy() for key, sources in grants.items()}
        for key in current - grants.keys():
            grants[key] = {"legacy"}
        for sources in grants.values():
            sources.discard("profile")
        for key in accounts:
            grants.setdefault(key, set()).add("profile")
        for key in set(internal) | (set(accounts) & set(INTERNAL_ACCOUNTS)):
            grants.setdefault(key, set()).add("internal")
        for key in revoke:
            if key in accounts or "internal" in grants.get(key, set()):
                raise PeopleError("不能撤销本机通道或仍在手动列表中的账号。")
            grants.pop(key, None)

        effective = set()
        for key, sources in grants.items():
            if sources - {"legacy"}:
                sources.discard("legacy")
                effective.add(key)
        for platform, account in sorted(effective - current):
            if self.find(platform, account, connection=conn) is not None:
                raise PeopleError(
                    f"{platform} 平台的账号 {account} 已经登记在别人名下，不能同时是用户的账号。"
                )
            conn.execute("INSERT INTO accounts VALUES (?, ?, ?)", (platform, account, user_id))
        for platform, account in sorted(current - effective):
            # Dormant links left by a verified import cannot follow a future new contact.
            targets = conn.execute(
                "SELECT target_person_id FROM person_account_links "
                "WHERE platform=? AND account_id=?",
                (platform, account),
            ).fetchall()
            for target in targets:
                self._remove_person_link(conn, target[0], platform, account, user_id)
            conn.execute(
                "DELETE FROM accounts WHERE platform=? AND account_id=? AND person_id=?",
                (platform, account, user_id),
            )
        for key in previous.keys() | grants.keys():
            old, new = previous.get(key, set()), grants.get(key, set())
            for source in old - new:
                conn.execute(
                    "DELETE FROM owner_grants WHERE platform=? AND account_id=? AND source=?",
                    (*key, source),
                )
            for source in new - old:
                conn.execute("INSERT INTO owner_grants VALUES (?, ?, ?)", (*key, source))
        return self._load(conn, user_id)

    def verifiable_contact(
        self, platform: str, account_id: str, *, connection: sqlite3.Connection | None = None
    ) -> int | None:
        """A legacy account may have received mail before the owner reviews it."""
        conn = connection if connection is not None else self._require_open()
        row = conn.execute(
            "SELECT a.person_id FROM accounts a JOIN owner_grants g USING(platform, account_id) "
            "JOIN people p ON p.id=a.person_id WHERE g.source='legacy' AND a.platform=? "
            "AND a.account_id=? AND p.kind='contact' "
            "AND (SELECT count(*) FROM accounts WHERE person_id=p.id)=1",
            (platform, account_id),
        ).fetchone()
        if row:
            return int(row[0])
        return self.imported_contact(platform, account_id, connection=conn)

    def imported_contact(
        self, platform: str, account_id: str, *, connection: sqlite3.Connection | None = None
    ) -> int | None:
        """Allow an imported contact only with a source key and one unambiguous account."""
        conn = connection if connection is not None else self._require_open()
        row = conn.execute(
            "SELECT a.person_id FROM accounts a JOIN people p ON p.id = a.person_id "
            "WHERE a.platform = ? AND a.account_id = ? AND p.kind = 'contact' "
            "AND EXISTS (SELECT 1 FROM historical_person_keys k WHERE k.person_id = p.id) "
            "AND (SELECT count(*) FROM accounts WHERE person_id = p.id) = 1",
            (platform, account_id),
        ).fetchone()
        return int(row[0]) if row else None

    def verification_sources(
        self, platform: str, account_id: str, *, connection: sqlite3.Connection | None = None
    ) -> tuple[str, ...]:
        """Snapshot grants to reject challenges superseded by revocation."""
        conn = connection if connection is not None else self._require_open()
        return tuple(
            row[0]
            for row in conn.execute(
                "SELECT source FROM owner_grants WHERE platform=? AND account_id=? ORDER BY source",
                (platform, account_id),
            )
        )

    def bind_verified_account(
        self,
        user: Person,
        platform: str,
        account_id: str,
        original_contact: int | None,
        *,
        expected_sources: tuple[str, ...] = (),
    ) -> None:
        """Bind the verified account atomically, preserving original timeline IDs."""
        self._require_open()
        with write_transaction(self._db_path, operation="people.bind_account") as conn:
            if not user.is_user:
                raise PeopleError("绑定目标须为本机用户。")
            if self.verification_sources(platform, account_id, connection=conn) != expected_sources:
                raise PeopleError("验证期间账号授权已变更。")
            if (
                original_contact is not None
                and self.verifiable_contact(platform, account_id, connection=conn)
                != original_contact
            ):
                raise PeopleError("验证期间账号归属已变更。")
            conn.execute(
                "DELETE FROM owner_grants WHERE platform=? AND account_id=? AND source='legacy'",
                (platform, account_id),
            )
            conn.execute(
                "INSERT OR IGNORE INTO owner_grants VALUES (?, ?, 'verified')",
                (platform, account_id),
            )
            if original_contact is None:
                owner = self.find(platform, account_id, connection=conn)
                if owner is None:
                    conn.execute(
                        "INSERT INTO accounts VALUES (?, ?, ?)", (platform, account_id, user.id)
                    )
                elif owner.id != user.id:
                    raise PeopleError("验证期间账号归属已变更。")
                return
            conn.execute(
                "UPDATE accounts SET person_id = ? WHERE platform = ? AND account_id = ?",
                (user.id, platform, account_id),
            )
            if "legacy" in expected_sources:
                # Keep history and imported keys on the original contact.
                return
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
