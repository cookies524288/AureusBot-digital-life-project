"""持久收件箱：按会话保留收到的感知和阅读状态。"""

import asyncio
import json
import logging
from collections.abc import Callable, Iterable
from contextlib import closing
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path
from sqlite3 import Connection
from sqlite3 import Row as Row
from threading import Lock

from aureus.common import Clock, SqliteStoreBase
from aureus.common.inbox_message_schema import USER_VISIBLE_MESSAGE, VISIBLE_INCOMING_INDEX
from aureus.common.sqlite import open_connection, read_only_connection, write_transaction
from aureus.common.subscriptions import Subscriptions
from aureus.common.write_queue import DatabaseWriteQueue, WritePriority
from aureus.memory.summary_work import discard_sources

from .inbox_attention_queries import InboxAttentionQueries
from .inbox_captions import CaptionMatch, ExpectedNote, PriorNote, save_attachment_note
from .inbox_queries import (
    _KEY,
    _MESSAGES,
    _PREVIEW_LENGTH,
    _SUMMARY_MESSAGE,
    _UNREAD,
    HEARD_LIMIT,
    ExclusionWatermark,
    InboxQueries,
    _affinity_projection,
    _attachment_data,
    _conversation,
    _conversation_affinity,
    _find_visible_message,
    _message,
)
from .inbox_queries import (
    USER_VISIBLE_INBOX_MESSAGE as USER_VISIBLE_INBOX_MESSAGE,
)
from .inbox_queries import (
    ConversationKey as ConversationKey,
)
from .inbox_queries import (
    InboxConversation as InboxConversation,
)
from .inbox_queries import (
    InboxImageNote as InboxImageNote,
)
from .inbox_queries import (
    InboxMessage as InboxMessage,
)
from .inbox_schema import initialize_inbox_schema
from .inbox_sent_media import InboxMediaQueries, insert_sent_media
from .inbox_sent_media import SentMedia as SentMedia
from .inbox_summary_queries import InboxSummaryQueries
from .perception import (
    MediaReference,
    MessageComponent,
    Perception,
    TrustLevel,
    VisibilityScope,
    same_image_source,
)


def _notify_media_change(
    subscribers: Subscriptions[Callable[[ConversationKey], None]], conversation: ConversationKey
) -> None:
    """A broken live viewer must not change the result of an already committed note."""
    for notify in subscribers.snapshot():
        try:
            notify(conversation)
        except Exception as error:
            logging.getLogger(__name__).warning(
                "收件箱媒体更新通知失败（%s）", type(error).__name__
            )


def _component_json(components: Iterable[MessageComponent]) -> str:
    def fields(entries: list[tuple[str, object]]) -> dict[str, object]:
        # Preserve the prior JSON shape for nested layers without generated image slots.
        return {k: v for k, v in entries if k not in ("media_slots", "forward_media_slots") or v}

    return json.dumps(
        [
            {k: v for k, v in asdict(item, dict_factory=fields).items() if v is not None}
            for item in components
        ],
        ensure_ascii=False,
    )


def _prepare_components(perception: Perception) -> str | Exception | None:
    """Freeze independent input. A reply needs the conversation's transaction snapshot."""
    if not perception.components:
        return "[]"
    try:
        if any(
            item.kind == "reply" and item.target_message_id is not None
            for item in perception.components
        ):
            return None
        return _component_json(perception.components)
    except Exception as error:
        # Excluded originals never consumed their components. Raise at the original
        # binding point only if the transaction still needs this value.
        return error


def _resolve_components(database: Connection, conversation_id: int, perception: Perception) -> str:
    resolved: list[MessageComponent] = []
    for component in perception.components:
        if component.kind == "reply" and component.target_message_id is not None:
            original = database.execute(
                """SELECT sender_id FROM inbox_messages WHERE conversation_id = ?
                AND message_id = ? AND visibility = ? AND direction IN ('incoming','outgoing')""",
                (conversation_id, component.target_message_id, perception.visibility),
            ).fetchone()
            if original is not None:
                component = replace(component, target_account_id=original["sender_id"] or None)
        resolved.append(component)
    return _component_json(resolved)


def _advance_read_range(database: Connection, conversation_id: int, confirmed: set[int]) -> None:
    candidates = database.execute(
        f"""SELECT m.id FROM inbox_messages m JOIN inbox_conversations c ON c.id = m.conversation_id
        WHERE c.id = ? AND {_UNREAD} ORDER BY m.id LIMIT ?""",
        (conversation_id, len(confirmed)),
    )
    adjacent: list[int] = []
    for row in candidates:
        message_id = row["id"]
        if message_id not in confirmed:
            break
        adjacent.append(message_id)
    if adjacent:
        database.execute(
            """UPDATE inbox_conversations SET first_read_id = COALESCE(first_read_id, ?),
            last_read_id = ? WHERE id = ?""",
            (adjacent[0], adjacent[-1], conversation_id),
        )


class InboxStore(SqliteStoreBase, InboxQueries, InboxMediaQueries):
    """Add, read-and-clear and heard writes share the optional foreground writer."""

    def __init__(
        self, path: Path, clock: Clock, *, write_queue: DatabaseWriteQueue | None = None
    ) -> None:
        super().__init__(path, write_queue=write_queue)
        self._path = self.db_path
        self._clock = clock
        self.summary_queries = InboxSummaryQueries(path)
        self.attention_queries = InboxAttentionQueries(path)
        self.media_changes = Subscriptions[Callable[[ConversationKey], None]]()
        self.on_image_message: Callable[[Connection, InboxMessage, int | None], None] | None = None
        self.on_image_note: (
            Callable[[Connection, int, int, InboxImageNote, str | None], None] | None
        ) = None
        with write_transaction(path, operation="inbox.schema") as database:
            initialize_inbox_schema(database)
            self.exclusions = ExclusionWatermark(database)
        self._water_lock = Lock()
        self._water = self.message_high_water()

    def committed_message_id(self) -> int:
        """Snapshot the inbox sequence without opening SQLite in a delivery callback."""
        with self._water_lock:
            return self._water

    def _message_committed(self, message: InboxMessage | None) -> None:
        if message is not None:
            # Writers without the shared queue can return out of commit order.
            with self._water_lock:
                self._water = max(self._water, message.id)

    def add(
        self, perception: Perception, *, sender_name: str = "", conversation_name: str = ""
    ) -> InboxMessage | None:
        """保存入站消息，重复投递返回 None。"""
        return self._add(perception, sender_name, conversation_name, "incoming")

    def add_delivered(
        self,
        perception: Perception,
        *,
        sender_name: str,
        sent_media: tuple[SentMedia, ...] = (),
        media_source: InboxMessage | None = None,
    ) -> InboxMessage | None:
        """Store confirmed outgoing messages and selected media without adding unread work."""
        return self._add(perception, sender_name, "", "outgoing", sent_media, media_source)

    @staticmethod
    def archive_chat_window(
        connection: Connection, conversation: ConversationKey, before_id: int, limit: int
    ) -> frozenset[int]:
        """Archive bot-visible originals without withdrawing them from local history (D433)."""
        rows = connection.execute(
            f"""UPDATE inbox_messages SET direction = 'archived'
                WHERE id IN (
                    SELECT id FROM inbox_messages
                    WHERE conversation_id = (SELECT id FROM inbox_conversations WHERE {_KEY})
                        AND id < ? AND direction IN ('incoming', 'outgoing')
                    ORDER BY id DESC LIMIT ?
                ) RETURNING id""",
            (*conversation.parameters(), before_id, limit),
        )
        return frozenset(row[0] for row in rows)

    def nearby_before(self, message: InboxMessage, limit: int) -> list[InboxMessage]:
        """只读同会话同可见性的近期相邻入站原件；这些旁白不再排入回复队列。"""
        at = (message.received_at or message.timestamp).timestamp()
        with read_only_connection(self._path) as database:
            rows = database.execute(
                f"""{_MESSAGES} WHERE {_KEY} AND m.visibility = ? AND m.direction = 'incoming'
                    AND m.trust != ? AND m.id < ? AND unixepoch(COALESCE(m.received_at,m.timestamp))
                    BETWEEN ? AND ? ORDER BY m.id DESC LIMIT ?""",
                (
                    *message.conversation.parameters(),
                    message.perception.visibility,
                    TrustLevel.UNVERIFIED,
                    message.id,
                    at - 300,
                    at,
                    limit,
                ),
            ).fetchall()
        return [_message(row) for row in reversed(rows)]

    def has_newer_incoming(self, key: ConversationKey, after_id: int) -> bool:
        """已有新来信时，旧正文后的附图不再打断当前会话。"""
        with read_only_connection(self._path) as database:
            return (
                database.execute(
                    "SELECT 1 FROM inbox_messages m JOIN inbox_conversations c "
                    f"ON m.conversation_id=c.id WHERE {_KEY} AND m.id>? "
                    "AND m.direction='incoming' LIMIT 1",
                    (*key.parameters(), after_id),
                ).fetchone()
                is not None
            )

    def recent_before_for_duel(self, message: InboxMessage, limit: int) -> list[InboxMessage]:
        """返回相邻同范围消息；自己的发言、撤回原件与普通来信都会中断斗图。"""
        with read_only_connection(self._path) as database:
            rows = database.execute(
                f"""{_MESSAGES} WHERE {_KEY} AND m.visibility = ? AND m.id < ?
                    AND m.direction != 'notice' ORDER BY m.id DESC LIMIT ?""",
                (
                    *message.conversation.parameters(),
                    message.perception.visibility,
                    message.id,
                    limit,
                ),
            ).fetchall()
        return [_message(row) for row in rows]

    def recent_non_notice(
        self, conversation: ConversationKey, visibility: VisibilityScope, limit: int
    ) -> list[InboxMessage]:
        """Return newest non-notice records for one conversation and visibility scope."""
        with read_only_connection(self._path) as database:
            rows = database.execute(
                f"""{_MESSAGES} WHERE {_KEY} AND m.visibility = ?
                    AND m.direction != 'notice' ORDER BY m.id DESC LIMIT ?""",
                (
                    *conversation.parameters(),
                    visibility,
                    limit,
                ),
            ).fetchall()
        return [_message(row) for row in rows]

    def mark_recalled(self, conversation: ConversationKey, platform_message_id: str) -> None:
        """记录平台消息撤回，支持通知先到且重复调用不改变收件箱水位。"""
        if not platform_message_id:
            return
        scope = conversation.language_scope_key()
        with write_transaction(self._path, operation="inbox.recalled") as database:
            database.execute(
                "INSERT OR IGNORE INTO inbox_history_exclusions VALUES (?, 'recalled', ?)",
                (scope, platform_message_id),
            )
            rows = database.execute(
                f"""UPDATE inbox_messages SET direction = 'recalled' WHERE conversation_id IN
                    (SELECT id FROM inbox_conversations WHERE {_KEY}) AND message_id = ?
                    RETURNING id, {USER_VISIBLE_MESSAGE} AS visible""",
                (*conversation.parameters(), platform_message_id),
            ).fetchall()
            ids = [row[0] for row in rows]
            discard_sources(
                database, "inbox", ids, self._clock.now(), "withdrawn", image_owner=scope
            )
            revision = self.exclusions.read(database)
        self.exclusions.committed(revision)
        if any(row["visible"] for row in rows):
            _notify_media_change(self.media_changes, conversation)

    def archive(
        self, perception: Perception, *, sender_name: str, conversation_name: str, notice: bool
    ) -> InboxMessage | None:
        """只保存平台事件，不进入未读、特别关心和回复流程。"""
        direction = "notice" if notice else "archived"
        return self._add(perception, sender_name, conversation_name, direction)

    def _add(
        self,
        perception: Perception,
        sender_name: str,
        conversation_name: str,
        direction: str,
        sent_media: tuple[SentMedia, ...] = (),
        media_source: InboxMessage | None = None,
    ) -> InboxMessage | None:
        key = ConversationKey.from_perception(perception)
        route = perception.route
        assert route is not None
        received_at = self._clock.now()
        timestamp = received_at
        source_timestamp = perception.source_timestamp
        if source_timestamp is not None:
            try:
                timestamp = datetime.fromtimestamp(source_timestamp, UTC)
            except (OSError, OverflowError, ValueError):
                source_timestamp = None
        fallback = f"群 {key.recipient_id}" if key.kind == "group" else key.recipient_id
        scope = key.language_scope_key()
        attachments = json.dumps([_attachment_data(item) for item in perception.attachments])
        received_text = received_at.isoformat()
        timestamp_text = received_text if timestamp is received_at else timestamp.isoformat()
        prepared = _prepare_components(perception)

        def insert(database: Connection) -> InboxMessage | None:
            if (
                database.execute(
                    "SELECT 1 FROM inbox_history_exclusions "
                    "WHERE scope=? AND source IN ('platform','recalled') AND source_key=?",
                    (scope, route.message_id),
                ).fetchone()
                is not None
            ):
                return None
            conversation_id, _ = database.execute(
                """INSERT INTO inbox_conversations
                (platform, account_id, kind, recipient_id, temporary_group_id, name)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT (platform, account_id, kind, recipient_id, temporary_group_id)
                DO UPDATE SET name = CASE WHEN ? = '' THEN name ELSE excluded.name END
                RETURNING id, name""",
                (*key.parameters(), conversation_name or fallback, conversation_name),
            ).fetchone()
            if isinstance(prepared, Exception):
                raise prepared
            components = (
                _resolve_components(database, conversation_id, perception)
                if prepared is None
                else prepared
            )
            added = database.execute(
                """INSERT INTO inbox_messages (id, conversation_id, message_id, sender_id,
                sender_name, content, visibility, trust, mentioned, quoted_message_id,
                source_timestamp, source_message_id, timestamp, received_at, attachments,
                direction, components, sender_group_title, sender_group_level, sender_nickname)
                VALUES ((SELECT high_water + 1 FROM inbox_message_sequence WHERE id=1),
                        ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (conversation_id, message_id) DO NOTHING RETURNING id""",
                (
                    conversation_id,
                    route.message_id,
                    perception.sender_id,
                    sender_name
                    or (perception.sender_group_card if key.kind == "group" else None)
                    or perception.sender_nickname
                    or perception.sender_id,
                    perception.content,
                    perception.visibility,
                    perception.trust,
                    perception.mentioned,
                    perception.quoted_message_id,
                    source_timestamp,
                    perception.source_message_id,
                    timestamp_text,
                    received_text,
                    attachments,
                    direction,
                    components,
                    perception.sender_group_title,
                    perception.sender_group_level,
                    perception.sender_nickname,
                ),
            ).fetchone()
            if added is None:
                return None
            if sent_media:
                insert_sent_media(
                    database,
                    conversation_id,
                    added["id"],
                    perception,
                    direction,
                    sent_media,
                    media_source,
                )
            row = database.execute(f"{_MESSAGES} WHERE m.id = ?", (added["id"],)).fetchone()
            assert row is not None
            message = _message(row)
            if (
                self.on_image_message
                and direction in ("incoming", "outgoing")
                and (sent_media or perception.attachments or perception.has_shared_content)
            ):
                self.on_image_message(database, message, None)
            return message

        if self._write_queue is not None:
            return self._write_queue.submit(
                "inbox.add", WritePriority.FOREGROUND, insert, after_commit=self._message_committed
            ).result()
        with write_transaction(self._path, operation="inbox.add") as database:
            result = insert(database)
        self._message_committed(result)
        return result

    def enrich_forwards(
        self, original: InboxMessage, updated: Perception, *, current: Callable[[], bool]
    ) -> bool:
        """Attach resolved data without changing arrival, read or exclusion state (D452)."""
        components = _component_json(updated.components)
        attachments = json.dumps([_attachment_data(item) for item in updated.attachments])
        with write_transaction(self._path, operation="inbox.enrich_forwards") as database:
            # D496: different child resolutions can leave identical folded previews.
            row = self.get_learning_original(original.conversation, original.id, database)
            if row is None or row.perception != original.perception or not current():
                return False
            # The trigger invalidates arbitrary edits. Carry only existing associations
            # across a verified forward expansion inside this same transaction.
            retained = []
            if updated != row.perception and same_image_source(updated, row.perception):
                retained = database.execute(
                    "DELETE FROM inbox_sent_media WHERE source_inbox_id=? RETURNING *",
                    (original.id,),
                ).fetchall()
            database.execute(
                """UPDATE inbox_messages SET content=?, components=?, attachments=?
                   WHERE id=?""",
                (updated.content, components, attachments, original.id),
            )
            if retained:
                database.executemany(
                    "INSERT INTO inbox_sent_media VALUES(?,?,?,?,?,?,?,?)", retained
                )
            if (
                self.on_image_message
                and updated != original.perception
                and same_image_source(updated, original.perception)
            ):
                self.on_image_message(
                    database, replace(row, perception=updated), len(original.perception.attachments)
                )
            return True

    def rename(
        self, conversation: ConversationKey, name: str, *, current: Callable[[], bool] | None = None
    ) -> None:
        """Check a delayed name inside the same write gate used by incoming messages."""
        with write_transaction(self._path, operation="inbox.rename") as database:
            if current is not None and not current():
                return
            database.execute(
                f"UPDATE inbox_conversations SET name = ? WHERE {_KEY}",
                (name, *conversation.parameters()),
            )

    def list_conversations(
        self,
        *,
        visible_to_user: bool = False,
        include_preview: bool = False,
        include_affinity: bool = False,
    ) -> list[InboxConversation]:
        """按最后收到消息的顺序列出会话，最近的在前。"""
        return self._list_conversations(
            only_unread=False,
            visible_to_user=visible_to_user,
            include_preview=include_preview,
            include_affinity=include_affinity,
        )

    def list_unread_conversations(self) -> list[InboxConversation]:
        """列出仍有未读的会话，各会话按最早未读的入箱序号排列。"""
        return self._list_conversations(only_unread=True)

    def _list_conversations(
        self,
        *,
        only_unread: bool,
        visible_to_user: bool = False,
        include_preview: bool = False,
        include_affinity: bool = False,
    ) -> list[InboxConversation]:
        visibility = f" AND {USER_VISIBLE_INBOX_MESSAGE}" if visible_to_user else ""
        # A sent or recalled row cannot make the same unread originals fresh again.
        latest_filter = f" AND {_UNREAD}" if only_unread else visibility
        affinity_projection = _affinity_projection(visibility) if include_affinity else ""
        first_unread = f"""(
            SELECT m.id FROM inbox_messages m
            WHERE m.conversation_id = c.id AND {_UNREAD}{visibility}
            ORDER BY m.id LIMIT 1
        )"""
        # D404: SQLite otherwise scans the wider index and tests visibility on every unread row.
        count_index = f" INDEXED BY {VISIBLE_INCOMING_INDEX}" if visible_to_user else ""
        unread_count = f"""(
            SELECT COUNT(*) FROM inbox_messages m{count_index}
            WHERE m.conversation_id = c.id AND {_UNREAD}{visibility}
        )"""
        condition = (
            f"WHERE {first_unread} IS NOT NULL ORDER BY {first_unread}"
            if only_unread
            else "ORDER BY m.id DESC"
        )
        avatar_projection = (
            f""", (
                SELECT m.id FROM inbox_messages m
                WHERE m.conversation_id = c.id AND m.sender_id = c.recipient_id
                  AND m.sender_id != c.account_id AND m.direction IN ('incoming', 'archived')
                  AND c.platform = 'qq' AND c.kind = 'private' AND c.temporary_group_id = ''
                  {visibility}
                ORDER BY m.id DESC LIMIT 1
            ) AS avatar_message_id"""
            if visible_to_user
            else ""
        )
        preview_projection = (
            f""", CASE WHEN m.direction = 'archived' AND {int(not visible_to_user)} THEN ''
                WHEN m.direction = 'recalled' THEN '[消息已撤回]'
                WHEN c.kind = 'group' AND m.direction IN ('incoming', 'archived')
                     AND m.sender_name != ''
                THEN substr(m.sender_name || '：' || m.content, 1, {_PREVIEW_LENGTH + 1})
                ELSE substr(m.content, 1, {_PREVIEW_LENGTH + 1})
                END AS preview"""
            if visible_to_user or include_preview
            else ""
        )
        with closing(open_connection(self._path)) as database:
            rows = database.execute(
                f"SELECT c.*, {unread_count} AS unread_count, m.id AS last_message_id, m.timestamp"
                f"{preview_projection}{avatar_projection}{affinity_projection}"
                " FROM inbox_conversations c"
                " JOIN inbox_messages m ON m.id = (SELECT m.id FROM inbox_messages m"
                f" WHERE m.conversation_id = c.id{latest_filter} ORDER BY m.id DESC LIMIT 1)"
                f" {condition}"
            ).fetchall()
        conversations = []
        for row in rows:
            preview = " ".join(row["preview"].split()) if visible_to_user or include_preview else ""
            if not visible_to_user and "[合并转发引文开始" in preview:
                preview = preview.partition("[合并转发引文开始")[0] + "[合并转发] …"
            if len(preview) > _PREVIEW_LENGTH:
                preview = preview[: _PREVIEW_LENGTH - 1] + "…"
            conversations.append(
                InboxConversation(
                    _conversation(row),
                    row["name"],
                    row["unread_count"],
                    row["last_message_id"],
                    datetime.fromisoformat(row["timestamp"]),
                    preview or None,
                    row["avatar_message_id"] if visible_to_user else None,
                    _conversation_affinity(row["affinity_evidence"]) if include_affinity else 0,
                )
            )
        return conversations

    def visible_conversation_keys(self) -> list[ConversationKey]:
        """只读取得网页可见会话键，调用方仍需核对账号和路由权限。"""
        with read_only_connection(self._path) as database:
            rows = database.execute(f"""
                SELECT c.* FROM inbox_conversations c WHERE EXISTS (
                    SELECT 1 FROM inbox_messages m WHERE m.conversation_id = c.id
                    AND {USER_VISIBLE_INBOX_MESSAGE}
                )
            """)
            return [_conversation(row) for row in rows]

    def visible_conversation_names(self, keys: Iterable[ConversationKey]) -> dict[str, str]:
        """只查指定会话的网页可见名称，不展开消息列表。"""
        with read_only_connection(self._path) as database:
            names = {}
            for key in keys:
                row = database.execute(
                    f"""SELECT c.name FROM inbox_conversations c WHERE {_KEY} AND EXISTS (
                        SELECT 1 FROM inbox_messages m WHERE m.conversation_id = c.id
                        AND {USER_VISIBLE_INBOX_MESSAGE}
                    )""",
                    key.parameters(),
                ).fetchone()
                if row is not None:
                    names[key.language_scope_key()] = row["name"]
            return names

    def list_messages(
        self,
        conversation: ConversationKey,
        *,
        before_id: int | None = None,
        limit: int = 50,
        offset: int = 0,
        visible_to_user: bool = False,
    ) -> list[InboxMessage]:
        """按收件箱序号倒序读取一页，游标边界不重复。"""
        visibility = f"AND {USER_VISIBLE_INBOX_MESSAGE}" if visible_to_user else ""
        with closing(open_connection(self._path)) as database:
            rows = database.execute(
                f"{_MESSAGES} WHERE {_KEY} {visibility} AND (? IS NULL OR m.id < ?) "
                "ORDER BY m.id DESC LIMIT ? OFFSET ?",
                (*conversation.parameters(), before_id, before_id, limit, offset),
            ).fetchall()
        return [_message(row) for row in rows]

    def count_visible_messages(self, conversation: ConversationKey) -> int:
        """统计完整路由中可供网页读取的规范原件。"""
        with read_only_connection(self._path) as database:
            return int(
                database.execute(
                    f"SELECT COUNT(*) FROM inbox_messages m JOIN inbox_conversations c "
                    f"ON c.id = m.conversation_id WHERE {_KEY} AND {USER_VISIBLE_INBOX_MESSAGE}",
                    conversation.parameters(),
                ).fetchone()[0]
            )

    def last_incoming(
        self, key: ConversationKey, *, read_only: bool = False
    ) -> InboxMessage | None:
        """回看只认指定会话的真实来信；可要求它已被接收者读过。"""
        read = f" AND NOT ({_UNREAD})" if read_only else ""
        with read_only_connection(self._path) as database:
            row = database.execute(
                f"{_MESSAGES} WHERE {_KEY} AND m.direction='incoming'{read} "
                "ORDER BY m.id DESC LIMIT 1",
                key.parameters(),
            ).fetchone()
        return _message(row) if row else None

    def list_read_history(
        self,
        conversation: ConversationKey,
        visibility: VisibilityScope,
        *,
        before_id: int | None,
        keyword: str | None,
        limit: int,
        since: datetime | None = None,
    ) -> list[InboxMessage]:
        """读取同一可见范围内连续已读的来信与实际送达的回信，不改变水位。"""
        with read_only_connection(self._path) as database:
            rows = database.execute(
                f"""{_MESSAGES} WHERE {_KEY} AND {_SUMMARY_MESSAGE} AND NOT ({_UNREAD})
                    AND m.visibility = ? AND (? IS NULL OR m.id < ?)
                    AND (? IS NULL OR m.timestamp >= ?)
                    AND (? IS NULL OR instr(lower(m.content), lower(?)) > 0 OR EXISTS (
                        SELECT 1 FROM json_each(m.image_notes) n
                        WHERE n.value ->> '$[0]' IN (
                            'vlm','vlm_direct','vlm_exact','voice','document','video')
                        AND instr(lower(n.value ->> '$[1]'), lower(?)) > 0
                        AND NOT EXISTS (
                            SELECT 1 FROM json_each(m.attachments) a
                            WHERE CAST(a.key AS TEXT) = n.key
                            AND coalesce(a.value->>'$[4]', '') != ''
                            AND EXISTS (SELECT 1 FROM json_each(m.components) p
                                        WHERE p.value->>'$.kind' IN ('forward','card')))))
                    ORDER BY m.id DESC LIMIT ?""",
                (
                    *conversation.parameters(),
                    visibility,
                    before_id,
                    before_id,
                    since.isoformat() if since else None,
                    since.isoformat() if since else None,
                    keyword,
                    keyword,
                    keyword,
                    limit,
                ),
            )
            return [_message(row, history_notes=True) for row in rows]

    def get_visible_message(
        self,
        conversation: ConversationKey,
        identifier: int,
    ) -> InboxMessage | None:
        """用会话完整路由和原件序号读取可见消息；不推进未读进度。"""
        with read_only_connection(self._path) as database:
            row = _find_visible_message(database, conversation, identifier)
        return _message(row) if row is not None else None

    def get_learning_original(
        self, conversation: ConversationKey, identifier: int, connection: Connection | None = None
    ) -> InboxMessage | None:
        """供学习来源复核读取入站原件，包括不对网页公开的私聊。"""
        if connection is None:
            with read_only_connection(self._path) as database:
                return self.get_learning_original(conversation, identifier, database)
        row = connection.execute(
            f"{_MESSAGES} WHERE {_KEY} AND m.id = ? AND m.direction = 'incoming'",
            (*conversation.parameters(), identifier),
        ).fetchone()
        return _message(row) if row is not None else None

    def get_visible_image(
        self, conversation: ConversationKey, identifier: int, position: int
    ) -> tuple[Perception, MediaReference, InboxImageNote | None] | None:
        """从同一原件快照取附件及已有图注，不读图片字节。"""
        snapshot = self.get_visible_attachment(conversation, identifier, position)
        return snapshot if snapshot is not None and snapshot[1].kind == "image" else None

    def save_image_note(
        self,
        identifier: int,
        source: Perception,
        position: int,
        note: InboxImageNote,
        *,
        expected_note: ExpectedNote = PriorNote.UNSPECIFIED,
        match: CaptionMatch | None = None,
        digest: str | None = None,
        allows: Callable[[ConversationKey], bool] | None = None,
    ) -> bool:
        """Notify observers only after both originals and any prior note are verified."""
        saved = save_attachment_note(
            self._path,
            identifier,
            source,
            position,
            note,
            expected_note,
            match,
            digest,
            allows,
            self.on_image_note,
        )
        if saved:
            _notify_media_change(self.media_changes, ConversationKey.from_perception(source))
        return saved

    def list_unread(self, conversation: ConversationKey, *, limit: int = 50) -> list[InboxMessage]:
        """从最早的未读开始读取一批。"""
        with closing(open_connection(self._path)) as database:
            rows = database.execute(
                f"{_MESSAGES} WHERE {_KEY} AND {_UNREAD} ORDER BY m.id LIMIT ?",
                (*conversation.parameters(), limit),
            ).fetchall()
        return [_message(row) for row in rows]

    def read_window(self, conversation: ConversationKey, *, limit: int) -> list[InboxMessage]:
        """从最早的未读开始读取一批，并在同一事务内推进到本批最后一条。"""
        with write_transaction(self._path, operation="inbox.read_window") as database:
            rows = database.execute(
                f"{_MESSAGES} WHERE {_KEY} AND {_UNREAD} ORDER BY m.id LIMIT ?",
                (*conversation.parameters(), limit),
            ).fetchall()
            if not rows:
                return []
            messages = [_message(row) for row in rows]
            database.execute(
                f"""UPDATE inbox_conversations SET last_read_id = ?,
                first_read_id = COALESCE(first_read_id, (SELECT MIN(m.id) FROM inbox_messages m
                    WHERE m.conversation_id = inbox_conversations.id AND m.direction = 'incoming'))
                WHERE {_KEY}""",
                (messages[-1].id, *conversation.parameters()),
            )
            return messages

    def latest_unread(self, conversation: ConversationKey, limit: int) -> list[InboxMessage]:
        """取得进房时的消息快照，确认进入前不改变水位。"""
        with read_only_connection(self._path) as database:
            rows = database.execute(
                f"{_MESSAGES} WHERE {_KEY} AND {_UNREAD} ORDER BY m.id DESC LIMIT ?",
                (*conversation.parameters(), limit),
            ).fetchall()
        return [_message(row) for row in reversed(rows)]

    def confirm_read_through(self, conversation: ConversationKey, through: int) -> None:
        """已接手的快照推进连续水位，不清除后来到达的消息。"""
        with write_transaction(self._path, operation="inbox.confirm_read_through") as database:
            database.execute(
                f"""UPDATE inbox_conversations SET last_read_id = ?, first_read_id = COALESCE(
                    first_read_id, (SELECT MIN(m.id) FROM inbox_messages m
                    WHERE m.conversation_id = inbox_conversations.id AND m.direction = 'incoming'
                    AND m.id <= ?)) WHERE {_KEY} AND COALESCE(last_read_id, 0) < ?""",
                (through, through, *conversation.parameters(), through),
            )

    def read_latest_and_clear(
        self, conversation: ConversationKey, *, limit: int, through: int | None = None
    ) -> list[InboxMessage]:
        """读取最新的 limit 条未读，并在同一事务内清空该会话的全部未读（D145）。

        大群消息来得比心跳快，从最早未读逐批追赶会让水位永远落在后面；这里只取最新一批，
        水位直接推到当前最大入站消息，更早没读到的直接标已读丢弃，下一轮从新未读开始。
        丢弃不等于删除：消息仍在收件箱里，已读历史仍可查询（D145 第四条）。

        Args:
            conversation: 完整会话路由。
            limit: 本次最多返回几条未读。
            through: 可选的查询快照上界；清空时保留更新的来信。

        Returns:
            最新的至多 limit 条未读，按入箱序号升序（时间顺序）；没有未读时返回空列表。
        """
        if limit == 0:
            return []
        eligibility = f"{_KEY} AND {_UNREAD} AND (? IS NULL OR m.id <= ?)"
        arguments = (*conversation.parameters(), through, through)
        with read_only_connection(self._path) as database:
            if not database.execute(
                "SELECT 1 FROM inbox_messages m JOIN inbox_conversations c "
                f"ON c.id = m.conversation_id WHERE {eligibility} LIMIT 1",
                arguments,
            ).fetchall():
                return []

        def read_and_clear(database: Connection) -> list[InboxMessage]:
            rows = database.execute(
                f"{_MESSAGES} WHERE {eligibility} ORDER BY m.id DESC LIMIT ?",
                (*arguments, limit),
            ).fetchall()
            if not rows:
                return []
            messages = [_message(row) for row in reversed(rows)]
            database.execute(
                f"""UPDATE inbox_conversations SET last_read_id = ?,
                    first_read_id = COALESCE(first_read_id, (SELECT MIN(m.id) FROM inbox_messages m
                    WHERE m.conversation_id = inbox_conversations.id AND m.direction = 'incoming'))
                WHERE {_KEY}""",
                (rows[0]["id"], *conversation.parameters()),
            )
            return messages

        return self.run_queued_write("inbox.read_latest_and_clear", read_and_clear)

    @property
    def database_path(self) -> Path:
        """平台保留策略需要与原件、旧时间线及关联缓存使用同一事务。"""
        return self._path

    def mark_read(self, ids: Iterable[int]) -> None:
        """把已确认且相邻的消息计入连续已读范围，保留中间的未读。"""
        confirmed = set(ids)
        if not confirmed:
            return
        selection = f"""SELECT DISTINCT m.conversation_id
            FROM inbox_messages m JOIN inbox_conversations c ON c.id = m.conversation_id
            WHERE m.id IN (SELECT value FROM json_each(?)) AND {_UNREAD}"""
        arguments = (json.dumps(sorted(confirmed)),)
        with read_only_connection(self._path) as database:
            if not database.execute(selection + " LIMIT 1", arguments).fetchall():
                return
        with write_transaction(self._path, operation="inbox.mark_read") as database:
            conversations = database.execute(selection, arguments).fetchall()
            for conversation in conversations:
                _advance_read_range(database, conversation["conversation_id"], confirmed)

    async def async_mark_read(self, ids: Iterable[int]) -> None:
        """在线程中推进已读水位，不把连接带出该线程。"""
        await asyncio.to_thread(self.mark_read, tuple(ids))

    def note_heard(self, identifiers: Iterable[int]) -> None:
        """Record actual intake in order, independently of the read cursor (D421)."""
        ids = tuple(identifiers)
        if not ids:
            return

        def record(database: Connection) -> None:
            database.execute(
                """INSERT INTO inbox_heard (message_id)
                SELECT m.id FROM json_each(?) item
                CROSS JOIN inbox_messages m ON m.id = item.value
                CROSS JOIN inbox_conversations c ON c.id = m.conversation_id
                WHERE c.platform = 'qq' AND m.direction = 'incoming' ORDER BY item.key
                ON CONFLICT(message_id) DO NOTHING""",
                (json.dumps(ids),),
            )
            database.execute(
                """DELETE FROM inbox_heard WHERE rowid < (
                   SELECT rowid FROM inbox_heard ORDER BY rowid DESC LIMIT 1 OFFSET ?)""",
                (HEARD_LIMIT - 1,),
            )

        self.run_queued_write("inbox.heard", record)

    async def async_note_heard(self, identifiers: Iterable[int]) -> None:
        """Record a concrete intake without blocking the heartbeat."""
        await asyncio.to_thread(self.note_heard, tuple(identifiers))
