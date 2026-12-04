"""D299 同音生成与纠错权重。"""

from datetime import timedelta
from random import Random

import pytest

from aureus.common import TypoConfig
from aureus.heartbeat import Perception, TrustLevel
from aureus.heartbeat.events import EVENT_REPLY_DELIVERED
from aureus.heartbeat.perception import MessageRoute, OutgoingMessage
from aureus.heartbeat.typo_generator import ChineseTypoGenerator, TypoPlan
from aureus.timeline import ActorType, TimelineQuery, VisibilityScope
from tests.heartbeat.test_agenda_flow import Env


def _generator(config: TypoConfig) -> ChineseTypoGenerator:
    return ChineseTypoGenerator(
        config,
        {"yin1": ["音", "因", "殷"]},
        {"音": 10, "因": 10, "殷": 1, "因因": 20},
        lambda word: ["yin1"] * len(word),
        lambda text: [text.strip()] if text == "音音" else list(text),
        Random(1),
    )


def test_min_freq_and_blacklist_protect_names_and_low_frequency_characters() -> None:
    generator = _generator(TypoConfig(enabled=True, error_rate=0.5, blacklist=("音",)))
    assert generator.plan("@音因 音", quote=True, recall=True, private=False).text == "@音因 音"
    generator = _generator(TypoConfig(enabled=True, error_rate=0.5))
    assert generator.plan("音", quote=True, recall=True, private=False).text == "因"
    generator = _generator(TypoConfig(enabled=True, error_rate=0.5, min_freq=11))
    assert generator.plan("音", quote=True, recall=True, private=False).text == "音"


def test_whole_word_plan_defers_and_private_disables_recall_before_draw() -> None:
    generator = _generator(
        TypoConfig(
            enabled=True,
            word_replace_rate=0.5,
            weight_direct=0,
            weight_quote=1,
            weight_recall=100,
            weight_none=0,
            last_correction_probability=1,
        )
    )
    plan = generator.plan("音音", quote=True, recall=True, private=True)
    assert (plan.text, plan.original, plan.correction, plan.mode, plan.defer) == (
        "因因",
        "音音",
        "音音",
        "quote",
        True,
    )


def test_word_combination_limit_skips_path_exceeding_the_bound(caplog) -> None:
    generator = ChineseTypoGenerator(
        TypoConfig(enabled=True, word_replace_rate=0.5),
        {"test": ["因"] * 500},
        {"因": 10},
        lambda _word: ["test", "test"],
        lambda text: [text],
        Random(1),
    )
    caplog.set_level("INFO")
    plan = generator.plan("音音", quote=True, recall=True, private=False)
    assert plan.text == "音音"
    assert "超过上限" in caplog.text


@pytest.mark.asyncio
async def test_failed_recall_neither_corrects_nor_changes_delivered_history(tmp_path) -> None:
    env = Env(tmp_path)
    rig, _, _ = env.build([], agenda_enabled=False)
    sent: list[OutgoingMessage] = []
    heart = rig.heartbeat
    heart.attach_channel("qq", sent.append, confirms_delivery=True, can_quote=lambda _: True)
    heart._typos = _generator(TypoConfig(enabled=True, recall_delay_seconds=1))
    target = Perception(
        "qq",
        "person",
        "来信",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "group", "room", "incoming"),
    )
    original = rig.timeline.append("message", "因", ActorType.ME, visibility=VisibilityScope.GROUP)
    try:
        plan = TypoPlan("因", "音", "音", "recall", True)
        receipt = heart._typo_receipt(
            target, (plan, TypoPlan("尾", "尾", "", "none", False)), lambda: True
        )
        assert receipt is not None
        receipt(1, "typo")
        env.clock.advance(timedelta(seconds=2))
        await heart._deliver_due_typo_corrections()
        assert sent == []
        receipt(2, "last")
        env.clock.advance(timedelta(seconds=1))
        await heart._deliver_due_typo_corrections()
        [recall] = sent
        assert recall.qq_action is not None and recall.qq_action.target_id == "typo"
        assert recall.report_delivery_failure is not None
        recall.report_delivery_failure("合成撤回失败")
        await heart._flush_deferred_records()
        assert sent == [recall]
        assert rig.timeline.query(TimelineQuery(event_type=EVENT_REPLY_DELIVERED)) == []
        assert rig.timeline.query(TimelineQuery(event_type="message"))[0] == original
    finally:
        await heart.shut_down()
        env.close()
