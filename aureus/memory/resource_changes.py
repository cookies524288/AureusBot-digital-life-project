"""Order adoption of selected memory sources against in-process maintenance commits."""

import asyncio
from collections.abc import AsyncIterator, Callable, Iterator
from concurrent.futures import Future
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from pathlib import Path
from sqlite3 import Connection
from threading import Lock

from aureus.common.sqlite import write_transaction

_lock = Lock()
_committing: dict[Path, Future[None]] = {}


async def _between_commits[Result](database: Path, action: Callable[[], Result]) -> Result:
    # Only registration and the synchronous claim run under this lock. The SQLite
    # writer can be on another thread, and a cancelled reader must not cancel it.
    while True:
        with _lock:
            if (finished := _committing.get(database)) is None:
                return action()
        await asyncio.shield(asyncio.wrap_future(finished))


@dataclass(eq=False)
class ResourceWatch:
    """Keep a single selection live until its owner claims or abandons it."""

    database: Path
    current: Callable[[Connection], bool]
    withdrawn: bool = False
    failure: Exception | None = None

    async def claim[Result](self, action: Callable[[bool], Result]) -> Result:
        """Apply a synchronous decision before a later writer can start committing."""

        def claim_current() -> Result:
            if self.failure is not None:
                raise self.failure
            return action(not self.withdrawn)

        return await _between_commits(self.database, claim_current)


_active: dict[Path, set[ResourceWatch]] = {}


@asynccontextmanager
async def watch_resources(
    database: Path, current: Callable[[Connection], bool]
) -> AsyncIterator[ResourceWatch]:
    """Register before the first read, including when a writer already took its snapshot."""
    watch = ResourceWatch(database, current)

    def register() -> None:
        _active.setdefault(database, set()).add(watch)

    await _between_commits(database, register)
    try:
        yield watch
    finally:
        with _lock:
            _active[database].remove(watch)
            if not _active[database]:
                del _active[database]


@contextmanager
def resource_transaction(db_path: Path, *, operation: str) -> Iterator[Connection]:
    """Publish invalidations only after a successful source-changing transaction."""
    database = db_path.resolve()
    withdrawn: dict[ResourceWatch, Exception | None] = {}

    def publish(committed: bool) -> None:
        # The per-database write gate still belongs to this transaction.
        with _lock:
            finished = _committing.pop(database, None)
            if committed:
                for watch, failure in withdrawn.items():
                    watch.withdrawn = True
                    watch.failure = failure
        if finished is not None:
            finished.set_result(None)

    with write_transaction(database, operation=operation, transaction_ended=publish) as connection:
        yield connection
        # This writer owns a fresh connection, so total_changes covers only this operation.
        if not connection.total_changes:
            return
        # Block new registrations even when the last existing reader has just left.
        with _lock:
            _committing[database] = Future()
            active = tuple(_active.get(database, ()))
        for watch in active:
            if watch.withdrawn:
                continue
            try:
                if not watch.current(connection):
                    withdrawn[watch] = None
            except Exception as error:
                # The check belongs to the reader. A read failure must not undo maintenance.
                withdrawn[watch] = error
