"""从已有时间线原件恢复和刷新全局无聊值的刺激锚点（D338）。"""

from datetime import datetime

from aureus.common import Clock
from aureus.heartbeat import events
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineQuery,
    TimelineRecord,
    VisibilityScope,
)

_PAGE_SIZE = 200
_COMPLETED_EXPLORATION = frozenset({"found", "boring"})
STIMULATION_EVENTS = (
    events.EVENT_MESSAGE,
    events.EVENT_REPLY_DELIVERED,
    events.EVENT_EXPLORATION_RESULT,
    events.EVENT_QZONE_ACTION,
    events.EVENT_DIARY_WRITTEN,
    events.EVENT_NIGHTLY_REFLECTION,
    events.EVENT_BOREDOM_RELIEVED,
)
_ACTION_LABELS = {
    "incoming": "收到新消息",
    "reply_delivered": "回复送达",
    "chat_outreach": "主动发言送达",
    "explore": "探索完成",
    "qzone": "QQ 空间浏览或互动完成",
    "read_inbox": "翻阅收件箱",
    "diary": "写完日记",
    "reflection": "完成夜间沉淀",
    "memory_reminisce": "回看旧记忆",
    "open_loop": "推进未完之事",
}


def stimulus_action(record: TimelineRecord) -> str | None:
    """只认来信、有回执的外发和完成的活动。"""
    kind, meta = record.event_type, record.metadata
    if kind == events.EVENT_MESSAGE and record.actor_type in (ActorType.USER, ActorType.PERSON):
        if meta.get("boredom_navigation"):
            return None
        if meta.get("channel") and not meta.get("qq_social_notice"):
            return "read_inbox" if meta.get("inbox_browsed") else "incoming"
    elif kind == events.EVENT_REPLY_DELIVERED:
        if meta.get("boredom_navigation"):
            return None
        return "chat_outreach" if meta.get("initiative") else "reply_delivered"
    elif kind == events.EVENT_EXPLORATION_RESULT and meta.get("outcome") in _COMPLETED_EXPLORATION:
        return "explore"
    elif kind == events.EVENT_QZONE_ACTION and meta.get("outcome") == "success":
        return "qzone"
    elif kind == events.EVENT_DIARY_WRITTEN:
        return "diary"
    elif kind == events.EVENT_NIGHTLY_REFLECTION:
        return "reflection"
    return None


class BoredomStimulation:
    """只保留最新有效活动的时刻，未完成的任务不改动它。"""

    def __init__(self, timeline: TimelineDatabase, clock: Clock, *, enabled: bool) -> None:
        self._timeline, self._clock = timeline, clock
        self.enabled = enabled
        self.last_stimulation_at: datetime | None = None
        self._last_relief: TimelineRecord | None = None
        self._cursor = 0

    def restore(self) -> None:
        """从最新有效刺激恢复进度，期间不重复写历史解闷事件。"""
        if not self.enabled:
            return
        reliefs = self._timeline.query(
            TimelineQuery(event_type=events.EVENT_BOREDOM_RELIEVED, limit=1, latest=True)
        )
        self._last_relief = reliefs[-1] if reliefs else None
        before = None
        while records := self._timeline.query(
            TimelineQuery(
                event_types=STIMULATION_EVENTS, latest=True, limit=_PAGE_SIZE, before_id=before
            )
        ):
            if before is None:
                self._cursor = records[-1].id
            for record in reversed(records):
                if record.event_type == events.EVENT_BOREDOM_RELIEVED or stimulus_action(record):
                    self.last_stimulation_at = record.timestamp
                    return
            before = records[0].id

    async def refresh(self, previous_level: float, *, ignored_action: str | None = None) -> None:
        """采用本拍最新的正常刺激，主动解闷动作由调度器确认后登记。"""
        if not self.enabled:
            return
        records = await self._timeline.async_query(
            TimelineQuery(event_types=STIMULATION_EVENTS, since_id=self._cursor, limit=-1)
        )
        if not records:
            return
        for record in reversed(records):
            action = stimulus_action(record)
            if record.event_type == events.EVENT_BOREDOM_RELIEVED:
                break
            if action is not None and action != ignored_action:
                await self.relieve(action, previous_level, _ACTION_LABELS[action])
                break
        self._cursor = max(self._cursor, records[-1].id)

    async def relieve(self, action: str, previous_level: float, summary: str) -> None:
        """在动作真实完成后清零并保留可恢复的解闷事件。"""
        if not self.enabled:
            return
        record = await self._timeline.async_append(
            events.EVENT_BOREDOM_RELIEVED,
            summary,
            ActorType.ME,
            visibility=VisibilityScope.PRIVATE,
            metadata={"action": action, "previous_level": previous_level, "summary": summary},
        )
        self._last_relief = record
        self._cursor = record.id
        self.last_stimulation_at = record.timestamp

    def describe_last_relief(self) -> str | None:
        """控制台显示动作类型和相隔时间，保留私有反刍正文的边界。"""
        if self._last_relief is None:
            return None
        action = _ACTION_LABELS.get(str(self._last_relief.metadata.get("action")))
        if action is None:
            return None
        minutes = max(
            0, int((self._clock.now() - self._last_relief.timestamp).total_seconds() / 60)
        )
        elapsed = "刚刚" if minutes == 0 else f"{minutes} 分钟前"
        return f"{action} · {elapsed}"
