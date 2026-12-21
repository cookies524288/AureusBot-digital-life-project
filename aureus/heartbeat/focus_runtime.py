"""精选工作记忆的心跳编排与观察查询。"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from aureus.body import EnergyTier
from aureus.heartbeat.live import TOPIC_VIEWPORT, LiveEvent
from aureus.heartbeat.planner_limits import planner_limits
from aureus.organs.context_window import ContextAllowance
from aureus.safety import ACTION_CALL_ORGAN
from aureus.timeline import ActorType, TimelineQuery, TimelineRecord
from aureus.timeline.focus_memory import FocusItemKey

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat

logger = logging.getLogger(__name__)


async def working_memory_summaries(self: Heartbeat) -> dict[str, str]:
    """读取当前启用的工作记忆摘要。"""
    summary = await self._focus_memory.summary()
    return {"all": summary} if summary else {}


async def pseudo_cli_memory_snapshot(self: Heartbeat) -> dict[str, object]:
    """读取精选记忆、摘要、轨迹与最近独白。"""
    items = await self._timeline.async_read(self.focus_memory_store.items, 200)
    activities = await self._timeline.async_read(
        self.focus_memory_store.activities, max(50, self._config.focus_activity_retain)
    )
    summaries = await self.working_memory_summaries()
    monologues = await self._timeline.async_query(
        TimelineQuery(event_type="inner_monologue", actor_type=ActorType.ME, latest=True, limit=3)
    )
    keys: list[FocusItemKey] = [(item["source_kind"], int(item["record_id"])) for item in items]
    records = await self._focus_memory._get_records(keys)
    content_by_key = {
        key: record.content for key, record in zip(keys, records, strict=True) if record is not None
    }
    enriched_items = [
        {
            **item,
            "content": content_by_key.get((item["source_kind"], int(item["record_id"])), ""),
            "scope": item.get("scope_label", ""),
        }
        for item in items
    ]
    return {
        "summary": summaries.get("all", ""),
        "items": enriched_items,
        "activities": [
            {"timestamp": item["timestamp"], "kind": item["kind"], "summary": item["summary"]}
            for item in activities
        ],
        "monologues": [record.content for record in monologues],
    }


def _can_compact(self: Heartbeat) -> bool:
    return not (
        "utils" not in self._available_organs
        or self._current_strategy().effective_tier is EnergyTier.OVERDRAFT
        or self._stop_requested
        or self._maintenance_paused
        or self._halt_status.halted
        or self._emergency_stop.status().halted
        or self._thought is not None
        or self._pending
        or self._unanswered
        or not self._permissions.check(ACTION_CALL_ORGAN).allowed
    )


async def summarize_focus_memory(self: Heartbeat) -> None:
    """Start only while idle and recheck eligibility before each continuation."""
    if not _can_compact(self):
        return
    if self._focus_compaction_task is not None and not self._focus_compaction_task.done():
        return

    async def compact() -> None:
        target, _ = planner_limits(self._config, self._context_allowances, self._config.plan_organ)
        utils = self._context_allowances.get("utils", ContextAllowance())
        await self._focus_memory.compact(
            self._config.working_memory_capacity,
            self._config.working_memory_retain,
            self._clock.now(),
            self._call_organ,
            self._current_strategy().model_preference,
            activity_limit=self._config.focus_activity_retain,
            max_chars=self._config.working_memory_summary_max_chars,
            selected_limit=target // 2,
            input_limit=min(utils.target, utils.limit or utils.target),
            allowed=lambda: (
                _can_compact(self)
                and utils == self._context_allowances.get("utils", ContextAllowance())
            ),
        )
        self._publish_pseudo_cli_change()

    task = asyncio.create_task(compact(), name="aureus-focus-memory-compaction")
    task.add_done_callback(self._on_focus_task_done)
    self._focus_compaction_task = task
    self._focus_tasks.add(task)


def publish_pseudo_cli_change(self: Heartbeat) -> None:
    """通知观察页视野或精选记忆已变化。"""
    self.live_events.publish(LiveEvent(TOPIC_VIEWPORT))


def on_focus_task_done(self: Heartbeat, task: asyncio.Task[None]) -> None:
    """消费后台任务异常并清理任务集合。"""
    self._focus_tasks.discard(task)
    if task.cancelled():
        return
    try:
        task.result()
    except Exception:
        logger.exception("精选工作记忆后台任务失败")


async def record_focus_rule_message(self: Heartbeat, record: TimelineRecord) -> None:
    """将自己发出的原件按硬规则放入精选记忆。"""
    scope = record.metadata.get("recipient_id") or record.metadata.get("channel", "")
    await self._focus_memory.record_rule_items(
        (record,),
        reason="自己发出的消息",
        scope_label=str(scope),
        now=self._clock.now(),
    )
    self._publish_pseudo_cli_change()


def set_pseudo_cli_snapshot(self: Heartbeat, snapshot: Any) -> None:
    """设置最近一次模型视野并发布更新。"""
    self._pseudo_cli_snapshot = snapshot
    self._publish_pseudo_cli_change()


def working_memory_capacity(self: Heartbeat) -> int | None:
    """返回启用的工作记忆容量。"""
    return self._config.working_memory_capacity


def pseudo_cli_snapshot(self: Heartbeat):
    """返回最近一次由心跳构造的模型视野快照。"""
    page = self._pseudo_cli_snapshot
    if page and page.request and page.request.key and not self._navigation.allows(page.request.key):
        page = replace(page, model_context_text="", request=None)
        self._pseudo_cli_snapshot = page
    return page


async def working_memory_focus(self: Heartbeat) -> tuple[int, int | None] | None:
    """返回当前工作记忆的容量与焦点边界。"""
    if self._working_memory is None or not self._working_memory.is_ready:
        return None
    return self._config.working_memory_capacity, await self._working_memory.focus_boundary()
