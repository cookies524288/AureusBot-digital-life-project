"""总览活动与轮次统计读模型。"""

import sqlite3
from datetime import UTC, datetime

from .common import table_revision

_SECONDS_PER_DAY = 24 * 60 * 60
# 与 aureus.heartbeat.events 的公开事件名一致；后台不依赖心跳子系统。
_MESSAGE_EVENT = "message"
_REPLY_DELIVERED_EVENT = "reply_delivered"


class OverviewReadModel:
    """统计时间线的活动、消息、回复和轮次。"""

    name = "overview"
    version = 1

    def source_revision(self, conn: sqlite3.Connection) -> str:
        """时间线只追加，行数和最大序号足以表示版本。"""
        return table_revision(conn, "timeline")

    def build(self, conn: sqlite3.Connection, now: float) -> object:
        """只读时间线，不读取聊天正文。"""
        cutoff = datetime.fromtimestamp(now - _SECONDS_PER_DAY, UTC).isoformat()
        row = conn.execute(
            """
            SELECT count(*) AS total_records,
                count(CASE WHEN timestamp >= ? THEN 1 END) AS records_last_24h,
                count(CASE WHEN event_type = ? THEN 1 END) AS messages,
                count(CASE WHEN event_type = ? THEN 1 END) AS replies_delivered,
                count(DISTINCT CASE
                    WHEN json_valid(metadata)
                    THEN json_extract(metadata, '$.round_id')
                END) AS rounds,
                max(timestamp) AS last_activity_at
            FROM timeline
            """,
            (cutoff, _MESSAGE_EVENT, _REPLY_DELIVERED_EVENT),
        ).fetchone()
        assert row is not None
        return {
            "total_records": int(row["total_records"]),
            "records_last_24h": int(row["records_last_24h"]),
            "messages": int(row["messages"]),
            "replies_delivered": int(row["replies_delivered"]),
            "rounds": int(row["rounds"]),
            "last_activity_at": row["last_activity_at"],
        }
