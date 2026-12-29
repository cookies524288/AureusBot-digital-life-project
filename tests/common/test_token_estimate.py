"""Check prompt estimates against the original per-code-point calculation."""

import pytest

from aureus.common.prompt_text import join_prompt
from aureus.common.token_estimate import estimate_tokens


def _reference(text: str) -> int:
    ascii_count = sum(character.isascii() for character in text)
    return (ascii_count + (len(text) - ascii_count) * 6 + 3) // 4


@pytest.mark.parametrize(
    "text",
    [
        "",
        "".join(map(chr, range(128))),
        "\x7f\x80\xff\u0100\ud7ff\ue000\uffff\U00010000\U0010ffff",
        "\u4e2d\u6587 ABC \u03a9\u0628\u3042",
        "e\u0301\u00e9\U0001f469\u200d\U0001f4bb",
        "\ud800A\udfff",
        "\ud83d\ude00",
        "\U0001f600",
        "GG" + "\u665a" * 18_000,
    ],
)
def test_estimate_counts_code_points_before_rounding(text: str) -> None:
    for suffix in ("", "a", "ab", "abc", "abcd"):
        value = text + suffix
        assert estimate_tokens(value) == _reference(value)


def test_estimate_preserves_prompt_parts() -> None:
    text = join_prompt(("GG", "\u665a\U0001f600"))
    parts = text.parts
    assert estimate_tokens(text) == _reference(text)
    assert text.parts is parts
    assert text.render({}) == text


def test_estimate_uses_string_contents_independently_of_subclass_codecs() -> None:
    class CustomText(str):
        def isascii(self) -> bool:
            return False

        def encode(self, encoding: str = "utf-8", errors: str = "strict") -> bytes:
            raise AssertionError("The caller's encoder must not run")

    for text in (CustomText("abcd"), CustomText("a\u665a")):
        assert estimate_tokens(text) == _reference(text)
