"""BPP 中文错字算法的 Aureus 移植（GPL-3.0，见 THIRD_PARTY.md）。"""

import itertools
import json
import logging
import math
import os
import re
import tempfile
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
        character_frequency: Mapping[str, float],
        word_frequency: Mapping[str, int],
        pronounce: Callable[[str], Sequence[str]],
        segment: Callable[[str], Sequence[str]],
        rng: Random | None = None,
    ) -> None:
        self.config = config
        self.homophones = homophones
        self.character_frequency = character_frequency
        self.word_frequency = word_frequency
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

        word_frequency = {
            word: frequency for word, frequency in tokenizer.FREQ.items() if frequency > 0
        }
        character_frequency = cls._load_character_frequency(cache, word_frequency)
        homophones: dict[str, list[str]] = defaultdict(list)
        for code in PINYIN_DICT:
            char = chr(code)
            if _CJK.fullmatch(char) and character_frequency.get(char, 0) >= config.min_freq:
                for syllable in pronounce(char):
                    homophones[syllable].append(char)
        return cls(
            config, homophones, character_frequency, word_frequency, pronounce, tokenizer.lcut
        )

    @staticmethod
    def _load_character_frequency(
        cache: Path, word_frequency: Mapping[str, int]
    ) -> dict[str, float]:
        """读取或构建结巴词频聚合后的归一化汉字频率。"""
        import jieba

        cache_path = cache / "char_frequency.json"
        if cache_path.exists():
            try:
                data = json.loads(cache_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
                raise RuntimeError(f"读取汉字频率缓存失败：{cache_path}") from error
            if (
                isinstance(data, dict)
                and data.get("version") == 1
                and data.get("jieba_version") == jieba.__version__
            ):
                try:
                    cached_frequency = data["frequency"]
                    if not isinstance(cached_frequency, dict):
                        raise TypeError("frequency 必须是对象")
                    return {
                        str(char): float(frequency) for char, frequency in cached_frequency.items()
                    }
                except (KeyError, TypeError, ValueError) as error:
                    raise RuntimeError(f"读取汉字频率缓存失败：{cache_path}") from error

        totals: dict[str, int] = defaultdict(int)
        for word, frequency in word_frequency.items():
            for char in word:
                if _CJK.fullmatch(char):
                    totals[char] += frequency
        maximum = max(totals.values(), default=0)
        normalized = {char: frequency / maximum * 1000 for char, frequency in totals.items()}
        payload = {
            "version": 1,
            "jieba_version": jieba.__version__,
            "frequency": normalized,
        }
        cache.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=cache, delete=False
        ) as temporary:
            json.dump(payload, temporary, ensure_ascii=False)
            temporary_path = Path(temporary.name)
        os.replace(temporary_path, cache_path)
        return normalized

    def _weight(self, source: str, replacement: str) -> float:
        difference = max(
            0,
            self.character_frequency.get(source, 0) - self.character_frequency.get(replacement, 0),
        )
        if difference > _MAX_FREQUENCY_DROP:
            return 0
        return math.exp(-3 * difference / _MAX_FREQUENCY_DROP)

    def _candidates(self, syllable: str) -> list[str]:
        return [
            char
            for char in self.homophones.get(syllable, ())
            if char not in self.blocked
            and self.character_frequency.get(char, 0) >= self.config.min_freq
        ]

    def _ranked_candidates(self, source: str, candidates: Sequence[str]) -> list[tuple[float, str]]:
        """按替换权重稳定排序，权重相同时保留词典候选顺序。"""
        return sorted(
            (
                (self._weight(source, candidate), candidate)
                for candidate in candidates
                if candidate != source
            ),
            key=lambda item: item[0],
            reverse=True,
        )[:5]

    def _whole_word(self, word: str, syllables: Sequence[str]) -> str:
        alternatives = [self._candidates(syllable) for syllable in syllables]
        if math.prod(map(len, alternatives)) > MAX_HOMOPHONE_COMBINATIONS:
            logger.info("同音词组合超过上限，跳过整词替换")
            return word
        candidates: list[tuple[float, str]] = []
        minimum_word_frequency = self.word_frequency.get(word, 0) * 0.1
        for chars in itertools.product(*alternatives):
            candidate = "".join(chars)
            frequency = self.word_frequency.get(candidate, 0)
            if candidate != word and frequency > 0 and frequency >= minimum_word_frequency:
                average = sum(self.character_frequency.get(char, 0) for char in chars) / len(chars)
                combined_score = frequency * 0.7 + average * 0.3
                if combined_score >= self.config.min_freq:
                    candidates.append((combined_score, candidate))
        return (
            self.rng.choice(sorted(candidates, key=lambda item: item[0], reverse=True)[:5])[1]
            if candidates
            else word
        )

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
        ranked = self._ranked_candidates(char, eligible)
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
        if (
            not correction
            or (
                self.config.correction_max_text_chars > 0
                and len(text) > self.config.correction_max_text_chars
            )
            or len(_CJK.findall(correction)) > self.config.correction_max_cjk
        ):
            return TypoPlan(altered, text, "", "none", False)
        mode = self._mode(quote=quote, recall=recall, private=private)
        defer = (
            self.config.last_correction_enabled
            and self.rng.random() < self.config.last_correction_probability
        )
        return TypoPlan(altered, text, correction, mode, defer)
