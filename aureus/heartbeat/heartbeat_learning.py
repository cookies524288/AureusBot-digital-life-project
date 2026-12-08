"""语言学习、工作记忆与画像刷新的后台调度（D312）。"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from datetime import datetime
from typing import TYPE_CHECKING

from aureus.attention import (
    summarize,
)
from aureus.attention.working_memory import ORGAN as WORKING_MEMORY_ORGAN
from aureus.attention.working_memory import TASK as WORKING_MEMORY_TASK
from aureus.body import EnergyTier
from aureus.heartbeat import (
    language_runner,
)
from aureus.heartbeat.conversation import (
    _Thought,
)
from aureus.heartbeat.live import (
    RESOURCE_LANGUAGE,
    TOPIC_RESOURCES,
    LiveEvent,
)
from aureus.heartbeat.pending_learning_buffer import PendingLearningBuffer
from aureus.heartbeat.profile_refresh import TASK as PROFILE_REFRESH_TASK
from aureus.heartbeat.session_notes import SessionSettings, normalize_session_scope
from aureus.organs.topology import resolve_task_organ
from aureus.safety import (
    ACTION_CALL_ORGAN,
)
from aureus.timeline import (
    TimelineRecord,
)

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat

logger = logging.getLogger(__name__)


def _has_language_organ(self: Heartbeat) -> bool:
    return (
        resolve_task_organ(self._language_config.organ, "language_learning", self._available_organs)
        in self._available_organs
    )


def _language_pending(self: Heartbeat) -> int:
    return sum(len(learner.pending) for learner in self._language_learners.values())



def _collect_trimmed_learning(self: Heartbeat, records: Sequence[TimelineRecord]) -> None:
    store = self._language
    if store is None:
        return
    for record in records:
        item = language_runner.trimmed_learning_sample(
            record, self._people.is_robot_account if self._people is not None else None
        )
        if item is None or item.conversation is None:
            continue
        scope = item.conversation
        if not store.learning_source_allowed(scope):
            continue
        for kind in language_runner.LanguageKind:
            key = (scope, kind)
            if key not in self._language_learners:
                self._language_learners[key] = language_runner.TrimmedLearner(
                    kind, scope, PendingLearningBuffer(lambda sample: sample.source_key)
                )
            self._language_learners[key].pending.extend((item.sample,))


def _maybe_learn_language(self: Heartbeat) -> None:
    """回复优先；同一来源有新样本时按上游间隔批量学习。"""
    if (
        self._language is None
        or not self._language_learners
        or self._thought is not None
        or self._unanswered
        or self._stop_requested
        or not self._permissions.check(ACTION_CALL_ORGAN).allowed
        or not self._has_language_organ()
    ):
        return
    now = self._clock.now()
    learner = next(
        (
            item
            for item in self._language_learners.values()
            if len(item.pending) >= language_runner.MIN_LEARNING_MESSAGES
            and (item.next_at is None or item.next_at <= now)
            and self._language.learning_source_allowed(item.scope)
        ),
        None,
    )
    if learner is None:
        self._language_last_status = "等待裁切素材或学习间隔"
        return
    batch = learner.batch()
    learner.next_at = now + language_runner.LEARNING_COOLDOWN
    self._language_last_status = "学习中"
    task = asyncio.create_task(
        language_runner.learn_language(
            self._language,
            self._language_config.organ,
            self._call_organ,
            batch,
            conversation_key=learner.scope,
            kinds=(learner.kind,),
            minimum=language_runner.MIN_LEARNING_MESSAGES,
            bot_names=self.bot_names(),
            expression_quality=(
                language_runner.ExpressionQuality(
                    self._language_config.expression_quality_organ, self._clock
                )
                if self._language_config.expression_quality_enabled
                else None
            ),
        ),
        name=language_runner.TASK_NAME,
    )
    task.add_done_callback(lambda finished: self._finish_language_task(finished, learner, batch))
    self._thought = _Thought(task=task, replying_to=(), strategy=self._current_strategy())


def _finish_language_task(
    self: Heartbeat,
    task: asyncio.Task[bool],
    learner: language_runner.TrimmedLearner,
    batch: Sequence[language_runner.LanguageSample],
) -> None:
    try:
        error = task.exception()
    except asyncio.CancelledError:
        error = None
    if task.cancelled():
        self._language_last_status = "已取消，样本保留"
    elif error is not None:
        logger.error("语言学习任务失败（%s）；保留样本供重试。", type(error).__name__)
        self._language_last_status = "失败，样本保留"
    elif task.result() is True:
        learner.pending.discard(batch)
        self._language_last_status = "本批结束"
        self.live_events.publish(LiveEvent(TOPIC_RESOURCES, {"resource": RESOURCE_LANGUAGE}))
    else:
        self._language_last_status = "未完成，样本保留"
    self._on_thought_done(task)


def _cancel_language_task(self: Heartbeat) -> None:
    thought = self._thought
    if thought is not None and thought.task.get_name() == language_runner.TASK_NAME:
        thought.task.cancel()


def _language_due_at(self: Heartbeat) -> datetime | None:
    now = self._clock.now()
    return min(
        (
            item.next_at or now
            for item in self._language_learners.values()
            if len(item.pending) >= language_runner.MIN_LEARNING_MESSAGES
        ),
        default=None,
    )


async def _maybe_summarize_working_memory(self: Heartbeat) -> None:
    tracker = self._working_memory
    if (
        tracker is None
        or self._stop_requested
        or self._thought is not None
        or self._unanswered
        or self._pending
        or WORKING_MEMORY_ORGAN not in self._available_organs
        or not self._permissions.check(ACTION_CALL_ORGAN).allowed
    ):
        return
    strategy = self._current_strategy()
    if strategy.effective_tier is EnergyTier.OVERDRAFT:
        return
    batch = await tracker.prepare(self._clock.now(), strategy.model_preference)
    if batch is not None and not (
        self._stop_requested or self._maintenance_paused or self._pending
    ):
        task = asyncio.create_task(summarize(batch, self._call_organ), name=WORKING_MEMORY_TASK)
        task.add_done_callback(self._on_thought_done)
        self._thought = _Thought(task, (), strategy)


def _maybe_consolidate_memory(self: Heartbeat) -> None:
    """夜间空闲时才检查积累量，沿用唯一后台思考槽。"""
    consolidator, reading = self._memory_consolidator, self._reading
    if (
        consolidator is None
        or reading is None
        or not reading.sleep.night
        or self._halt_status.halted
        or reading.energy.tier is EnergyTier.OVERDRAFT
        or (
            reading.energy.optional_ceiling is not None
            and reading.energy.used_today is not None
            and reading.energy.used_today >= reading.energy.optional_ceiling
        )
        or self._stop_requested
        or self._thought
        or self._unanswered
        or self._pending
        or not consolidator.due(self._clock.now())
    ):
        return
    strategy = self._current_strategy()
    task = asyncio.create_task(
        consolidator.run(self._call_organ, strategy.model_preference, self._identity.facts.name),
        name="aureus-memory-consolidation",
    )
    task.add_done_callback(self._on_thought_done)
    self._thought = _Thought(task, (), strategy)


def _profile_refresh_allowed(self: Heartbeat) -> bool:
    reading = self._reading
    return (
        reading is not None
        and self._current_strategy().effective_tier is not EnergyTier.OVERDRAFT
        and not (
            reading.energy.optional_ceiling is not None
            and reading.energy.used_today is not None
            and reading.energy.used_today >= reading.energy.optional_ceiling
        )
        and not self._halt_status.halted
        and not self._stop_requested
        and not self._maintenance_paused
        and not self._unanswered
        and not self._pending
        and self._permissions.check(ACTION_CALL_ORGAN).allowed
    )


def _maybe_refresh_profiles(self: Heartbeat) -> None:
    strategy = self._current_strategy()
    work = self._profile_memory.prepare(
        self._call_organ,
        strategy.model_preference,
        self._profile_refresh_allowed,
        busy=self._thought is not None,
        has_organ="summarizer" in self._available_organs,
    )
    if work is not None:
        task = asyncio.create_task(work, name=PROFILE_REFRESH_TASK)
        task.add_done_callback(self._on_thought_done)
        self._thought = _Thought(task, (), strategy)

def session_learning_enabled(self: Heartbeat, scope: str) -> bool:
    """默认关闭学习，仅会话设置显式开启时允许采集与学习。"""
    return self.session_settings is None or self.session_settings.learning_enabled(scope)


def clear_session_learning_buffer(self: Heartbeat, scope: str) -> None:
    """关闭会话学习时清空尚未学习的缓冲并取消进行中的任务。"""
    target = normalize_session_scope(scope)
    for key in [
        item_key
        for item_key in self._language_learners
        if normalize_session_scope(item_key[0]) == target
    ]:
        del self._language_learners[key]
    if (
        self._thought is not None
        and self._thought.task.get_name() == language_runner.TASK_NAME
        and not self._session_learning_enabled(scope)
    ):
        self._cancel_language_task()


def handle_session_settings_changed(
    self: Heartbeat, scope: str, settings: SessionSettings
) -> None:
    """同步静音唤醒与学习开关关闭时的待学缓冲清理。"""
    if (
        not settings.enabled
        and self._platform_inbox is not None
        and self._platform_inbox.residence is not None
    ):
        self._wake.set()
    if not settings.learning_enabled:
        self._clear_session_learning_buffer(scope)


def language_learning_status(self: Heartbeat) -> dict[str, object]:
    """只读后台语言学习状态，不包含消息正文或会话标识。"""
    return {
        "pending": self._language_pending(),
        "dropped": sum(
            learner.pending.dropped_count for learner in self._language_learners.values()
        ),
        "status": self._language_last_status,
        "next_at": next_at.isoformat() if (next_at := self._language_due_at()) else None,
    }
