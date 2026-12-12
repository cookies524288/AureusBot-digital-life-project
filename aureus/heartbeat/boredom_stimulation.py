"""从已有时间线原件恢复和刷新全局无聊值的刺激锚点（D338）。"""

from datetime import datetime
from enum import StrEnum

from aureus.common import Clock
from aureus.heartbeat import events
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineQuery,
    TimelineRecord,
    VisibilityScope,
)


class EffectiveActivity(StrEnum):
    """已完成活动的稳定时间线标签，供新功能复用。"""

    REPLY_DELIVERED = "reply_delivered"
    CHAT_OUTREACH = "chat_outreach"
    EXPLORE = "explore"
    QZONE = "qzone"
    READ_INBOX = "read_inbox"
    DIARY = "diary"
    REFLECTION = "reflection"
    MEMORY_REMINISCE = "memory_reminisce"
    OPEN_LOOP = "open_loop"


_PAGE_SIZE = 200
_COMPLETED_EXPLORATION = frozenset({"found", "boring"})
STIMULATION_EVENTS = (
    events.EVENT_QZONE_FEED_READ,
    events.EVENT_REPLY_DELIVERED,
    events.EVENT_EXPLORATION_RESULT,
    events.EVENT_QZONE_ACTION,
    events.EVENT_DIARY_WRITTEN,
    events.EVENT_NIGHTLY_REFLECTION,
    events.EVENT_BOREDOM_RELIEVED,
)
_ACTION_LABELS = {
    EffectiveActivity.REPLY_DELIVERED: "回复送达",
    EffectiveActivity.CHAT_OUTREACH: "主动发言送达",
    EffectiveActivity.EXPLORE: "探索完成",
    EffectiveActivity.QZONE: "QQ 空间浏览或互动完成",
    EffectiveActivity.READ_INBOX: "翻阅收件箱",
    EffectiveActivity.DIARY: "写完日记",
    EffectiveActivity.REFLECTION: "完成夜间沉淀",
    EffectiveActivity.MEMORY_REMINISCE: "回看旧记忆",
    EffectiveActivity.OPEN_LOOP: "推进未完之事",
}


def stimulus_action(record: TimelineRecord) -> EffectiveActivity | None:
    """将有成功凭据的原件映射到可复用的活动标签。"""
    kind, meta = record.event_type, record.metadata
    if kind == events.EVENT_REPLY_DELIVERED:
        if meta.get("boredom_navigation"):
            return None
        if meta.get("initiative"):
            return EffectiveActivity.CHAT_OUTREACH
        return EffectiveActivity.REPLY_DELIVERED
    elif kind == events.EVENT_EXPLORATION_RESULT and meta.get("outcome") in _COMPLETED_EXPLORATION:
        return EffectiveActivity.EXPLORE
    elif kind == events.EVENT_QZONE_FEED_READ or (
        kind == events.EVENT_QZONE_ACTION
        and meta.get("outcome") == "success"
        and meta.get("action") != "browse"
    ):
        return EffectiveActivity.QZONE
    elif kind == events.EVENT_DIARY_WRITTEN:
        return EffectiveActivity.DIARY
    elif kind == events.EVENT_NIGHTLY_REFLECTION:
        return EffectiveActivity.REFLECTION
    return None


class BoredomStimulation:
    """只保留最新有效活动的时刻，未完成的任务不改动它。"""

    def __init__(self, timeline: TimelineDatabase, clock: Clock, *, enabled: bool) -> None:
        self._timeline, self._clock = timeline, clock
        self.enabled = enabled
        self.last_stimulation_at: datetime | None = None
        self._last_relief: tuple[datetime, EffectiveActivity] | None = None
        self._cursor = 0

    def restore(self) -> None:
        """从最新有效刺激恢复进度，期间不重复写历史解闷事件。"""
        if not self.enabled:
            return
        before = None
        while records := self._timeline.query(
            TimelineQuery(
                event_types=STIMULATION_EVENTS, latest=True, limit=_PAGE_SIZE, before_id=before
            )
        ):
            if before is None:
                self._cursor = records[-1].id
            for record in reversed(records):
                if record.event_type == events.EVENT_BOREDOM_RELIEVED:
                    action = record.metadata.get("action")
                else:
                    action = stimulus_action(record)
                if action is not None and action in _ACTION_LABELS:
                    self.last_stimulation_at = record.timestamp
                    self._last_relief = record.timestamp, EffectiveActivity(action)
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

    async def relieve(self, action: EffectiveActivity, previous_level: float, summary: str) -> None:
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
        self._last_relief = record.timestamp, action
        self._cursor = record.id
        self.last_stimulation_at = record.timestamp

    def describe_last_relief(self) -> str | None:
        """控制台显示动作类型和相隔时间，保留私有反刍正文的边界。"""
        if self._last_relief is None:
            return None
        timestamp, activity = self._last_relief
        action = _ACTION_LABELS[activity]
        minutes = max(0, int((self._clock.now() - timestamp).total_seconds() / 60))
        elapsed = "刚刚" if minutes == 0 else f"{minutes} 分钟前"
        return f"{action} · {elapsed}"
