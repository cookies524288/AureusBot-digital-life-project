"""从主动消息和回应结果还原次数、退避和等待，不合并残缺记录（D76、D78）。"""

from dataclasses import dataclass
from datetime import datetime

from aureus.common import BudgetCalendar, InitiativeConfig
from aureus.heartbeat import events
from aureus.heartbeat.initiative import USER_TARGET, InitiativeState
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery, TimelineRecord

_RESTORE_LIMIT = 50


@dataclass(frozen=True)
class InitiativeHistory:
    """恢复出的把关状态和最近一次尚未结算的主动消息。"""

    state: InitiativeState
    message: TimelineRecord | None = None
    answer_at: datetime | None = None
    last_send: datetime | None = None


def read_initiative_history(
    timeline: TimelineDatabase,
    calendar: BudgetCalendar,
    now: datetime,
    config: InitiativeConfig,
    target_key: str = USER_TARGET,
) -> InitiativeHistory:
    """消息就是联系凭据；考虑记录只用于恢复上次考虑的时刻（D78）。"""
    messages = timeline.query(
        TimelineQuery(
            event_type=events.EVENT_MESSAGE,
            actor_type=ActorType.ME,
            metadata={"initiative": True},
            latest=True,
            limit=_RESTORE_LIMIT,
        )
    )
    results = timeline.query(
        TimelineQuery(event_type=events.EVENT_INITIATIVE_RESULT, latest=True, limit=_RESTORE_LIMIT)
    )
    considered = timeline.query(
        TimelineQuery(
            event_type=events.EVENT_INITIATIVE_CONSIDERED, latest=True, limit=_RESTORE_LIMIT
        )
    )
    answers = timeline.query(
        TimelineQuery(
            event_type=events.EVENT_MESSAGE,
            actor_type=ActorType.USER if target_key == USER_TARGET else None,
            metadata={} if target_key == USER_TARGET else {"initiative_target": target_key},
            since_id=messages[0].id if messages else 0,
            without_metadata=("initiative", "qq_social_notice"),
            latest=True,
        )
    )
    latest_user_id = answers[-1].id if answers else 0
    targets = [message for message in messages if _target_key(message) == target_key]
    target_results = [result for result in results if _target_key(result) == target_key]
    last_send = next(
        (entry.timestamp for entry in reversed(considered) if entry.metadata.get("sent") is True),
        None,
    )
    considered = [entry for entry in considered if _target_key(entry) == target_key]
    streak = 0
    for result in reversed(target_results):
        if result.metadata["message_id"] < latest_user_id or result.metadata["answered"]:
            break
        streak += 1
    settled = {result.metadata["message_id"] for result in results}
    pending = targets[-1] if targets and targets[-1].id not in settled else None
    answer = next((item for item in answers if pending is not None and item.id > pending.id), None)
    day = calendar.day_of(now)
    count = sum(calendar.day_of(message.timestamp) == day for message in messages)
    if len(messages) == _RESTORE_LIMIT and calendar.day_of(messages[0].timestamp) == day:
        count = max(count, config.max_per_day)
    return InitiativeHistory(
        InitiativeState(
            contacts_today=count,
            last_considered_at=considered[-1].timestamp if considered else None,
            unanswered_streak=streak,
            pending_since=pending.timestamp if pending is not None else None,
            last_sent_at=next(
                (
                    entry.timestamp
                    for entry in reversed(considered)
                    if entry.metadata.get("sent") is True
                ),
                None,
            ),
            last_skipped_at=(
                considered[-1].timestamp
                if considered and considered[-1].metadata.get("decided") in ("skip", "failed")
                else None
            ),
        ),
        pending,
        answer.timestamp if answer is not None else None,
        last_send,
    )


def _target_key(record: TimelineRecord) -> str:
    value = record.metadata.get("initiative_target")
    return value if isinstance(value, str) else USER_TARGET
