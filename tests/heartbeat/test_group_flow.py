"""Group interest follows real inbox reads and channel acknowledgements (J19)."""

from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from aureus.common import BodyConfig, ManualClock
from aureus.heartbeat import Perception, TrustLevel, navigation_enter
from aureus.heartbeat.flow import ConversationAffect, ConversationFlowState
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.perception import MessageComponent, MessageRoute
from aureus.timeline import VisibilityScope
from tests.heartbeat.test_judging_flow import NOW
from tests.heartbeat.test_proactive_entry_identity import _enter_entry
from tests.heartbeat.test_residence import (
    Organs,
    finish_round,
    immediate_config,
    running_heart,
    save,
)

NEUTRAL = ConversationAffect()
GROUP = ConversationKey("qq", "bot", "group", "A")


@pytest.mark.parametrize(
    "threshold, contact, turns", [(0.1, 0.05, 1), (0.6, 0.2, 2), (1.0, 0.2, 4)]
)
def test_group_thresholds_and_no_credit_for_repeated_anchors(
    threshold: float, contact: float, turns: int
) -> None:
    clock = ManualClock(NOW)
    state = ConversationFlowState(clock, BodyConfig(flow_high_at=threshold))
    for i in range(1, 31):
        state.observe(GROUP, NEUTRAL, incoming=True, group_message_id=i, directed=i > 10)
        reading = state.reading(GROUP, NEUTRAL)
        assert reading.level == pytest.approx(contact if i > 10 else contact / 2)
        assert not reading.high and not reading.prompt_text()
    for i in range(31, 31 + turns):
        state.observe(GROUP, NEUTRAL, incoming=True, group_message_id=i, directed=True)
        assert not state.reading(GROUP, NEUTRAL).high
        state.observe(GROUP, NEUTRAL, incoming=False, group_message_id=i)
    earned = state.reading(GROUP, NEUTRAL)
    assert earned.high
    clock.advance(timedelta(minutes=2))
    for incoming in (True, False):
        state.observe(GROUP, NEUTRAL, incoming=incoming, group_message_id=30 + turns)
    clock.advance(timedelta(minutes=2))
    assert not state.active()
    assert state.reading(GROUP, NEUTRAL).level == pytest.approx(earned.level * 0.5 ** (4 / 12))


@pytest.mark.asyncio
async def test_participation_beats_volume(tmp_path: Path) -> None:
    organs = Organs()
    organs.reply = False
    async with running_heart(tmp_path, immediate_config(), organs, confirms_delivery=True) as (
        heart,
        store,
        clock,
        sent,
    ):
        state = heart._flow = ConversationFlowState(clock, BodyConfig())
        for i in range(12):
            heart.on_inbox_message(save(store, "A", f"闲聊{i}"))
        assert not state.active() and state.latest is None
        assert state.reading(GROUP, NEUTRAL).level == 0
        await navigation_enter.enter(heart._navigation, _enter_entry(GROUP))
        await heart.wait_for_thought()
        await heart.beat()
        assert not sent and not store.list_unread(GROUP)
        assert state.reading(GROUP, NEUTRAL).level == pytest.approx(0.1)
        clock.advance(timedelta(minutes=1))
        await navigation_enter.enter(heart._navigation, _enter_entry(GROUP))
        await heart.wait_for_thought()
        await heart.beat()
        assert state.reading(GROUP, NEUTRAL).level == pytest.approx(0.1 * 0.5 ** (1 / 12))
        organs.reply = True
        heart.on_inbox_message(save(store, "A", "点名", mentioned=True))
        await finish_round(heart)
        assert state.reading(GROUP, NEUTRAL).level == pytest.approx(0.2)
        assert sent[-1].report_delivery_failure
        sent[-1].report_delivery_failure("合成失败")
        assert state.reading(GROUP, NEUTRAL).level == pytest.approx(0.2)
        organs.response = "第一段。///第二段。"
        for i in (1, 2):
            heart.on_inbox_message(save(store, "A", f"继续聊{i}"))
            await finish_round(heart)
            first = sent[-1]
            assert first.content == "第一段。" and first.confirm_delivery
            first.confirm_delivery()
            await heart._flush_deferred_records()
            earned = state.reading(GROUP, NEUTRAL)
            assert earned.level == pytest.approx(0.2 + i * 0.2)
            await heart.beat()
            second = sent[-1]
            assert second.content == "第二段。" and second.confirm_delivery
            second.confirm_delivery()
            await heart._flush_deferred_records()
            assert state.reading(GROUP, NEUTRAL) == earned
        assert earned.high
        clock.advance(timedelta(minutes=4))
        for i in range(10):
            heart.on_inbox_message(save(store, "A", f"旁观{i}"))
        assert not state.active()
        assert state.reading(GROUP, NEUTRAL).level == pytest.approx(earned.level * 0.5 ** (4 / 12))


@pytest.mark.asyncio
@pytest.mark.parametrize("original_room, expected", [("A", 0.2), ("B", 0.1)])
async def test_verified_quote_and_unaddressed_reciprocity(
    tmp_path: Path, original_room: str, expected: float
) -> None:
    organs = Organs()
    async with running_heart(tmp_path, immediate_config(), organs, confirms_delivery=True) as (
        heart,
        store,
        clock,
        sent,
    ):
        state = heart._flow = ConversationFlowState(clock, BodyConfig())
        store.add_delivered(
            Perception(
                "qq",
                "bot",
                "旧回复",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", original_room, "old-reply"),
            ),
            sender_name="测试助手",
        )
        heart.on_inbox_message(save(store, "A", "引用", quote="old-reply"))
        await navigation_enter.enter(heart._navigation, _enter_entry(GROUP))
        await heart.wait_for_thought()
        await heart.beat()
        assert state.reading(GROUP, NEUTRAL).level == pytest.approx(expected)
        for i in range(3):
            if i:
                heart.on_inbox_message(save(store, "A", f"接着聊{i}"))
                await finish_round(heart)
            assert len(sent) == i + 1
            assert sent[-1].confirm_delivery
            sent[-1].confirm_delivery()
            await heart._flush_deferred_records()
            assert state.reading(GROUP, NEUTRAL).level == pytest.approx(expected + (i + 1) * 0.2)
        assert state.reading(GROUP, NEUTRAL).high


@pytest.mark.asyncio
async def test_notices_stale_and_already_read_messages_cannot_earn_interest(tmp_path: Path) -> None:
    async with running_heart(
        tmp_path, immediate_config(inbox_stale_message_seconds=60), Organs()
    ) as (heart, store, clock, _):
        state = heart._flow = ConversationFlowState(clock, BodyConfig())
        stale = save(store, "A", "过时消息")
        clock.advance(timedelta(minutes=2))
        read = replace(save(store, "A", "已读"), status="read")
        unverified = save(store, "A", "未验证", mentioned=True, trust=TrustLevel.UNVERIFIED)
        records = [stale, read, unverified]
        for component in (MessageComponent("reaction", 0), MessageComponent("poke", 0)):
            item = save(store, "A", component.kind, mentioned=True)
            records.append(
                replace(item, perception=replace(item.perception, components=(component,)))
            )
        heart._submit_inbox(records)
        await heart._take_in_perceptions()
        assert state.latest is None and not state.active()
