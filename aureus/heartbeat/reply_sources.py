"""按原件来源记录回复所回应的消息。"""

from collections.abc import Iterable

from aureus.heartbeat.inbox_projection import record_source_kind
from aureus.timeline import TimelineRecord


def reply_sources(records: Iterable[TimelineRecord]) -> dict[str, list[int]]:
    """将本地时间线和平台收件箱的编号分开，排除导航占位行。"""
    sources: dict[str, list[int]] = {}
    for record in records:
        if record.id > 0:
            key = (
                "in_reply_to_inbox_ids"
                if record_source_kind(record) == "inbox"
                else "in_reply_to"
            )
            sources.setdefault(key, []).append(record.id)
    return sources
