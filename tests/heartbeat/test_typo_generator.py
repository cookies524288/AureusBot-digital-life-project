"""D299 同音生成与纠错权重。"""

from random import Random

from aureus.common import TypoConfig
from aureus.heartbeat.typo_generator import ChineseTypoGenerator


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
