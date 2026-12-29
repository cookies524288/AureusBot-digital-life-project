"""D295 关系账本：保存真实互动及带证据的线头和关系边。"""

import asyncio
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from sqlite3 import Connection, Row
from typing import Literal, overload

from aureus.common import Clock, PeopleConfig, SqliteStoreBase
from aureus.common.write_queue import DatabaseWriteQueue, WritePriority
from aureus.people.directory import PeopleDirectory

ThreadStatus = Literal["open", "fulfilled", "expired", "dismissed"]
RelationKind = Literal["friendly", "banter", "conflict"]
_REPLY_WINDOW = 10
_MIN_REPLY_SAMPLES = 3
_NEGLECT_STREAK = 3
_SECONDS_PER_DAY = 86400
THREAD_TOPIC_MAX = 160
THREAD_URGENT_IN = timedelta(days=2)


@dataclass(frozen=True)
class TopicThread:
    """待续话题及它的真实来源；scope 始终使用调用方已有的会话键。"""

    id: int
    person_id: int
    topic: str
    evidence_ref: str
    source_scope: str
    status: ThreadStatus
    created_at: datetime
    expires_at: datetime


@dataclass(frozen=True)
class InteractionStats:
    """由真实收发记录及有效判断计算的状态。"""

    unanswered_outbound_streak: int = 0
    recent_reply_rate: float | None = None
    days_since_bidirectional: float | None = None
    temperature: float | None = None
    neglect: float = 0
    positive_judge_streak: int = 0
    reconciliation: bool = False


@dataclass(frozen=True)
class SocialEdge:
    """关于两个已知群友的有证据观察。"""

    person_a_id: int
    person_b_id: int
    relation_kind: RelationKind
    strength: float
    evidence_ref: str
    updated_at: datetime


class SocialLedger(SqliteStoreBase):
    """通过共享写队列维护关系资料；所有跨账号查询复用已确认关联。"""

    def __init__(
        self,
        database: Path,
        clock: Clock,
        config: PeopleConfig,
        people: PeopleDirectory,
        writer: DatabaseWriteQueue,
    ) -> None:
        super().__init__(database, write_queue=writer)
        self._clock, self.config, self._people = clock, config, people
        self.contact_revision = 0
        self.inbox_authors: Callable[[Connection, Sequence[int], str], dict[int, int]] | None = None

    def _now(self) -> datetime:
        return self._clock.now().astimezone(UTC)

    async def _write[Result](
        self,
        name: str,
        action: Callable[[Connection], Result],
        priority: WritePriority,
    ) -> Result:
        return await asyncio.wrap_future(
            self._submit_write(f"people.social.{name}", priority, action)
        )

    @staticmethod
    def _expire(conn: Connection, ids: Sequence[int], now: str) -> None:
        conn.executemany(
            "UPDATE person_threads SET status = 'expired', closed_at = ? "
            "WHERE person_id = ? AND status = 'open' AND expires_at <= ?",
            [(now, member, now) for member in ids],
        )

    @overload
    async def add_thread(
        self,
        person_id: int,
        topic: str,
        evidence_ref: str,
        source_scope: str,
        ttl_days: int | None = None,
        *,
        manual: bool = False,
        current: None = None,
    ) -> int: ...

    @overload
    async def add_thread(
        self,
        person_id: int,
        topic: str,
        evidence_ref: str,
        source_scope: str,
        ttl_days: int | None = None,
        *,
        manual: bool = False,
        current: Callable[[Connection], bool],
    ) -> int | None: ...

    async def add_thread(
        self,
        person_id: int,
        topic: str,
        evidence_ref: str,
        source_scope: str,
        ttl_days: int | None = None,
        *,
        manual: bool = False,
        current: Callable[[Connection], bool] | None = None,
    ) -> int | None:
        """保存线头；同一证据及题目重复提交时沿用已有记录。"""
        topic = topic.strip()
        if not topic or len(topic) > THREAD_TOPIC_MAX or not evidence_ref.strip():
            raise ValueError("话题长度不合法，或缺少真实来源。")
        now = self._now()
        timestamp = now.isoformat()
        days = self.config.thread_default_ttl_days if ttl_days is None else ttl_days
        expires = now + timedelta(days=min(max(days, 1), self.config.thread_max_ttl_days))

        def change(conn: Connection) -> int | None:
            if current is not None and not current(conn):
                return None
            ids = self._people.linked_person_ids(person_id, connection=conn)
            self._expire(conn, ids, timestamp)
            rows = _rows_for(
                conn, "person_threads", ids, "AND status = 'open' ORDER BY expires_at, id"
            )
            valid = self._verified_threads(conn, rows)
            rows = [row for row in rows if row["id"] in valid]
            for row in rows:
                if (row["topic"], row["evidence_ref"], row["source_scope"]) == (
                    topic,
                    evidence_ref,
                    source_scope,
                ):
                    return int(row["id"])
            count = len(rows) - self.config.thread_max_open_per_person + 1
            if count > 0:
                conn.executemany(
                    "UPDATE person_threads SET status = 'dismissed', closed_at = ? WHERE id = ?",
                    [(timestamp, row["id"]) for row in rows[:count]],
                )
            cursor = conn.execute(
                "INSERT INTO person_threads (person_id, topic, evidence_ref, source_scope, "
                "status, created_at, expires_at) VALUES (?, ?, ?, ?, 'open', ?, ?)",
                (person_id, topic, evidence_ref, source_scope, timestamp, expires.isoformat()),
            )
            assert cursor.lastrowid is not None
            return cursor.lastrowid

        result = await self._write(
            "thread_add", change, WritePriority.USER if manual else WritePriority.BACKGROUND
        )
        if result is not None:
            self.contact_revision += 1
        return result

    async def close_thread(
        self,
        person_id: int,
        thread_id: int,
        *,
        fulfilled: bool,
        source_scope: str | None = None,
        current: Callable[[Connection], bool] | None = None,
    ) -> bool:
        """结案或清除该人物的线头；自动结案只允许同一来源会话。"""
        now = self._now().isoformat()
        status = "fulfilled" if fulfilled else "dismissed"

        def change(conn: Connection) -> bool:
            if current is not None and not current(conn):
                return False
            ids = self._people.linked_person_ids(person_id, connection=conn)
            self._expire(conn, ids, now)
            row = conn.execute(
                "SELECT person_id, source_scope FROM person_threads WHERE id = ?", (thread_id,)
            ).fetchone()
            if (
                row is None
                or row[0] not in ids
                or (source_scope is not None and row[1] != source_scope)
            ):
                return False
            return (
                conn.execute(
                    "UPDATE person_threads SET status = ?, closed_at = ? "
                    "WHERE id = ? AND status = 'open'",
                    (status, now, thread_id),
                ).rowcount
                == 1
            )

        priority = WritePriority.USER if source_scope is None else WritePriority.BACKGROUND
        closed = await self._write("thread_close", change, priority)
        if closed:
            self.contact_revision += 1
        return closed

    def thread_schedule(self) -> tuple[bool, datetime | None]:
        """Report current urgency and the next transition without reading topic text."""
        now = self._now()
        threshold = (now + THREAD_URGENT_IN).isoformat()
        with self.read_connection() as conn:
            urgent, future = conn.execute(
                "SELECT MIN(expires_at), MIN(CASE WHEN expires_at > ? THEN expires_at END) "
                "FROM person_threads WHERE status = 'open' AND expires_at > ?",
                (threshold, now.isoformat()),
            ).fetchone()
        return (
            bool(urgent and urgent <= threshold),
            datetime.fromisoformat(future) - THREAD_URGENT_IN if future else None,
        )

    def open_threads(
        self, person_id: int, *, source_scope: str | None = None
    ) -> tuple[TopicThread, ...]:
        """读取未过期线头；指定会话时隐藏其他会话的措辞。"""
        with self.read_connection() as conn:
            ids = self._people.linked_person_ids(person_id, connection=conn)
            values = _rows_for(
                conn, "person_threads", ids, "AND status = 'open' ORDER BY expires_at, id"
            )
            valid = self._verified_threads(conn, values)
        now = self._now()
        return tuple(
            TopicThread(
                row["id"],
                row["person_id"],
                row["topic"],
                row["evidence_ref"],
                row["source_scope"],
                "open",
                datetime.fromisoformat(row["created_at"]),
                expires,
            )
            for row in values
            if row["id"] in valid
            and (source_scope is None or row["source_scope"] == source_scope)
            and (expires := datetime.fromisoformat(row["expires_at"])) > now
        )

    def threads_current(self, conn: Connection, entries: Sequence[TopicThread]) -> bool:
        """Reject an observation based on a topic that changed during the model call."""
        if not entries:
            return True
        rows = conn.execute(
            "SELECT * FROM person_threads WHERE id IN (SELECT value FROM json_each(?)) "
            "AND status = 'open' AND expires_at > ?",
            (json.dumps([item.id for item in entries]), self._now().isoformat()),
        ).fetchall()
        return len(self._verified_threads(conn, rows)) == len(entries)

    def _verified_threads(self, conn: Connection, rows: Sequence[Row]) -> set[int]:
        """Keep the audit row, excluding inbox threads whose original or binding vanished."""
        valid = set()
        pending: dict[str, list[tuple[int, int, int]]] = {}
        for row in rows:
            ref = row["evidence_ref"]
            if not ref.startswith("inbox:"):
                # Timeline originals are append-only and have a different ID space.
                valid.add(row["id"])
            elif ref[6:].isdecimal():
                pending.setdefault(row["source_scope"], []).append(
                    (row["id"], int(ref[6:]), row["person_id"])
                )
        if self.inbox_authors is not None:
            for scope, items in pending.items():
                owners = self.inbox_authors(conn, [key for _, key, _ in items], scope)
                for thread_id, key, pid in items:
                    if owners.get(key) in self._people.linked_person_ids(pid, connection=conn):
                        valid.add(thread_id)
        return valid

    async def expire_threads(self) -> None:
        """由心跳队列结案已经到期的线头。"""
        now = self._now().isoformat()
        await self._write(
            "thread_expire",
            lambda conn: (
                conn.execute(
                    "UPDATE person_threads SET status = 'expired', closed_at = ? "
                    "WHERE status = 'open' AND expires_at <= ?",
                    (now, now),
                ).rowcount
            ),
            WritePriority.BACKGROUND,
        )

    async def note_interaction(
        self,
        person_id: int,
        *,
        outbound: bool,
        at: datetime | None = None,
        inbox_order: int | None = None,
    ) -> None:
        """Use receipt time and inbox high water rather than delayed processing order."""
        now = at.astimezone(UTC) if at is not None else self._now()
        timestamp = now.isoformat()

        def change(conn: Connection) -> bool:
            conn.execute(
                "INSERT OR IGNORE INTO person_interaction_stats(person_id, updated_at) "
                "VALUES (?, ?)",
                (person_id, timestamp),
            )
            ids = self._people.linked_person_ids(person_id, connection=conn)
            rows = _rows_for(conn, "person_interaction_stats", ids)
            own = next(row for row in rows if row["person_id"] == person_id)
            latest = max(
                (row for row in rows if row["last_outbound_at"]),
                key=lambda row: row["last_outbound_at"],
                default=None,
            )
            if outbound:
                samples = _samples(own)
                samples.append((now.timestamp(), False, inbox_order))
                _save_samples(
                    conn,
                    own["person_id"],
                    samples,
                    own["unanswered_outbound_streak"] + 1,
                    timestamp,
                )
                conn.execute(
                    "UPDATE person_interaction_stats SET last_outbound_at = ? WHERE person_id = ?",
                    (timestamp, person_id),
                )
                return False
            conn.execute(
                "UPDATE person_interaction_stats SET last_inbound_at = ?, "
                "updated_at = ? WHERE person_id = ? AND "
                "(last_inbound_at IS NULL OR last_inbound_at < ?)",
                (timestamp, timestamp, person_id, timestamp),
            )
            if latest is None or not (samples := _samples(latest)) or samples[-1][1]:
                return False
            sent, _, water = samples[-1]
            if now.timestamp() < sent:
                return False
            if water is not None and inbox_order is not None:
                if inbox_order <= water:
                    return False
            elif now.timestamp() == sent and at is not None:
                return False
            samples[-1] = (sent, True, water)
            _save_samples(conn, latest["person_id"], samples, 0, timestamp)
            conn.execute(
                "UPDATE person_interaction_stats SET last_bidirectional_at = ? WHERE person_id = ?",
                (timestamp, person_id),
            )
            conn.executemany(
                "UPDATE person_interaction_stats SET unanswered_outbound_streak = 0 "
                "WHERE person_id = ?",
                [(member,) for member in ids],
            )

            # The pre-write rows already include linked accounts and their response history.
            return self._interaction(rows, None).neglect >= self.config.neglect_initiative_block_at

        if await self._write("interaction", change, WritePriority.FOREGROUND):
            self.contact_revision += 1

    async def note_judge(self, person_id: int, *, positive: bool) -> None:
        """只记录有效判断是否连续正向；普通或负向判断清零。"""
        now = self._now().isoformat()

        def change(conn: Connection) -> None:
            ids = self._people.linked_person_ids(person_id, connection=conn)
            previous = _latest_judge(_rows_for(conn, "person_interaction_stats", ids))
            streak = (
                (int(previous["positive_judge_streak"]) if previous else 0) + 1 if positive else 0
            )
            # 同一时刻多个判断用最近写入档案作为全组判断来源。
            conn.executemany(
                "UPDATE person_interaction_stats SET last_judge_at = NULL WHERE person_id = ?",
                [(member,) for member in ids if member != person_id],
            )
            conn.execute(
                "INSERT INTO person_interaction_stats(person_id, positive_judge_streak, "
                "last_judge_at, updated_at) "
                "VALUES (?, ?, ?, ?) ON CONFLICT(person_id) DO UPDATE SET "
                "positive_judge_streak=excluded.positive_judge_streak, "
                "last_judge_at=excluded.last_judge_at, updated_at=excluded.updated_at",
                (person_id, streak, now, now),
            )

        await self._write("judge", change, WritePriority.FOREGROUND)

    def interaction(self, person_id: int, affinity: float | None = None) -> InteractionStats:
        """按观察到的事实计算冷落度、互动温度和和解信号。"""
        with self.read_connection() as conn:
            ids = self._people.linked_person_ids(person_id, connection=conn)
            rows = _rows_for(conn, "person_interaction_stats", ids)
        return self._interaction(rows, affinity)

    def _interaction(self, rows: Sequence[Row], affinity: float | None) -> InteractionStats:
        samples = sorted((sample for row in rows for sample in _samples(row)), key=lambda s: s[0])[
            -_REPLY_WINDOW:
        ]
        answered = sum(sample[1] for sample in samples)
        rate = answered / len(samples) if len(samples) >= _MIN_REPLY_SAMPLES else None
        now = self._now()
        latest_outbound = max(
            (row["last_outbound_at"] for row in rows if row["last_outbound_at"]), default=None
        )
        bidirectional = max(
            (row["last_bidirectional_at"] for row in rows if row["last_bidirectional_at"]),
            default=None,
        )
        days = _age_days(now, bidirectional) if bidirectional else None
        streak = sum(row["unanswered_outbound_streak"] for row in rows)
        neglect = min(1.0, streak / _NEGLECT_STREAK)
        if rate is not None and streak:
            neglect = max(neglect, 1 - rate)
        if latest_outbound:
            neglect = max(
                0.0, neglect - self.config.neglect_daily_decay * _age_days(now, latest_outbound)
            )
        recent = _latest_judge(rows)
        positive = int(recent["positive_judge_streak"]) if recent else 0
        return InteractionStats(
            streak,
            rate,
            days,
            (rate if rate is not None else answered / len(samples)) / (1 + days)
            if days is not None and samples
            else None,
            neglect,
            positive,
            affinity is not None
            and affinity < self.config.reconciliation_affinity_below
            and positive >= self.config.reconciliation_positive_streak,
        )

    async def note_edge(
        self,
        a: int,
        b: int,
        kind: RelationKind,
        strength: float,
        evidence_ref: str,
        *,
        current: Callable[[Connection], bool] | None = None,
    ) -> bool:
        """为两个不同的人保存最新有据关系，统一双向边的存放顺序。"""
        if (
            a == b
            or kind not in ("friendly", "banter", "conflict")
            or not 0 <= strength <= 1
            or not evidence_ref.strip()
        ):
            return False
        a, b = sorted((a, b))
        now = self._now().isoformat()

        def change(conn: Connection) -> bool:
            if current is not None and not current(conn):
                return False
            if b in self._people.linked_person_ids(a, connection=conn):
                return False
            conn.execute(
                "INSERT INTO person_social_edges VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(person_a_id, person_b_id) DO UPDATE SET "
                "relation_kind=excluded.relation_kind, "
                "strength=excluded.strength, evidence_ref=excluded.evidence_ref, "
                "updated_at=excluded.updated_at",
                (a, b, kind, strength, evidence_ref, now),
            )
            return True

        return await self._write("edge", change, WritePriority.BACKGROUND)

    def tone_edge(self, person_id: int, participants: set[int], scope: str) -> SocialEdge | None:
        """Return one fresh observation supported by two authors in the current group."""
        if not self.inbox_authors or not participants.difference({person_id}):
            return None
        cutoff = self._now() - timedelta(days=self.config.thread_default_ttl_days)
        for edge in self.edges(person_id):
            pair = {edge.person_a_id, edge.person_b_id}
            if (
                not pair <= participants
                or person_id not in pair
                or edge.updated_at < cutoff
                or not edge.strength
            ):
                continue
            refs = edge.evidence_ref.split(",")
            ids = [int(ref[6:]) for ref in refs if ref.startswith("inbox:") and ref[6:].isdecimal()]
            if len(ids) != 2 or len(refs) != 2:
                continue
            with self.read_connection() as conn:
                if set(self.inbox_authors(conn, ids, scope).values()) == pair:
                    return edge
        return None

    def social_current(
        self, threads: Sequence[TopicThread], hint: tuple[str, SocialEdge] | None
    ) -> bool:
        """Recheck the exact thread and relationship evidence shown before adoption."""
        if any(
            thread not in self.open_threads(thread.person_id, source_scope=thread.source_scope)
            for thread in threads
        ):
            return False
        if hint is None:
            return True
        scope, edge = hint
        return self.tone_edge(edge.person_a_id, {edge.person_a_id, edge.person_b_id}, scope) == edge

    def edges(self, person_id: int) -> tuple[SocialEdge, ...]:
        """返回关联组对外的关系边。"""
        with self.read_connection() as conn:
            ids = self._people.linked_person_ids(person_id, connection=conn)
            markers = ",".join("?" for _ in ids)
            rows = conn.execute(
                f"SELECT * FROM person_social_edges WHERE person_a_id IN ({markers}) "
                f"OR person_b_id IN ({markers}) ORDER BY updated_at DESC, person_a_id, person_b_id",
                (*ids, *ids),
            ).fetchall()
        return tuple(
            SocialEdge(row[0], row[1], row[2], row[3], row[4], datetime.fromisoformat(row[5]))
            for row in rows
            if (row[0] in ids) != (row[1] in ids)
        )


def _rows_for(conn: Connection, table: str, ids: Sequence[int], suffix: str = "") -> list[Row]:
    markers = ",".join("?" for _ in ids)
    return conn.execute(
        f"SELECT * FROM {table} WHERE person_id IN ({markers}) {suffix}", tuple(ids)
    ).fetchall()


def _latest_judge(rows: Sequence[Row]) -> Row | None:
    return max(
        (row for row in rows if row["last_judge_at"]),
        key=lambda row: row["last_judge_at"],
        default=None,
    )


def _samples(row: Row) -> list[tuple[float, bool, int | None]]:
    # Earlier samples predate the persisted confirmation watermark.
    return [
        (stamp, answered, order[0] if order else None)
        for stamp, answered, *order in json.loads(row["reply_samples"])
    ]


def _save_samples(
    conn: Connection,
    person_id: int,
    samples: list[tuple[float, bool, int | None]],
    streak: int,
    timestamp: str,
) -> None:
    window = samples[-_REPLY_WINDOW:]
    rate = (
        sum(sample[1] for sample in window) / len(window)
        if len(window) >= _MIN_REPLY_SAMPLES
        else None
    )
    conn.execute(
        "UPDATE person_interaction_stats SET reply_samples=?, unanswered_outbound_streak=?, "
        "recent_reply_rate=?, updated_at=? WHERE person_id=?",
        (json.dumps(window), streak, rate, timestamp, person_id),
    )


def _age_days(now: datetime, timestamp: str) -> float:
    return max(0.0, (now - datetime.fromisoformat(timestamp)).total_seconds() / _SECONDS_PER_DAY)
