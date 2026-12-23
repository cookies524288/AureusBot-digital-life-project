"""D299 同音生成与纠错权重。"""

import asyncio
import re
from datetime import timedelta
from pathlib import Path
from random import Random
from typing import cast
from unittest.mock import ANY, AsyncMock, patch

import pytest

from aureus.common import HeartbeatConfig, TypoConfig
from aureus.heartbeat import Perception, TrustLevel
from aureus.heartbeat.events import EVENT_REPLY_DELIVERED
from aureus.heartbeat.memory_clear import clear_working_memory
from aureus.heartbeat.perception import MessageRoute, OutgoingMessage
from aureus.heartbeat.typo_generator import ChineseTypoGenerator, CorrectionMode, TypoPlan
from aureus.timeline import ActorType, TimelineQuery, VisibilityScope
from tests.heartbeat.test_agenda_flow import Env
from tests.heartbeat.test_proactive_entry_identity import (
    GROUP_KEY,
    ProactiveOrgans,
    _make_env,
    _reply_and_stop,
)


def _generator(config: TypoConfig) -> ChineseTypoGenerator:
    return ChineseTypoGenerator(
        config,
        {"yin1": ["音", "因", "殷"]},
        {"音": 10, "因": 10, "殷": 1},
        {"因因": 20},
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
        {},
        lambda _word: ["test", "test"],
        lambda text: [text],
        Random(1),
    )
    caplog.set_level("INFO")
    plan = generator.plan("音音", quote=True, recall=True, private=False)
    assert plan.text == "音音"
    assert "超过上限" in caplog.text


def _group_target() -> Perception:
    return Perception(
        "qq",
        "person",
        "来信",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "group", "room", "incoming"),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode, change",
    [
        (mode, change)
        for mode in ("direct", "quote", "recall")
        for change in ("soft", "hard", "withdraw", "other")
    ]
    + [("recall", "clear_after_recall"), ("recall", "withdraw_after_recall")],
)
async def test_typo_rechecks_original_and_clear_before_each_send(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: CorrectionMode, change: str
) -> None:
    setup = _make_env(
        tmp_path,
        config=HeartbeatConfig(message_debounce_mode="off", planner_max_rounds=1),
        organs=ProactiveOrgans(on_plan=_reply_and_stop(), reply_text="音"),
    )
    heart = setup.heartbeat
    try:
        assert heart._typos is None
        heart.enable_qq_actions(True)
        heart._quote_routes["qq"] = lambda _: True
        heart._typos = _generator(
            TypoConfig(
                enabled=True,
                correction_delay_seconds="1",
                recall_resend_delay_multiplier=1.0,
            )
        )
        monkeypatch.setattr(
            heart._typos, "plan", lambda *a, **kw: TypoPlan("因", "音", "音", mode, False)
        )
        target = Perception(
            "qq",
            "200002",
            "来信",
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute(GROUP_KEY.account_id, "group", GROUP_KEY.recipient_id, "incoming"),
            mentioned=True,
        )
        row = setup.inbox.add(target)
        assert row
        heart.on_inbox_message(row)
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        sent = cast(list[OutgoingMessage], setup.sent)
        [first] = sent
        assert first.content == "因" and first.confirm_platform_delivery
        first.confirm_platform_delivery("outgoing")
        await heart.flush_channel_records()
        assert heart._typo_due
        if change == "withdraw":
            setup.inbox.mark_recalled(GROUP_KEY, "incoming")
        elif change == "other":
            other = Perception(
                "web", "local", "/clear_soft", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER
            )
            await clear_working_memory(heart, other, before_id=None, hard=False)
        elif change in {"soft", "hard"}:
            await clear_working_memory(heart, target, before_id=row.id + 1, hard=change == "hard")
        setup.clock.advance(timedelta(seconds=3))
        await heart._deliver_due_typo_corrections()
        assert not heart._typo_due
        if change in {"withdraw", "soft", "hard"}:
            assert sent == [first]
        else:
            _, correction = sent
            assert correction.confirm_delivery
            if mode == "recall":
                assert correction.qq_action and correction.qq_action.kind == "recall"
                setup.inbox.mark_recalled(GROUP_KEY, "outgoing")
            else:
                assert correction.content == "音" and correction.quote_source == (mode == "quote")
            correction.confirm_delivery()
            if change == "clear_after_recall":
                await clear_working_memory(heart, target, before_id=row.id + 1, hard=True)
            elif change == "withdraw_after_recall":
                setup.inbox.mark_recalled(GROUP_KEY, "incoming")
            await heart.flush_channel_records()
            if change.endswith("_after_recall"):
                assert sent == [first, correction]
                assert not heart._typo_due
            elif mode == "recall":
                assert sent == [first, correction]
                assert heart._typo_due
                setup.clock.advance(timedelta(milliseconds=999))
                await heart._deliver_due_typo_corrections()
                assert sent == [first, correction]
                setup.clock.advance(timedelta(milliseconds=1))
                await heart._deliver_due_typo_corrections()
                assert not heart._typo_due
                _, _, resend = sent
                assert resend.content == "音" and resend.confirm_delivery
                resend.confirm_delivery()
                await heart.flush_channel_records()
        assert not heart._reply_outbox.pending
    finally:
        await heart.shut_down()
        setup.close_sync()


@pytest.mark.asyncio
async def test_each_text_correction_waits_from_its_eligible_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = Env(tmp_path)
    rig, _, _ = env.build([], agenda_enabled=False)
    sent: list[OutgoingMessage] = []
    heart = rig.heartbeat
    heart.attach_channel("qq", sent.append, confirms_delivery=True, can_quote=lambda _: True)
    heart._typos = _generator(TypoConfig(enabled=True, correction_delay_seconds="1.5-3"))
    delays = iter((1.5, 3.0))

    def draw(low: float, high: float) -> float:
        assert (low, high) == (1.5, 3.0)
        return next(delays)

    monkeypatch.setattr(heart._typos.rng, "uniform", draw)
    plans = (
        TypoPlan("因", "音", "音", "direct", False),
        TypoPlan("音", "因", "因", "quote", True),
        TypoPlan("尾", "尾", "", "none", False),
    )
    try:
        receipt = heart._typo_receipt(_group_target(), plans, lambda: True)
        assert receipt is not None
        receipt(1, "first")
        receipt(1, "duplicate")
        receipt(2, "second")
        env.clock.advance(timedelta(milliseconds=1499))
        await heart._deliver_due_typo_corrections()
        assert sent == []
        env.clock.advance(timedelta(milliseconds=1))
        await heart._deliver_due_typo_corrections()
        [direct] = sent
        assert direct.content == "音" and not direct.quote_source

        receipt(3, "last")
        env.clock.advance(timedelta(milliseconds=2999))
        await heart._deliver_due_typo_corrections()
        assert sent == [direct]
        env.clock.advance(timedelta(milliseconds=1))
        await heart._deliver_due_typo_corrections()
        _, quote = sent
        assert quote.content == "因" and quote.quote_source
        assert quote.route is not None and quote.route.message_id == "second"
    finally:
        await heart.shut_down()
        env.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("override", ["1.5-3", "0", "1"])
async def test_failed_recall_neither_corrects_nor_changes_delivered_history(
    tmp_path: Path, override: str
) -> None:
    env = Env(tmp_path)
    rig, _, _ = env.build([], agenda_enabled=False)
    sent: list[OutgoingMessage] = []
    heart = rig.heartbeat
    heart.attach_channel("qq", sent.append, confirms_delivery=True, can_quote=lambda _: True)
    heart._typos = _generator(TypoConfig(enabled=True, correction_delay_seconds=override))
    delay = Random(1).uniform(1.5, 3.0) if override == "1.5-3" else float(override)
    target = _group_target()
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
        if delay:
            env.clock.advance(timedelta(seconds=delay, milliseconds=-1))
            await heart._deliver_due_typo_corrections()
            assert sent == []
            env.clock.advance(timedelta(milliseconds=1))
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


def test_min_freq_uses_normalized_character_frequency() -> None:
    generator = ChineseTypoGenerator(
        TypoConfig(enabled=True, min_freq=9, error_rate=0.5),
        {"yin1": ["音", "因", "殷"]},
        {"音": 1000, "因": 8.1, "殷": 3.8},
        {"音": 100, "因": 90, "殷": 1},
        lambda _word: ["yin1"],
        lambda text: [text],
        Random(2),
    )
    assert generator._candidates("yin1") == ["音"]
    assert generator._one_character("音", "yin1") == "音"

    generator = ChineseTypoGenerator(
        TypoConfig(enabled=True, min_freq=0, error_rate=0.5),
        {"yin1": ["音", "因", "殷"]},
        {"音": 1000, "因": 8.1, "殷": 3.8},
        {"音": 100, "因": 90, "殷": 1},
        lambda _word: ["yin1"],
        lambda text: [text],
        Random(2),
    )
    assert generator._candidates("yin1") == ["音", "因", "殷"]


def test_equal_weight_candidates_keep_dictionary_order() -> None:
    candidates = ["\u5143", "\u539f", "\u5458", "\u56ed", "\u9662", "\u8fdc", "\u8881"]
    source = "\u56ed"
    expected = ["\u5143", "\u539f", "\u5458", "\u9662", "\u8fdc"]
    for seed in range(20):
        generator = ChineseTypoGenerator(
            TypoConfig(enabled=True, error_rate=0.5),
            {"yuan2": candidates},
            dict.fromkeys(candidates, 100),
            dict.fromkeys(candidates, 1000),
            lambda _word: ["yuan2"],
            lambda text: [text],
            Random(seed),
        )
        ranked = generator._ranked_candidates(source, candidates)
        assert [char for _, char in ranked] == expected
        assert generator._one_character(source, "yuan2") in [source, *expected]


def test_from_dictionaries_builds_normalized_cached_frequency(tmp_path) -> None:
    first = ChineseTypoGenerator.from_dictionaries(TypoConfig(), tmp_path)
    cache_path = tmp_path / "char_frequency.json"
    assert cache_path.exists()
    assert max(first.character_frequency.values()) == 1000
    assert first.character_frequency["\u5143"] > first.character_frequency["\u7f18"]
    assert first.character_frequency["\u8d62"] < 9
    assert first.character_frequency["\u7f18"] < 9
    assert first.character_frequency["\u786c"] >= 9
    assert "\u8d62" not in first._candidates("ying2")

    cached_data = cache_path.read_bytes()
    cached_frequency = ChineseTypoGenerator._load_character_frequency(tmp_path, {"新词": 100})
    assert cached_frequency == first.character_frequency
    assert cache_path.read_bytes() == cached_data


def test_character_frequency_cache_rebuilds_when_jieba_version_changes(tmp_path) -> None:
    import json

    import jieba

    cache_path = tmp_path / "char_frequency.json"
    cache_path.write_text(
        json.dumps({"version": 1, "jieba_version": "old", "frequency": {"旧": 1000}}),
        encoding="utf-8",
    )
    frequency = ChineseTypoGenerator._load_character_frequency(tmp_path, {"新": 100})
    assert frequency == {"新": 1000.0}
    assert json.loads(cache_path.read_text(encoding="utf-8"))["jieba_version"] == jieba.__version__


def test_corrupt_character_frequency_cache_raises_with_path(tmp_path) -> None:
    cache_path = tmp_path / "char_frequency.json"
    cache_path.write_text("{", encoding="utf-8")
    with pytest.raises(RuntimeError, match=re.escape(str(cache_path))) as error:
        ChineseTypoGenerator._load_character_frequency(tmp_path, {"新": 100})
    assert error.value.__cause__ is not None


def test_invalid_utf8_character_frequency_cache_raises_with_path_and_cause(tmp_path) -> None:
    cache_path = tmp_path / "char_frequency.json"
    cache_path.write_bytes(b"\xff")

    with pytest.raises(RuntimeError, match=re.escape(str(cache_path))) as error:
        ChineseTypoGenerator._load_character_frequency(tmp_path, {"新": 100})

    assert isinstance(error.value.__cause__, UnicodeDecodeError)


@pytest.mark.parametrize(
    ("original_frequency", "candidate_frequency", "candidate_character_frequency", "expected"),
    [
        pytest.param(100, 9, 40, "AD", id="below-ten-percent-word-frequency"),
        pytest.param(10, 1, 9, "AD", id="below-combined-score-threshold"),
        pytest.param(10, 1, 40, "BE", id="higher-character-average-passes"),
    ],
)
def test_whole_word_candidate_uses_word_and_normalized_character_frequency(
    original_frequency: int,
    candidate_frequency: int,
    candidate_character_frequency: float,
    expected: str,
) -> None:
    generator = ChineseTypoGenerator(
        TypoConfig(min_freq=9),
        {"a": ["A", "B", "C"], "b": ["D", "E", "F"]},
        {
            "A": 100,
            "B": candidate_character_frequency,
            "C": 8.1,
            "D": 100,
            "E": candidate_character_frequency,
            "F": 3.8,
        },
        {"AD": original_frequency, "BE": candidate_frequency, "CF": 100},
        lambda word: ["a", "b"][: len(word)],
        lambda text: [text],
        Random(4),
    )
    assert generator._candidates("a") == ["A", "B"]
    assert generator._candidates("b") == ["D", "E"]
    assert generator._whole_word("AD", ["a", "b"]) == expected


def test_correction_max_text_chars_skips_correction_but_keeps_typo() -> None:
    config = TypoConfig(
        enabled=True,
        error_rate=0.5,
        blacklist=("山",),
        weight_direct=0,
        weight_quote=0,
        weight_recall=1,
        weight_none=0,
    )
    at_limit = "音" + "山" * 24
    assert len(at_limit) == 25
    plan_at_limit = _generator(config).plan(at_limit, quote=False, recall=True, private=False)
    assert plan_at_limit.text.startswith("因")
    assert (plan_at_limit.mode, plan_at_limit.correction) == ("recall", "音")

    over_limit = "音" + "山" * 25
    assert len(over_limit) == 26
    plan_over_limit = _generator(config).plan(over_limit, quote=False, recall=True, private=False)
    assert plan_over_limit.text.startswith("因")
    assert (plan_over_limit.mode, plan_over_limit.correction, plan_over_limit.defer) == (
        "none",
        "",
        False,
    )

    unlimited = _generator(config.model_copy(update={"correction_max_text_chars": 0}))
    plan_unlimited = unlimited.plan(over_limit, quote=False, recall=True, private=False)
    assert plan_unlimited.text.startswith("因")
    assert (plan_unlimited.mode, plan_unlimited.correction) == ("recall", "音")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("correction_delay", "multiplier", "expected_recall_delay", "expected_resend_delay"),
    [
        ("1.5-3", 1.5, 2.0, 3.0),
        ("1.5", 2.0, 1.5, 3.0),
        ("1.5", 0.0, 1.5, 0.0),
    ],
)
async def test_recall_resend_waits_by_configured_multiplier(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    correction_delay: str,
    multiplier: float,
    expected_recall_delay: float,
    expected_resend_delay: float,
) -> None:
    env = Env(tmp_path)
    rig, _, _ = env.build([], agenda_enabled=False)
    sent: list[OutgoingMessage] = []
    heart = rig.heartbeat
    heart.attach_channel("qq", sent.append, confirms_delivery=True, can_quote=lambda _: True)
    heart._typos = _generator(
        TypoConfig(
            enabled=True,
            correction_delay_seconds=correction_delay,
            recall_resend_delay_multiplier=multiplier,
        )
    )

    def draw(low: float, high: float) -> float:
        assert (low, high) == (1.5, 3.0)
        return 2.0

    monkeypatch.setattr(heart._typos.rng, "uniform", draw)
    target = _group_target()
    try:
        plan = TypoPlan("因", "音", "音", "recall", False)
        receipt = heart._typo_receipt(target, (plan,), lambda: True)
        assert receipt is not None
        receipt(1, "typo")
        env.clock.advance(timedelta(seconds=expected_recall_delay, milliseconds=-1))
        await heart._deliver_due_typo_corrections()
        assert sent == []
        env.clock.advance(timedelta(milliseconds=1))
        await heart._deliver_due_typo_corrections()
        [recall] = sent
        assert recall.qq_action is not None and recall.qq_action.kind == "recall"
        assert recall.confirm_delivery is not None
        recall.confirm_delivery()
        await heart._flush_deferred_records()
        if expected_resend_delay == 0.0:
            assert not heart._typo_due
            _, resend = sent
            assert resend.content == "音"
        else:
            assert sent == [recall]
            assert heart._typo_due
            env.clock.advance(timedelta(seconds=expected_resend_delay, milliseconds=-1))
            await heart._deliver_due_typo_corrections()
            assert sent == [recall]
            env.clock.advance(timedelta(milliseconds=1))
            await heart._deliver_due_typo_corrections()
            assert not heart._typo_due
            _, resend = sent
            assert resend.content == "音"
    finally:
        await heart.shut_down()
        env.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("invalidation", ["clear", "withdraw", "revoke", "shutdown"])
async def test_recall_resend_cancelled_when_invalidated_during_delay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, invalidation: str
) -> None:
    setup = _make_env(
        tmp_path,
        config=HeartbeatConfig(message_debounce_mode="off", planner_max_rounds=1),
        organs=ProactiveOrgans(on_plan=_reply_and_stop(), reply_text="音"),
    )
    heart = setup.heartbeat
    try:
        heart.enable_qq_actions(True)
        heart._typos = _generator(
            TypoConfig(
                enabled=True, correction_delay_seconds="1", recall_resend_delay_multiplier=2.0
            )
        )
        monkeypatch.setattr(
            heart._typos, "plan", lambda *a, **kw: TypoPlan("因", "音", "音", "recall", False)
        )
        target = Perception(
            "qq",
            "200002",
            "来信",
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute(GROUP_KEY.account_id, "group", GROUP_KEY.recipient_id, "incoming"),
            mentioned=True,
        )
        row = setup.inbox.add(target)
        assert row
        heart.on_inbox_message(row)
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        sent = cast(list[OutgoingMessage], setup.sent)
        [first] = sent
        assert first.content == "因" and not heart._typo_due
        assert first.confirm_platform_delivery is not None
        first.confirm_platform_delivery("outgoing")
        first.confirm_platform_delivery("duplicate")
        await heart.flush_channel_records()
        assert len(heart._typo_due) == 1
        setup.clock.advance(timedelta(microseconds=999_999))
        await heart._deliver_due_typo_corrections()
        assert sent == [first]
        setup.clock.advance(timedelta(microseconds=1))
        await heart._deliver_due_typo_corrections()
        _, recall = sent
        assert recall.qq_action is not None and recall.qq_action.kind == "recall"
        assert recall.qq_action.target_id == "outgoing" and not heart._typo_due
        assert recall.confirm_delivery is not None
        setup.inbox.mark_recalled(GROUP_KEY, "outgoing")
        setup.clock.advance(timedelta(milliseconds=300))
        recall.confirm_delivery()
        recall.confirm_delivery()
        await heart.flush_channel_records()
        assert sent == [first, recall]
        [(deadline, _)] = heart._typo_due
        assert deadline == setup.clock.now() + timedelta(seconds=2)
        assert heart._wake.is_set()
        monkeypatch.setattr(heart, "seconds_until_next_beat", AsyncMock(return_value=30.0))
        with patch.object(asyncio, "wait_for", wraps=asyncio.wait_for) as wait:
            await heart._wait_for_next_beat()
            wait.assert_awaited_once_with(ANY, timeout=2.0)
        setup.clock.advance(timedelta(seconds=2, microseconds=-1))
        await heart._deliver_due_typo_corrections()
        assert sent == [first, recall] and len(heart._typo_due) == 1
        if invalidation == "clear":
            await clear_working_memory(heart, target, before_id=row.id + 1, hard=True)
        elif invalidation == "withdraw":
            setup.inbox.mark_recalled(GROUP_KEY, "incoming")
        elif invalidation == "revoke":
            assert heart._emergency_stop.engage("合成测试")
        else:
            heart.request_stop()
        setup.clock.advance(timedelta(microseconds=1))
        if invalidation == "shutdown":
            await heart.beat()
            await heart.shut_down()
        else:
            await heart._deliver_due_typo_corrections()
            assert not heart._typo_due
            setup.clock.advance(timedelta(microseconds=1))
            await heart._deliver_due_typo_corrections()
        assert sent == [first, recall]
        assert not heart._reply_outbox.pending
        assert heart._initiative.state.contacts_today == 0
    finally:
        await heart.shut_down()
        setup.close_sync()


def test_correction_fragment_protection_and_no_eligible_weight() -> None:
    config = TypoConfig(
        enabled=True,
        error_rate=0.5,
        correction_max_cjk=1,
        blacklist=("高山",),
        weight_direct=0,
        weight_quote=0,
        weight_recall=1,
        weight_none=0,
    )
    text = "音" + "山" * 30
    skipped = _generator(config).plan(text, quote=False, recall=True, private=False)
    assert skipped.text.startswith("因")
    assert (skipped.mode, skipped.correction, skipped.defer) == ("none", "", False)
    unlimited = config.model_copy(update={"correction_max_text_chars": 0})
    plan = _generator(unlimited).plan(text, quote=False, recall=True, private=False)
    assert plan.mode == "recall" and plan.correction == "音"
    private = _generator(unlimited).plan(text, quote=False, recall=False, private=True)
    assert private.mode == "none" and private.text.startswith("因")
    protected = _generator(unlimited.model_copy(update={"blacklist": ("音乐", "高山")}))
    assert protected.plan(text, quote=True, recall=True, private=False).text == text
