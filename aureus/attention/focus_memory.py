"""将当前页消息交给 focus 器官精选，并维护工作记忆上下文。"""

import json
import logging
from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime, tzinfo
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from aureus.attention.working_memory import (
    ALL_SCOPE,
    SummaryBatch,
    build_working_memory_summary_request,
    summarize,
)
from aureus.organs import (
    ModelPreference,
    OrganCallError,
    OrganRequest,
    OrganResponse,
)
from aureus.timeline import ActorType, TimelineDatabase, TimelineRecord
from aureus.timeline.focus_memory import FocusMemoryStore

logger = logging.getLogger(__name__)


class FocusSelection(BaseModel):
    """器官精选的原始消息编号和简短理由。"""

    model_config = ConfigDict(extra="forbid")

    record_id: int = Field(validation_alias="id")
    why: str = Field(max_length=32)


def build_focus_select_request(
    messages: Sequence[TimelineRecord],
    user_name: str,
    timezone: tzinfo | None,
    preference: ModelPreference,
) -> OrganRequest:
    """只请求消息编号与极短原因，不请求改写原文。"""
    rows = [
        {
            "id": record.id,
            "time": record.timestamp.isoformat(),
            "speaker": record.actor_id,
            "content": record.content,
        }
        for record in messages
    ]
    return OrganRequest(
        "focus",
        json.dumps(
            {"user_name": user_name, "timezone": str(timezone), "messages": rows},
            ensure_ascii=False,
        ),
        context={"task": "working_memory_focus"},
        model_preference=preference,
        system_context=(
            "从当前页挑选之后可能仍有用的消息。只返回严格 JSON："
            '{"items":[{"id":123,"why":"不超过16字"}]}。'
            "仅引用输入中真实 id，不改写消息原文；没有值得记住的内容返回空数组。"
        ),
    )


class FocusMemory:
    """封装规则入池、并行筛选、轨迹与压缩摘要读取。"""

    def __init__(self, store: FocusMemoryStore, timeline: TimelineDatabase) -> None:
        self.store = store
        self.timeline = timeline

    async def compact(
        self,
        capacity: int,
        retain: int,
        now: datetime,
        call: Callable[[OrganRequest], Awaitable[OrganResponse]],
        preference: ModelPreference,
    ) -> None:
        """容量到达时复用已有 WorkingMemory 摘要器官并压旧留新。"""
        items = await self.timeline.async_read(
            lambda: self.store.items(capacity, oldest_first=True)
        )
        if len(items) < capacity:
            return
        count = capacity - retain
        oldest = items[:count]
        ids = [int(item["record_id"]) for item in oldest]
        records = await self.timeline.async_read(
            lambda: [self.timeline.get(record_id) for record_id in ids]
        )
        selected = [record for record in records if record is not None]
        summaries = await self.timeline.async_read(self.store.summaries)
        previous = summaries[-1]["content"] if summaries else ""
        request = build_working_memory_summary_request(previous, selected, preference)
        batch = SummaryBatch(ids[-1], ((ALL_SCOPE, request),))
        outcome = await summarize(batch, call)
        if outcome.summaries is None:
            return
        summary = await self.timeline.async_append(
            "working_memory_summary",
            outcome.summaries[ALL_SCOPE],
            ActorType.ME,
            metadata={"through": outcome.through, "source": "focus"},
        )
        await self.timeline.async_read(self.store.archive_items, ids, summary.id)

    async def select_page(
        self,
        records: Sequence[TimelineRecord],
        *,
        scope_label: str,
        user_name: str,
        timezone: tzinfo | None,
        preference: ModelPreference,
        now: datetime,
        call: Callable[[OrganRequest], Awaitable[OrganResponse]],
    ) -> None:
        """并行筛选当前页未审消息，只保存页内存在的编号。"""
        unseen = set(self.store.unseen([record.id for record in records]))
        pending = [record for record in records if record.id in unseen]
        if not pending:
            return
        try:
            response = await call(
                build_focus_select_request(pending, user_name, timezone, preference)
            )
        except OrganCallError:
            logger.exception("focus 器官调用失败")
            return
        try:
            payload = json.loads(response.suggestion)
            if not isinstance(payload, dict) or set(payload) != {"items"}:
                raise ValueError("focus 结果必须只含 items 数组")
            if not isinstance(payload["items"], list):
                raise ValueError("focus items 必须是数组")
            selected = [FocusSelection.model_validate(item) for item in payload["items"]]
            allowed = {record.id for record in pending}
            self.store.add_items(
                [(item.record_id, item.why) for item in selected if item.record_id in allowed],
                source="focus",
                scope_label=scope_label,
                now=now,
            )
        except (ValueError, KeyError, TypeError, ValidationError):
            logger.exception("focus 器官返回无效的精选结果")
            return
        self.store.mark_seen(list(unseen), now)

    def record_rule_items(
        self,
        records: Sequence[TimelineRecord],
        *,
        reason: str,
        scope_label: str,
        now: datetime,
    ) -> None:
        """按明确规则收录消息并标记已审，避免再次调用器官。"""
        self.store.add_items(
            [(record.id, reason) for record in records],
            source="rule",
            scope_label=scope_label,
            now=now,
        )
        self.store.mark_seen([record.id for record in records], now)

    def record_activity(
        self,
        kind: Literal["tool", "navigation", "state"],
        summary: str,
        *,
        scope_label: str | None,
        now: datetime,
    ) -> None:
        """追加一条工具、导航或自身状态轨迹。"""
        self.store.add_activity(kind, summary, scope_label=scope_label, now=now)

    async def context(self, activity_limit: int = 15) -> tuple[str, str]:
        """生成滚动摘要与精选原文、近期轨迹组成的工作记忆层。"""
        items = await self.timeline.async_read(self.store.items, 200)
        ids = [item["record_id"] for item in items]
        records = await self.timeline.async_read(
            lambda: [self.timeline.get(record_id) for record_id in ids]
        )
        visible = {record.id: record for record in records if record is not None}
        focus_rows = []
        for item in items:
            record = visible.get(int(item["record_id"]))
            if record is not None:
                focus_rows.append(
                    {
                        "record_id": record.id,
                        "content": record.content,
                        "why": item["why"],
                        "source": item["scope_label"],
                    }
                )
        activities = await self.timeline.async_read(lambda: self.store.activities(activity_limit))
        summaries = await self.timeline.async_read(self.store.summaries)
        summary = str(summaries[-1]["content"]) if summaries else ""
        return summary, json.dumps(
            {"精选消息": focus_rows, "自我轨迹": activities}, ensure_ascii=False
        )
