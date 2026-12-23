"""探索状态和只读探索流程；写入只在心跳中完成（D79）。"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from sqlite3 import Connection
from typing import cast

from aureus.actions.search import SearchProvider
from aureus.actions.web import WebPage, WebReader
from aureus.agenda import Finding, FindingStore, InterestStore
from aureus.agenda.open_loops import MAX_OPEN_LOOP_TITLE, OpenLoop, OpenLoopDraft
from aureus.attention.action_memory import ActionReceipt, admit_action
from aureus.attention.focus_memory import FocusMemory
from aureus.body import EnergyTier
from aureus.common import BudgetCalendar, ExplorationConfig
from aureus.common.async_cleanup import wait_for_cleanup
from aureus.heartbeat import events
from aureus.heartbeat import exploration as rules
from aureus.heartbeat.context import build_exploration_prompt
from aureus.organs import CallPurpose, OrganRequest, OrganResponse
from aureus.safety import PermissionChecker
from aureus.safety.permissions import ACTION_READ_WEB, ACTION_WEB_SEARCH
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineQuery,
    TimelineRecord,
    VisibilityScope,
)
from aureus.timeline.database import PrivateEvent

logger = logging.getLogger(__name__)
_RESTORE_LIMIT = 50
_MAX_FETCHES = 2

type CuriosityAdmission = Callable[[Connection, OpenLoop], bool]


@dataclass(frozen=True)
class ExplorationOutcome:
    """后台返回的资料建议；没有任何已写入状态。"""

    outcome: rules.ExplorationResult
    url: str = ""
    title: str = ""
    finding: str = ""
    failure: str = ""


@dataclass(frozen=True)
class ExplorationSettlement:
    """The committed outcome may differ from the suggestion when a finding write fails."""

    open_loop_id: int | None
    share: OpenLoopDraft | None
    text: str


_RESULT_TEXT = {
    rules.ExplorationResult.FOUND: "已保存探索收获",
    rules.ExplorationResult.BORING: "探索后没有值得记录的收获",
    rules.ExplorationResult.NO_RESULTS: "探索没有找到资料",
    rules.ExplorationResult.SEARCH_FAILED: "探索时搜索失败",
    rules.ExplorationResult.FETCH_FAILED: "探索时读取资料失败",
    rules.ExplorationResult.SUMMARY_FAILED: "探索时整理资料失败",
    rules.ExplorationResult.BLOCKED: "探索未获准",
    rules.ExplorationResult.RECORD_FAILED: "探索收获保存失败",
}


class ExplorationTracker:
    """从开始记录恢复次数；写失败就停止本次运行的探索，不补记。"""

    def __init__(
        self,
        timeline: TimelineDatabase,
        calendar: BudgetCalendar,
        interests: InterestStore | None,
        findings: FindingStore | None,
        config: ExplorationConfig,
        search: SearchProvider | None,
        reader: WebReader,
        has_organ: bool,
        focus_memory: FocusMemory | None = None,
    ) -> None:
        self.timeline, self.calendar = timeline, calendar
        self.interests, self.findings = interests, findings
        self.config = config
        if interests is None or not interests.config.enabled:
            self.config = self.config.model_copy(update={"enabled": False})
        self.search, self.reader = search, reader
        self.has_organ = has_organ
        self.focus_memory = focus_memory
        self.state = rules.ExplorationState()
        self.last_explored: dict[int, datetime] = {}
        self.failed = self._restored = False
        self._day: date | None = None
        self._missing_logged: set[str] = set()
        self._active_exploration: int | None = None

    def finding_to_share(self, now: datetime, *, after_id: int = 0) -> Finding | None:
        """仅给已通过把关的主动联系附加资料；读取失败仍可按原原因联系。"""
        if self.interests is None or not self.interests.config.enabled or self.findings is None:
            return None
        try:
            since = now - timedelta(days=self.config.share_within_days)
            return self.findings.oldest_unshared(since, after_id=after_id)
        except Exception:
            logger.exception("分享收获读不了，这次不附加")
            return None

    def mark_shared(self, finding_id: int, message_id: int, now: datetime) -> None:
        """主动消息已落盘才标记；失败只记日志，以后可能再提一次。"""
        try:
            if self.findings is not None:
                self.findings.mark_shared(finding_id, message_id, now)
        except Exception:
            logger.exception("收获分享标记失败，不补记")

    def restore(self, now: datetime) -> None:
        """只读最近开始的事实；读取失败允许下一拍再读。"""
        try:
            query = TimelineQuery(
                event_type=events.EVENT_EXPLORATION_STARTED,
                actor_type=ActorType.ME,
                latest=True,
                limit=_RESTORE_LIMIT,
            )
            records = self.timeline.query(query)
            day = self.calendar.day_of(now)
            count = sum(self.calendar.day_of(r.timestamp) == day for r in records)
            if len(records) == _RESTORE_LIMIT and self.calendar.day_of(records[0].timestamp) == day:
                count = max(count, self.config.max_per_day)
            self.state = rules.ExplorationState(count, records[-1].timestamp if records else None)
            self.last_explored = {
                interest: r.timestamp
                for r in records
                if type(interest := r.metadata.get("interest_id")) is int
            }
            self._day, self._restored, self.failed = day, True, False
        except Exception:
            self.failed = True
            logger.exception("探索历史读不了，这一拍不探索")

    def begin_beat(self, now: datetime) -> None:
        """跨预算日清次数；读取未成功时再试，写入失败保持停止。"""
        if not self.config.enabled:
            return
        if not self._restored:
            self.restore(now)
        if self._day != self.calendar.day_of(now):
            self.state = replace(self.state, explorations_today=0)
            self._day = self.calendar.day_of(now)

    def ready(
        self,
        now: datetime,
        *,
        tier: EnergyTier | None,
        night: bool,
        curiosity: bool = False,
    ) -> bool:
        """判断兴趣、预算和冷却，不消耗探索名额。"""
        if not self.config.enabled or self.failed or not self._restored:
            return False
        items = self.interests.active() if self.interests is not None else []
        return rules.decide(
            now=now,
            config=self.config,
            state=self.state,
            interests=[
                rules.InterestStatus(item.id, self.last_explored.get(item.id)) for item in items
            ],
            effective_tier=tier,
            night=night,
            halted=False,
            busy=False,
            cautious=False,
            has_search=self.search is not None,
            has_organ=self.has_organ,
            curiosity=curiosity,
        ).allowed

    async def prepare(
        self,
        now: datetime,
        *,
        tier: EnergyTier | None,
        night: bool,
        halted: bool,
        busy: bool,
        cautious: bool,
        open_loop: OpenLoop | None = None,
        admit_curiosity: CuriosityAdmission | None = None,
        topic: str | None = None,
    ) -> TimelineRecord | None:
        """在拍里读取在用兴趣并把关；缺服务只记一次日志。"""
        if not self.config.enabled or self.failed or not self._restored:
            return None
        try:
            items = (
                self.interests.active() if self.interests is not None and open_loop is None else []
            )
            decision = rules.decide(
                now=now,
                config=self.config,
                state=self.state,
                interests=[
                    rules.InterestStatus(item.id, self.last_explored.get(item.id))
                    for item in items
                    if topic is None or item.text == topic
                ],
                effective_tier=tier,
                night=night,
                halted=halted,
                busy=busy,
                cautious=cautious,
                has_search=self.search is not None,
                has_organ=self.has_organ,
                curiosity=open_loop is not None,
            )
            missing = decision.blocked_by
            if missing in ("no_search", "no_organ") and missing not in self._missing_logged:
                self._missing_logged.add(missing)
                logger.warning(
                    "%s，不探索", "没配搜索服务" if missing == "no_search" else "没配总结器官"
                )
            if open_loop is not None:
                if not decision.allowed or admit_curiosity is None or not open_loop.explorable:
                    return None
                return await wait_for_cleanup(
                    asyncio.create_task(self._start_curiosity(now, open_loop, admit_curiosity))
                )
            interest_id = decision.interest_id
            return self.start(interest_id, now) if interest_id is not None else None
        except Exception:
            logger.exception("兴趣读不了，这一拍不探索")
            return None

    async def _start_curiosity(
        self, now: datetime, item: OpenLoop, allowed: CuriosityAdmission
    ) -> TimelineRecord | None:
        # The timeline writer serializes the last owner check and start with agenda edits.
        def admit(connection: Connection) -> tuple[None, list[PrivateEvent]]:
            if not allowed(connection, item):
                return None, []
            return None, [
                PrivateEvent(
                    events.EVENT_EXPLORATION_STARTED,
                    f"探索：{item.title}",
                    ActorType.ME,
                    {"interest_id": None, "query": item.title, "open_loop_id": item.id},
                )
            ]

        try:
            _, records = await asyncio.wrap_future(self.timeline.submit_audited_change(admit))
        except Exception:
            self.failed = True
            logger.exception("探索开始记录写失败，本次运行停止探索")
            return None
        if not records:
            return None
        [record] = records
        self._active_exploration = record.id
        self.state = rules.ExplorationState(self.state.explorations_today + 1, now)
        return record

    def start(self, interest_id: int, now: datetime) -> TimelineRecord | None:
        """开始记录写成功后才占次数，之后失败也算一次。"""
        item = self.interests.get(interest_id) if self.interests is not None else None
        if item is None:
            return None
        metadata = {"interest_id": interest_id, "query": item.text}
        try:
            record = self.timeline.append(
                events.EVENT_EXPLORATION_STARTED,
                f"探索：{item.text}",
                ActorType.ME,
                visibility=VisibilityScope.PRIVATE,
                metadata=metadata,
            )
        except Exception:
            self.failed = True
            logger.exception("探索开始记录写失败，本次运行停止探索")
            return None
        self.state = rules.ExplorationState(self.state.explorations_today + 1, now)
        self._active_exploration = record.id
        self.last_explored[interest_id] = now
        return record

    async def finish(
        self,
        started: TimelineRecord,
        outcome: ExplorationOutcome,
    ) -> ExplorationSettlement | None:
        """保存真实探索结果，返回可闭环的未完之事编号。"""
        finding_id = None
        open_loop_id = started.metadata.get("open_loop_id")
        if self._active_exploration != started.id:
            return None
        self._active_exploration = None
        if outcome.outcome is rules.ExplorationResult.FOUND:
            try:
                finding = await asyncio.to_thread(
                    cast(FindingStore, self.findings).add,
                    started.metadata["interest_id"],
                    outcome.finding,
                    outcome.title,
                    outcome.url,
                    **({"open_loop_id": open_loop_id} if open_loop_id is not None else {}),
                )
                finding_id = finding.id
            except Exception:
                self.failed = True
                outcome = replace(outcome, outcome=rules.ExplorationResult.RECORD_FAILED)
                logger.exception("收获写失败，本次运行停止探索")
        text = _RESULT_TEXT[outcome.outcome]
        receipt = ActionReceipt(
            "explore",
            "confirmed"
            if finding_id is not None
            else "blocked"
            if outcome.outcome == rules.ExplorationResult.BLOCKED
            else "failed",
            text,
            str(started.id),
        )
        try:
            await self.timeline.async_append(
                events.EVENT_EXPLORATION_RESULT,
                f"探索结果：{outcome.outcome.value}",
                ActorType.ME,
                visibility=VisibilityScope.PRIVATE,
                metadata={
                    "started_id": started.id,
                    "interest_id": started.metadata["interest_id"],
                    "outcome": outcome.outcome.value,
                    "url": outcome.url,
                    "failure": outcome.failure,
                    "finding_id": finding_id,
                    **receipt.metadata(self.focus_memory),
                    **({"open_loop_id": open_loop_id} if open_loop_id is not None else {}),
                },
                after_insert=admit_action(self.focus_memory, "探索"),
            )
        except Exception:
            self.failed = True
            logger.exception("探索结果写失败，本次运行停止探索")
            return None
        completed = outcome.outcome in (
            rules.ExplorationResult.FOUND,
            rules.ExplorationResult.BORING,
            rules.ExplorationResult.NO_RESULTS,
        )
        share = None
        if finding_id is not None:
            title = f"想分享探索收获：{started.metadata['query']}"
            share = OpenLoopDraft(
                title[:MAX_OPEN_LOOP_TITLE],
                "share",
                "exploration",
                detail=f"finding:{finding_id}",
            )
        return ExplorationSettlement(
            open_loop_id if completed and type(open_loop_id) is int else None, share, text
        )


async def explore(
    config: ExplorationConfig,
    search: SearchProvider,
    reader: WebReader,
    call: Callable[[OrganRequest], Awaitable[OrganResponse]],
    checker: PermissionChecker,
    query: str,
) -> ExplorationOutcome:
    """后台只搜索、读网页、问器官，返回资料建议，不碰时间线和存储。"""
    if not checker.check(ACTION_WEB_SEARCH).allowed:
        return ExplorationOutcome(rules.ExplorationResult.BLOCKED)
    try:
        results = await search.search(query, config.max_results)
    except Exception:
        logger.exception("探索搜索失败")
        return ExplorationOutcome(rules.ExplorationResult.SEARCH_FAILED)
    if not results:
        return ExplorationOutcome(rules.ExplorationResult.NO_RESULTS)
    index = 0
    while True:
        result = results[index]
        if not checker.check(ACTION_READ_WEB).allowed:
            return ExplorationOutcome(rules.ExplorationResult.BLOCKED)
        page = await reader.read(result.url)
        if isinstance(page, WebPage):
            break
        index += 1
        if index == min(len(results), _MAX_FETCHES):
            return ExplorationOutcome(
                rules.ExplorationResult.FETCH_FAILED, url=result.url, failure=page.value
            )
    prompt, system = build_exploration_prompt(query, page)
    try:
        request = OrganRequest(
            config.organ,
            prompt,
            system_context=system,
            purpose=CallPurpose.OPTIONAL,
            context={"task": "exploration_summary"},
        )
        response = await call(request)
        summary = rules.parse_summary(response.suggestion)
    except Exception:
        logger.exception("探索总结失败")
        summary = None
    if summary is None:
        return ExplorationOutcome(rules.ExplorationResult.SUMMARY_FAILED, url=page.url)
    return ExplorationOutcome(
        rules.ExplorationResult.FOUND if summary.interesting else rules.ExplorationResult.BORING,
        url=page.url,
        title=page.title,
        finding=summary.finding,
    )
