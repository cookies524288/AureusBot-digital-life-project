"""按原始读权和精确路由读取旧时间线消息，不改写时间线。"""

import json
from collections.abc import Iterator
from contextlib import closing, suppress
from datetime import UTC, datetime
from pathlib import Path
from sqlite3 import Connection, Row

from aureus.common.sqlite import open_connection
from aureus.common.web_identity import WEB_CHANNEL_NAME, WEB_USER_ID

from .models import ActorType, TimelineRecord, VisibilityScope

_METADATA = "CASE WHEN json_valid(metadata) THEN metadata ELSE '{}' END"
_BASE = f"""
    SELECT id, timestamp, actor_type, actor_id, event_type, content, visibility,
           {_METADATA} AS details
    FROM timeline WHERE event_type = 'message' AND visibility IN ('user_only', 'group', 'public')
"""
_PLATFORM_ROWS = f"""
WITH candidates AS ({_BASE}), routed AS (
    SELECT *, details ->> '$.channel' AS platform,
           details ->> '$.account_id' AS account, details ->> '$.message_type' AS kind,
           details ->> '$.recipient_id' AS recipient, details ->> '$.temporary_group_id' AS temp,
           details ->> '$.message_id' AS message_key
    FROM candidates WHERE details ->> '$.channel' IN ('qq', 'web', 'terminal')
), classified AS (
    SELECT *, CASE WHEN platform = 'qq' AND typeof(account) = 'text' AND account != ''
        AND typeof(recipient) = 'text' AND recipient != ''
        AND (
            (kind = 'group' AND temp IS NULL)
            OR (kind = 'private' AND (
                json_type(details, '$.temporary_group_id') = 'null'
                OR (typeof(temp) = 'text' AND temp != '')
            ))
        ) THEN 1 ELSE 0 END AS has_route
    FROM routed WHERE details ->> '$.inbox_message_id' IS NULL
)
"""

type LegacyRoute = tuple[str, str, str, str, str | None]

# A clear can only refer to older records. Recent pages therefore need only the
# checkpoint index range after the first record on the page (D433).
CLEARED_CHAT_IDS = """
    SELECT hidden.value FROM timeline AS checkpoint,
        json_each(checkpoint.metadata, '$.cleared_chat_ids') AS hidden
    WHERE checkpoint.event_type = 'working_memory_checkpoint'
        AND checkpoint.id > :after AND hidden.type = 'integer'
"""

_WEB_PRIVATE = """
WITH records AS NOT MATERIALIZED (
    SELECT id, timestamp, actor_type, actor_id, event_type, content, visibility,
           CASE WHEN json_valid(metadata) THEN metadata ELSE '{}' END AS details
    FROM timeline
    WHERE visibility = 'user_only' AND event_type IN ('message', 'reply_delivered')
) SELECT record.* FROM records record WHERE record.details ->> '$.channel' = :channel
    AND NOT COALESCE(record.details ->> '$.outbox_internal', 0)
    AND (
        (record.event_type = 'message' AND record.actor_type = 'user'
         AND record.actor_id = :account AND record.details ->> '$.trust' = 'verified_user'
         AND record.details ->> '$.account_id' IS NULL
         AND record.details ->> '$.inbox_message_id' IS NULL)
        OR (record.event_type = 'reply_delivered' AND record.actor_type = 'me' AND EXISTS (
            SELECT 1 FROM records draft WHERE draft.id = record.details ->> '$.reply_id'
                AND draft.event_type = 'message' AND draft.actor_type = 'me'
                AND draft.details ->> '$.channel' = :channel
                AND draft.details ->> '$.to_user' = 1
                AND draft.details ->> '$.account_id' IS NULL
        ))
    )
"""


def _record(row: Row) -> TimelineRecord:
    details = json.loads(row["details"])
    timestamp = datetime.fromisoformat(row["timestamp"])
    source = details.get("source_timestamp")
    if type(source) is int:
        with suppress(OSError, OverflowError, ValueError):
            timestamp = datetime.fromtimestamp(source, UTC)
    return TimelineRecord(
        id=row["id"],
        timestamp=timestamp,
        actor_type=ActorType(row["actor_type"]),
        actor_id=row["actor_id"],
        event_type=row["event_type"],
        content=row["content"],
        visibility=VisibilityScope(row["visibility"]),
        metadata=details,
    )


class LegacyPlatformHistory:
    """从时间线提供有边界的旧消息页和原路由目录。"""

    def __init__(self, path: Path) -> None:
        self._path = path

    def shares_database(self, path: Path) -> bool:
        """清理预览和确认只能在平台原件所在的同一个数据库中进行。"""
        return self._path.resolve() == path.resolve()

    def high_water(self, connection: Connection) -> int:
        """取得同一事务中的当前追加水位，不读取任何正文。"""
        return int(connection.execute("SELECT COALESCE(MAX(id),0) FROM timeline").fetchone()[0])

    def retention_candidates(
        self,
        connection: Connection,
        route: LegacyRoute,
        visibility: VisibilityScope,
        cutoff_epoch: float,
        high_water: int,
    ) -> list[tuple[int, str | None]]:
        """保留旧入站记录的定位；从不修改时间线或打开未归类历史。"""
        if route[0] != "qq":
            return []
        scope = "has_route AND account = ? AND kind = ? AND recipient = ? AND temp IS ?"
        rows = connection.execute(
            f"""{_PLATFORM_ROWS} SELECT id, message_key FROM classified WHERE {scope}
                AND (typeof(message_key) != 'text' OR message_key = '' OR id IN (
                    SELECT MIN(id) FROM classified WHERE {scope} AND id <= ? GROUP BY message_key))
                AND id <= ? AND actor_type IN ('user', 'person') AND visibility = ?
                AND CASE WHEN typeof(details ->> '$.source_timestamp') = 'integer'
                  AND datetime(details ->> '$.source_timestamp', 'unixepoch') IS NOT NULL
                    THEN details ->> '$.source_timestamp'
                    ELSE unixepoch(timestamp, 'subsec') END < ?
                AND unixepoch(timestamp, 'subsec') < ? ORDER BY id""",
            (
                *route[1:],
                *route[1:],
                high_water,
                high_water,
                visibility,
                cutoff_epoch,
                cutoff_epoch,
            ),
        )
        return [(row[0], row[1] if isinstance(row[1], str) and row[1] else None) for row in rows]

    def web_private_before(
        self, connection: Connection, before: int, limit: int
    ) -> tuple[TimelineRecord, ...]:
        """Return only eligible earlier messages and individually confirmed reply parts."""
        rows = connection.execute(
            _WEB_PRIVATE
            + f" AND record.id < :before AND record.id NOT IN ({CLEARED_CHAT_IDS})"
            + " ORDER BY record.id DESC LIMIT :limit",
            {
                "channel": WEB_CHANNEL_NAME,
                "account": WEB_USER_ID,
                "after": 0,
                "before": before,
                "limit": limit,
            },
        )
        return tuple(map(_record, rows))

    def web_private_sequences(
        self, connection: Connection, after_id: int, through: int
    ) -> Iterator[int]:
        """Use the same trust and clear rules for counts without deserializing any bodies."""
        rows = connection.execute(
            f"""SELECT id FROM ({_WEB_PRIVATE}) WHERE id > :after AND id <= :through
                AND id NOT IN ({CLEARED_CHAT_IDS}) ORDER BY id""",
            {
                "channel": WEB_CHANNEL_NAME,
                "account": WEB_USER_ID,
                "after": after_id,
                "through": through,
            },
        )
        return (row[0] for row in rows)

    def web_private_window(
        self, after_id: int, limit: int, *, connection: Connection | None = None
    ) -> tuple[TimelineRecord, ...]:
        """只读取已验证本地网页用户及其已投递回复，按时间线序号推进。"""
        if connection is None:
            with closing(open_connection(self._path, read_only=True)) as database:
                return self.web_private_window(after_id, limit, connection=database)
        # Revalidate pending windows without revoking evidence for completed memories.
        rows = connection.execute(
            _WEB_PRIVATE
            + f" AND record.id > :after AND record.id NOT IN ({CLEARED_CHAT_IDS})"
            + " ORDER BY record.id LIMIT :limit",
            {
                "channel": WEB_CHANNEL_NAME,
                "account": WEB_USER_ID,
                "after": after_id,
                "limit": limit,
            },
        )
        return tuple(map(_record, rows))

    def web_private_evidence(
        self, connection: Connection, identifier: int
    ) -> TimelineRecord | None:
        """按网页私聊的权限和原件序号复核，不退回按可见性泛查。"""
        row = connection.execute(
            _WEB_PRIVATE + " AND record.id = :identifier",
            {"channel": WEB_CHANNEL_NAME, "account": WEB_USER_ID, "identifier": identifier},
        ).fetchone()
        return _record(row) if row is not None else None

    def has_archive(self, archive_account_id: str | None) -> bool:
        """是否存在未归类的旧时间线消息；只查第一行，不聚合路由（D121）。"""
        with closing(open_connection(self._path, read_only=True)) as database:
            row = database.execute(
                f"""{_PLATFORM_ROWS}
                SELECT 1 FROM classified
                WHERE NOT has_route AND (account IS NULL OR account = ?) LIMIT 1""",
                (archive_account_id,),
            ).fetchone()
        return row is not None

    def routes(self) -> list[tuple[LegacyRoute, int, datetime]]:
        """列出有完整路由的旧 QQ 会话，不含未知路由。"""
        with closing(open_connection(self._path)) as database:
            rows = database.execute(f"""
                {_PLATFORM_ROWS}
                SELECT account, kind, recipient, temp, MAX(id) AS id, timestamp
                FROM classified WHERE has_route
                GROUP BY account, kind, recipient, temp ORDER BY id DESC
            """).fetchall()
        return [
            (
                ("qq", row["account"], row["kind"], row["recipient"], row["temp"]),
                row["id"],
                datetime.fromisoformat(row["timestamp"]),
            )
            for row in rows
        ]

    def page(
        self,
        route: LegacyRoute | None,
        *,
        before_id: int | None,
        limit: int,
        archive_account_id: str | None = None,
        offset: int = 0,
        visibility: VisibilityScope | None = None,
        keyword: str | None = None,
        received_only: bool = False,
        since: datetime | None = None,
    ) -> list[TimelineRecord]:
        """按追加序号倒序读取精确原路由或显式未归类的独立页。"""
        if route is None:
            scope = "NOT has_route AND (account IS NULL OR account = ?)"
            parameters: tuple[str | None, ...] = (archive_account_id,)
        elif route[0] == "qq":
            scope = "has_route AND account = ? AND kind = ? AND recipient = ? AND temp IS ?"
            parameters = route[1:]
        else:
            return []
        distinct = (
            ""
            if route is None
            else f"""
            AND (typeof(message_key) != 'text' OR message_key = '' OR id IN (
                SELECT MIN(id) FROM classified WHERE {scope} GROUP BY message_key))
        """
        )
        distinct_parameters = () if route is None else parameters
        received = "AND actor_type IN ('user', 'person')" if received_only else ""
        with closing(open_connection(self._path, read_only=True)) as database:
            rows = database.execute(
                f"""{_PLATFORM_ROWS}
                SELECT * FROM classified WHERE {scope} {distinct} {received}
                  AND (? IS NULL OR visibility = ?) AND (? IS NULL OR id < ?)
                  AND (? IS NULL OR instr(lower(content), lower(?)) > 0)
                  AND (? IS NULL OR CASE WHEN json_type(details, '$.source_timestamp') = 'integer'
                      AND datetime(details ->> '$.source_timestamp', 'unixepoch') IS NOT NULL
                      THEN (details ->> '$.source_timestamp') >= ? ELSE timestamp >= ? END)
                ORDER BY id DESC LIMIT ? OFFSET ?""",
                (
                    *parameters,
                    *distinct_parameters,
                    visibility,
                    visibility,
                    before_id,
                    before_id,
                    keyword,
                    keyword,
                    since.isoformat() if since else None,
                    since.timestamp() if since else None,
                    since.isoformat() if since else None,
                    limit,
                    offset,
                ),
            ).fetchall()
        return [_record(row) for row in rows]
