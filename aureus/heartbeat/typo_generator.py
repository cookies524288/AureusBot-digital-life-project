"""BPP 中文错字算法的 Aureus 移植（GPL-3.0，见 THIRD_PARTY.md）。"""

import itertools
import logging
import math
import re
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from random import Random
from typing import Literal

from aureus.common.config import TypoConfig
from aureus.heartbeat.style_guard import protected_from_cleanup

logger = logging.getLogger(__name__)
MAX_HOMOPHONE_COMBINATIONS = 200_000
_MAX_FREQUENCY_DROP = 200
_CJK = re.compile(r"[\u3400-\u9fff]")
_MENTION = re.compile(r"@[^\s，。！？、：；:;@]+")
CorrectionMode = Literal["direct", "quote", "recall", "none"]


@dataclass(frozen=True)
class TypoPlan:
    """错字正文与收到送达回执后可执行的纠正。"""

    text: str
    original: str
    correction: str
    mode: CorrectionMode
    defer: bool


class ChineseTypoGenerator:
    """在普通文字分段内用词频和拼音挑错字。"""

    def __init__(
        self,
        config: TypoConfig,
        homophones: Mapping[str, Sequence[str]],
        frequency: Mapping[str, int],
        pronounce: Callable[[str], Sequence[str]],
        segment: Callable[[str], Sequence[str]],
        rng: Random | None = None,
    ) -> None:
        self.config = config
        self.homophones = homophones
        self.frequency = frequency
        self.pronounce = pronounce
        self.segment = segment
        self.rng = rng if rng is not None else Random()
        self.blocked = frozenset(char for entry in config.blacklist for char in entry.strip())

    @classmethod
    def from_dictionaries(cls, config: TypoConfig, cache: Path) -> "ChineseTypoGenerator":
        """从随应用部署的结巴、拼音词典构建；缓存放在数据根目录。"""
        import jieba
        from pypinyin import Style, lazy_pinyin
        from pypinyin.constants import PINYIN_DICT

        cache.mkdir(parents=True, exist_ok=True)
        tokenizer = jieba.Tokenizer()
        # 结巴初始化时用 None 表示默认位置，也接受调用者设置的目录。
        tokenizer.tmp_dir = str(cache)  # pyright: ignore[reportAttributeAccessIssue]
        tokenizer.initialize()

        def pronounce(text: str) -> list[str]:
            return lazy_pinyin(text, style=Style.TONE3, neutral_tone_with_five=True)

        homophones: dict[str, list[str]] = defaultdict(list)
        for code in PINYIN_DICT:
            char = chr(code)
            if _CJK.fullmatch(char) and tokenizer.FREQ.get(char, 0) >= config.min_freq:
                for syllable in pronounce(char):
                    homophones[syllable].append(char)
        return cls(config, homophones, tokenizer.FREQ, pronounce, tokenizer.lcut)

    def _weight(self, source: str, replacement: str) -> float:
        difference = max(0, self.frequency.get(source, 0) - self.frequency.get(replacement, 0))
        if difference > _MAX_FREQUENCY_DROP:
            return 0
        return math.exp(-3 * difference / _MAX_FREQUENCY_DROP)

    def _candidates(self, syllable: str) -> list[str]:
        return [
            char
            for char in self.homophones.get(syllable, ())
            if char not in self.blocked and self.frequency.get(char, 0) >= self.config.min_freq
        ]

    def _whole_word(self, word: str, syllables: Sequence[str]) -> str:
        alternatives = [self._candidates(syllable) for syllable in syllables]
        if math.prod(map(len, alternatives)) > MAX_HOMOPHONE_COMBINATIONS:
            logger.info("同音词组合超过上限，跳过整词替换")
            return word
        candidates: list[tuple[float, str]] = []
        for chars in itertools.product(*alternatives):
            candidate = "".join(chars)
            frequency = self.frequency.get(candidate, 0)
            if candidate != word and frequency >= self.config.min_freq:
                average = sum(self.frequency.get(char, 0) for char in chars) / len(chars)
                candidates.append((frequency * 0.7 + average * 0.3, candidate))
        return self.rng.choice(sorted(candidates, reverse=True)[:5])[1] if candidates else word

    def _one_character(self, char: str, syllable: str) -> str:
        if char in self.blocked or self.rng.random() >= self.config.error_rate:
            return char
        eligible = self._candidates(syllable)
        if self.rng.random() < self.config.tone_error_rate:
            base = syllable.rstrip("12345")
            other = self.rng.choice(
                [f"{base}{tone}" for tone in "1234" if f"{base}{tone}" != syllable]
            )
            eligible += self._candidates(other)
        ranked = sorted(
            (
                (self._weight(char, candidate), candidate)
                for candidate in eligible
                if candidate != char
            ),
            reverse=True,
        )[:5]
        if not ranked:
            return char
        probability, candidate = self.rng.choice(ranked)
        return candidate if self.rng.random() < probability else char

    def _change(self, word: str) -> tuple[str, tuple[str, ...]]:
        if not word or not all(_CJK.fullmatch(char) for char in word):
            return word, ()
        syllables = self.pronounce(word)
        if len(syllables) != len(word):
            return word, ()
        if (
            len(word) > 1
            and not self.blocked.intersection(word)
            and self.rng.random() < self.config.word_replace_rate
        ):
            replaced = self._whole_word(word, syllables)
            if replaced != word:
                return replaced, (word,)
        replaced = "".join(
            self._one_character(char, syllable)
            for char, syllable in zip(word, syllables, strict=True)
        )
        return replaced, tuple(
            char for char, new in zip(word, replaced, strict=True) if char != new
        )

    def _mode(self, *, quote: bool, recall: bool, private: bool) -> CorrectionMode:
        options: tuple[CorrectionMode, ...] = ("direct", "quote", "recall", "none")
        config = self.config
        weights = (
            config.weight_direct,
            config.weight_quote if quote else 0,
            config.weight_recall
            if recall and not (private and config.disable_recall_in_private)
            else 0,
            config.weight_none,
        )
        return self.rng.choices(options, weights=weights, k=1)[0] if any(weights) else "none"

    def plan(self, text: str, *, quote: bool, recall: bool, private: bool) -> TypoPlan:
        """按模式权重决定如何纠正实际引入的错字。"""
        if not self.config.enabled or protected_from_cleanup(text):
            return TypoPlan(text, text, "", "none", False)
        parts = re.split(f"({_MENTION.pattern})", text)
        repairs: list[str] = []
        for index in range(0, len(parts), 2):
            changes = [self._change(word) for word in self.segment(parts[index])]
            parts[index] = "".join(word for word, _ in changes)
            repairs.extend(repair for _, group in changes for repair in group)
        altered = "".join(parts)
        correction = " ".join(repairs)
        if not correction or len(_CJK.findall(correction)) > self.config.correction_max_cjk:
            return TypoPlan(altered, text, "", "none", False)
        mode = self._mode(quote=quote, recall=recall, private=private)
        defer = (
            self.config.last_correction_enabled
            and self.rng.random() < self.config.last_correction_probability
        )
        return TypoPlan(altered, text, correction, mode, defer)
