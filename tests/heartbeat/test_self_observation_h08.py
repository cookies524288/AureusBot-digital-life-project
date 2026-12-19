"""H08: self-observation describes the real task, focus, and evidence without false claims."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from aureus.body import Body, BodySampleStore
from aureus.common import BodyConfig, BudgetCalendar, FeedbackConfig, HeartbeatConfig, ManualClock
from aureus.feedback import FeedbackStore, Outcome
from aureus.heartbeat import Perception, TrustLevel, thought_slot
from aureus.heartbeat.conversation_round import _Heard, _RoundTrace
from aureus.heartbeat.diary_runner import read_material
from aureus.heartbeat.events import EVENT_COGNITIVE_STATE
from aureus.heartbeat.heartbeat_idle_tasks import REFLECTION_TASK
from aureus.heartbeat.heartbeat_learning import CONSOLIDATION_TASK, WORKING_MEMORY_TASK
from aureus.heartbeat.heartbeat_navigation import ENTERED_TASK, LOBBY_TASK
from aureus.heartbeat.heartbeat_observation import TASK_IDLE, TASK_REPLYING
from aureus.heartbeat.inbox_attention import SELECTION_TASK
from aureus.heartbeat.perception import MessageRoute
from aureus.heartbeat.profile_refresh import TASK as PROFILE_REFRESH_TASK
from aureus.heartbeat.subagent_callbacks import CALLBACK_TASK
from aureus.people import PeopleDirectory
from aureus.safety import Ledger
from aureus.timeline import ActorType, TimelineQuery, TimelineRecord, VisibilityScope
from tests.heartbeat.test_judging_flow import make_rig

pytestmark = pytest.mark.asyncio

START = datetime(2026, 11, 17, 12, 0, tzinfo=UTC)


def _hold_task(name: str):
    gate = asyncio.Event()

    async def work() -> None:
        await gate.wait()

    return work(), gate


def _make_obs_env(
    tmp_path: Path,
    *,
    broadcast: bool = True,
    with_feedback: bool = False,
    with_samples: bool = False,
) -> tuple[
    Any, PeopleDirectory, FeedbackStore | None, BodySampleStore | None, ManualClock, list[Any]
]:
    config = HeartbeatConfig(
        broadcast_cognitive_state=broadcast, unified_lobby_wakeup_enabled=False
    )
    rig = make_rig([], tmp_path, None, config=config)
    heart = rig.heartbeat
    clock = heart._clock
    assert isinstance(clock, ManualClock)
    people = PeopleDirectory(tmp_path / "people.db", clock)
    people.open()
    people.ensure_user("阿明", [("web", "local"), ("qq", "300")])
    heart._people = people
    closables: list[Any] = [people, rig.timeline, rig.ledger]

    feedback: FeedbackStore | None = None
    if with_feedback:
        feedback = FeedbackStore(tmp_path / "feedback.db", FeedbackConfig(min_samples=1), clock)
        feedback.open()
        heart._feedback = feedback
        heart._observer._feedback = feedback
        closables.append(feedback)

    samples: BodySampleStore | None = None
    if with_samples:
        calendar = BudgetCalendar()
        ledger = Ledger(tmp_path / "body_ledger.db", clock, calendar=calendar)
        ledger.open()
        closables.append(ledger)
        body = Body(
            BodyConfig(sample_enabled=True, sample_interval_seconds=60),
            None,
            ledger,
            clock,
            calendar,
            timeline=rig.timeline,
        )
        heart._body = body
        heart._reading = body.read()
        samples = BodySampleStore(tmp_path / "samples.db", clock)
        samples.open()
        heart._samples = samples
        closables.append(samples)

    heart.attach_channel("web", rig.sent.append)
    heart.attach_channel("qq", rig.sent.append)
    return heart, people, feedback, samples, clock, closables


async def test_h08_1_task_and_focus_match_real_activity(tmp_path: Path) -> None:
    heart, people, _feedback, _samples, clock, closables = _make_obs_env(tmp_path)
    try:
        # Idle baseline
        await heart._broadcast_cognitive_state()
        assert heart.cognitive_state is not None
        assert heart.cognitive_state.current_task == TASK_IDLE
        assert heart.cognitive_state.attention_focus == ""

        owner_rec = TimelineRecord(
            id=1,
            timestamp=clock.now(),
            actor_type=ActorType.USER,
            event_type="message",
            content="主人私聊",
            visibility=VisibilityScope.USER_ONLY,
        )
        owner_heard = _Heard(
            Perception(
                "web", "local", "主人私聊", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER
            ),
            owner_rec,
            True,
        )
        friend = people.meet("qq", "400", "私密朋友真名")
        friend_rec = TimelineRecord(
            id=2,
            timestamp=clock.now(),
            actor_type=ActorType.PERSON,
            event_type="message",
            content="朋友私聊秘密",
            visibility=VisibilityScope.PRIVATE,
            metadata={"person_id": friend.id, "person_name": "私密朋友真名"},
        )
        friend_heard = _Heard(
            Perception(
                "qq",
                "400",
                "朋友私聊秘密",
                VisibilityScope.PRIVATE,
                TrustLevel.VERIFIED_CONTACT,
                MessageRoute("100", "private", "400", "m1"),
                sender_nickname="私密朋友真名",
            ),
            friend_rec,
            False,
        )
        unknown_rec = TimelineRecord(
            id=3,
            timestamp=clock.now(),
            actor_type=ActorType.PERSON,
            event_type="message",
            content="陌生人私聊",
            visibility=VisibilityScope.PRIVATE,
        )
        unknown_heard = _Heard(
            Perception(
                "qq",
                "500",
                "陌生人私聊",
                VisibilityScope.PRIVATE,
                TrustLevel.UNVERIFIED,
                MessageRoute("100", "private", "500", "m2"),
            ),
            unknown_rec,
            False,
        )
        group_rec = TimelineRecord(
            id=4,
            timestamp=clock.now(),
            actor_type=ActorType.USER,
            event_type="message",
            content="群消息",
            visibility=VisibilityScope.GROUP,
        )
        group_heard = _Heard(
            Perception(
                "qq",
                "300",
                "群消息",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                MessageRoute("100", "group", "999888", "m3"),
            ),
            group_rec,
            True,
        )
        explore_rec = TimelineRecord(
            id=5,
            timestamp=clock.now(),
            actor_type=ActorType.ME,
            event_type="exploration_started",
            content="探索：木卫二",
            visibility=VisibilityScope.PRIVATE,
            metadata={"interest_id": 7, "query": "木卫二"},
        )
        loop_explore_rec = TimelineRecord(
            id=6,
            timestamp=clock.now(),
            actor_type=ActorType.ME,
            event_type="exploration_started",
            content="探索：私密好奇",
            visibility=VisibilityScope.PRIVATE,
            metadata={"open_loop_id": 3, "query": "不该泄露的私密主题"},
        )

        cases = [
            ("aureus-thought", (owner_heard,), None, None, TASK_REPLYING, "阿明", 1),
            ("aureus-thought", (friend_heard,), None, None, "回复联系人", "其他联系人", 1),
            ("aureus-thought", (unknown_heard,), None, None, "回复联系人", "", 1),
            ("aureus-thought", (group_heard,), None, None, "回复群聊", "群聊", 1),
            (SELECTION_TASK, (), None, None, "选择会话", "", 0),
            ("aureus-diary", (), None, None, "写日记", "日记", 0),
            ("aureus-persona-review", (), None, None, "人设回顾", "人设回顾", 0),
            (REFLECTION_TASK, (), None, None, "夜间反思", "夜间反思", 0),
            (LOBBY_TASK, (), None, None, "大厅规划", "", 0),
            ("aureus-exploration", (), explore_rec, None, "探索", "木卫二", 0),
            ("aureus-exploration", (), loop_explore_rec, None, "探索", "探索", 0),
            ("aureus-language-learning", (), None, None, "语言学习", "语言学习", 0),
            (WORKING_MEMORY_TASK, (), None, None, "整理工作记忆", "工作记忆", 0),
            (CONSOLIDATION_TASK, (), None, None, "整理长期记忆", "长期记忆", 0),
            (PROFILE_REFRESH_TASK, (), None, None, "刷新人物画像", "人物画像", 0),
            (CALLBACK_TASK, (owner_heard,), None, None, "处理后台回调", "阿明", 0),
            (
                ENTERED_TASK,
                (friend_heard,),
                None,
                _RoundTrace(1, navigation_recheck=True),
                "回看会话",
                "其他联系人",
                0,
            ),
            ("aureus-unknown-custom", (), None, None, "处理任务", "", 0),
        ]

        for (
            name,
            replying_to,
            exploration,
            trace,
            expected_task,
            expected_focus,
            reply_count,
        ) in cases:
            work, gate = _hold_task(name)
            thought_slot.start(
                heart,
                work,
                name=name,
                strategy=heart._current_strategy(),
                replying_to=replying_to,
                exploration=exploration,
                round_trace=trace,
            )
            try:
                await heart._broadcast_cognitive_state()
                state = heart.cognitive_state
                assert state is not None
                assert state.current_task == expected_task, f"{name}: {state.current_task}"
                assert state.attention_focus == expected_focus, f"{name}: {state.attention_focus}"
                # Privacy: never leak contact name, group id, or private open-loop query.
                text = state.self_awareness_statement() + heart.describe_state()
                for forbidden in ("私密朋友真名", "999888", "不该泄露的私密主题", "朋友私聊秘密"):
                    assert forbidden not in text
                    assert forbidden not in state.attention_focus
                if reply_count == 0:
                    assert "正在想怎么回复" not in heart.describe_state()
                else:
                    assert f"正在想怎么回复 {reply_count} 条消息。" in heart.describe_state()
            finally:
                gate.set()
                await heart.wait_for_thought()
                thought_slot.take_finished(heart, heart._thought)
    finally:
        await heart.shut_down()
        for item in closables:
            item.close()


async def test_h08_2_state_samples_diary_and_confidence_no_false_claims(tmp_path: Path) -> None:
    heart, _people, feedback, samples, clock, closables = _make_obs_env(
        tmp_path, with_feedback=True, with_samples=True
    )
    assert feedback is not None and samples is not None
    try:
        # Record a prior unrelated settled feedback outcome.
        rec_id = feedback.record_expectation("sticker_followup", 0.5)
        feedback.record_outcome(rec_id, Outcome.SUCCESS)

        work, gate = _hold_task("aureus-diary")
        thought_slot.start(heart, work, name="aureus-diary", strategy=heart._current_strategy())
        try:
            await heart._broadcast_cognitive_state()
            await heart._broadcast_cognitive_state()
            await heart._record_body_sample()
            state = heart.cognitive_state
            assert state is not None
            assert state.current_task == "写日记"
            assert state.planning_depth is None
            assert state.why_this_decision == ""
            assert state.next_likely_action is None
            # Unrelated prior category must NOT leak as current decision confidence.
            assert state.planning_confidence is None
            assert state.confidence_note == "没有数据"

            desc = heart.describe_state()
            assert "正在想怎么回复 0 条消息" not in desc
            assert "回复用户" not in desc
            assert "保持常态" not in desc
            assert "没有明显障碍" not in desc

            latest_sample = samples.latest()
            assert latest_sample is not None
            assert latest_sample.focus == "日记"

            events = heart._timeline.query(TimelineQuery(event_type=EVENT_COGNITIVE_STATE))
            assert len(events) == 1
            event = events[0]
            assert event.visibility is VisibilityScope.PRIVATE
            assert event.content == "我现在在写日记。"
            assert event.metadata["current_task"] == "写日记"
            assert event.metadata["attention_focus"] == "日记"
            assert event.metadata["planning_depth"] is None
            assert event.metadata["why_this_decision"] == ""
            assert event.metadata["planning_confidence"] is None
            assert event.metadata["confidence_note"] == "没有数据"
            assert event.metadata["next_likely_action"] is None

            material = read_material(
                heart._timeline,
                BudgetCalendar(),
                clock.now(),
                2000,
                people=heart._people,
                findings=None,
            )
            assert "写日记" in material
            assert "回复用户" not in material
        finally:
            gate.set()
            await heart.wait_for_thought()
            thought_slot.take_finished(heart, heart._thought)
    finally:
        await heart.shut_down()
        for item in closables:
            item.close()


async def test_h08_3_broadcast_disabled_keeps_live_observation_without_events(
    tmp_path: Path,
) -> None:
    heart, _people, _feedback, samples, clock, closables = _make_obs_env(
        tmp_path, broadcast=False, with_samples=True
    )
    assert samples is not None
    try:
        # Pre-existing historical record must remain untouched.
        history = heart._timeline.append(
            EVENT_COGNITIVE_STATE,
            "历史记录不应被改写",
            ActorType.ME,
            visibility=VisibilityScope.PRIVATE,
            metadata={"current_task": TASK_REPLYING},
        )
        work, gate = _hold_task("aureus-persona-review")
        thought_slot.start(
            heart, work, name="aureus-persona-review", strategy=heart._current_strategy()
        )
        try:
            await heart._broadcast_cognitive_state()
            clock.advance(timedelta(seconds=61))
            await heart._record_body_sample()
            assert heart.cognitive_state is not None
            assert heart.cognitive_state.current_task == "人设回顾"
            assert heart.cognitive_state.attention_focus == "人设回顾"
            assert "人设回顾" in await heart.async_describe_state()
            latest_sample = samples.latest()
            assert latest_sample is not None and latest_sample.focus == "人设回顾"
            # No new cognitive_state events written; historical row untouched.
            rows = heart._timeline.query(TimelineQuery(event_type=EVENT_COGNITIVE_STATE))
            assert [row.id for row in rows] == [history.id]
            assert rows[0].content == "历史记录不应被改写"
        finally:
            gate.set()
            await heart.wait_for_thought()
            thought_slot.take_finished(heart, heart._thought)
    finally:
        await heart.shut_down()
        for item in closables:
            item.close()
