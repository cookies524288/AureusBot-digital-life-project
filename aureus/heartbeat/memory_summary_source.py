"""把已授权的平台原件适配为总结窗口与只读证据。"""

from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import datetime, timedelta
from sqlite3 import Connection

from aureus.common import Clock
from aureus.common.web_identity import WEB_CHANNEL_NAME, WEB_USER_ID
from aureus.heartbeat.inbox_queries import authored_text
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore
from aureus.heartbeat.perception import TrustLevel, VisibilityScope
from aureus.memory import MemoryIndex, SummaryMessage, SummaryScope, SummaryWindow
from aureus.memory.summary_protocol import SummaryEvidence
from aureus.people import PeopleDirectory
from aureus.timeline import ActorType, TimelineDatabase, TimelineRecord

WEB_PRIVATE_SCOPE: SummaryScope = (f"{WEB_CHANNEL_NAME}:{WEB_USER_ID}", VisibilityScope.USER_ONLY)
VISIBLE_SUMMARY_SCOPES = (VisibilityScope.USER_ONLY, VisibilityScope.GROUP, VisibilityScope.PUBLIC)
# D401 lets quiet conversations finish a short window during nighttime checks.
_QUIET_INTERVAL = timedelta(hours=1)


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


def _material(message: InboxMessage) -> SummaryMessage:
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
    return SummaryMessage(
        message.id,
        route.message_id,
        perception.sender_id,
        message.bot_sender_name,
        authored_text(perception),
        human,
        quoted_message_id=perception.quoted_message_id,
        images=tuple(map(str, positions)),
        image_context=tuple(
            (str(index), perception.attachments[index].file_id, note.value)
            for index in positions
            if human
            and message.attachment_notes
            and (note := message.attachment_notes[index]) is not None
            and note.source == "vlm"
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
        self._clock = clock
        self.allows: Callable[[ConversationKey], bool] | None = None
        self.web_enabled: Callable[[], bool] | None = None

    def next_window(
        self, size: int, retry_after: Mapping[SummaryScope, datetime] | None = None
    ) -> SummaryWindow | None:
        """Choose the oldest ready scope, rotating rejected windows behind pending work."""
        return self.scan_windows(size, retry_after)[0]

    def scan_windows(
        self, size: int, retry_after: Mapping[SummaryScope, datetime] | None
    ) -> tuple[SummaryWindow | None, datetime | None]:
        """Return the selected window or the earliest quiet-tail deadline from this scan."""
        store, timeline = self.store, self.timeline
        now = self._clock.now()
        scopes: list[SummaryScope] = (
            [
                (key.language_scope_key(), visibility)
                for key, visibility in store.summary_queries.summary_scopes()
                if self.allows is not None and self.allows(key)
            ]
            if store is not None and self.allows is not None
            else []
        )
        if timeline is not None and self.allows_scope(WEB_PRIVATE_SCOPE):
            scopes.append(WEB_PRIVATE_SCOPE)
        earliest: tuple[datetime, SummaryWindow] | None = None
        quiet_until = None
        # Share the connection, without pinning a stale snapshot across the full scan.
        with self.index.read_connection() as connection:
            for scope in scopes:
                retry_at = retry_after.get(scope) if retry_after else None
                if retry_at is not None and now < retry_at:
                    continue
                start = self.index.summary_cursor(connection, scope)
                messages, first, last = self._window(scope, start, size, connection=connection)
                if first is None or last is None:
                    continue
                partial = len(messages) < size
                if partial and now - last < _QUIET_INTERVAL:
                    deadline = last + _QUIET_INTERVAL
                    if quiet_until is None or deadline < quiet_until:
                        quiet_until = deadline
                    continue
                # A busy thought slot can delay the very next scan beyond the cooldown.
                ready_since = retry_at or first
                if earliest is None or ready_since < earliest[0]:
                    earliest = (
                        ready_since,
                        SummaryWindow(scope, start, messages, quiet_tail=partial),
                    )
            if earliest is not None and self.allows_scope(earliest[1].scope):
                window = earliest[1]
                start, summaries, facts = self.index.summary_reference(window.scope)
                if (
                    start == window.start
                    and self.check_window(connection, window)
                    and self.index.summary_cursor(connection, window.scope) == start
                ):
                    return replace(window, previous_summaries=summaries, previous_facts=facts), None
        return None, quiet_until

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
        return tuple(map(_material, messages)), messages[0].timestamp, last

    def current_window(self, window: SummaryWindow) -> bool:
        """Recheck current messages and the selected background in one snapshot."""
        with self.index.read_connection() as connection:
            connection.execute("BEGIN")
            return self.check_window(connection, window) and self.index.summary_reference(
                window.scope, connection=connection
            ) == (window.start, window.previous_summaries, window.previous_facts)

    def check_window(self, connection: Connection, window: SummaryWindow) -> bool:
        """在提交事务内确认仍是同一批当前获准原件。"""
        # A new arrival during extraction invalidates a quiet tail, even if its prefix survives.
        messages, _, _ = self._window(
            window.scope,
            window.start,
            len(window.messages) + int(window.quiet_tail),
            connection=connection,
        )
        return window.messages == messages and self.allows_scope(window.scope)

    def check_evidence(
        self,
        connection: Connection,
        scope: SummaryScope,
        evidence: SummaryEvidence,
    ) -> bool:
        """Check originals together so confirmation can still rely on a previous message."""
        if not self.allows_scope(scope) or not evidence.locations:
            return False
        if scope == WEB_PRIVATE_SCOPE and self.timeline is not None:
            return all(
                message_id == f"web:{sequence}"
                and not paths
                and self.timeline.platform_history.web_private_evidence(connection, sequence)
                is not None
                for sequence, message_id, paths in evidence.locations
            )
        if self.store is None:
            return False
        route, visibility = scope
        key = ConversationKey.from_scope_key(route)
        materials = []
        changed = False
        for sequence, message_id, paths in evidence.locations:
            message = self.store.summary_queries.summary_evidence(
                connection, key, VisibilityScope(visibility), sequence, message_id
            )
            if message is None:
                return False
            material = _material(message)
            if not material.content or (
                paths and (not material.is_human or not set(paths) <= set(material.images))
            ):
                return False
            changed |= material.content != message.perception.content
            materials.append(material)
        return not changed or evidence.supported_by(materials)
