"""激素接进心跳的测试（路线图 2.3 步骤 4a，D69）：判断结果变成触发，记进时间线，重启后还原。"""

import asyncio
import json
from collections.abc import Iterator
from datetime import UTC, timedelta
from pathlib import Path

import pytest

from aureus.attention import WorkingMemory
from aureus.body import Body
from aureus.common import (
    BodyConfig,
    EmpathyConfig,
    HeartbeatConfig,
    HormonesConfig,
    JudgeConfig,
    ManualClock,
    MoodConfig,
)
from aureus.feedback import FeedbackStore
from aureus.heartbeat import Heartbeat, MessageRoute, Perception, TrustLevel
from aureus.hormones import HormoneKind, Hormones
from aureus.identity import Identity
from aureus.mood import Mood
from aureus.organs import assemble_messages
from aureus.people import AffinityBook, PeopleDirectory
from aureus.safety import EmergencyStop, Ledger, PermissionChecker
from aureus.timeline import TimelineDatabase, TimelineQuery, VisibilityScope
from tests.heartbeat import test_judging_flow
from tests.heartbeat.test_judging_flow import (
    CALENDAR,
    CHANNEL,
    GOOD_JUDGMENT,
    MONTHLY_LIMIT,
    NOW,
    GatedReplyer,
    Rig,
    ScriptedOrgans,
)
from tests.planner_fixtures import is_reply_review
from tests.prompt_assertions import current_state

pytestmark = pytest.mark.asyncio

EVENT_HORMONE_TRIGGERED = "hormone_triggered"


class Env:
    """同一个数据库文件上先后建两个心跳，模拟重启。"""

    def __init__(self, tmp_path: Path) -> None:
        self.tmp_path = tmp_path
        self.clock = ManualClock(NOW)
        self.opened: list[Rig] = []
        self.people: list[PeopleDirectory] = []

    def build(
        self,
        judge: list[str | BaseException],
        *,
        enabled: bool = True,
        state_enabled: bool = True,
        hormone_config: HormonesConfig | None = None,
        body_config: BodyConfig | None = None,
        with_mood: bool = False,
        affinity: AffinityBook | None = None,
        empathy: EmpathyConfig | None = None,
        feedback: FeedbackStore | None = None,
        roleplay: bool = False,
        organs: ScriptedOrgans | None = None,
    ) -> tuple[Rig, Hormones | None]:
        db_path = self.tmp_path / "aureus.db"
        ledger = Ledger(db_path, self.clock, calendar=CALENDAR)
        timeline = TimelineDatabase(db_path, self.clock)
        people = PeopleDirectory(db_path, self.clock)
        for opened in (ledger, timeline, people):
            opened.open()
        people.ensure_user("阿明", [(CHANNEL, "local")])
        stop = EmergencyStop(self.tmp_path / "halt.json", self.clock)
        organs = organs or ScriptedOrgans(judge)
        hormones = Hormones(hormone_config or HormonesConfig()) if enabled else None
        config = HeartbeatConfig(roleplay_mode=roleplay)
        beating = Heartbeat(
            clock=self.clock,
            timeline=timeline,
            organs=organs,
            identity=Identity.model_validate(
                {
                    "facts": {"name": "小测", "birthday": "2008-01-01"},
                    "user": {"name": "阿明"},
                    "persona": {"immutable": "温和。", "behavior_style": "少打断。"},
                }
            ),
            config=config,
            permissions=PermissionChecker(stop),
            emergency_stop=stop,
            timezone=UTC,
            body=Body(
                body_config or BodyConfig(),
                MONTHLY_LIMIT,
                ledger,
                self.clock,
                CALENDAR,
                timeline=timeline,
            ),
            judge=JudgeConfig(state_context_enabled=state_enabled),
            people=people,
            hormones=hormones,
            mood=Mood(MoodConfig()) if with_mood else None,
            affinity=affinity,
            empathy=empathy,
            working_memory=WorkingMemory(timeline, config) if empathy is not None else None,
            feedback=feedback,
        )
        rig = Rig(ledger, timeline, organs, beating)
        beating.attach_channel(CHANNEL, rig.sent.append)
        beating.wake_up()
        self.opened.append(rig)
        self.people.append(people)
        return rig, hormones

    def close(self) -> None:
        for rig in self.opened:
            rig.ledger.close()
            rig.timeline.close()
        for people in self.people:
            people.close()


@pytest.fixture
def env(tmp_path: Path) -> Iterator[Env]:
    environment = Env(tmp_path)
    yield environment
    environment.close()


async def test_a_judged_offense_raises_anger_and_is_recorded(env: Env) -> None:
    rig, hormones = env.build([GOOD_JUDGMENT])
    assert hormones is not None
    await rig.exchange("你这个破 AI")

    assert hormones.level(HormoneKind.ANGER, env.clock.now()) > 0
    [record] = rig.records(EVENT_HORMONE_TRIGGERED)
    assert record.visibility is VisibilityScope.PRIVATE
    assert record.metadata["kind"] == "anger"
    assert isinstance(record.metadata["person_id"], int)


async def test_no_hormones_means_no_trigger_records(env: Env) -> None:
    rig, hormones = env.build([GOOD_JUDGMENT], enabled=False)
    assert hormones is None
    await rig.exchange("你这个破 AI")

    assert rig.records(EVENT_HORMONE_TRIGGERED) == []


async def test_a_calm_judgment_triggers_nothing(env: Env) -> None:
    rig, hormones = env.build(['{"others": [], "toward_me": []}'])
    assert hormones is not None
    await rig.exchange("你好")

    assert rig.records(EVENT_HORMONE_TRIGGERED) == []
    assert hormones.level(HormoneKind.ANGER, env.clock.now()) == 0


@pytest.mark.parametrize("state_enabled", [True, False])
@pytest.mark.parametrize("valid", [True, False])
async def test_judgment_affects_only_the_next_round(
    env: Env, monkeypatch: pytest.MonkeyPatch, *, state_enabled: bool, valid: bool
) -> None:
    """D400 keeps the start-of-turn snapshot even when the report arrives with the action."""
    monkeypatch.setattr(test_judging_flow, "PLAN", test_judging_flow.PLAN.replace('"短"', '"长"'))
    confidence = 1 if valid else 2
    judgment = (
        '{"others": [], "toward_me": [{"kind": "rejection", '
        f'"intensity": 1, "confidence": {confidence}' + "}]}"
    )
    calm = '{"others": [], "toward_me": []}'
    rig, _ = env.build(
        [judgment, calm],
        state_enabled=state_enabled,
        hormone_config=HormonesConfig(hurt_shorten_at=0.3, joy_enabled=False),
        body_config=BodyConfig(stress_enabled=False),
        with_mood=True,
    )
    await rig.exchange("我不想理你了")

    planner, replyer, review = rig.organs.requests
    assert is_reply_review(review)
    assert (planner.organ_id, replyer.organ_id) == ("planner", "replyer")
    assert ("自身状态仅供参考" in planner.system_context) is state_enabled
    assert ("不参考自身状态" in planner.system_context) is not state_enabled
    assert "【判断前的自身状态】" not in planner.system_context
    assert all("toward_me" not in message["content"] for message in assemble_messages(replyer))
    for request in (planner, replyer):
        state = current_state(request)
        assert "低落 0.40" not in state
        assert "心情 -0.20" not in state
        assert "回复长度上限调整为：三五句话" not in state
    assert "三五句话" not in replyer.prompt
    assert len(rig.records(EVENT_HORMONE_TRIGGERED)) == int(valid)

    await rig.exchange("好吧")
    planner, replyer, review = rig.organs.requests[-3:]
    assert is_reply_review(review)
    for request in (planner, replyer):
        state = current_state(request)
        assert ("低落 0.40" in state) is valid
        assert ("心情 -0.20" in state) is valid
        assert ("回复长度上限调整为：三五句话" in state) is valid
    assert ("三五句话" in replyer.prompt) is valid
    assert len(rig.records(EVENT_HORMONE_TRIGGERED)) == int(valid)


@pytest.mark.parametrize("adopt_before_reply", [True, False])
async def test_judgment_uses_adoption_clock_once_without_changing_reply(
    env: Env, adopt_before_reply: bool
) -> None:
    gate, started = asyncio.Event(), asyncio.Event()
    calm = '{"others": [], "toward_me": []}'
    organs = GatedReplyer([GOOD_JUDGMENT, calm], gate, started)
    rig, hormones = env.build([], organs=organs)
    assert hormones is not None
    assert rig.heartbeat.submit(
        Perception(
            channel=CHANNEL,
            sender_id="local",
            content="你这个破 AI",
            visibility=VisibilityScope.USER_ONLY,
            trust=TrustLevel.VERIFIED_USER,
        )
    )
    await rig.heartbeat.beat()
    await asyncio.wait_for(started.wait(), timeout=5)
    assert rig.records(EVENT_HORMONE_TRIGGERED) == []
    assert hormones.level(HormoneKind.ANGER, env.clock.now()) == 0
    env.clock.advance(timedelta(seconds=90))
    if adopt_before_reply:
        await rig.heartbeat._collect_finished_judgments()
        assert not rig.replies()
        assert hormones.level(HormoneKind.ANGER, env.clock.now()) > 0
    gate.set()
    await rig.heartbeat.wait_for_thought()
    await rig.heartbeat.beat()
    assert rig.replies() == ["好的。"]
    [replyer] = [request for request in organs.requests if request.organ_id == "replyer"]
    assert "怒气" not in current_state(replyer)
    [trigger] = rig.records(EVENT_HORMONE_TRIGGERED)
    assert trigger.metadata["kind"] == "anger"
    assert trigger.metadata["triggered_at"] == (NOW + timedelta(seconds=90)).isoformat()
    first_message = next(
        record for record in rig.records("message") if record.actor_type.value == "user"
    )
    assert trigger.metadata["source_record_id"] == first_message.id
    assert hormones.level(HormoneKind.ANGER, env.clock.now()) > 0

    await rig.exchange("还在吗")
    planner = [request for request in organs.requests if request.organ_id == "planner"][-1]
    assert "怒气" in current_state(planner)
    assert len(rig.records(EVENT_HORMONE_TRIGGERED)) == 1


async def test_judge_does_not_reuse_private_or_other_group_evidence(env: Env) -> None:
    calm = '{"others": [], "toward_me": []}'
    rig, _ = env.build([calm, calm, calm], with_mood=True)
    await rig.exchange("私聊证据只出现在终端")
    for group, index, content in (
        ("a", "1", "本群先前消息"),
        ("b", "2", "另一群的消息"),
        ("a", "3", "本群当前消息"),
    ):
        if index == "3":
            sources = [
                record.id
                for record in rig.records("message")
                if record.content in ("私聊证据只出现在终端", "另一群的消息")
            ]
            assert len(sources) == 2
            report = json.loads(GOOD_JUDGMENT)
            report["others"] = [
                {**report["others"][0], "source_record_id": source} for source in sources
            ]
            assert rig.organs.judge is not None
            rig.organs.judge.append(json.dumps(report))
        assert rig.heartbeat.submit(
            Perception(
                CHANNEL,
                "group-member",
                content,
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                MessageRoute("bot", "group", group, index),
                mentioned=True,
            )
        )
        await rig.heartbeat.beat()
        await rig.heartbeat.wait_for_thought()
        await rig.heartbeat.beat()
        await rig.settle_judgments()

    _, review, _, _, group_plan = [
        item for item in rig.organs.requests if item.organ_id == "planner"
    ]
    assert is_reply_review(review)
    assert group_plan.prompt.count("本群当前消息") == 1
    assert "仅可参考同一会话" in group_plan.system_context
    latest = rig.records("judgment")[-1]
    assert "failure" in latest.metadata
    assert rig.records(EVENT_HORMONE_TRIGGERED) == []
    assert len(rig.replies()) == 4
    assert latest.metadata["in_reply_to"] == [
        next(record.id for record in rig.records("message") if record.content == "本群当前消息")
    ]


async def test_roleplay_disallows_state_guidance_for_judgment(env: Env) -> None:
    rig, _ = env.build([GOOD_JUDGMENT], roleplay=True, with_mood=True)
    await rig.exchange("你好吗")
    planner, review = [request for request in rig.organs.requests if request.organ_id == "planner"]
    assert is_reply_review(review)
    assert "不参考自身状态" in planner.system_context
    assert all("【判断前的自身状态】" not in m["content"] for m in assemble_messages(planner))


async def test_levels_are_restored_after_a_restart_and_fade_with_downtime(env: Env) -> None:
    rig, _ = env.build([GOOD_JUDGMENT])
    await rig.exchange("你这个破 AI")
    before = len(rig.records(EVENT_HORMONE_TRIGGERED))
    assert before == 1
    await rig.heartbeat.shut_down()
    env.clock.advance(timedelta(minutes=5))

    _, restored = env.build([])
    assert restored is not None
    assert restored.level(HormoneKind.ANGER, env.clock.now()) > 0

    env.clock.advance(timedelta(days=30))
    _, faded = env.build([])
    assert faded is not None
    assert faded.level(HormoneKind.ANGER, env.clock.now()) == 0
    # 还原不会重复写记录。
    rows = TimelineQuery(event_type=EVENT_HORMONE_TRIGGERED, limit=100)
    assert len(list(env.opened[-1].timeline.query(rows))) == before
