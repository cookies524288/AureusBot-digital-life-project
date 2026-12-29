"""D301 纠错后以有效事实生成画像，按人工覆盖分层发布。"""

import asyncio
import json
from collections.abc import Awaitable, Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from sqlite3 import Connection, Row
from typing import Literal

from aureus.common import Clock
from aureus.common.profile_retention import EXPIRE_PROFILE_BODY
from aureus.common.sqlite import open_connection
from aureus.heartbeat.profile_evidence import (
    DEBOUNCE,
    ProfileFacts,
    fingerprint,
    profile_prompt,
    references,
)
from aureus.memory import MemoryIndex, SummaryScope
from aureus.memory.summary_store import mark_profile_fact
from aureus.organs import CallPurpose, ModelPreference, OrganCallError, OrganRequest, OrganResponse
from aureus.people import profile_refresh as profiles
from aureus.safety import CallRejectedError

TASK = "aureus-profile-refresh"
_MAX_SUMMARY = 1200
_BACKFILL_PAGE_SIZE = 128
_RENEWAL_PAGE_SIZE = 8


@dataclass(frozen=True)
class _Material:
    person_id: int
    marks: tuple[tuple[str, str, str], ...]
    facts: ProfileFacts
    renewal_event: int | None = None
    unchanged: bool = False


def _marks(conn: Connection, person_id: int) -> tuple[tuple[str, str, str], ...]:
    return tuple(
        (row["operation_id"], row["marked_at"], row["reason"])
        for row in conn.execute(
            """SELECT operation_id,marked_at,reason FROM memory_stale_marks
               WHERE target_kind='profile' AND target_key=? AND resolved_at IS NULL
               ORDER BY operation_id""",
            (str(person_id),),
        )
    )


def _latest(conn: Connection, person_id: int) -> Row | None:
    return conn.execute(
        """SELECT v.* FROM people_profile_refresh_events e
           JOIN people_profile_refresh_versions v ON v.id=e.version_id
           WHERE e.person_id=? AND e.action IN ('publish','draft') ORDER BY e.id DESC LIMIT 1""",
        (person_id,),
    ).fetchone()


def _unchanged(person_id: int, facts: ProfileFacts, previous: Row | None) -> bool:
    return previous is not None and fingerprint(person_id, references(facts)) == fingerprint(
        person_id, json.loads(previous["facts"])
    )


def _last_generated_fact(conn: Connection, person_id: int) -> int:
    # A rollback or ignored draft is a decision to keep, even if there is no live profile.
    row = conn.execute(
        """SELECT json_extract(v.facts, '$[0][0]') FROM people_profile_refresh_events e
           JOIN people_profile_refresh_versions v ON v.id=e.version_id
           WHERE e.person_id=? AND e.action IN ('publish','draft') ORDER BY e.id DESC LIMIT 1""",
        (person_id,),
    ).fetchone()
    return row[0] if row and row[0] is not None else 0


class ProfileRefresh:
    """在提交事务内重查标脏代次、当前授权事实与人工覆盖。"""

    def __init__(self, memory: MemoryIndex, clock: Clock, *, debounce: bool = False) -> None:
        self.memory = memory
        self.clock = clock
        self.path = memory.database_path
        self._backfill_before: int | None = None
        self._renew_before: int | None = None
        self._retry_mark = False
        self._last_attempt = 0
        self._debounce = debounce

    def _waiting(self, previous: Row | None) -> bool:
        return (
            self._debounce
            and previous is not None
            and self.clock.now() < datetime.fromisoformat(previous["recorded_at"]) + DEBOUNCE
        )

    def _missing_fact(self, conn: Connection, person_id: int, ids: tuple[int, ...]) -> int | None:
        covered = _last_generated_fact(conn, person_id)
        if ids[0] <= covered or _marks(conn, person_id):
            return None
        facts = self.memory.profile_refresh_facts(conn, person_id, lambda _: True, ids)
        return facts[0][0] if facts and facts[0][0] > covered else None

    def _backfill(self) -> tuple[int, tuple[int, int] | None]:
        """Inspect one bounded page and schedule at most one previously missed person."""
        with closing(open_connection(self.path, read_only=True)) as conn:
            conn.execute("BEGIN")
            if not profiles.available(conn):
                return 0, None
            before, candidates = self.memory.profile_backfill_page(
                conn, self._backfill_before, _BACKFILL_PAGE_SIZE
            )
            for person_id, ids in candidates.items():
                fact = self._missing_fact(conn, person_id, tuple(ids))
                if fact is not None:
                    return ids[0], (person_id, fact)
        return before, None

    def _schedule(self, conn: Connection, person_id: int, fact: int) -> bool:
        if self._missing_fact(conn, person_id, (fact,)) is None:
            return False
        mark_profile_fact(conn, person_id, self.clock.now())
        return True

    def _material(self) -> _Material | None:
        with closing(open_connection(self.path, read_only=True)) as conn:
            conn.execute("BEGIN")
            if not profiles.available(conn):
                return None
            if self._retry_mark and (renewal := self._renewal(conn)) is not None:
                return renewal
            people = conn.execute(
                """SELECT people.id FROM memory_stale_marks marks JOIN people
                   ON people.id=CAST(marks.target_key AS INTEGER)
                   WHERE marks.target_kind='profile' AND marks.resolved_at IS NULL
                   GROUP BY people.id ORDER BY people.id <= ?,people.id""",
                (self._last_attempt,),
            )
            for row in people:
                person_id = row["id"]
                previous = _latest(conn, person_id)
                if self._waiting(previous):
                    continue
                facts = self.memory.profile_refresh_facts(conn, person_id, lambda _scope: True)
                if facts:
                    return _Material(
                        person_id,
                        _marks(conn, person_id),
                        facts,
                        unchanged=_unchanged(person_id, facts, previous),
                    )
            return None if self._retry_mark else self._renewal(conn)

    def _needs_renewal(
        self, conn: Connection, person_id: int, event: int, *, include_withdrawal: bool = True
    ) -> bool:
        latest = conn.execute(
            """SELECT id,version_id,action FROM people_profile_refresh_events
               WHERE person_id=? ORDER BY id DESC LIMIT 1""",
            (person_id,),
        ).fetchone()
        if (
            latest is None
            or latest["id"] != event
            or latest["action"] not in ("publish", "draft", "adopt")
        ):
            return False
        version = profiles.version(conn, person_id, latest["version_id"])
        if version is None:
            return False
        stored = dict(json.loads(version["facts"]))
        if include_withdrawal and self.memory.profile_source_withdrawn(
            conn, tuple(stored), person_id
        ):
            return True
        # A text edit changes the selected version even if no higher fact ID appears.
        # Linking an account can add a fact with a lower ID than the latest published one.
        facts = self.memory.profile_refresh_facts(conn, person_id, lambda _: True)
        return any(sha256(text.encode()).hexdigest() != stored.get(key) for key, text in facts)

    def _renewal(self, conn: Connection) -> _Material | None:
        """Rotate through a bounded page. Original withdrawals need not add any new fact."""
        rows = conn.execute(
            """SELECT id,person_id FROM people_profile_refresh_events
               WHERE id < ? ORDER BY id DESC LIMIT ?""",
            (self._renew_before or 2**63 - 1, _RENEWAL_PAGE_SIZE),
        ).fetchall()
        for row in rows:
            person_id, event = row["person_id"], row["id"]
            if (
                _marks(conn, person_id)
                or self._waiting(_latest(conn, person_id))
                or not self._needs_renewal(conn, person_id, event)
            ):
                continue
            facts = self.memory.profile_refresh_facts(conn, person_id, lambda _: True)
            if facts:
                self._renew_before = event
                return _Material(person_id, (), facts, event)
        self._renew_before = rows[-1]["id"] if len(rows) == _RENEWAL_PAGE_SIZE else None
        return None

    def _publish(self, conn: Connection, material: _Material, summary: str | None) -> bool:
        person_id = material.person_id
        now = self.clock.now()
        if (
            _marks(conn, person_id) != material.marks
            or (
                material.renewal_event is not None
                and not self._needs_renewal(conn, person_id, material.renewal_event)
            )
            or self.memory.profile_refresh_facts(conn, person_id, lambda _scope: True)
            != material.facts
        ):
            return False
        if summary is None and not _unchanged(person_id, material.facts, _latest(conn, person_id)):
            return False
        conn.execute(
            """UPDATE memory_stale_marks SET resolved_at=?
               WHERE target_kind='profile' AND target_key=? AND resolved_at IS NULL""",
            (now.isoformat(), str(person_id)),
        )
        if summary is None:
            return True
        manual = profiles.manual_version(conn, person_id, now)
        row = conn.execute(
            """INSERT INTO people_profile_refresh_versions
               (person_id,summary,facts,operation_ids,manual_version,recorded_at)
               VALUES (?,?,?,?,?,?) RETURNING id""",
            (
                person_id,
                summary,
                json.dumps(references(material.facts)),
                json.dumps([key for key, _, _ in material.marks]),
                manual,
                now.isoformat(),
            ),
        ).fetchone()
        conn.execute(
            EXPIRE_PROFILE_BODY + " WHERE person_id=? AND summary<>'' AND id NOT IN "
            "(SELECT id FROM people_profile_refresh_versions WHERE person_id=? "
            "ORDER BY id DESC LIMIT 3)",
            (person_id, person_id),
        )
        live, _ = profiles.state(conn, person_id)
        profiles.event(
            conn,
            person_id,
            row["id"],
            profiles.active_id(live),
            "draft" if manual else "publish",
            now,
        )
        return True

    async def prepare(self, allowed: Callable[[], bool]) -> _Material | None:
        """An empty scan or a debounced profile cannot claim the idle thought slot."""
        if not allowed():
            return None
        if self._backfill_before != 0:
            before, candidate = await asyncio.to_thread(self._backfill)
            if candidate is not None:
                await self.memory.write_profile_refresh(
                    lambda conn: self._schedule(conn, *candidate)
                )
            self._backfill_before = before
        return await asyncio.to_thread(self._material)

    async def run(
        self,
        call: Callable[[OrganRequest], Awaitable[OrganResponse]],
        preference: ModelPreference,
        allowed: Callable[[], bool],
        *,
        prepared: _Material | None = None,
    ) -> bool:
        """处理一个人物。失败时保留持久化标脏。"""
        material = prepared or await self.prepare(allowed)
        if material is None or not allowed():
            return False
        # A repeatedly rejected response must not starve another person's queued work.
        self._last_attempt = material.person_id
        self._retry_mark = bool(material.marks)
        if material.unchanged:
            return await self.memory.write_profile_refresh(
                lambda conn: allowed() and self._publish(conn, material, None)
            )
        prompt = profile_prompt(material.facts, _MAX_SUMMARY)
        try:
            response = await call(
                OrganRequest(
                    "summarizer",
                    prompt,
                    purpose=CallPurpose.OPTIONAL,
                    model_preference=preference,
                    context={"task": "profile_refresh"},
                )
            )
            summary = json.loads(response.suggestion)["summary"]
        except (OrganCallError, CallRejectedError, ValueError, TypeError, KeyError):
            return False
        if (
            response.tool_calls
            or not isinstance(summary, str)
            or not 0 < len(summary.strip()) <= _MAX_SUMMARY
        ):
            return False
        if not allowed():
            return False
        published = await self.memory.write_profile_refresh(
            lambda conn: allowed() and self._publish(conn, material, summary.strip())
        )
        if published:
            self._retry_mark = False
        return published

    def _visible(
        self,
        conn: Connection,
        row: Row | None,
        allows: Callable[[SummaryScope], bool],
        *,
        historical: bool = False,
    ) -> bool:
        if row is None or not row["summary"].strip():
            return False
        stored = json.loads(row["facts"])
        facts = self.memory.profile_refresh_facts(
            conn,
            row["person_id"],
            allows,
            tuple(identifier for identifier, _ in stored),
            historical=historical,
        )
        return references(facts) == stored

    def visible(
        self,
        conn: Connection,
        row: Row,
        allows: Callable[[SummaryScope], bool] = lambda _: True,
    ) -> bool:
        """消费自动画像前，复核人工正文版本、原始来源权限与证据。"""
        person_id = row["person_id"]
        if row["manual_version"] != profiles.manual_version(conn, person_id, self.clock.now()):
            return False
        if self._visible(conn, row, allows):
            return True
        # Only an explicit maintainer rollback can deliberately reinstate historical facts.
        live, _ = profiles.state(conn, person_id)
        return (
            live is not None
            and live["action"] == "rollback"
            and live["previous_id"] == row["id"]
            and not _marks(conn, person_id)
            and self._visible(conn, row, allows, historical=True)
        )

    def details(
        self, person_id: int, allows: Callable[[SummaryScope], bool]
    ) -> dict[str, object] | None:
        """仅返回当前维护者可见的自动画像与待确认草稿。"""
        with closing(open_connection(self.path, read_only=True)) as conn:
            conn.execute("BEGIN")
            if not profiles.available(conn):
                return None
            live, draft = profiles.state(conn, person_id)
            current = profiles.version(conn, person_id, profiles.active_id(live))
            suggestion = profiles.version(conn, person_id, draft["version_id"]) if draft else None
            result: dict[str, object] = {}
            if current is not None and self.visible(conn, current, allows):
                result["current"] = {
                    "id": current["id"],
                    "summary": current["summary"],
                    "recorded_at": current["recorded_at"],
                    "can_rollback": bool(live)
                    and (
                        live["previous_id"] is None
                        or profiles.version(conn, person_id, live["previous_id"]) is not None
                    ),
                }
            elif (
                current is not None
                and (
                    _marks(conn, person_id)
                    or (
                        live is not None
                        and self._needs_renewal(
                            conn, person_id, live["id"], include_withdrawal=False
                        )
                    )
                )
                and self.memory.profile_refresh_facts(conn, person_id, allows)
            ):
                result["pending"] = True
            if (
                suggestion is not None
                and not _marks(conn, person_id)
                and self._visible(conn, suggestion, allows)
            ):
                result["draft"] = {
                    "id": suggestion["id"],
                    "summary": suggestion["summary"],
                    "recorded_at": suggestion["recorded_at"],
                }
            return result or None

    async def review(
        self,
        person_id: int,
        version_id: int,
        action: Literal["adopt", "ignore", "rollback"],
        allows: Callable[[SummaryScope], bool],
        active: Callable[[], bool],
    ) -> bool:
        """在同一事务内重查维护授权、版本和当前来源，再追加审核记录。"""

        def write(conn: Connection) -> bool:
            now = self.clock.now()
            if not profiles.available(conn) or not active():
                return False
            live, draft = profiles.state(conn, person_id)
            current = profiles.active_id(live)
            row = profiles.version(conn, person_id, version_id)
            if row is None or not self._visible(conn, row, allows, historical=action == "rollback"):
                return False
            manual = profiles.manual_version(conn, person_id, now)
            if action == "rollback":
                if live is None or current != version_id or row["manual_version"] != manual:
                    return False
                previous = live["previous_id"] if live["action"] != "rollback" else None
                older = profiles.version(conn, person_id, previous)
                if previous is not None and older is None:
                    return False
                if older is not None and (
                    older["manual_version"] != manual
                    or not self._visible(conn, older, allows, historical=True)
                ):
                    return False
            else:
                if draft is None or draft["version_id"] != version_id or _marks(conn, person_id):
                    return False
                if action == "adopt" and row["manual_version"] != manual:
                    return False
                previous = current
            if not active():
                return False
            profiles.event(conn, person_id, version_id, previous, action, now)
            return True

        return await self.memory.write_profile_refresh(write, review=True)
