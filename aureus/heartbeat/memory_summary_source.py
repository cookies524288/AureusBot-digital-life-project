"""Read authorized summary windows and recheck their source messages.

Adapted from MaiBot 1.4.8, src/services/memory_flow_service.py,
ChatSummaryWritebackService (GPL-3.0). Sequence ranges replace session counts.
"""

from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import datetime, timedelta
from sqlite3 import Connection

from aureus.common import Clock
from aureus.common.web_identity import WEB_CHANNEL_NAME, WEB_USER_ID
from aureus.heartbeat.history_windows import HistoryWindows
from aureus.heartbeat.inbox_notes import OBSERVED_CAPTIONS
from aureus.heartbeat.inbox_queries import authored_text
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore
from aureus.heartbeat.perception import TrustLevel, VisibilityScope
from aureus.memory import MemoryIndex, SummaryMessage, SummaryScope, SummaryWindow
from aureus.memory.history_jobs import history_batch_current
from aureus.memory.person_work import ReceiptBatch
from aureus.memory.summary_protocol import (
    SummaryEvidence,
    source_revision,
    verified_image_positions,
)
from aureus.memory.summary_work import (
    Partition,
    WorkItem,
    account_empty_history,
    cutover,
    paused_work,
    progress,
    ready_work,
    refs_for,
    unresolved_scopes,
)
from aureus.people import PeopleDirectory
from aureus.timeline import ActorType, TimelineDatabase, TimelineRecord

WEB_PRIVATE_SCOPE: SummaryScope = (f"{WEB_CHANNEL_NAME}:{WEB_USER_ID}", VisibilityScope.USER_ONLY)
VISIBLE_SUMMARY_SCOPES = (VisibilityScope.USER_ONLY, VisibilityScope.GROUP, VisibilityScope.PUBLIC)
# D401 lets quiet conversations finish a short window during nighttime checks.
_QUIET_INTERVAL = timedelta(hours=1)


def partition_for(scope: SummaryScope) -> Partition:
    """Never compare Timeline sequence numbers with Inbox row IDs."""
    return Partition("timeline" if scope == WEB_PRIVATE_SCOPE else "inbox", scope)


def person_for_claim(
    people: PeopleDirectory,
    connection: Connection,
    scope: SummaryScope,
    account: str,
) -> int | None:
    """Resolve personal claims using the source platform and the current account binding."""
    if scope == WEB_PRIVATE_SCOPE and account == WEB_USER_ID:
        user = people.find(WEB_CHANNEL_NAME, account, connection=connection)
        return user.id if user is not None and user.is_user else None
    if not scope[0].startswith("[") or not account:
        return None
    key = ConversationKey.from_scope_key(scope[0])
    if key.platform != "qq" or account == key.account_id:
        return None
    person = people.find("qq", account, connection=connection)
    return person.id if person is not None else None


def summary_scope_for(
    channel: str,
    sender_id: str,
    trust: TrustLevel,
    visibility: VisibilityScope,
    route_key: str | None,
) -> SummaryScope | None:
    """平台召回需要真实的目标路由；网页私聊要求固定的经验证账号。"""
    if (
        route_key is not None
        and channel == "qq"
        and visibility in VISIBLE_SUMMARY_SCOPES
        and trust in (TrustLevel.VERIFIED_USER, TrustLevel.VERIFIED_CONTACT)
    ):
        return route_key, visibility
    if (channel, sender_id, trust, visibility) == (
        WEB_CHANNEL_NAME,
        WEB_USER_ID,
        TrustLevel.VERIFIED_USER,
        VisibilityScope.USER_ONLY,
    ) and route_key is None:
        return WEB_PRIVATE_SCOPE
    return None


def platform_material(message: InboxMessage) -> SummaryMessage:
    """Project the human evidence used by V2 supports and D524 image witnesses."""
    perception = message.perception
    route = perception.route
    assert route is not None
    human = (
        message.direction == "incoming"
        and perception.sender_id != route.account_id
        and perception.trust in (TrustLevel.VERIFIED_USER, TrustLevel.VERIFIED_CONTACT)
    )
    forwarded = {
        index
        for part in perception.components
        if part.kind == "forward"
        for index in part.attachment_indices or ()
    }
    positions = [
        index
        for index, item in enumerate(perception.attachments)
        if item.kind == "image"
        and not item.is_emoji
        and item.file_id.strip()
        and not item.forward_sender
        and index not in forwarded
    ]
    mentions = [part for part in perception.components if part.kind == "at"]
    directed = (
        mentions[0].target_account_id
        if len(mentions) == 1
        and not mentions[0].all_members
        and message.direction == "outgoing"
        and perception.sender_id == route.account_id
        else None
    )
    return SummaryMessage(
        message.id,
        route.message_id,
        perception.sender_id,
        message.bot_sender_name,
        authored_text(perception),
        human,
        quoted_message_id=perception.quoted_message_id,
        images=tuple(map(str, positions)),
        image_ids=tuple(perception.attachments[index].file_id for index in positions),
        observed_at=message.timestamp,
        directed_to=directed,
        image_context=tuple(
            (str(index), perception.attachments[index].file_id, note.value)
            for index in positions
            if human
            and message.attachment_notes
            and (note := message.attachment_notes[index]) is not None
            and note.source in OBSERVED_CAPTIONS
        ),
    )


def _web_material(record: TimelineRecord) -> SummaryMessage:
    is_human = record.actor_type is ActorType.USER
    return SummaryMessage(
        record.id,
        f"web:{record.id}",
        WEB_USER_ID if is_human else "bot",
        "网页用户" if is_human else "助手",
        record.content,
        is_human,
        observed_at=record.timestamp,
        directed_to=None if is_human else WEB_USER_ID,
    )


class PlatformSummarySource:
    """在取材、写入与召回时复用当前通道范围，不凭历史授权推断。"""

    def __init__(
        self,
        store: InboxStore | None,
        index: MemoryIndex,
        timeline: TimelineDatabase | None = None,
        *,
        clock: Clock,
    ) -> None:
        self.store = store
        self.index = index
        self.timeline = timeline
        self.history = HistoryWindows(self, WEB_PRIVATE_SCOPE)
        index.history_selector = self.history.select
        index.history_scopes = self.history.scopes
        index.eligible_count = self.history.eligible_count
        self._clock = clock
        self.allows: Callable[[ConversationKey], bool] | None = None
        self.web_enabled: Callable[[], bool] | None = None
        self._paused_after: dict[SummaryScope, int] = {}
        self._last_admission: dict[SummaryScope, int] = {}
        self._admissions = 0

    def admitted(self, scope: SummaryScope) -> None:
        """Rotate admitted scopes independently of source timestamps or scan attempts."""
        self._admissions += 1
        self._last_admission[scope] = self._admissions

    def account_history(self, conn: Connection, partition: Partition) -> None:
        """A global fence may contain no eligible rows for this late-discovered scope."""
        state = progress(conn, partition)
        if state.known or not state.cutover:
            return
        history = progress(conn, replace(partition, lane="historical"))
        if history.known or history.scan >= state.cutover:
            return
        messages, _, _ = self._window(partition.scope, history.scan, 1, connection=conn)
        if not messages or messages[0].sequence > state.cutover:
            account_empty_history(conn, partition)

    def next_window(
        self, size: int, retry_after: Mapping[SummaryScope, datetime] | None = None
    ) -> SummaryWindow | None:
        """Choose the oldest ready scope, rotating rejected windows behind pending work."""
        return self.scan_windows(size, retry_after)[0]

    def scan_windows(
        self, size: int, retry_after: Mapping[SummaryScope, datetime] | None
    ) -> tuple[SummaryWindow | None, datetime | None]:
        """Return the selected window or the earliest quiet-tail deadline from this scan."""
        now = self._clock.now()
        earliest: tuple[tuple[int, datetime], SummaryWindow] | None = None
        quiet_until = None
        # Share the connection, without pinning a stale snapshot across the full scan.
        with self.index.read_connection() as connection:
            scopes = list(unresolved_scopes(connection))
            if self.store is not None and self.allows is not None:
                scopes.extend(
                    (key.language_scope_key(), visibility)
                    for key, visibility in self.store.summary_queries.summary_scopes(
                        cutover(connection, "inbox")
                    )
                )
            scopes.append(WEB_PRIVATE_SCOPE)
            for scope in dict.fromkeys(scopes):
                if not self.allows_scope(scope):
                    continue
                retry_at = retry_after.get(scope) if retry_after else None
                if retry_at is not None and now < retry_at:
                    continue
                window, first, deadline = self._candidate(connection, scope, size, now)
                if deadline is not None and (quiet_until is None or deadline < quiet_until):
                    quiet_until = deadline
                if window is None or first is None:
                    continue
                rank = (self._last_admission.get(scope, 0), retry_at or first)
                if earliest is None or rank < earliest[0]:
                    earliest = (rank, window)
            if earliest is not None and self.allows_scope(earliest[1].scope):
                window = earliest[1]
                _, summaries, facts = self.index.summary_reference(window.scope)
                if self.check_window(connection, window):
                    return replace(
                        window,
                        previous_summaries=summaries,
                        previous_facts=facts,
                        earlier=self.earlier_context(connection, window),
                    ), None
        return None, quiet_until

    def _candidate(
        self, conn: Connection, scope: SummaryScope, size: int, now: datetime
    ) -> tuple[SummaryWindow | None, datetime | None, datetime | None]:
        partition = partition_for(scope)
        scan = progress(conn, partition).scan
        work = ready_work(conn, partition, now)
        if work is None:
            # Check one paused range per scope for replacements. Cold failures cannot
            # consume an unbounded scan or repeatedly call the same organ.
            after = self._paused_after.get(scope, -1)
            paused = next(paused_work(conn, partition, after_start=after), None)
            if paused is not None:
                self._paused_after[scope] = paused.start
                work = paused
            else:
                self._paused_after.pop(scope, None)
        if work is not None:
            window, last = self._resume_window(conn, work, size, scan)
            if work.state != "paused" or refs_for(window) != work.refs:
                if window.quiet_tail and last and now < last + _QUIET_INTERVAL:
                    return None, None, last + _QUIET_INTERVAL
                return window, work.created_at, None
        messages, first, last = self._window(scope, scan, size, connection=conn)
        if first is None or last is None:
            return None, None, None
        partial = len(messages) < size
        if partial and now < last + _QUIET_INTERVAL:
            return None, None, last + _QUIET_INTERVAL
        return SummaryWindow(scope, scan, messages, quiet_tail=partial), first, None

    def _resume_window(
        self, conn: Connection, work: WorkItem, size: int, scan: int
    ) -> tuple[SummaryWindow, datetime | None]:
        # A new arrival reopens a quiet tail only while no later range has been frozen.
        extend = work.quiet_tail and scan == work.end
        scope = work.partition.scope
        limit = max(size, len(work.refs)) if extend else len(work.refs)
        messages, _, last = self._window(scope, work.start, limit, connection=conn)
        if not extend:
            messages = tuple(item for item in messages if item.sequence <= work.end)
        partial = extend and len(messages) < limit
        return SummaryWindow(scope, work.start, messages, quiet_tail=partial, work=work), last

    def allows_scope(self, scope: SummaryScope) -> bool:
        """授权随通道改变，不能以曾经成功的窗口代替。"""
        if scope == WEB_PRIVATE_SCOPE:
            return self.timeline is not None and self.web_enabled is not None and self.web_enabled()
        if (
            self.allows is None
            or self.store is None
            or not scope[0].startswith("[")
            or scope[1] not in VISIBLE_SUMMARY_SCOPES
        ):
            return False
        return self.allows(ConversationKey.from_scope_key(scope[0]))

    def _window(
        self,
        scope: SummaryScope,
        start: int,
        size: int,
        *,
        connection: Connection | None = None,
    ) -> tuple[tuple[SummaryMessage, ...], datetime | None, datetime | None]:
        if not self.allows_scope(scope):
            return (), None, None
        if scope == WEB_PRIVATE_SCOPE and self.timeline is not None:
            records = self.timeline.platform_history.web_private_window(
                start,
                size,
                connection=connection,
            )
            if not records:
                return (), None, None
            return tuple(map(_web_material, records)), records[0].timestamp, records[-1].timestamp
        if self.store is None:
            return (), None, None
        route, visibility = scope
        messages = self.store.summary_queries.summary_window(
            ConversationKey.from_scope_key(route),
            VisibilityScope(visibility),
            start,
            size,
            connection=connection,
        )
        if not messages:
            return (), None, None
        # Backfilled platform timestamps can predate the last real arrival by days.
        last = messages[-1].received_at or messages[-1].timestamp
        material = tuple(
            self._context_message(connection, row)
            if connection is not None
            else platform_material(row)
            for row in messages
        )
        return material, messages[0].timestamp, last

    def current_window(self, window: SummaryWindow) -> bool:
        """Recheck current messages and the selected background in one snapshot."""
        with self.index.read_connection() as connection:
            connection.execute("BEGIN")
            return self.current_input(connection, window)

    def original(
        self, conn: Connection, scope: SummaryScope, sequence: int
    ) -> SummaryMessage | None:
        """An ineligible original cannot be replaced by its next eligible neighbor."""
        messages, _, _ = self._window(scope, sequence - 1, 1, connection=conn)
        return messages[0] if messages and messages[0].sequence == sequence else None

    def person_targets(self, conn: Connection, batch: ReceiptBatch) -> tuple[SummaryMessage, ...]:
        """Verify both the adopted source and its originally resolved person."""
        resolve = self.index.summary_person_for_claim
        scope = batch.partition.scope
        return tuple(
            target
            for ref in batch.targets
            if (target := self.original(conn, scope, ref.sequence)) is not None
            and target.is_human
            and source_revision(target) == ref.revision
            and resolve is not None
            and resolve(conn, scope, target.sender_id) == batch.person_id
        )

    def _context_message(self, conn: Connection, message: InboxMessage) -> SummaryMessage:
        """The confirmed QQ part retains the original it was actually sent to."""
        item = platform_material(message)
        if (
            message.direction != "outgoing"
            or message.perception.sender_id != message.conversation.account_id
            or self.store is None
            or not (target_id := message.perception.source_message_id)
        ):
            return item
        original = self.store.summary_queries.summary_link(
            conn, message.conversation, message.perception.visibility, message.id, target_id
        )
        if original is not None and platform_material(original).is_human:
            account = original.perception.sender_id
            if (
                any(part.kind == "at" for part in message.perception.components)
                and item.directed_to != account
            ):
                return replace(item, directed_to=None)
            return replace(item, directed_to=account)
        return item

    def with_context(
        self, conn: Connection, scope: SummaryScope, targets: tuple[SummaryMessage, ...]
    ) -> tuple[SummaryMessage, ...]:
        """Read up to eight adjacent originals, plus explicit links, without moving a cursor."""
        adjacent = 8
        messages = {target.sequence: target for target in targets}
        for index, target in enumerate(targets):
            limit = adjacent // (len(targets) - index)
            if scope == WEB_PRIVATE_SCOPE and self.timeline is not None:
                context = tuple(
                    map(
                        _web_material,
                        self.timeline.platform_history.web_private_before(
                            conn, target.sequence, limit
                        ),
                    )
                )
            elif self.store is not None:
                key, visibility = (
                    ConversationKey.from_scope_key(scope[0]),
                    VisibilityScope(scope[1]),
                )
                queries = self.store.summary_queries
                context = tuple(
                    self._context_message(conn, row)
                    for row in queries.summary_before(conn, key, visibility, target.sequence, limit)
                )
                if target.quoted_message_id and (
                    quoted := queries.summary_link(
                        conn, key, visibility, target.sequence, target.quoted_message_id
                    )
                ):
                    messages[quoted.id] = self._context_message(conn, quoted)
            else:
                continue
            for item in context:
                if item.sequence not in messages:
                    messages[item.sequence] = item
                    adjacent -= 1
        return tuple(messages[key] for key in sorted(messages))

    def current_input(self, connection: Connection, window: SummaryWindow) -> bool:
        """Separate an obsolete model input from a permanent evidence conflict."""
        if not self.check_window(connection, window):
            return False
        return window.history is not None or self.index.summary_reference(
            window.scope, connection=connection
        )[1:] == (window.previous_summaries, window.previous_facts)

    def earlier_context(
        self, conn: Connection, window: SummaryWindow
    ) -> tuple[SummaryMessage, ...]:
        """Only the immediately preceding exchange and explicit quotes can cross a boundary."""
        if not window.messages or not window.start:
            return ()
        first = window.messages[0]
        recent = self.with_context(conn, window.scope, (first,))
        previous = next((item for item in reversed(recent) if item.sequence < first.sequence), None)
        earlier: dict[int, SummaryMessage] = {}
        if (
            previous
            and first.is_human
            and (
                "？" in previous.authored_text
                or "?" in previous.authored_text
                or (previous.sender_id == first.sender_id and len(first.content.strip()) <= 8)
            )
        ):
            earlier[previous.sequence] = previous
        if self.store is not None and window.scope != WEB_PRIVATE_SCOPE:
            quoted = dict.fromkeys(
                item.quoted_message_id for item in window.messages if item.quoted_message_id
            )
            known = {item.message_id for item in window.messages}
            for identifier in [key for key in quoted if key not in known][:8]:
                row = self.store.summary_queries.summary_link(
                    conn,
                    ConversationKey.from_scope_key(window.scope[0]),
                    VisibilityScope(window.scope[1]),
                    first.sequence,
                    identifier,
                )
                if row:
                    earlier[row.id] = self._context_message(conn, row)
        return tuple(earlier[key] for key in sorted(earlier))

    def check_window(self, connection: Connection, window: SummaryWindow) -> bool:
        """在提交事务内确认仍是同一批当前获准原件。"""
        if window.history is not None:
            if not history_batch_current(connection, window.history):
                return False
            current = self.history.restore(connection, window.history)
            return (
                current is not None
                and current.scope == window.scope
                and current.start == window.start
                and current.messages == window.messages
                and current.earlier == window.earlier
                and not window.previous_facts
                and not window.previous_summaries
            )
        # A new arrival during extraction invalidates a quiet tail, even if its prefix survives.
        work = window.work
        if window.receipts is not None:
            targets = self.person_targets(connection, window.receipts)
            return (
                self.allows_scope(window.scope)
                and tuple(item.sequence for item in targets) == window.targets
                and self.with_context(connection, window.scope, targets) == window.messages
            )
        if work is None and progress(connection, partition_for(window.scope)).scan != window.start:
            return False
        messages, _, _ = self._window(
            window.scope,
            window.start,
            max(1, len(window.messages) + int(window.quiet_tail)),
            connection=connection,
        )
        if work is not None and not window.messages:
            return self.allows_scope(window.scope) and (
                not messages or messages[0].sequence > work.end
            )
        return (
            window.messages == messages
            and (not window.earlier or self.earlier_context(connection, window) == window.earlier)
            and self.allows_scope(window.scope)
        )

    def check_evidence(
        self,
        connection: Connection,
        scope: SummaryScope,
        evidence: SummaryEvidence,
    ) -> bool:
        """Check originals together so confirmation can still rely on a previous message."""
        if scope != WEB_PRIVATE_SCOPE:
            return bool(self.messages_for_image(connection, scope, evidence))
        if not self.timeline or not self._allowed_evidence(connection, scope, evidence):
            return False
        versions = []
        for sequence, message_id, paths in evidence.locations:
            row = self.timeline.platform_history.web_private_evidence(connection, sequence)
            if row is None or message_id != f"web:{sequence}" or paths:
                return False
            versions.append(source_revision(_web_material(row)))
        return not evidence.revisions or tuple(versions) == evidence.revisions

    def _allowed_evidence(
        self, connection: Connection, scope: SummaryScope, evidence: SummaryEvidence
    ) -> bool:
        if not self.allows_scope(scope) or not evidence.locations:
            return False
        resolve = self.index.summary_person_for_claim
        return evidence.person_id is None or (
            resolve is not None
            and resolve(connection, scope, evidence.sender_id) == evidence.person_id
        )

    def messages_for_image(
        self, conn: Connection, scope: SummaryScope, evidence: SummaryEvidence
    ) -> tuple[SummaryMessage, ...]:
        """Resolve the same authorized Inbox originals for V2 and image associations."""
        if (
            self.store is None
            or scope == WEB_PRIVATE_SCOPE
            or not self._allowed_evidence(conn, scope, evidence)
        ):
            return ()
        route, visibility = scope
        key = ConversationKey.from_scope_key(route)
        materials = []
        changed = False
        for sequence, message_id, paths in evidence.locations:
            message = self.store.summary_queries.summary_evidence(
                conn, key, VisibilityScope(visibility), sequence, message_id
            )
            if message is None:
                return ()
            material = self._context_message(conn, message)
            if paths and (not material.is_human or not set(paths) <= set(material.images)):
                return ()
            changed |= material.content != message.perception.content
            materials.append(material)
        if evidence.revisions and tuple(map(source_revision, materials)) != evidence.revisions:
            return ()
        # An image-only context can locate a direct quote, never supply the assertion.
        if any(not item.content for item in materials) and not (
            len(materials) == 2
            and materials[0].content
            and materials[0].quoted_message_id == materials[1].message_id
            and verified_image_positions(tuple(materials), evidence)
        ):
            return ()
        return tuple(materials) if not changed or evidence.supported_by(materials) else ()
