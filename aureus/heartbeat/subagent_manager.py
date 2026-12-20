"""管理后台子代理的并发、会话边界和完成回调（D339）。"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import datetime
from itertools import count
from typing import TYPE_CHECKING, Literal, TypedDict

from aureus.common import Clock
from aureus.heartbeat.conversation_round import _DelegatedRecall
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.perception import Perception
from aureus.heartbeat.subagent_tools import SubagentRejectedError
from aureus.organs import CallPurpose

if TYPE_CHECKING:
    from aureus.heartbeat.conversation_recall import ConversationRecall
    from aureus.heartbeat.subagent_tools import SubagentToolResult

logger = logging.getLogger(__name__)
_RECENT_PER_SESSION = 20
_OVERVIEW_LIMIT = 20
SubagentStatus = Literal["running", "completed", "failed", "timeout", "cancelled"]


class SubagentStatusItem(TypedDict):
    """只包含操作台可以读到的任务状态。"""

    task_id: str
    status: SubagentStatus
    started_at: datetime
    finished_at: datetime | None
    duration_ms: int
    tool_calls: int
    rounds: int


class SubagentsSnapshot(TypedDict):
    """后台任务计数和最近的任务状态。"""

    active_count: int
    recent: list[SubagentStatusItem]


@dataclass(frozen=True, slots=True)
class SubagentTaskRecord:
    """一次派发及其完成结果。"""

    task_id: str
    session_scope: tuple[str, ...]
    conversation_key: ConversationKey | None
    destination: Perception
    task_summary: str
    status: SubagentStatus
    created_at: datetime
    finished_at: datetime | None = None
    rounds: int = 0
    tool_calls: int = 0
    result_summary: str = ""
    sources: _DelegatedRecall | None = field(default=None, repr=False, compare=False)
    unsolicited: bool = False
    person_id: int | None = None
    purpose: CallPurpose = CallPurpose.OPTIONAL


async def current_task_results(
    records: tuple[SubagentTaskRecord, ...],
    recall: ConversationRecall,
) -> tuple[SubagentTaskRecord, ...]:
    """Separate independent results before combining them into a single prompt."""
    if len(records) < 2:
        # A single result only needs the normal checks around each model call.
        return records
    invalid = await recall.invalid_delegations(
        {item.task_id: item.sources for item in records if item.sources is not None}
    )
    return tuple(item for item in records if item.task_id not in invalid)


class SubagentManager:
    """后台任务只向其来源会话交还器官的结论。"""

    def __init__(
        self,
        clock: Clock,
        max_concurrent: int,
        allowed: Callable[[Perception], bool],
        completed: Callable[[SubagentTaskRecord], None],
    ) -> None:
        self._clock = clock
        self._max_concurrent = max_concurrent
        self._allowed = allowed
        self._completed = completed
        self._ids = count(1)
        self._records: dict[str, SubagentTaskRecord] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}

    def spawn[Recall](
        self,
        scope: tuple[str, ...],
        conversation_key: ConversationKey | None,
        destination: Perception,
        task_summary: str,
        work: Callable[[], Awaitable[SubagentToolResult[Recall]]],
        *,
        sources: _DelegatedRecall | None = None,
        unsolicited: bool = False,
        person_id: int | None = None,
        purpose: CallPurpose = CallPurpose.OPTIONAL,
    ) -> SubagentTaskRecord:
        """派发一项后台任务，超限或失权时返回可解释的拒绝。"""
        if not self.allows(destination):
            raise SubagentRejectedError("当前会话不允许派发后台子代理")
        if sum(item.status == "running" for item in self.status(scope)) >= self._max_concurrent:
            raise SubagentRejectedError("当前会话的后台子代理已达到并发上限")
        task_id = f"sa-{next(self._ids)}"
        record = SubagentTaskRecord(
            task_id,
            scope,
            conversation_key,
            destination,
            task_summary,
            "running",
            self._clock.now(),
            sources=sources,
            unsolicited=unsolicited,
            person_id=person_id,
            purpose=purpose,
        )
        self._records[task_id] = record
        task = asyncio.create_task(self._run(record, work), name=f"aureus-subagent-{task_id}")
        self._tasks[task_id] = task
        task.add_done_callback(lambda _: self._tasks.pop(task_id, None))
        return record

    def allows(self, destination: Perception) -> bool:
        """核对后台工作开始及执行期间的实时权限。"""
        return self._allowed(destination)

    async def _run[Recall](
        self, record: SubagentTaskRecord, work: Callable[[], Awaitable[SubagentToolResult[Recall]]]
    ) -> None:
        try:
            result = await work()
        except Exception:
            logger.exception("后台子代理执行失败 task_id=%s", record.task_id)
            self._finish(record, "failed", "后台子代理执行失败")
        else:
            self._finish(record, result.status, result.summary, result.rounds, result.tool_calls)

    def _finish(
        self,
        record: SubagentTaskRecord,
        status: SubagentStatus,
        summary: str = "",
        rounds: int = 0,
        tool_calls: int = 0,
    ) -> None:
        if self._records.get(record.task_id) is not record:
            return
        finished = replace(
            record,
            status=status,
            result_summary=summary,
            rounds=rounds,
            tool_calls=tool_calls,
            finished_at=self._clock.now(),
        )
        del self._records[record.task_id]
        self._records[record.task_id] = finished
        recent = [
            item for item in self.status(record.session_scope) if item.finished_at is not None
        ]
        for item in recent[_RECENT_PER_SESSION:]:
            del self._records[item.task_id]
        if status != "cancelled" and self.allows(record.destination):
            self._completed(finished)

    def status(
        self, scope: tuple[str, ...], task_id: str | None = None
    ) -> tuple[SubagentTaskRecord, ...]:
        """只查看同一会话的进行中和近期任务。"""
        if task_id is not None:
            record = self._records.get(task_id)
            return (record,) if record is not None and record.session_scope == scope else ()
        return tuple(
            record for record in reversed(self._records.values()) if record.session_scope == scope
        )

    def cancel(self, scope: tuple[str, ...], task_id: str, reason: str = "") -> bool:
        """只终止同一会话内仍在运行的任务。"""
        records = self.status(scope, task_id)
        if not records or records[0].status != "running":
            return False
        self._finish(records[0], "cancelled", reason)
        self._tasks[task_id].cancel()
        return True

    async def cancel_all(self, reason: str) -> None:
        """取消后台工作并等待器官释放资源。"""
        tasks = tuple(self._tasks.values())
        self.cancel_running(reason)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def cancel_running(self, reason: str) -> None:
        """立即发出取消，供急停和维护暂停使用。"""
        for record in tuple(self._records.values()):
            self.cancel(record.session_scope, record.task_id, reason)

    def snapshot(self) -> SubagentsSnapshot:
        """操作台仅使用显式投影出的时间和计数。"""
        now = self._clock.now()
        recent = [
            SubagentStatusItem(
                task_id=record.task_id,
                status=record.status,
                started_at=record.created_at,
                finished_at=record.finished_at,
                duration_ms=max(
                    0, int(((record.finished_at or now) - record.created_at).total_seconds() * 1000)
                ),
                tool_calls=record.tool_calls,
                rounds=record.rounds,
            )
            for record in list(reversed(self._records.values()))[:_OVERVIEW_LIMIT]
        ]
        return {
            "active_count": sum(row.status == "running" for row in self._records.values()),
            "recent": recent,
        }
