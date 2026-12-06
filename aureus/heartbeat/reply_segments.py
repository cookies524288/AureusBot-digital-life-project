"""回复分段协议：回复器用 `///` 标出气泡边界，容器内同形符号自动保护。"""

import re
from collections.abc import Iterator
from dataclasses import dataclass

_CODE_DELIMITER = r"`+|(?m:^[ \t]{0,3}~{3,})"
_CODE = re.compile(_CODE_DELIMITER)
_SPLIT = re.compile(r"(?<!/)\\?///(?!/)")
_PAIRS = {
    "(": ")",
    "（": "）",
    "[": "]",
    "［": "］",
    "【": "】",
    "{": "}",
    "｛": "｝",
    "〈": "〉",
    "《": "》",
    "“": "”",
    "‘": "’",
    "「": "」",
    "『": "』",
    '"': '"',
    "'": "'",
}
_WRAPPER = re.compile(r"<(/?)(think|analysis)>", re.I)
_ROLE = re.compile(r"^\s*(?:<\|assistant\|>|assistant\s*[:：])\s*", re.I)
_URL = re.compile(r"(?:https?|file)://[^\s<>`\"'“”‘’「」『』]+", re.I)
_BLOCK_QUOTE = re.compile(r"^[ \t]{0,3}>[^\n]*", re.M)


@dataclass(frozen=True)
class ReplyDraft:
    """去除格式记号后的回复分段。"""

    sections: tuple[str, ...]

    @property
    def text(self) -> str:
        """取去掉分段符后的完整回复。"""
        return "\n".join(self.sections)

    def segments(self, limit: int) -> tuple[str, ...]:
        """按显式分段符切出气泡；段数超过上限时将余下原文连回最后一段。"""
        if len(self.sections) <= limit:
            return self.sections
        return (*self.sections[: limit - 1], "\n".join(self.sections[limit - 1 :]))


def _without_wrappers(text: str) -> str:
    text = _ROLE.sub("", text)
    if not _WRAPPER.search(text):
        return text
    plain = set(_plain_positions(text))
    pieces: list[str] = []
    hidden: list[str] = []
    start = 0
    for match in _WRAPPER.finditer(text):
        if match.start() not in plain:
            continue
        closing, kind = match[1], match[2].lower()
        if not hidden:
            pieces.append(text[start : match.start()])
        if not closing:
            hidden.append(kind)
        elif hidden and hidden[-1] == kind:
            hidden.pop()
        start = match.end()
    if not hidden:
        pieces.append(text[start:])
    return _ROLE.sub("", "".join(pieces))


def prepare_reply(text: str) -> ReplyDraft:
    """读出 `///` 分段边界；代码块、行内代码、引号括号及 URL 内的同形字符保留。"""
    text = _without_wrappers(text)
    sections: list[str] = []
    previous = 0
    markers = tuple(_SPLIT.finditer(text))
    plain = set(_plain_positions(text)) if markers else set()
    for match in markers:
        token = match.group()
        if match.start() not in plain or token.startswith("\\"):
            continue
        piece = text[previous : match.start()].strip()
        if piece:
            sections.append(piece)
        previous = match.end()
    tail = text[previous:].strip()
    if tail:
        sections.append(tail)
    return ReplyDraft(tuple(sections))


def _plain_positions(text: str) -> Iterator[int]:
    endings: list[str] = []
    code = ""
    offset = 0
    while offset < len(text):
        if not code and (quote := _BLOCK_QUOTE.match(text, offset)):
            offset = quote.end()
            continue
        if delimiter := _CODE.match(text, offset):
            code = _update_code_delimiter(code, delimiter.group())
            offset = delimiter.end()
            continue
        if not code and (url := _URL.match(text, offset)):
            offset = url.end()
            continue
        position, char = offset, text[offset]
        offset += 1
        if code:
            continue
        if char in "\"'" and (
            (position > 0 and text[position - 1] == "\\")
            or (
                char == "'"
                and 0 < position < len(text) - 1
                and text[position - 1].isalnum()
                and text[position + 1].isalnum()
            )
        ):
            continue
        if endings and char == endings[-1]:
            endings.pop()
        elif char in _PAIRS and (not endings or endings[-1] not in "\"'"):
            endings.append(_PAIRS[char])
        elif not endings:
            yield position


def _update_code_delimiter(current: str, token: str) -> str:
    token = token.lstrip()
    if not current:
        return token
    if token == current or (current.startswith("~") and token.startswith(current)):
        return ""
    return current
