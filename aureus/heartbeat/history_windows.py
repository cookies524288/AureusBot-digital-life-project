"""Read immutable historical selections with the same source policy as new summaries (D518)."""

from collections.abc import Iterator
from dataclasses import replace
from sqlite3 import Connection
from typing import TYPE_CHECKING

from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.perception import TrustLevel, VisibilityScope
from aureus.memory import SummaryMessage, SummaryScope, SummaryWindow
from aureus.memory.fact_supports import ScopeCheck
from aureus.memory.history_jobs import (
    MAX_HISTORY_WINDOWS,
    HistoryBatch,
    HistoryRequest,
    HistorySelection,
    HistoryWindow,
    covered_sequences,
    history_batch_current,
)
from aureus.memory.summary_proposal import SummaryIdentityContext
from aureus.memory.summary_work import Partition, cutover, progress, refs_for

if TYPE_CHECKING:
    from aureus.heartbeat.memory_summary_source import PlatformSummarySource

_PAGE = 128


class HistoryWindows:
    """A caller-owned read transaction pins coverage, identities, context and original revisions."""

    def __init__(self, source: "PlatformSummarySource", web: SummaryScope) -> None:
        self.source = source
        self._web = web

    def _partitions(
        self, conn: Connection, allows: ScopeCheck, *, historical: bool
    ) -> Iterator[Partition]:
        lane = "historical" if historical else "new"
        store = self.source.store
        if store and self.source.allows:
            fence = cutover(conn, "inbox")
            for key, visibility in store.summary_queries.summary_scopes(
                0 if historical else fence,
                connection=conn,
                through=fence if historical else 2**63 - 1,
            ):
                scope = key.language_scope_key(), visibility
                if allows(scope) and self.source.allows_scope(scope):
                    yield Partition("inbox", scope, lane)
        if allows(self._web) and self.source.allows_scope(self._web):
            partition = Partition("timeline", self._web, lane)
            state = progress(conn, partition)
            start = state.resolved if historical else state.scan
            through = state.cutover if historical else 2**63 - 1
            if next(self._sequences(conn, partition, start, through), None) is not None:
                yield partition

    def scopes(self, conn: Connection, allows: ScopeCheck) -> tuple[SummaryScope, ...]:
        """List actual authorized conversations without exposing an inaccessible scope."""
        return tuple(p.scope for p in self._partitions(conn, allows, historical=True))

    def _messages(
        self, conn: Connection, partition: Partition, start: int, end: int
    ) -> Iterator[SummaryMessage]:
        while start < end:
            page, _, _ = self.source._window(partition.scope, start, _PAGE, connection=conn)
            for item in page:
                if item.sequence > end:
                    return
                yield item
                start = item.sequence
            if len(page) < _PAGE:
                return

    def _sequences(
        self, conn: Connection, partition: Partition, start: int, end: int
    ) -> Iterator[int]:
        if partition.family == "timeline":
            assert self.source.timeline is not None
            return self.source.timeline.platform_history.web_private_sequences(conn, start, end)
        assert self.source.store is not None
        route, visibility = partition.scope
        return self.source.store.summary_queries.summary_sequences(
            conn, ConversationKey.from_scope_key(route), VisibilityScope(visibility), start, end
        )

    def eligible_count(self, conn: Connection, allows: ScopeCheck) -> int:
        """Count authorized, unreserved originals on both sides of each cutover."""
        total = 0
        for historical in (True, False):
            for partition in self._partitions(conn, allows, historical=historical):
                state = progress(conn, partition)
                start = state.resolved if historical else state.scan
                end = state.cutover if historical else 2**63 - 1
                covered = covered_sequences(conn, partition) if historical else iter(())
                position = next(covered, None)
                for sequence in self._sequences(conn, partition, start, end):
                    while position is not None and position < sequence:
                        position = next(covered, None)
                    if position != sequence:
                        total += 1
        return total

    def _priority(self, conn: Connection, scope: SummaryScope, item: SummaryMessage) -> bool:
        if scope == self._web or item.correction_candidate:
            return True
        key = ConversationKey.from_scope_key(scope[0])
        if item.directed_to or (
            key.kind != "group" and (item.is_human or item.sender_id == key.account_id)
        ):
            return True
        store = self.source.store
        if not item.is_human or store is None:
            return False
        original = store.summary_queries.summary_evidence(
            conn, key, VisibilityScope(scope[1]), item.sequence, item.message_id
        )
        if not original:
            return False
        if original.perception.trust is TrustLevel.VERIFIED_USER or original.perception.mentioned:
            return True
        if item.quoted_message_id:
            quoted = store.summary_queries.summary_link(
                conn, key, VisibilityScope(scope[1]), item.sequence, item.quoted_message_id
            )
            return bool(
                quoted
                and quoted.direction == "outgoing"
                and quoted.perception.sender_id == key.account_id
            )
        return False

    def _selected(
        self, conn: Connection, request: HistoryRequest, scope: SummaryScope, item: SummaryMessage
    ) -> bool:
        if request.mode == "priority":
            return self._priority(conn, scope, item)
        if request.since and (not item.observed_at or item.observed_at < request.since):
            return False
        if request.before and (not item.observed_at or item.observed_at >= request.before):
            return False
        if request.person_id is None:
            return True
        resolve = self.source.index.summary_person_for_claim
        return bool(
            item.is_human and resolve and resolve(conn, scope, item.sender_id) == request.person_id
        )

    def _freeze(
        self,
        conn: Connection,
        partition: Partition,
        start: int,
        items: list[SummaryMessage],
        through: int | None,
    ) -> tuple[HistoryWindow, int]:
        window = SummaryWindow(partition.scope, start, tuple(items))
        earlier = self.source.earlier_context(conn, window)
        window = replace(window, earlier=earlier)
        return (
            HistoryWindow(
                partition,
                start,
                refs_for(window),
                refs_for(replace(window, messages=earlier)),
                through,
            ),
            len(SummaryIdentityContext(window).render()),
        )

    def select(
        self, conn: Connection, request: HistoryRequest, allows: ScopeCheck, window_size: int
    ) -> Iterator[HistorySelection]:
        """Split on every omitted original. A, B, A leaves a real hole for B."""
        windows: list[HistoryWindow] = []
        excluded = chars = 0
        for partition in self._partitions(conn, allows, historical=True):
            if request.scope and request.scope != partition.scope:
                continue
            state = progress(conn, partition)
            start = state.resolved
            items: list[SummaryMessage] = []
            covered = covered_sequences(conn, partition)
            position = next(covered, None)
            for message in self._messages(conn, partition, start, state.cutover):
                while position is not None and position < message.sequence:
                    position = next(covered, None)
                selected = position != message.sequence and self._selected(
                    conn, request, partition.scope, message
                )
                if items and (len(items) == window_size or not selected):
                    window, size = self._freeze(conn, partition, start, items, None)
                    windows.append(window)
                    chars += size
                    start = window.until
                    items.clear()
                if selected:
                    items.append(message)
                else:
                    excluded += 1
                    start = message.sequence
                if len(windows) >= MAX_HISTORY_WINDOWS or excluded >= _PAGE:
                    yield HistorySelection(tuple(windows), excluded, chars)
                    windows = []
                    excluded = chars = 0
            if items:
                window, size = self._freeze(conn, partition, start, items, state.cutover)
                windows.append(window)
                chars += size
                if len(windows) >= MAX_HISTORY_WINDOWS:
                    yield HistorySelection(tuple(windows), excluded, chars)
                    windows = []
                    excluded = chars = 0
        if windows or excluded:
            yield HistorySelection(tuple(windows), excluded, chars)

    def restore(self, conn: Connection, batch: HistoryBatch) -> SummaryWindow | None:
        """Reconstruct exactly the confirmed originals and context, never extend a stale tail."""
        scope = batch.partition.scope
        messages, _, _ = self.source._window(scope, batch.start, len(batch.refs), connection=conn)
        window = SummaryWindow(scope, batch.start, messages, work=batch.work, history=batch)
        if refs_for(window) != batch.refs:
            return None
        request = HistoryRequest(batch.mode, person_id=batch.person_id)
        if not all(self._selected(conn, request, scope, message) for message in messages):
            return None
        context = self.source.earlier_context(conn, window)
        if refs_for(replace(window, messages=context)) != batch.earlier:
            return None
        return replace(window, earlier=context)

    def load(self, batch: HistoryBatch) -> SummaryWindow | None:
        """Read only the confirmed context, leaving later summaries outside the prompt."""
        with self.source.index.read_connection() as conn:
            conn.execute("BEGIN")
            if not history_batch_current(conn, batch):
                return None
            return self.restore(conn, batch)
