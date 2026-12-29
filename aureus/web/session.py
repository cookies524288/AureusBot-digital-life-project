"""网页通道：登录状态（路线图 1.10，D63 第 7 条）。

登录后给浏览器一个不透明的随机 token；数据库里只存它的 SHA-256，所以库被人看到也拿不到能用的 token。
每台设备各自一条记录、各自计时：有效期从最后一次活动算起；只读检修不续期。
表 web_sessions 只属于网页通道，放在 aureus.db 里；它是登录状态，不是审计记录，可以删改。
"""

import asyncio
import hashlib
import logging
import secrets
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Condition, Lock, Thread, current_thread

from aureus.common import Clock
from aureus.common.clock import ensure_aware
from aureus.common.sqlite import ensure_not_in_write_transaction, open_connection, write_transaction
from aureus.common.sqlite_store import SqliteStoreBase
from aureus.common.write_queue import DatabaseWriteQueue, WritePriority

logger = logging.getLogger(__name__)

# token 的随机字节数：256 位，猜不出来。
TOKEN_BYTES = 32
# 收到的 token 超过这个长度直接当作无效，不去查库。
MAX_TOKEN_LENGTH = 256
# 同一 token 的活动时间最多每 30 秒写一次库；每次请求都写会把心跳和网页互相拖住（D121）。
TOUCH_WRITE_INTERVAL = timedelta(seconds=30)


@dataclass
class _SessionTouch:
    """内存里的登录活动；有效期按这里的最近活动判断，数据库只是定期跟上。"""

    session_id: int
    last_active: datetime
    last_written: datetime


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def revoke_imported_sessions(database: Path) -> None:
    """Remove source logins from the verified, offline database before placement."""
    with closing(sqlite3.connect(f"{database.as_uri()}?mode=rw", uri=True)) as connection:
        if connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'web_sessions'"
        ).fetchone():
            with connection:
                connection.execute("DELETE FROM web_sessions")


class SessionStore(SqliteStoreBase):
    """登录状态的存取。"""

    def __init__(
        self,
        db_path: Path,
        clock: Clock,
        session_days: int,
        *,
        write_queue: DatabaseWriteQueue | None = None,
    ) -> None:
        super().__init__(db_path, write_queue=write_queue)
        self._lifecycle = Lock()
        self._clock = clock
        self._lifetime = timedelta(days=session_days)
        self._opened = False
        self._touches: dict[str, _SessionTouch] = {}
        self._cache_lock = Lock()
        self._revoked_tokens: set[str] = set()
        self._revoking_all = False
        self._revocation_generation = 0
        self._flush_condition = Condition()
        self._pending_touches: dict[int, datetime] = {}
        self._in_flight_session_id: int | None = None
        self._flush_stop = False
        self._flush_thread: Thread | None = None
        self._flush_error: BaseException | None = None

    def open(self) -> None:
        """Start one producer after schema setup, even when a prior close was still draining."""
        self._ensure_can_wait()
        with self._lifecycle:
            self._open()

    def _open(self) -> None:
        if self._opened:
            return
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with write_transaction(self.db_path, operation="session.schema") as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS web_sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    token_hash TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL,
                    last_active_at TEXT NOT NULL
                )
                """
            )
        with self._flush_condition:
            self._pending_touches.clear()
            self._in_flight_session_id = None
            self._flush_stop = False
        thread = Thread(target=self._flush_loop, name="aureus-session-flush", daemon=True)
        thread.start()
        self._flush_thread = thread
        self._opened = True

    def _ensure_can_wait(self) -> None:
        ensure_not_in_write_transaction(self.db_path, "session.flush")
        if current_thread() is self._flush_thread or (
            self._write_queue is not None and self._write_queue.is_worker_thread()
        ):
            raise RuntimeError("会话续期线程和数据库写队列不能等待自身。")

    def _raise_flush_error(self) -> None:
        # A failure belongs to the first explicit drain that observes it, including close.
        if self._flush_error is not None:
            error, self._flush_error = self._flush_error, None
            raise error

    def close(self) -> None:
        """Reject new activity before joining the producer. Core owns the borrowed queue."""
        self._ensure_can_wait()
        with self._lifecycle:
            thread = self._flush_thread
            if thread is None:
                return
            with self._cache_lock:
                self._opened = False
                self._revocation_generation += 1
                self._touches.clear()
                self._revoked_tokens.clear()
                self._revoking_all = False
            with self._flush_condition:
                self._flush_stop = True
                self._flush_condition.notify_all()
            thread.join()
            with self._flush_condition:
                self._flush_thread = None
                self._raise_flush_error()

    def flush_pending(self, timeout: float = 5.0) -> bool:
        """Wait up to timeout seconds, raising the first unreported persistence failure."""
        self._ensure_can_wait()
        deadline = time.monotonic() + timeout
        with self._flush_condition:
            while self._pending_touches or self._in_flight_session_id is not None:
                thread = self._flush_thread
                if thread is None or not thread.is_alive():
                    return False
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._flush_condition.wait(timeout=remaining)
            self._raise_flush_error()
            return True

    def _enqueue_touch(self, session_id: int, moment: datetime) -> None:
        """Coalesce dirty session activity timestamps for background persistence."""
        with self._flush_condition:
            self._require_open()
            self._pending_touches[session_id] = moment
            self._flush_condition.notify_all()

    def _flush_loop(self) -> None:
        """Persist coalesced session activity updates off the HTTP request path."""
        while True:
            with self._flush_condition:
                while not self._pending_touches and not self._flush_stop:
                    self._flush_condition.wait()
                if not self._pending_touches and self._flush_stop:
                    return
                session_id = next(iter(self._pending_touches))
                moment = self._pending_touches.pop(session_id)
                self._in_flight_session_id = session_id
            try:
                self._write_last_active(session_id, moment)
            except BaseException as error:
                with self._flush_condition:
                    if self._flush_error is None:
                        self._flush_error = error
                logger.error("后台续期会话活动时间失败（%s）", type(error).__name__)
            finally:
                with self._flush_condition:
                    self._in_flight_session_id = None
                    self._flush_condition.notify_all()

    def _require_open(self) -> None:
        if not self._opened:
            raise RuntimeError("登录状态的存储还没有打开")

    def _now(self) -> datetime:
        # 统一存 UTC：同样的格式，字符串的先后就是时间的先后（purge_expired 靠这个）。
        return ensure_aware(self._clock.now()).astimezone(UTC)

    def create(self) -> str:
        """新建一个登录状态，返回给浏览器的 token（只此一次，库里没有明文）。"""
        self._require_open()
        self.purge_expired()  # 顺手清理，让这张表不会无限增长
        token = secrets.token_urlsafe(TOKEN_BYTES)
        digest = _hash_token(token)
        now = self._now()
        moment = now.isoformat(timespec="microseconds")
        with self._cache_lock:
            generation = self._revocation_generation
        with write_transaction(self.db_path, operation="session.create") as conn:
            cursor = conn.execute(
                "INSERT INTO web_sessions (token_hash, created_at, last_active_at) "
                "VALUES (?, ?, ?)",
                (digest, moment, moment),
            )
        # 这次 INSERT 就是最近一次写入，刚登录的 30 秒内不必再写。
        with self._cache_lock:
            if generation == self._revocation_generation:
                self._touches[digest] = _SessionTouch(int(cursor.lastrowid or 0), now, now)
        return token

    def is_revoked(self, token: str) -> bool:
        """只查内存里的退出标记，不读库（D203：事件循环里不做同步数据库读）。

        网页在真正操作 QQ 前已经在工作线程里核对过完整登录状态；这里用于操作中途
        由核心循环回调的复核，只能发现「刚退出登录 / 退出所有设备」这类内存变化。
        """
        if not token or len(token) > MAX_TOKEN_LENGTH:
            return True
        digest = _hash_token(token)
        with self._cache_lock:
            return self._revoking_all or digest in self._revoked_tokens

    def is_active(self, token: str) -> bool:
        """只核对登录有效期，不续期、不清理过期状态。

        内存里已有这个令牌的活动记录时只按内存判断；没有时才读一次库并记入同一份
        内存记录（D211 第四条）。退出和退出所有设备会先清掉或作废这些记录，所以
        仍然立即生效。这个方法由工作线程调用，不在事件循环里做同步数据库读。
        """
        if not token or len(token) > MAX_TOKEN_LENGTH:
            return False
        self._require_open()
        digest = _hash_token(token)
        now = self._now()
        with self._cache_lock:
            if self._revoking_all or digest in self._revoked_tokens:
                return False
            generation = self._revocation_generation
            state = self._touches.get(digest)
        if state is None:
            found = self._read_session(digest)
            if found is None:
                return False
            identifier, last_active = found
            with self._cache_lock:
                if (
                    self._revoking_all
                    or digest in self._revoked_tokens
                    or generation != self._revocation_generation
                ):
                    return False
                state = self._touches.setdefault(
                    digest, _SessionTouch(identifier, last_active, last_active)
                )
        return now - state.last_active < self._lifetime

    def _read_session(self, digest: str) -> tuple[int, datetime] | None:
        """在工作线程里用独立连接读登录记录，不碰事件循环的数据库连接。"""
        with closing(open_connection(self.db_path, read_only=True)) as connection:
            row = connection.execute(
                "SELECT id, last_active_at FROM web_sessions WHERE token_hash = ?", (digest,)
            ).fetchone()
        if row is None:
            return None
        return int(row["id"]), datetime.fromisoformat(row["last_active_at"])

    def _write_last_active(self, session_id: int, moment: datetime) -> None:
        """Keep D424 coalescing off the HTTP loop and preserve concurrent deletion."""
        timestamp = moment.isoformat(timespec="microseconds")

        def persist(connection: sqlite3.Connection) -> None:
            connection.execute(
                "UPDATE web_sessions SET last_active_at = ? WHERE id = ?", (timestamp, session_id)
            )

        self.run_queued_write("session.touch", persist, priority=WritePriority.BACKGROUND)

    def _delete_session(self, session_id: int) -> None:
        """过期时在工作线程里删掉记录。"""
        with write_transaction(self.db_path, operation="session.delete_expired") as connection:
            connection.execute("DELETE FROM web_sessions WHERE id = ?", (session_id,))

    async def touch(self, token: str) -> bool:
        """这个 token 现在还有效吗？有效就续期，过期了就删掉。

        有效期按内存里的最近活动判断；数据库最多每 30 秒写一次，写库在工作线程（D121）。
        """
        if not token or len(token) > MAX_TOKEN_LENGTH:
            return False
        self._require_open()
        digest = _hash_token(token)
        now = self._now()
        with self._cache_lock:
            if self._revoking_all or digest in self._revoked_tokens:
                return False
            generation = self._revocation_generation
            state = self._touches.get(digest)
        if state is None:
            found = await asyncio.to_thread(self._read_session, digest)
            if found is None:
                return False
            identifier, last_active = found
            with self._cache_lock:
                if (
                    self._revoking_all
                    or digest in self._revoked_tokens
                    or generation != self._revocation_generation
                ):
                    return False
                state = self._touches.setdefault(
                    digest, _SessionTouch(identifier, last_active, last_active)
                )
        with self._cache_lock:
            self._require_open()
            if (
                self._revoking_all
                or digest in self._revoked_tokens
                or generation != self._revocation_generation
            ):
                return False
            if now - state.last_active >= self._lifetime:
                self._touches.pop(digest, None)
            else:
                state.last_active = now
                if now - state.last_written >= TOUCH_WRITE_INTERVAL:
                    # Serialize admission with revoke and close, never wait for the receipt here.
                    self._enqueue_touch(state.session_id, now)
                    state.last_written = now
                return True
        await asyncio.to_thread(self._delete_session, state.session_id)
        return False

    def revoke(self, token: str) -> None:
        """让这个 token 失效（退出这一台设备）。"""
        digest = _hash_token(token)
        self._require_open()
        with self._cache_lock:
            self._revoked_tokens.add(digest)
            removed_state = self._touches.pop(digest, None)
        if removed_state is not None:
            with self._flush_condition:
                self._pending_touches.pop(removed_state.session_id, None)
                self._flush_condition.notify_all()
        with write_transaction(self.db_path, operation="session.revoke") as conn:
            conn.execute("DELETE FROM web_sessions WHERE token_hash = ?", (digest,))

    def revoke_all(self) -> int:
        """让所有设备的登录失效（退出所有设备、改密码），返回删掉了几条。"""
        self._require_open()
        with self._cache_lock:
            self._revoking_all = True
            self._revocation_generation += 1
            self._touches.clear()
        with self._flush_condition:
            self._pending_touches.clear()
            self._flush_condition.notify_all()
        with write_transaction(self.db_path, operation="session.revoke_all") as conn:
            removed = conn.execute("DELETE FROM web_sessions").rowcount
        with self._cache_lock:
            self._revoked_tokens.clear()
            self._revoking_all = False
        return removed

    def purge_expired(self) -> int:
        """删掉已经过期的登录状态，返回删掉了几条。"""
        self._require_open()
        cutoff = (self._now() - self._lifetime).isoformat(timespec="microseconds")
        with write_transaction(self.db_path, operation="session.purge_expired") as conn:
            return conn.execute(
                "DELETE FROM web_sessions WHERE last_active_at <= ?", (cutoff,)
            ).rowcount
