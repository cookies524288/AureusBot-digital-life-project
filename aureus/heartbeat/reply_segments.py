"""Reply segmentation protocol: Replyer marks bubble boundaries with `///`.

Delimiter markers inside matched containers (blockquotes, fenced/inline code,
URLs, and balanced quotes/brackets) are protected from splitting.
"""

import re
from dataclasses import dataclass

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
_BLOCK_QUOTE = re.compile(r"[ \t]{0,3}>+(?:[ \t][^\n]*|(?=\r?\n|\Z))")
_FENCE_OPEN = re.compile(r"[ \t]{0,3}(`{3,}|~{3,})([^\n]*)")
_BACKTICKS = re.compile(r"`+")
_URL_SCHEME = re.compile(r"(?:https?|file)://", re.I)
_ASCII_URL_CONTINUATION = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789&=%/#?+_.~:;@-$!*+,-"
)
_URL_STOP_CHARS = frozenset("<>`\"'，。！？；：、（）［］【】｛｝〈〉《》“”‘’「」『』…—")
_PAREN_LITERAL_SPLIT = re.compile(
    r"\(///(?!(?:\d{1,2}|[A-Za-z])\)|[^\s)]*[A-Za-z]{2,})[^\s\u4e00-\u9fff)]*\)"
    r"|（///(?!(?:\d{1,2}|[A-Za-z])）|[^\s）]*[A-Za-z]{2,})[^\s\u4e00-\u9fff）]*）"
)
_LIST_MARKER_PREFIX = re.compile(r"(?:^|\n|///)[ \t]*(?:\d{1,2}|[A-Za-z])\Z")


@dataclass(frozen=True)
class _ProtectedSpans:
    """Half-open `[start, end)` ranges protected from splitting and wrapper opening."""

    all_spans: tuple[tuple[int, int], ...]
    code_spans: tuple[tuple[int, int], ...]

    def is_protected(self, position: int) -> bool:
        """Return whether `position` lies inside any protected span."""
        return any(start <= position < end for start, end in self.all_spans)

    def in_code(self, position: int) -> bool:
        """Return whether `position` lies inside a fenced or inline code span."""
        return any(start <= position < end for start, end in self.code_spans)


@dataclass(frozen=True)
class ReplyDraft:
    """Reply segments after stripping format wrappers and split markers."""

    sections: tuple[str, ...]

    @property
    def text(self) -> str:
        """Return the visible full reply with split markers removed."""
        return "\n".join(self.sections)

    def segments(self, limit: int) -> tuple[str, ...]:
        """Return explicit segments; merge overflow back into the final segment."""
        if len(self.sections) <= limit:
            return self.sections
        return (*self.sections[: limit - 1], "\n".join(self.sections[limit - 1 :]))


def _without_wrappers(text: str) -> str:
    text = _ROLE.sub("", text)
    if not _WRAPPER.search(text):
        return text
    spans = _scan_protected_spans(text)
    pieces: list[str] = []
    hidden: list[str] = []
    start = 0
    for match in _WRAPPER.finditer(text):
        closing, kind = match[1], match[2].lower()
        if not hidden:
            if spans.is_protected(match.start()):
                continue
            pieces.append(text[start : match.start()])
            if not closing:
                hidden.append(kind)
            start = match.end()
        elif not closing:
            if spans.is_protected(match.start()):
                continue
            hidden.append(kind)
            start = match.end()
        elif hidden[-1] == kind and not spans.in_code(match.start()):
            # Allow closing tags even if an unclosed bracket/quote appeared inside <think>.
            hidden.pop()
            start = match.end()
    if not hidden:
        pieces.append(text[start:])
    return _ROLE.sub("", "".join(pieces))


def prepare_reply(text: str) -> ReplyDraft:
    """Parse `///` boundaries while protecting code, URLs, blockquotes, and balanced pairs."""
    text = _without_wrappers(text)
    sections: list[str] = []
    previous = 0
    markers = tuple(_SPLIT.finditer(text))
    spans = _scan_protected_spans(text) if markers else None
    for match in markers:
        token = match.group()
        if (spans is not None and spans.is_protected(match.start())) or token.startswith("\\"):
            continue
        piece = text[previous : match.start()].strip()
        if piece:
            sections.append(piece)
        previous = match.end()
    tail = text[previous:].strip()
    if tail:
        sections.append(tail)
    return ReplyDraft(tuple(sections))


def _scan_protected_spans(text: str) -> _ProtectedSpans:
    """Scan matched protected spans in linear time; unclosed delimiters protect nothing."""
    all_spans: list[tuple[int, int]] = []
    code_spans: list[tuple[int, int]] = []
    stack: list[tuple[int, str]] = []
    closer_counts: dict[str, int] = {}
    no_closing_fence: dict[str, int] = {}
    unmatched_ticks: set[int] = set()
    offset = 0
    length = len(text)

    while offset < length:
        at_line_start = offset == 0 or text[offset - 1] == "\n"
        if at_line_start:
            if quote := _BLOCK_QUOTE.match(text, offset):
                all_spans.append((quote.start(), quote.end()))
                offset = quote.end()
                continue
            if fence_match := _FENCE_OPEN.match(text, offset):
                fence = fence_match.group(1)
                fence_char = fence[0]
                fence_len = len(fence)
                info = fence_match.group(2)
                if not (fence_char == "`" and "`" in info):
                    if fence_len < no_closing_fence.get(fence_char, length + 1):
                        search_start = (
                            fence_match.end() + 1
                            if fence_match.end() < length and text[fence_match.end()] == "\n"
                            else length
                        )
                        esc = re.escape(fence_char)
                        close_pattern = re.compile(
                            rf"(?m)^[ \t]{{0,3}}{esc}{{{fence_len},}}[ \t]*(?:\r?$|(?=///(?!/)))"
                        )
                        if close_match := close_pattern.search(text, search_start):
                            span = (fence_match.start(), close_match.end())
                            all_spans.append(span)
                            code_spans.append(span)
                            offset = close_match.end()
                            continue
                        no_closing_fence[fence_char] = min(
                            no_closing_fence.get(fence_char, fence_len), fence_len
                        )
                    if fence_char == "~":
                        offset = fence_match.end(1)
                        continue
                    # Unclosed backtick fence falls through to inline code check.
                    if offset < fence_match.start(1):
                        offset = fence_match.start(1)
                        continue

        if text[offset] == "`":
            ticks = _BACKTICKS.match(text, offset)
            assert ticks is not None
            tick_len = ticks.end() - ticks.start()
            if tick_len not in unmatched_ticks:
                close_pattern = re.compile(rf"(?<!`)`{{{tick_len}}}(?!`)")
                if close_match := close_pattern.search(text, ticks.end()):
                    span = (ticks.start(), close_match.end())
                    all_spans.append(span)
                    code_spans.append(span)
                    offset = close_match.end()
                    continue
                unmatched_ticks.add(tick_len)
            offset = ticks.end()
            continue

        if text[offset] in "hHfF" and (scheme := _URL_SCHEME.match(text, offset)):
            url_end = _match_url_end(text, scheme.end())
            all_spans.append((offset, url_end))
            offset = url_end
            continue

        if (
            text[offset] in "(（"
            and text.startswith("///", offset + 1)
            and not text.startswith("////", offset + 1)
        ):
            if literal := _PAREN_LITERAL_SPLIT.match(text, offset):
                all_spans.append((literal.start(), literal.end()))
                offset = literal.end()
            else:
                # Trailing open parenthesis right before a split marker stays unstacked.
                offset += 1
            continue

        position, char = offset, text[offset]
        offset += 1

        if char in "\"'" and _is_escaped(text, position):
            continue
        if (
            char == "'"
            and 0 < position < length - 1
            and _is_ascii_alnum(text[position - 1])
            and _is_ascii_alnum(text[position + 1])
        ):
            continue

        if closer_counts.get(char, 0) > 0:
            skip_close = False
            if char == ")":
                skip_close = _is_emoticon_close_paren(text, position) or _is_list_marker_paren(
                    text, position
                )
            elif char == "'" and position + 1 < length and _is_ascii_alnum(text[position + 1]):
                skip_close = True
            if not skip_close:
                for idx in range(len(stack) - 1, -1, -1):
                    if stack[idx][1] == char:
                        open_pos, _ = stack[idx]
                        for _, popped_close in stack[idx:]:
                            closer_counts[popped_close] -= 1
                        del stack[idx:]
                        all_spans.append((open_pos, position + 1))
                        break
                continue

        if char in _PAIRS:
            if char in "\"'" and position > 0 and _is_ascii_alnum(text[position - 1]):
                continue
            expected = _PAIRS[char]
            stack.append((position, expected))
            closer_counts[expected] = closer_counts.get(expected, 0) + 1

    return _ProtectedSpans(tuple(all_spans), tuple(code_spans))


def _match_url_end(text: str, scheme_end: int) -> int:
    url_brackets: list[tuple[int, str]] = []
    pos = scheme_end
    length = len(text)
    while pos < length:
        if (
            pos > scheme_end
            and text[pos - 1] != "/"
            and text.startswith("///", pos)
            and not text.startswith("////", pos)
        ):
            after = pos + 3
            if after >= length or text[after] not in _ASCII_URL_CONTINUATION:
                break
        char = text[pos]
        if char.isspace() or char in _URL_STOP_CHARS:
            break
        if char in "([{":
            url_brackets.append((pos, _PAIRS[char]))
            pos += 1
            continue
        if char in ")]}":
            if url_brackets and url_brackets[-1][1] == char:
                url_brackets.pop()
                pos += 1
                continue
            break
        pos += 1
    if url_brackets:
        return url_brackets[0][0]
    return pos


def _is_escaped(text: str, position: int) -> bool:
    backslashes = 0
    cursor = position - 1
    while cursor >= 0 and text[cursor] == "\\":
        backslashes += 1
        cursor -= 1
    return backslashes % 2 == 1


def _is_ascii_alnum(char: str) -> bool:
    return char.isascii() and char.isalnum()


def _is_emoticon_close_paren(text: str, position: int) -> bool:
    if position == 0 or text[position - 1] == "(":
        return False
    if text[position - 1] in ":;=":
        return True
    return position >= 2 and text[position - 2 : position] in {":-", ";-", "=-"}


def _is_list_marker_paren(text: str, position: int) -> bool:
    if position + 1 >= len(text):
        return False
    following = text[position + 1]
    if not (following.isspace() or not following.isascii()):
        return False
    return _LIST_MARKER_PREFIX.search(text[:position]) is not None
