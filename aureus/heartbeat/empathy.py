"""从工作记忆的近期来源和时间线证据计算临时共情，不改变激素或心情基线（3.15）。"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from aureus.attention import WorkingMemory
from aureus.attention.experience import Selected
from aureus.attention.focus_memory import FocusMemory
from aureus.common import HormonesConfig
from aureus.heartbeat.events import EVENT_EMPATHY, EVENT_MESSAGE
from aureus.hormones import HormoneTrigger, kind_enabled
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineQuery,
    TimelineRecord,
    VisibilityScope,
)
from aureus.timeline.focus_memory import FocusItemKey


@dataclass(frozen=True)
class _Source:
    timestamp: datetime
    retained_at: datetime


type _Sources = dict[FocusItemKey, _Source]


class EmpathyFocus:
    """只读取焦点内共情；时间线记录原因，不当作持久刺激。"""

    def __init__(
        self,
        timeline: TimelineDatabase,
        memory: WorkingMemory | None,
        focus: FocusMemory,
        config: HormonesConfig | None,
    ) -> None:
        self._timeline = timeline
        self._memory = memory
        self._focus = focus
        self._config = config

    async def sources(self) -> _Sources:
        """Resolve retained originals without blocking the heartbeat thread."""
        memory = self._memory
        if memory is None or self._config is None or not self._config.enabled:
            return {}
        return await self._timeline.async_read(
            self._sources,
            await memory.async_retained_focus_ids(),
            await self._focus.protected_items(memory.config.working_memory_retain)
            if self._focus.inbox_store is not None
            else [],
        )

    def _sources(self, local_ids: frozenset[int], protected: list[list[Selected]]) -> _Sources:
        sources: _Sources = {
            ("timeline", record.id): _Source(record.timestamp, record.timestamp)
            for record in self._timeline.get_many(local_ids)
            if record.event_type == EVENT_MESSAGE
        }
        inbox = self._focus.inbox_store
        if inbox is not None:
            retained = {
                item["record_id"]: datetime.fromisoformat(item["created_at"])
                for group in protected
                for item, _ in group
                if item["source_kind"] == "inbox"
            }
            for identifier, record in inbox.get_focus_records(list(retained)).items():
                if record.actor_type != ActorType.ME:
                    sources[("inbox", identifier)] = _Source(record.timestamp, retained[identifier])
        return sources

    async def candidates(self, source_ids: _Sources) -> tuple[HormoneTrigger, ...]:
        """从原始来源仍在焦点的留痕中取候选。"""
        config = self._config
        if not source_ids or config is None:
            return ()
        records = await self._timeline.async_query(self._query(source_ids))
        return self._triggers(records, source_ids, config)

    @staticmethod
    def _query(source_ids: _Sources) -> TimelineQuery:
        # Only the local retention clock bounds the evidence query, never a platform clock.
        since = min(source.retained_at for source in source_ids.values())
        return TimelineQuery(event_type=EVENT_EMPATHY, since_time=since, limit=-1)

    @staticmethod
    def _triggers(
        records: Iterable[TimelineRecord], source_ids: _Sources, config: HormonesConfig
    ) -> tuple[HormoneTrigger, ...]:
        return tuple(
            trigger
            for record in records
            if (trigger := HormoneTrigger.from_metadata(record.metadata)) is not None
            and trigger.is_empathy
            and (trigger.source_kind, trigger.source_record_id) in source_ids
            and kind_enabled(trigger.kind, config)
        )

    async def active(self, extra: Iterable[HormoneTrigger] = ()) -> tuple[HormoneTrigger, ...]:
        """同一目标只采用最新来源；同一来源的重复判断不再加量。"""
        source_ids = await self.sources()
        return self._select(source_ids, (*await self.candidates(source_ids), *extra))

    def active_sync(self) -> tuple[HormoneTrigger, ...]:
        """供终端同步观察，不走拍内或网页接口。"""
        config, memory = self._config, self._memory
        if config is None or not config.enabled or memory is None:
            return ()
        source_ids = self._sources(
            memory.retained_focus_ids(),
            self._focus.protected_items_sync(memory.config.working_memory_retain),
        )
        if not source_ids:
            return ()
        records = self._timeline.query(self._query(source_ids))
        return self._select(source_ids, self._triggers(records, source_ids, config))

    @staticmethod
    def _select(
        source_ids: _Sources, triggers: Iterable[HormoneTrigger]
    ) -> tuple[HormoneTrigger, ...]:
        selected: dict[tuple[int | None, str], HormoneTrigger] = {}
        for trigger in triggers:
            if trigger.empathy_for is None or trigger.source_kind is None:
                continue
            source = source_ids.get((trigger.source_kind, trigger.source_record_id))
            if source is None:
                continue
            key = (trigger.person_id, trigger.empathy_for.casefold())
            previous = selected.get(key)
            if previous is None or previous.source_kind is None:
                selected[key] = trigger
                continue
            prior = source_ids[(previous.source_kind, previous.source_record_id)]
            if source.timestamp > prior.timestamp or (
                source.timestamp == prior.timestamp
                and (
                    trigger.source_kind != previous.source_kind
                    or trigger.source_record_id > previous.source_record_id
                )
            ):
                selected[key] = trigger
        return tuple(selected.values())

    async def record(self, triggers: Iterable[HormoneTrigger]) -> None:
        """保留来源的对象、好感和量；同一个来源和目标只记一次。"""
        pending = tuple(triggers)
        if not pending:
            return
        source_ids = await self.sources()
        seen = {_source_key(trigger) for trigger in await self.candidates(source_ids)}
        for trigger in pending:
            key = _source_key(trigger)
            if (trigger.source_kind, trigger.source_record_id) not in source_ids or key in seen:
                continue
            await self._timeline.async_append(
                EVENT_EMPATHY,
                f"{trigger.kind.value} 临时上涨 {trigger.rise:.2f}：{trigger.reason}",
                ActorType.ME,
                visibility=VisibilityScope.PRIVATE,
                metadata=trigger.to_metadata(),
            )
            seen.add(key)


def _source_key(trigger: HormoneTrigger) -> tuple[str | None, int, str]:
    return trigger.source_kind, trigger.source_record_id, (trigger.empathy_for or "").casefold()
