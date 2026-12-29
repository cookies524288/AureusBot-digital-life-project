"""同一只读快照中的归档图片和平台附件引用。"""

from contextlib import closing
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from aureus.common.sqlite import open_connection
from aureus.heartbeat.inbox_images import PICTURE_REFERENCES, InboxImageIndex
from aureus.memory.history import MemorySource
from aureus.memory.resources import PICTURE_ARCHIVE


def browse_pictures(
    database: Path,
    archived: bool,
    images: InboxImageIndex | None,
    query: str,
    availability: str,
    offset: int,
    limit: int,
) -> tuple[list[dict[str, Any]], int]:
    """按原图可用情况筛选，在同一个读取快照查询计数和页面。"""
    projections = []
    if archived:
        projections.append(
            "SELECT archive.*, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL "
            f"FROM ({PICTURE_ARCHIVE}) archive"
        )
    if images is not None:
        projections.append(PICTURE_REFERENCES)
    if not projections:
        return [], 0
    combined = " UNION ALL ".join(projections)
    filtered = f"""
        WITH catalog(kind, id, happened, text, source_key, status, attachment, message_id,
                     conversation, timestamp, digest, position, platform, account_id,
                     conversation_kind, recipient_id, temporary_group_id, index_status, origin)
            AS ({combined}),
        matching AS (SELECT * FROM catalog
            WHERE (:availability = '' OR (digest IS NOT NULL) = (:availability = 'archived'))
              AND (:query = '' OR picture_matches(text) OR picture_matches(conversation)
                              OR picture_matches(source_key) OR picture_matches(attachment)))
    """
    params = {"query": query, "availability": availability, "offset": offset, "limit": limit}
    needle = query.casefold()

    def matches(value: str | None) -> bool:
        return value is not None and needle in value.casefold()

    with closing(open_connection(database)) as connection, connection:
        connection.create_function("picture_matches", 1, matches, deterministic=True)
        if images is not None:
            images.prepare_picture_queries(connection)
        connection.execute("BEGIN")
        total = connection.execute(filtered + "SELECT count(*) FROM matching", params).fetchone()[0]
        rows = connection.execute(
            filtered + "SELECT * FROM matching ORDER BY happened DESC NULLS LAST, kind, "
            "message_id DESC, position, id DESC LIMIT :limit OFFSET :offset",
            params,
        )
        items = []
        for row in rows:
            item = dict(row)
            if item["kind"] == "archive":
                del item["origin"]
            source, happened = item.pop("source_key"), item.pop("happened")
            item["source"] = asdict(MemorySource.decode(source)) if source else None
            item["timestamp"] = item["timestamp"] or (
                datetime.fromtimestamp(happened, UTC) if happened is not None else None
            )
            items.append(item)
        return items, total
