"""精选工作记忆的心跳编排与观察查询。"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from functools import partial
from hashlib import blake2s
from typing import TYPE_CHECKING, Any

from aureus.attention.experience import Experience, FocusChangedError, FocusSnapshot
from aureus.attention.focus_memory import FocusMemory
from aureus.body import EnergyTier
from aureus.heartbeat.live import TOPIC_VIEWPORT, LiveEvent
from aureus.heartbeat.planner_limits import planner_limits
from aureus.heartbeat.reply_records import INTERNAL_REPLY_RECORD
from aureus.organs.context_window import ContextAllowance
from aureus.safety import ACTION_CALL_ORGAN
from aureus.timeline import ActorType, TimelineQuery, TimelineRecord
from aureus.timeline.focus_memory import FocusItemKey

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat
    from aureus.organs import VisionImage

logger = logging.getLogger(__name__)


async def working_memory_summaries(self: Heartbeat) -> dict[str, str]:
    """读取当前启用的工作记忆摘要。"""
    summary = await self._focus_memory.summary()
    return {"all": summary} if summary else {}


_PAGE_GROUPS = 20
_LEGACY_ITEMS = 200
_LEGACY_ACTIVITIES = 50


def _display_key(value: object) -> str:
    return blake2s(repr(value).encode(), digest_size=16).hexdigest()


def _group_page(snapshot: FocusSnapshot, before: str | None) -> tuple[int, int, str | None]:
    # Bind page boundaries to stable identifiers and source revisions, never the text itself.
    count = len(snapshot.groups)
    if before is None and count <= _PAGE_GROUPS:
        return 0, count, None
    version = _display_key(
        (
            snapshot.generation,
            snapshot.revision,
            snapshot.summary_id,
            snapshot.state,
            snapshot.capacity,
            snapshot.retain,
            tuple(tuple(member.key for member in group.members) for group in snapshot.groups),
            tuple(item.key for item in snapshot.activities),
        )
    )
    end = count
    if before is not None:
        for end in range(count - _PAGE_GROUPS, 0, -_PAGE_GROUPS):
            if before == _display_key((version, end)):
                break
        else:
            raise FocusChangedError("短期记忆快照已变化")
    start = max(0, end - _PAGE_GROUPS)
    return start, end, _display_key((version, start)) if start else None


def _member_detail(member: Experience, links: set[int]) -> dict[str, object]:
    source, identifier = member.key
    return {
        "kind": member.kind,
        "status": member.status,
        "observed_at": member.observed_at,
        "occurred_at": member.occurred_at,
        "attribution": member.attribution,
        "text": member.text,
        "source_label": member.source_label,
        "reason": member.reason,
        "timeline_id": identifier if source == "timeline" and identifier in links else None,
    }


async def _inspectable_originals(
    focus: FocusMemory, identifiers: list[int]
) -> dict[int, TimelineRecord]:
    """Keep the audit event type, but only expose the current public projection."""
    if not identifiers or focus.project_many is None:
        return {}
    rows = await focus.timeline.async_read(focus._timeline_records, identifiers)
    events = {row.id: row.event_type for row in rows if INTERNAL_REPLY_RECORD not in row.metadata}
    projected = await focus.project_many(rows, True, frozenset())
    result: dict[int, TimelineRecord] = {}
    for row in projected:
        if row.id not in events or row.metadata.get("delivery_status"):
            continue
        fields = {
            key: row.metadata[key]
            for key in ("channel", "message_type", "sender_name", "source_timestamp")
            if isinstance(row.metadata.get(key), str)
        }
        result[row.id] = row.model_copy(update={"event_type": events[row.id], "metadata": fields})
    return result


async def selected_timeline_record(self: Heartbeat, identifier: int) -> TimelineRecord | None:
    """Revalidate selection, current permissions and public projection at navigation time."""
    focus = self._focus_memory
    generation = focus.view_generation
    revision = await focus._revision(public=True)
    key: FocusItemKey = ("timeline", identifier)
    if not await self._timeline.async_read(focus.store.is_pending, key):
        return None
    record = (await _inspectable_originals(focus, [identifier])).get(identifier)
    if (
        record is None
        or not await self._timeline.async_read(focus.store.is_pending, key)
        or revision != await focus._revision(public=True)
        or generation != focus.view_generation
    ):
        return None
    return record


async def pseudo_cli_memory_snapshot(
    self: Heartbeat, before: str | None = None
) -> dict[str, object]:
    """Inspect live memory independently of the last dispatch."""
    monologues = await self._timeline.async_query(
        TimelineQuery(event_type="inner_monologue", actor_type=ActorType.ME, latest=True, limit=3)
    )
    focus = self._focus_memory
    activity_limit = self._config.focus_activity_retain
    snapshot = await focus.snapshot(max(_LEGACY_ACTIVITIES, activity_limit), backlog=True)
    start, end, cursor = _group_page(snapshot, before)
    page = snapshot.groups[start:end]
    # A recalled QQ reply may remain in private working memory without a public original.
    identifiers = [
        item.key[1] for group in page for item in group.members if item.key[0] == "timeline"
    ]
    links = set(await _inspectable_originals(focus, identifiers))
    if snapshot.revision != await focus._revision() or snapshot.generation != focus.view_generation:
        raise FocusChangedError("短期记忆来源已变化")
    members = [member for group in snapshot.groups for member in group.members]
    selected = {member.key for group in page for member in group.members}
    return {
        "summary": snapshot.summary,
        "items": [
            {
                "source_kind": member.key[0],
                "record_id": member.key[1],
                "scope": member.source_label,
                "source": member.selection_source,
                "why": member.reason,
                "content": member.text,
            }
            for member in members[-_LEGACY_ITEMS:]
        ],
        "activities": [item.activity_row() for item in snapshot.activities],
        "monologues": [record.content for record in monologues],
        "short_term": {
            "as_of": self._clock.now(),
            "capacity": snapshot.capacity,
            "retain": snapshot.retain,
            "pending_groups": len(snapshot.groups),
            "visible_groups": min(len(snapshot.groups), snapshot.capacity),
            "source_count": len(members),
            "groups": [
                {
                    "key": _display_key(tuple(member.key for member in group.members)),
                    "protected": group.protected,
                    "members": [_member_detail(member, links) for member in group.members],
                }
                for group in page
            ],
            "activities": [
                item.activity_row()
                for item in snapshot.activities
                if 0 < item.activity_position <= activity_limit
                and selected.isdisjoint(item.evidence_keys)
            ],
            "has_older": bool(cursor),
            "next_before": cursor,
        },
        "mid_term": {
            "state": snapshot.state,
            "rolling_text": snapshot.rolling_text,
            "updated_at": snapshot.updated_at,
            "source_count": snapshot.source_count,
            "reflection_text": snapshot.reflection_text,
        },
        "index_available": (
            self._memory.index is not None
            and self._memory.config.enabled
            and not self._memory.failed
        ),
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
    task.add_done_callback(partial(on_focus_task_done, self))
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
    if snapshot is None:
        self._navigation.dispatch.clear()
    self._pseudo_cli_snapshot = snapshot
    self._publish_pseudo_cli_change()


def working_memory_capacity(self: Heartbeat) -> int | None:
    """返回启用的工作记忆容量。"""
    return self._config.working_memory_capacity


def pseudo_cli_snapshot(self: Heartbeat):
    """返回最近一次由心跳构造的模型视野快照。"""
    page = self._pseudo_cli_snapshot
    if page and page.request and not self._navigation.dispatch.available(page.request):
        page = replace(page, model_context_text="", request=None)
        self._pseudo_cli_snapshot = page
    return page


def pseudo_cli_image(self: Heartbeat, image_ref: str) -> VisionImage | None:
    """Read only the bytes submitted on the last still-authorized attempt."""
    return self._navigation.dispatch.image(image_ref)


async def working_memory_focus(self: Heartbeat) -> tuple[int, int | None] | None:
    """返回当前工作记忆的容量与焦点边界。"""
    if self._working_memory is None or not self._working_memory.is_ready:
        return None
    return self._config.working_memory_capacity, await self._working_memory.focus_boundary()
