"""语言学习、工作记忆与画像刷新的后台调度（D312）。"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from datetime import datetime
from functools import partial
from math import ceil
from typing import TYPE_CHECKING

from aureus.attention import (
    summarize,
)
from aureus.attention.working_memory import ORGAN as WORKING_MEMORY_ORGAN
from aureus.attention.working_memory import TASK as WORKING_MEMORY_TASK
from aureus.body import EnergyTier
from aureus.heartbeat import language_runner, thought_slot
from aureus.heartbeat.idle_memory import EPISODE_TASK, Activity
from aureus.heartbeat.live import (
    RESOURCE_LANGUAGE,
    TOPIC_RESOURCES,
    LiveEvent,
)
from aureus.heartbeat.memory_consolidation import TASK as CONSOLIDATION_TASK
from aureus.heartbeat.memory_consolidation import ConsolidationOutcome
from aureus.heartbeat.pending_learning_buffer import PendingLearningBuffer
from aureus.heartbeat.profile_refresh import TASK as PROFILE_REFRESH_TASK
from aureus.heartbeat.session_notes import SessionSettings, normalize_session_scope
from aureus.memory import SummaryWindow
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
    """Queue authorized fresh originals at intake, independent of compaction (D415, D456)."""
    store = self._language
    if store is None:
        return
    for record in records:
        item = language_runner.trimmed_learning_sample(
            record, self._people.robots.is_robot_account if self._people is not None else None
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
    ):
        return
    # The permission check reads the emergency-stop file. Never repeat it for an observer.
    self._language_permission_blocked = not self._permissions.check(ACTION_CALL_ORGAN).allowed
    if self._language_permission_blocked or not self._has_language_organ():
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
        return
    store = self._language
    batch: list[language_runner.LanguageSample] = []

    async def learn() -> bool:
        batch.extend(await learner.batch(store))
        if len(batch) < language_runner.MIN_LEARNING_MESSAGES:
            return False
        return await language_runner.learn_language(
            store,
            self._language_config.organ,
            self._call_organ,
            batch,
            conversation_key=learner.scope,
            kinds=(learner.kind,),
            learner=learner,
            minimum=language_runner.MIN_LEARNING_MESSAGES,
            bot_names=self.bot_names(),
            expression_quality=(
                language_runner.ExpressionQuality(
                    self._language_config.expression_quality_organ, self._clock
                )
                if self._language_config.expression_quality_enabled
                else None
            ),
        )

    learner.awaiting_meaning = False
    learner.next_at = now + language_runner.LEARNING_COOLDOWN
    thought_slot.start(
        self,
        learn(),
        name=language_runner.TASK_NAME,
        strategy=self._current_strategy(),
        on_done=lambda finished: self._finish_language_task(finished, learner, batch),
    )
    learner.running = True


def _finish_language_task(
    self: Heartbeat,
    task: asyncio.Task[bool],
    learner: language_runner.TrimmedLearner,
    batch: Sequence[language_runner.LanguageSample],
) -> None:
    learner.running = False
    try:
        error = task.exception()
    except asyncio.CancelledError:
        error = None
    if task.cancelled():
        result = "已取消，样本保留"
    elif error is not None:
        logger.error("语言学习任务失败（%s）。", type(error).__name__)
        result = "失败，样本保留"
    elif task.result() is True:
        learner.pending.discard(batch)
        result = f"处理 {len(batch)} 条"
        self.live_events.publish(LiveEvent(TOPIC_RESOURCES, {"resource": RESOURCE_LANGUAGE}))
    elif len(batch) < language_runner.MIN_LEARNING_MESSAGES:
        result = "有效样本不足" + ("，保留待学样本" if len(learner.pending) else "")
    else:
        result = "未完成，样本保留"
    if learner.awaiting_meaning:
        learner.pending.discard(batch)
        result = "候选已提取，释义未完成，等待新证据"
    if self._language_learners.get((learner.scope, learner.kind)) is not learner:
        result = "会话学习关闭，队列已清空"
    self._language_last_status[learner.kind] = result
    self._on_thought_done(task)


def _cancel_language_task(self: Heartbeat) -> None:
    thought = self._thought
    if thought is not None and thought.task.get_name() == language_runner.TASK_NAME:
        thought_slot.cancel(self, thought)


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
        thought_slot.start(
            self, summarize(batch, self._call_organ), name=WORKING_MEMORY_TASK, strategy=strategy
        )


def _consolidation_gate(self: Heartbeat, *, running: bool = False, person: bool = False) -> str:
    """Use the scheduler's current body reading and slot state for both callers."""
    reading = self._reading
    if reading is None:
        return "等待身体状态"
    if self._halt_status.halted:
        return "急停中"
    if reading.energy.tier is EnergyTier.OVERDRAFT:
        return "精力透支"
    if (
        reading.energy.optional_ceiling is not None
        and reading.energy.used_today is not None
        and reading.energy.used_today >= reading.energy.optional_ceiling
    ):
        return "今日可选预算已用完"
    if self._stop_requested:
        return "正在停止"
    if self._maintenance_paused:
        return "维护暂停"
    if (
        (not running and self._thought)
        or self._unanswered
        or self._pending
        or self._reply_outbox.pending
    ):
        return "等待空闲"
    if (
        not running
        and not person
        and not (reading.sleep.enabled and reading.sleep.night)
        and self._memory_consolidator
    ):
        return self._memory_consolidator.daytime_gate(self._clock.now())
    return ""


def describe_consolidation(self: Heartbeat) -> str:
    """Describe automatic consolidation without reading the index or source windows."""
    if self._memory_consolidator is None:
        return "长期记忆整理：已关闭。"
    if self._thought and self._thought.task.get_name() == CONSOLIDATION_TASK:
        gate = "等待处理整理结果" if self._thought.task.done() else "正在整理"
    else:
        gate = _consolidation_gate(self)
    return self._memory_consolidator.describe(self._clock.now(), gate)


def memory_work_status(self: Heartbeat, purpose: str = "summary") -> tuple[str, bool]:
    """Report active gates separately from permission to enqueue a reviewed attempt."""
    runner = self._memory_consolidator
    enabled = (
        runner is not None
        and (
            (purpose == "summary" and runner.has_organ)
            or (
                purpose == "person"
                and runner.has_person_organ
                and runner.config.person_fact_writeback_enabled
            )
        )
        and runner.source is not None
        and runner.config.enabled
        and runner.config.consolidation_enabled
        and runner.config.consolidation_extract_enabled
        and not self._maintenance_paused
        and not self._stop_requested
        and not self._halt_status.halted
    )
    if purpose == "person":
        if runner is None or not runner.config.enabled or not runner.config.consolidation_enabled:
            gate = "后台记忆整理已关闭"
        elif not runner.config.consolidation_extract_enabled:
            gate = "会话提取已关闭"
        elif not runner.config.person_fact_writeback_enabled:
            gate = "回复后提取已关闭"
        elif not runner.has_person_organ:
            gate = "缺少工具模型（utils）"
        elif runner.source is None:
            gate = "未连接会话来源"
        else:
            gate = _consolidation_gate(self, person=True) or "等待检查已确认的回复"
        return f"人物事实提取：{gate}。", enabled
    return describe_consolidation(self), enabled


async def _maybe_consolidate_memory(self: Heartbeat) -> None:
    """Admit one idle batch through the shared, preemptible thought slot."""
    consolidator = self._memory_consolidator
    if (
        consolidator is None
        or _consolidation_gate(self, person=True)
        or not consolidator.due(self._clock.now())
    ):
        return
    ordinary = not _consolidation_gate(self)
    if not ordinary and not consolidator.person_due:
        return
    prepared = await consolidator.prepare(
        ordinary=ordinary,
        auxiliary=partial(_maybe_profile_or_episode, self),
    )
    if self._thought is not None:
        return
    if isinstance(prepared, ConsolidationOutcome):
        if ordinary or prepared.reason != "idle":
            consolidator.finish(prepared, self._clock.now())
        return
    person = isinstance(prepared[0], SummaryWindow) and prepared[0].receipts is not None
    if _consolidation_gate(self, person=person):
        return
    assert self._reading is not None
    sleep = self._reading.sleep
    strategy = self._current_strategy()
    thought_slot.start(
        self,
        consolidator.run(
            self._call_organ,
            strategy.model_preference,
            self._identity.facts.name,
            prepared=prepared,
            daytime=not (sleep.enabled and sleep.night),
            available=lambda: not _consolidation_gate(self, running=True),
        ),
        name=CONSOLIDATION_TASK,
        strategy=strategy,
    )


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
        and not self._reply_outbox.pending
        and self._permissions.check(ACTION_CALL_ORGAN).allowed
    )


async def _maybe_profile_or_episode(self: Heartbeat, activity: Activity) -> bool:
    if activity == "profile":
        await self._maybe_refresh_profiles()
        return self._thought is not None
    consolidator = self._memory_consolidator
    if consolidator is None or not consolidator.has_organ or not _profile_refresh_allowed(self):
        return False
    worker = consolidator.episodes
    prepared = await worker.prepare()
    if prepared is None or self._thought is not None or not _profile_refresh_allowed(self):
        return False
    strategy = self._current_strategy()
    thought_slot.start(
        self,
        worker.run(
            self._call_organ,
            strategy.model_preference,
            prepared=prepared,
            available=lambda: consolidator.has_organ and _profile_refresh_allowed(self),
        ),
        name=EPISODE_TASK,
        strategy=strategy,
    )
    return True


async def _maybe_refresh_profiles(self: Heartbeat) -> None:
    strategy = self._current_strategy()
    work = await self._profile_memory.prepare(
        self._call_organ,
        strategy.model_preference,
        partial(_profile_refresh_allowed, self),
        busy=self._thought is not None,
        has_organ="summarizer" in self._available_organs,
    )
    if work is not None:
        thought_slot.start(self, work, name=PROFILE_REFRESH_TASK, strategy=strategy)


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
        learner = self._language_learners.pop(key)
        if learner.running and not self._session_learning_enabled(scope):
            self._cancel_language_task()


def handle_session_settings_changed(self: Heartbeat, scope: str, settings: SessionSettings) -> None:
    """同步静音唤醒与学习开关关闭时的待学缓冲清理。"""
    self._navigation.motives.invalidate()
    if not settings.enabled:
        # A subsequent re-enable may already be in the store's post-commit cache.
        self._revoke_background_images(lambda key: key.language_scope_key() != scope)
        self._conversation.heuristic_prefetch.cancel_disallowed(self._session_enabled)
    if (
        not settings.enabled
        and self._platform_inbox is not None
        and self._platform_inbox.residence is not None
    ):
        self._wake.set()
    if not settings.learning_enabled:
        clear_session_learning_buffer(self, scope)


def _queue_status(self: Heartbeat, kind: language_runner.LanguageKind, now: datetime) -> str:
    """Each conversation and kind has its own threshold and cooldown."""
    store = self._language
    assert store is not None
    learners = [item for item in self._language_learners.values() if item.kind == kind]
    pending = [item for item in learners if len(item.pending)]
    allowed = [item for item in pending if store.learning_source_allowed(item.scope)]
    eligible = [
        item for item in allowed if len(item.pending) >= language_runner.MIN_LEARNING_MESSAGES
    ]
    label = "表达" if kind == language_runner.LanguageKind.EXPRESSION else "黑话"
    text = f"{label} {sum(len(item.pending) for item in pending)} 条"
    reasons = []
    if any(item.running for item in learners):
        reasons.append("学习中")
    elif pending:
        if len(allowed) != len(pending):
            reasons.append("有来源未获授权")
        if allowed and not eligible:
            reasons.append("单会话不足")
        if eligible and any(item.next_at is None or item.next_at <= now for item in eligible):
            reasons.append("已达门槛")
        elif waits := [
            item.next_at - now
            for item in (eligible or allowed)
            if item.next_at is not None and item.next_at > now
        ]:
            reasons.append(f"冷却 {ceil(min(waits).total_seconds())} 秒")
    if result := self._language_last_status.get(kind):
        reasons.append(f"上次{result}")
    return text + ("（" + "，".join(reasons) + "）" if reasons else "")


def _learning_status_text(self: Heartbeat, pending: int) -> str:
    if self._language is None:
        return "未启用语言学习"
    now = self._clock.now()
    parts = [_queue_status(self, kind, now) for kind in language_runner.LanguageKind]
    if self.session_settings is not None and not self.session_settings.has_learning_sessions():
        parts.append("未开启会话学习，请在会话设置中开启")
    elif self._maintenance_paused or self._stop_requested or self._halt_status.halted:
        parts.append("已暂停")
    elif not self._has_language_organ():
        parts.append("缺少学习模型")
    elif not pending:
        parts.append("等待新样本")
    elif self._language_permission_blocked:
        parts.append("模型调用权限受限")
    elif self._unanswered or (
        self._thought is not None and self._thought.task.get_name() != language_runner.TASK_NAME
    ):
        parts.append("等待空闲")
    if pending:
        parts.append(f"每个会话每类至少 {language_runner.MIN_LEARNING_MESSAGES} 条有效样本")
    return "；".join(parts)


def language_learning_status(self: Heartbeat) -> dict[str, object]:
    """只读后台语言学习状态，不包含消息正文或会话标识。"""
    pending = self._language_pending()
    return {
        "pending": pending,
        "dropped": sum(
            learner.pending.dropped_count for learner in self._language_learners.values()
        ),
        "status": _learning_status_text(self, pending),
        "next_at": next_at.isoformat() if (next_at := self._language_due_at()) else None,
    }
