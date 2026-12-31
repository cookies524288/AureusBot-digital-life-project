"""One Planner decision with an optional private emotional assessment (D400)."""

import asyncio
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest

from aureus.body import Body
from aureus.common import BodyConfig, BudgetCalendar, HeartbeatConfig, JudgeConfig, ManualClock
from aureus.heartbeat import (
    EVENT_JUDGMENT,
    EVENT_MESSAGE,
    Heartbeat,
    MessageRoute,
    OutgoingMessage,
    Perception,
    TrustLevel,
)
from aureus.identity import Identity
from aureus.organs import (
    CallAttempt,
    CallPurpose,
    OrganCallError,
    OrganRequest,
    OrganResponse,
    assemble_messages,
)
from aureus.safety import EmergencyStop, Ledger, PermissionChecker
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineQuery,
    TimelineRecord,
    VisibilityScope,
)
from tests.planner_fixtures import is_reply_review, plan_response

pytestmark = pytest.mark.asyncio

NOW = datetime(2026, 11, 17, 12, 0, tzinfo=UTC)
CALENDAR = BudgetCalendar(UTC)
CHANNEL = "terminal"
MONTHLY_LIMIT = 1_400_000  # 今日额度 10 万 token
PLAN = '{"reply": true, "intent": "回应一下", "length": "短", "reason": "要回"}'
GOOD_JUDGMENT = (
    '{"others": [{"subject": "sender", "emotion": "hurt", "intensity": 0.6, "confidence": 0.8}],'
    ' "toward_me": [{"kind": "offense", "intensity": 0.7, "confidence": 0.9}]}'
)


class ScriptedOrgans:
    """Attach a scripted assessment to the Planner action when requested."""

    def __init__(self, judge: list[str | BaseException] | None) -> None:
        self.judge = judge
        self.requests: list[OrganRequest] = []

    def plan(self, request: OrganRequest) -> OrganResponse:
        return plan_response(request, PLAN)

    async def call(self, request: OrganRequest) -> OrganResponse:
        self.requests.append(request)
        assert request.organ_id != "judge"
        if request.context.get("task") != "plan":
            return OrganResponse(organ_id=request.organ_id, suggestion="好的。")
        response = self.plan(request)
        if not self.judge or not response.tool_calls:
            return response
        first, *rest = response.tool_calls
        tool = next(item for item in request.tools if item.name == first.name)
        if "judgment" not in tool.parameters["properties"]:
            return response
        report = self.judge.pop(0)
        if isinstance(report, BaseException):
            raise report
        try:
            value = json.loads(report)
        except ValueError:
            value = report
        first = replace(first, arguments={**first.arguments, "judgment": value})
        return replace(response, tool_calls=(first, *rest))


class GatedReplyer(ScriptedOrgans):
    """Hold the first reply while Heartbeat can collect the completed assessment."""

    def __init__(
        self,
        judgments: list[str | BaseException],
        gate: asyncio.Event,
        started: asyncio.Event,
    ) -> None:
        super().__init__(judgments)
        self.gate = gate
        self.started = started
        self.cancelled = False

    async def call(self, request: OrganRequest) -> OrganResponse:
        response = await super().call(request)
        if request.organ_id == "replyer" and not self.started.is_set():
            self.started.set()
            try:
                await self.gate.wait()
            except asyncio.CancelledError:
                self.cancelled = True
                raise
        return response


@dataclass
class Rig:
    ledger: Ledger
    timeline: TimelineDatabase
    organs: ScriptedOrgans
    heartbeat: Heartbeat
    sent: list[OutgoingMessage] = field(default_factory=list)

    async def exchange(self, content: str) -> None:
        assert self.heartbeat.submit(
            Perception(
                channel=CHANNEL,
                sender_id="local",
                content=content,
                visibility=VisibilityScope.USER_ONLY,
                trust=TrustLevel.VERIFIED_USER,
            )
        )
        await self.heartbeat.beat()
        await self.heartbeat.wait_for_thought()
        await self.heartbeat.beat()
        await self.settle_judgments()
        if self.heartbeat._thought and self.heartbeat._thought.navigation_opened:
            await self.heartbeat.wait_for_thought()
            await self.heartbeat.beat()

    async def settle_judgments(self) -> None:
        await self.heartbeat.beat()

    def records(self, event_type: str) -> list[TimelineRecord]:
        return list(self.timeline.query(TimelineQuery(event_type=event_type, limit=100)))

    def organ_ids(self) -> list[str]:
        return [request.organ_id for request in self.organs.requests]

    def replies(self) -> list[str]:
        return [r.content for r in self.records(EVENT_MESSAGE) if r.actor_type is ActorType.ME]


@pytest.fixture
def made() -> Iterator[list[Rig]]:
    rigs: list[Rig] = []
    yield rigs
    for rig in rigs:
        rig.ledger.close()
        rig.timeline.close()


def make_rig(
    made: list[Rig],
    tmp_path: Path,
    judge: list[str | BaseException] | None,
    *,
    enabled: bool = True,
    used_today: int = 0,
    context_messages: int = 5,
    organs: ScriptedOrgans | None = None,
    config: HeartbeatConfig | None = None,
) -> Rig:
    clock = ManualClock(NOW)
    db_path = tmp_path / "aureus.db"
    ledger = Ledger(db_path, clock, calendar=CALENDAR)
    timeline = TimelineDatabase(db_path, clock)
    ledger.open()
    timeline.open()
    if used_today:
        ledger.record(
            "replyer", [CallAttempt("m", "p", prompt_tokens=used_today, completion_tokens=0)]
        )
    emergency_stop = EmergencyStop(tmp_path / "halt.json", clock)
    organs = organs or ScriptedOrgans(judge)
    beating = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(
            {
                "facts": {"name": "小测", "birthday": "2008-01-01"},
                "user": {"name": "阿明"},
                "persona": {"immutable": "温和。", "behavior_style": "少打断。"},
            }
        ),
        config=config or HeartbeatConfig(),
        permissions=PermissionChecker(emergency_stop),
        emergency_stop=emergency_stop,
        timezone=UTC,
        body=Body(BodyConfig(), MONTHLY_LIMIT, ledger, clock, CALENDAR, timeline=timeline),
        judge=JudgeConfig(enabled=enabled, context_messages=context_messages),
    )
    rig = Rig(ledger, timeline, organs, beating)
    beating.attach_channel(CHANNEL, rig.sent.append)
    beating.wake_up()
    made.append(rig)
    return rig


async def test_planner_returns_action_and_judgment_in_one_call(
    made: list[Rig], tmp_path: Path
) -> None:
    config = HeartbeatConfig(
        planner_max_rounds=1, planner_max_calls_per_round=1, planner_max_total_calls=1
    )
    rig = make_rig(made, tmp_path, [GOOD_JUDGMENT], config=config)
    await rig.exchange("你这个破 AI")

    assert rig.organ_ids() == ["planner", "replyer", "planner"]
    planner, replyer, review = rig.organs.requests
    assert is_reply_review(review)
    assert [tool.name for tool in review.tools] == ["stop"]
    assert "上一条回复已送达" in review.prompt
    assert "收到新消息。" not in review.prompt
    assert planner.purpose is CallPurpose.USER_REPLY
    assert planner.prompt.count("你这个破 AI") == 1
    system, *dialogue = assemble_messages(planner)
    assert "toward_me" in system["content"]
    assert all("toward_me" not in message["content"] for message in dialogue)
    assert all("toward_me" not in message["content"] for message in assemble_messages(replyer))
    assert rig.replies() == ["好的。"]
    [record] = rig.records(EVENT_JUDGMENT)
    assert record.visibility is VisibilityScope.PRIVATE
    assert record.metadata["judgment"]["toward_me"][0]["kind"] == "offense"
    user, reply = rig.records(EVENT_MESSAGE)
    assert record.metadata["in_reply_to"] == [user.id]
    assert record.metadata["round_id"] == reply.metadata["round_id"]
    assert "judgment" not in reply.metadata


@pytest.mark.parametrize(
    "outcome",
    [
        None,
        "乱码",
        '{"others":[],"toward_me":[{"kind":"x","intensity":1,"confidence":1}]}',
        '{"others":[{"source_record_id":999,"subject":"sender","emotion":"joy",'
        '"intensity":1,"confidence":1}],"toward_me":[]}',
    ],
)
async def test_missing_or_invalid_judgment_leaves_the_reply_unchanged(
    made: list[Rig], tmp_path: Path, outcome: str | None
) -> None:
    rig = make_rig(made, tmp_path, [outcome] if outcome is not None else None)
    await rig.exchange("在吗")
    assert rig.organ_ids() == ["planner", "replyer", "planner"]
    assert is_reply_review(rig.organs.requests[-1])
    assert rig.replies() == ["好的。"]
    [record] = rig.records(EVENT_JUDGMENT)
    assert "judgment" not in record.metadata
    assert record.metadata["failure"]
    assert record.visibility is VisibilityScope.PRIVATE


@pytest.mark.parametrize(("enabled", "used_today"), [(False, 0), (True, 90_000)])
async def test_disabled_or_low_energy_omits_the_field_and_instruction(
    made: list[Rig], tmp_path: Path, enabled: bool, used_today: int
) -> None:
    rig = make_rig(made, tmp_path, [GOOD_JUDGMENT], enabled=enabled, used_today=used_today)
    await rig.exchange("在吗")
    assert rig.organ_ids() == ["planner", "replyer", "planner"]
    assert is_reply_review(rig.organs.requests[-1])
    planner = rig.organs.requests[0]
    assert all("toward_me" not in message["content"] for message in assemble_messages(planner))
    assert all("judgment" not in tool.parameters["properties"] for tool in planner.tools)
    assert rig.replies() == ["好的。"]
    assert rig.records(EVENT_JUDGMENT) == []


async def test_single_sender_review_uses_only_the_initial_assessment(
    made: list[Rig], tmp_path: Path
) -> None:
    class ReviewingOrgans(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            response = await super().call(request)
            if request.organ_id == "replyer" and len(self.requests) == 2:
                marker = re.search(r"<(reply_review_[0-9a-f]{32})>", request.prompt)
                assert marker is not None
                tag = marker.group(1)
                return OrganResponse(request.organ_id, f"<{tag}>改成口语</{tag}>")
            return response

    organs = ReviewingOrgans([GOOD_JUDGMENT])
    rig = make_rig(made, tmp_path, [], organs=organs, context_messages=0)
    await rig.exchange("在吗")
    assert rig.organ_ids() == ["planner", "replyer", "planner", "replyer", "planner"]
    first, _, revised, _, review = organs.requests
    assert is_reply_review(review) and not is_reply_review(revised)
    assert "不参考历史" in assemble_messages(first)[0]["content"]
    assert all("toward_me" not in message["content"] for message in assemble_messages(revised))
    assert all("judgment" not in tool.parameters["properties"] for tool in revised.tools)
    [report] = rig.records(EVENT_JUDGMENT)
    assert report.metadata["judgment"]["others"][0]["emotion"] == "hurt"
    assert rig.replies() == ["好的。"]


async def test_declined_reply_still_collects_the_judgment(made: list[Rig], tmp_path: Path) -> None:
    class DecliningOrgans(ScriptedOrgans):
        def plan(self, request: OrganRequest) -> OrganResponse:
            return plan_response(request, {"reply": False, "reason": "不想回"})

    rig = make_rig(made, tmp_path, [], organs=DecliningOrgans([GOOD_JUDGMENT]))
    await rig.exchange("在吗")

    assert rig.organ_ids() == ["planner"]
    assert rig.replies() == []
    [record] = rig.records(EVENT_JUDGMENT)
    assert record.metadata["judgment"]["others"][0]["emotion"] == "hurt"


async def test_reply_failure_still_collects_the_judgment(made: list[Rig], tmp_path: Path) -> None:
    class FailingReplyer(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.organ_id != "replyer":
                return await super().call(request)
            self.requests.append(request)
            raise OrganCallError("replyer", ["模型失败"])

    rig = make_rig(made, tmp_path, [], organs=FailingReplyer([GOOD_JUDGMENT]))
    await rig.exchange("在吗")

    assert rig.replies() == []
    assert len(rig.records(EVENT_JUDGMENT)) == 1


async def test_failed_planner_has_no_judgment(made: list[Rig], tmp_path: Path) -> None:
    rig = make_rig(made, tmp_path, [OrganCallError("planner", ["模型失败"])])
    await rig.exchange("在吗")
    assert rig.organ_ids() == ["planner"]
    assert not rig.replies()
    assert not rig.records(EVENT_JUDGMENT)


@pytest.mark.parametrize("cause", ["halt", "shutdown", "invalidated", "revoked"])
async def test_invalidated_suggestion_is_discarded_before_adoption(
    made: list[Rig], tmp_path: Path, cause: str
) -> None:
    gate, started = asyncio.Event(), asyncio.Event()
    organs = GatedReplyer([GOOD_JUDGMENT], gate, started)
    rig = make_rig(
        made, tmp_path, [], organs=organs, config=HeartbeatConfig(shutdown_grace_seconds=0.01)
    )
    assert rig.heartbeat.submit(
        Perception(
            channel=CHANNEL,
            sender_id="local",
            content="在吗",
            visibility=VisibilityScope.USER_ONLY,
            trust=TrustLevel.VERIFIED_USER,
            route=MessageRoute("bot", "group", "group-1", "message-1")
            if cause == "revoked"
            else None,
        )
    )
    await rig.heartbeat.beat()
    await asyncio.wait_for(started.wait(), timeout=5)
    [pending] = rig.heartbeat._pending_judgments
    assert pending.judgment is not None
    if cause == "halt":
        rig.heartbeat.halt("测试急停")
        await rig.heartbeat.beat()
        await rig.heartbeat.wait_for_thought()
        await rig.heartbeat.beat()
        assert organs.cancelled
    elif cause == "shutdown":
        await asyncio.wait_for(rig.heartbeat.shut_down(), timeout=5)
        assert organs.cancelled
    else:
        if cause == "revoked":

            class DeniedInbox:
                def allows(self, key: object) -> bool:
                    return False

            assert pending.source_key is not None
            rig.heartbeat._platform_inbox = cast(Any, DeniedInbox())
        else:
            rig.heartbeat._invalidate_judgments(round_trace=pending.round_trace)
        await rig.heartbeat._collect_finished_judgments()
        rig.heartbeat._platform_inbox = None
        gate.set()
        await rig.heartbeat.wait_for_thought()
        await rig.heartbeat.beat()
    assert not rig.heartbeat._pending_judgments
    assert not rig.records(EVENT_JUDGMENT)
