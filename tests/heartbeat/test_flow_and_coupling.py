"""会话心流基于互动与时钟，并影响真实回复和表达参数（D342）。"""

from datetime import timedelta
from pathlib import Path

import pytest

from aureus.common import BodyConfig, HeartbeatConfig, ManualClock
from aureus.heartbeat import heartbeat_flow
from aureus.heartbeat.debounce import BATCH_LIMIT, MENTION_LIMIT, MessageDebouncer
from aureus.heartbeat.flow import ConversationAffect, ConversationFlowState, ExpressionReading
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.perception import MessageKind
from aureus.organs import OrganRequest, OrganResponse
from tests.heartbeat.test_judging_flow import CHANNEL, NOW, Rig, ScriptedOrgans, make_rig
from tests.heartbeat.test_judging_flow import made as rigs
from tests.heartbeat.test_tired_reminder import _raise_fatigue
from tests.planner_fixtures import is_reply_review
from tests.prompt_assertions import current_state

__all__ = ["rigs"]

KEY = ConversationKey(CHANNEL, "", "local", "local")
OTHER = ConversationKey("qq", "bot", "private", "other", "group")
NEUTRAL = ConversationAffect()
HAPPY = ConversationAffect(valence=0.8, joy=0.9)


def build_flow(state: ConversationFlowState, affect: ConversationAffect = HAPPY) -> None:
    for incoming in (True, False, True, False, True):
        state.observe(KEY, affect, incoming=incoming)


def test_flow_accumulates_and_decays_with_the_injected_clock() -> None:
    clock = ManualClock(NOW)
    state = ConversationFlowState(clock, BodyConfig())
    build_flow(state)
    initial = state.reading(KEY, HAPPY)
    assert initial.high and initial.prompt_text()
    assert state.reading(OTHER, HAPPY).level == 0.0
    clock.advance(timedelta(minutes=12))
    assert state.reading(KEY, HAPPY).level == pytest.approx(initial.level / 2)
    assert state.active() == ()


@pytest.mark.asyncio
async def test_monitor_uses_the_same_active_conversation_for_level_and_pace(
    rigs: list[Rig], tmp_path: Path
) -> None:
    rig = make_rig(rigs, tmp_path, None)
    heart = rig.heartbeat
    await heart.beat()
    state = heart._flow = ConversationFlowState(heart._clock, BodyConfig())
    build_flow(state)
    group = ConversationKey("qq", "bot", "group", "other")
    state.observe(group, NEUTRAL, incoming=True, group_message_id=1)
    snapshot = heart.vital_signs()
    assert snapshot and snapshot.get("flow_level") == state.reading(KEY, NEUTRAL).level
    assert snapshot.get("expression_pace") == heart._conversation_pace(KEY)
    assert heart._conversation_pace(KEY) < heart._conversation_pace(group)
    assert state.latest == group


def test_fatigue_does_not_rewrite_interest() -> None:
    tired = ConversationAffect(fatigue_high=True)
    clock = ManualClock(NOW)
    histories = [ConversationFlowState(clock, BodyConfig()) for _ in range(2)]
    for state, affect in zip(histories, (NEUTRAL, tired), strict=True):
        build_flow(state, affect)
        initial = state.reading(KEY, affect)
        assert initial.level == pytest.approx(0.8) and initial.high
    clock.advance(timedelta(minutes=6))
    for state in histories:
        assert state.reading(KEY, tired) == state.reading(KEY, NEUTRAL)
        assert state.reading(KEY, tired).level == pytest.approx(0.8 * 0.5**0.5)
        state.observe(KEY, tired, incoming=True)
    clock.advance(timedelta(minutes=6))
    for state in histories:
        assert state.reading(KEY, NEUTRAL).level == pytest.approx(0.4)
        negative = ConversationAffect(hurt=0.7, fatigue_high=True)
        for _ in range(2):
            state.update_active_affect(negative)
            assert state.reading(KEY, negative).level == pytest.approx(0.1)
        state.update_active_affect(NEUTRAL)
        assert state.reading(KEY, NEUTRAL).level == pytest.approx(0.1)


@pytest.mark.parametrize(
    "negative",
    [ConversationAffect(hurt=0.7), ConversationAffect(anger=0.7), ConversationAffect(valence=-0.5)],
)
def test_negative_emotion_cools_once_and_does_not_restore_old_value(
    negative: ConversationAffect,
) -> None:
    state = ConversationFlowState(ManualClock(NOW), BodyConfig())
    build_flow(state)
    cooled = state.reading(KEY, NEUTRAL).level / 4
    for _ in range(2):
        state.update_active_affect(negative)
        assert state.reading(KEY, negative).level == pytest.approx(cooled)
    state.update_active_affect(NEUTRAL)
    assert state.reading(KEY, NEUTRAL).level == pytest.approx(cooled)


@pytest.mark.parametrize(
    ("affect", "base", "expected"),
    [
        (ConversationAffect(joy=1.0), 0.42, 0.42),
        (ConversationAffect(joy=1.0), 0.30, 0.30),
        (ConversationAffect(anger=1.0), 0.42, 0.50),
        (ConversationAffect(hurt=1.0, joy=0.5), 0.42, 0.47),
        (ConversationAffect(fatigue_high=True), 0.42, 0.50),
        (ConversationAffect(fatigue_high=True), 0.95, 1.0),
    ],
)
def test_followup_threshold_never_drops_below_base(
    affect: ConversationAffect, base: float, expected: float
) -> None:
    assert ExpressionReading(False, affect=affect).emoji_threshold(base) == base
    assert ExpressionReading(True, affect=affect).emoji_threshold(base) == pytest.approx(expected)


def test_dynamic_expression_scales_limits_and_disables_independently() -> None:
    state = ConversationFlowState(ManualClock(NOW), BodyConfig())
    build_flow(state)
    flow = state.reading(KEY, HAPPY)
    energetic = ExpressionReading(True, flow, HAPPY)
    low = ExpressionReading(
        True,
        affect=ConversationAffect(
            valence=-0.8,
            fatigue_high=True,
        ),
    )
    disabled = ExpressionReading(False, flow, low.affect)
    assert energetic.pace(1.0) < 1.0 < low.pace(1.0)
    assert energetic.emoji_threshold(0.5) == 0.5 < low.emoji_threshold(0.5)
    assert energetic.emoji_cooldown(100) < 100 < low.emoji_cooldown(100)
    assert not energetic.skip_emoji and low.skip_emoji
    assert energetic.max_segments(4) == 4 and low.max_segments(4) == 1
    assert disabled.pace(1.0) == 1.0
    assert disabled.emoji_threshold(0.5) == 0.5 and disabled.emoji_cooldown(100) == 100
    assert disabled.max_segments(4) == 4 and not disabled.replyer_hint(4)
    for urgent, limit in ((False, BATCH_LIMIT), (True, MENTION_LIMIT)):
        debounce = MessageDebouncer()
        debounce.observe(
            author="id",
            is_bare_image=False,
            is_pure_emoji=False,
            at_bot=urgent,
            received_at=0.0,
            wall_time=0.0,
            now=0.0,
            mode="steady",
            pace_multiplier=low.pace(1.7),
        )
        assert debounce.deadline is not None and debounce.deadline <= limit


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [False, True])
async def test_real_chat_warms_up_planner_replyer_and_overview(
    rigs: list[Rig],
    tmp_path: Path,
    enabled: bool,
) -> None:
    rig = make_rig(rigs, tmp_path, None, config=HeartbeatConfig())
    heart = rig.heartbeat
    heart._flow = ConversationFlowState(heart._clock, BodyConfig(flow_enabled=enabled))
    for _ in range(3):
        await rig.exchange("我接着讲")
    phrases = {
        request.organ_id
        for request in rig.organs.requests
        if "当前和对方聊得挺顺" in current_state(request)
    }
    assert phrases == ({"planner", "replyer"} if enabled else set())
    snapshot = heart.vital_signs()
    assert snapshot is not None and snapshot.get("flow_high") is enabled
    if enabled:
        level = snapshot.get("flow_level")
        assert level is not None and level >= 0.6
        assert snapshot.get("expression_pace") == heart._conversation_pace(KEY) < 1.0
    else:
        assert snapshot.get("flow_level") is None
        assert snapshot.get("expression_pace") == heart._conversation_pace(None)


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("split", [False, True])
async def test_coupling_changes_actual_reply_segments_and_hint(
    rigs: list[Rig],
    tmp_path: Path,
    enabled: bool,
    split: bool,
) -> None:
    class SplitOrgans(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.organ_id != "replyer":
                return await super().call(request)
            self.requests.append(request)
            return OrganResponse("replyer", "第一段话。///第二段话。///第三段话。")

    rig = make_rig(
        rigs,
        tmp_path,
        None,
        organs=SplitOrgans(None),
        config=HeartbeatConfig(
            typing_delay_enabled=False,
            max_reply_messages=3,
            split_reply_enabled=split,
        ),
    )
    heart = rig.heartbeat
    heart._flow = ConversationFlowState(
        heart._clock, BodyConfig(emotion_expression_coupling_enabled=enabled)
    )
    build_flow(heart._flow)
    _raise_fatigue(heart)
    await rig.exchange("请回复这条消息")
    assert not rig.sent and not rig.organs.requests
    assert isinstance(heart._clock, ManualClock)
    wait = await heart._batch_wait_remaining()
    assert wait == BodyConfig().fatigue_batch_seconds
    heart._clock.advance(timedelta(seconds=wait))
    await heart.beat()
    await heart.wait_for_thought()
    await heart.beat()
    await heart.beat()
    await heart.wait_for_thought()
    await heart.beat()
    assert sum(part.kind is MessageKind.REPLY for part in rig.sent) == (
        1 if enabled or not split else 3
    )
    replyer = next(request for request in rig.organs.requests if request.organ_id == "replyer")
    assert ("尽量简短一句说完" in current_state(replyer)) is enabled
    assert heart._reading and heart._reading.fatigue.high
    assert rig.organ_ids() == ["planner", "replyer", "planner"]
    assert is_reply_review(rig.organs.requests[-1])
    for request in rig.organs.requests:
        state = current_state(request)
        assert ("对话题仍有兴致，但精力有限" in state) is enabled
        assert "兴致不高" not in state
    snapshot = heart.vital_signs()
    assert snapshot and snapshot.get("flow_high")
    assert snapshot.get("expression_pace") == heart._conversation_pace(KEY)
    reading = heartbeat_flow.expression(heart, KEY)
    assert (reading.pace(1.0) > 1.0) is enabled
    assert (reading.emoji_threshold(0.5) > 0.5) is enabled
    assert (reading.emoji_cooldown(100) > 100) is enabled


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [False, True])
async def test_high_flow_changes_when_second_bubble_is_sent(
    rigs: list[Rig],
    tmp_path: Path,
    enabled: bool,
) -> None:
    class SplitOrgans(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.organ_id == "replyer":
                return OrganResponse("replyer", "首段///第二段")
            return await super().call(request)

    rig = make_rig(
        rigs,
        tmp_path,
        None,
        organs=SplitOrgans(None),
        config=HeartbeatConfig(
            typing_han_seconds=1.0,
            typing_jitter_min_seconds=0.0,
            typing_jitter_max_seconds=0.0,
            typing_speed_multiplier=1.0,
        ),
    )
    heart = rig.heartbeat
    assert isinstance(heart._clock, ManualClock)
    heart._flow = ConversationFlowState(
        heart._clock,
        BodyConfig(emotion_expression_coupling_enabled=enabled),
    )
    build_flow(heart._flow)
    await rig.exchange("我接着讲")
    assert [part.content for part in rig.sent if part.kind is MessageKind.REPLY] == ["首段"]
    base = heart._conversation_pace(None)
    actual = heart._conversation_pace(KEY)
    assert (actual < base) is enabled
    # 第二段三个汉字。在未耦合节拍与加速节拍之间检查实际出站。
    heart._clock.advance(timedelta(seconds=3 * base - 0.1))
    await heart.beat()
    assert sum(part.kind is MessageKind.REPLY for part in rig.sent) == (2 if enabled else 1)
