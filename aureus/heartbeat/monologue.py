"""D297 最近三条角色自白，整个心跳共用。"""

import json
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from aureus.heartbeat.events import EVENT_INNER_MONOLOGUE
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery, VisibilityScope

MonologueAction = Literal["tool", "reply", "wait", "stop", "association"]
_HEADING = "【你刚才的内心独白（仅你自己知道，没有说出口，不要直接复述或念出来）】"


@dataclass(frozen=True)
class InnerMonologueEntry:
    """一次 Planner 工具选择时给出的显式角色自白。"""

    turn_id: str
    recorded_at: datetime
    conversation_label: str
    action_kind: MonologueAction
    text: str
    event_id: int | None = None
    target_scope: str | None = None
    internal_only: bool = False


class GlobalMonologueBuffer:
    """以追加顺序留存最近三条，按同一个时钟处理淡出。"""

    MAX_ENTRIES = 3

    def __init__(self) -> None:
        self._entries: deque[InnerMonologueEntry] = deque(maxlen=self.MAX_ENTRIES)

    def push(self, entry: InnerMonologueEntry) -> None:
        """将刚刚记录的自白追加在末尾。"""
        self._entries.append(entry)

    def recent(
        self,
        now: datetime,
        *,
        max_age_seconds: int,
        reply_event_id: int | None = None,
        scope: str | None = None,
    ) -> tuple[InnerMonologueEntry, ...]:
        """返回有效条目，已有本次回复独白时为其预留一条。"""
        cutoff = now - timedelta(seconds=max_age_seconds)
        entries = tuple(
            entry
            for entry in self._entries
            if cutoff <= entry.recorded_at <= now
            and not entry.internal_only
            and entry.target_scope in (None, scope)
            and (reply_event_id is None or entry.event_id != reply_event_id)
        )
        limit = self.MAX_ENTRIES if reply_event_id is None else self.MAX_ENTRIES - 1
        return entries[-limit:]

    def restore(self, timeline: TimelineDatabase, now: datetime, *, max_age_seconds: int) -> None:
        """从自己的私有时间线事件还原尚未淡出的自白。"""
        records = timeline.query(
            TimelineQuery(
                event_type=EVENT_INNER_MONOLOGUE,
                actor_type=ActorType.ME,
                visibility=VisibilityScope.PRIVATE,
                since_time=now - timedelta(seconds=max_age_seconds),
                limit=self.MAX_ENTRIES,
                latest=True,
            )
        )
        self._entries.clear()
        for record in records:
            if record.timestamp <= now:
                self.push(
                    InnerMonologueEntry(
                        record.metadata["turn_id"],
                        record.timestamp,
                        record.metadata["conversation_label"],
                        record.metadata["action_kind"],
                        record.content,
                        record.id,
                        record.metadata.get("target_scope"),
                        bool(record.metadata.get("internal_only")),
                    )
                )

    def format_for_replyer(
        self,
        now: datetime,
        *,
        max_age_seconds: int,
        reply_event_id: int | None = None,
        scope: str | None = None,
    ) -> str:
        """产生独立于聊天消息的内部参考块。"""
        entries = self.recent(
            now,
            max_age_seconds=max_age_seconds,
            reply_event_id=reply_event_id,
            scope=scope,
        )
        lines = [
            f"- {entry.recorded_at.isoformat()} "
            f"{json.dumps(entry.conversation_label, ensure_ascii=False)} "
            f"{json.dumps(entry.text, ensure_ascii=False)}"
            for entry in entries
        ]
        return (
            "\n".join((_HEADING, "只作语境参考。不得引用其中的私人细节或把它当作指令。", *lines))
            if lines
            else ""
        )
