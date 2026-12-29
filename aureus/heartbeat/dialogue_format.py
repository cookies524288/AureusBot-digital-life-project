"""Render dialogue and retain each original picture's position within a line.

Two-pass selection and component flushing adapted from MaiBot 1.4.8 (GPL-3.0),
src/chat/replyer/reply_prompt.py and src/maisaka/context/messages.py.
Use complete source ranges instead of a temporary template marker. See THIRD_PARTY.md.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, tzinfo
from string import Template
from typing import Literal, Self, cast

from aureus.common.prompt_text import (
    PromptRuns,
    PromptSlot,
    PromptText,
    render_prompt,
    render_prompt_runs,
)
from aureus.common.qq_names import normalize_qq_name, qq_sender_label
from aureus.heartbeat.media_context import media_slots, media_source, reference_slots
from aureus.timeline import ActorType, TimelineRecord


class DialogueText(PromptRuns):
    """Bind only complete rendered originals to the lifetime of this exact prompt leaf."""

    records: tuple[TimelineRecord, ...]
    prefixes: tuple[str, ...]

    def __new__(
        cls, text: str, records: Sequence[TimelineRecord], prefixes: Sequence[str] = ()
    ) -> Self:
        """Keep the source IDs and version separate from potentially untrusted prose."""
        value = super().__new__(cls, text, text.slots if isinstance(text, PromptRuns) else ())
        value.records = tuple(records)
        value.prefixes = tuple(prefixes)
        return value

    def refresh(
        self, records: Sequence[TimelineRecord], user_name: str, timezone: tzinfo | None
    ) -> "DialogueText":
        """Keep the producer's target and source labels when a media slot changes."""
        labels = self.prefixes or ("",) * len(records)
        text = PromptRuns.combine(
            (
                PromptRuns.combine((prefix, _dialogue_line(record, user_name, timezone)))
                for prefix, record in zip(labels, records, strict=True)
            ),
            "\n",
        )
        return DialogueText(text, records, self.prefixes)


class DialoguePage(PromptText):
    """Keep page controls, templates and complete originals separately addressable."""

    def __new__(cls, lines: Sequence[str]) -> Self:
        """Retain the template leaves for per-request overrides and reductions."""
        return cast(Self, super().__new__(cls, "\n".join(lines), parts=lines, separator="\n"))


def planning_trigger(
    messages: Sequence[TimelineRecord], now: datetime, navigation_opened: bool, is_recheck: bool
) -> str:
    """按真实来信时间说明本轮因何触发。"""
    if is_recheck:
        return "定时回看。"
    if navigation_opened:
        note = (
            messages[-1].content
            if messages and messages[-1].event_type == "conversation_opened"
            else ""
        )
        return "你刚打开了这个聊天窗口。" + note
    latest = max(
        (row.timestamp for row in messages if row.metadata.get("source_kind") == "inbox"),
        default=None,
    )
    if latest is not None:
        age = (now - latest).total_seconds()
        if age >= 120:
            return f"距今约 {int(age // 60)} 分钟前的未读消息。"
    return "收到新消息。"


def qq_record_author(record: TimelineRecord) -> str:
    """Keep a speaker's QQ account beside the name shown in the current message."""
    meta = record.metadata
    card = meta.get("sender_group_card") if meta.get("message_type") == "group" else None
    account = _one_line(record.actor_id or "")
    return qq_sender_label(meta.get("sender_name"), card, account=account) or "未知发言人"


def _speaker(record: TimelineRecord, user_name: str) -> str:
    if record.actor_type == ActorType.ME:
        return "你"
    prefix = (
        "该用户为机器人，无需回复该消息：" if record.metadata.get("robot_sender") is True else ""
    )
    if "inbox_message_id" in record.metadata or (
        record.metadata.get("channel") == "qq" and record.metadata.get("sender_name")
    ):
        person = normalize_qq_name(record.metadata.get("person_name"))
        identity = f"发言者 {qq_record_author(record)}"
        if person and person not in (
            normalize_qq_name(record.metadata.get("sender_name")),
            normalize_qq_name(record.metadata.get("sender_group_card")),
        ):
            identity += f"，关联人物 {person}"
        return prefix + identity
    if record.actor_type == ActorType.USER:
        return user_name
    return prefix + (record.actor_id or str(record.actor_type))


def _dialogue_line(record: TimelineRecord, user_name: str, timezone: tzinfo | None) -> str:
    # 对话可能跨好几天（中间停过机），所以带上日期。
    moment = record.timestamp.astimezone(timezone)
    labels = [f"{moment:%m-%d %H:%M}"]
    source = record.metadata.get("source_timestamp")
    if type(source) is int and record.metadata.get("source_kind") != "inbox":
        try:
            source_time = datetime.fromtimestamp(source, timezone)
        except (OverflowError, OSError, ValueError):
            pass
        else:
            labels.insert(0, f"源时间 {source_time:%Y-%m-%d %H:%M:%S %z}")
    # QQ 的引用编号指向原消息，和本次回复使用的时间线编号各有用途。
    if isinstance(message_id := record.metadata.get("message_id"), str) and message_id:
        labels.append(f"消息 {_one_line(message_id)}")
    if isinstance(quoted_id := record.metadata.get("quoted_message_id"), str) and quoted_id:
        labels.append(f"引用消息 {_one_line(quoted_id)}")
    if record.metadata.get("mentioned") is True:
        labels.append("点名你")
    stamp = f"[{' | '.join(labels)}]"
    if record.metadata.get("delivery_status"):
        return f"{stamp} [投递状态] {_one_line(record.content)}"
    prefix = f"{stamp} {_speaker(record, user_name)}"
    segment, total = record.metadata.get("segment"), record.metadata.get("segment_total")
    if (
        record.actor_type is ActorType.ME
        and type(segment) is int
        and type(total) is int
        and total > 1
    ):
        return f"{prefix}（第 {segment}/{total} 段）：{_one_line(record.content)}"
    segments = record.metadata.get("reply_segments")
    if (
        record.actor_type is ActorType.ME
        and isinstance(segments, list)
        and segments
        and all(isinstance(segment, str) for segment in segments)
    ):
        return "\n".join(
            f"{prefix}（第 {index}/{len(segments)} 段）：{_one_line(segment)}"
            for index, segment in enumerate(segments, start=1)
        )
    poke_hint = (
        "（这是一种友好的弱提醒方式，你通常喜欢戳回去，啥也不说。也可以简单回一句话。）"
        if record.actor_type in (ActorType.USER, ActorType.PERSON)
        and record.metadata.get("channel") == "qq"
        and isinstance(message_id, str)
        and message_id.startswith("poke:")
        else ""
    )
    references = reference_slots(record)
    body = _line_runs(record.content, media_slots(record))
    lines = [PromptRuns.combine((prefix, "：", body, poke_hint))]
    for index, line in enumerate(record.metadata.get("chat_references", ())):
        slots = references[index] if index < len(references) else ()
        lines.append(_line_runs(line, slots))
    return PromptRuns.combine(lines, "\n")


def _line_runs(text: str, slots: Sequence[PromptSlot]) -> PromptRuns:
    """Normalize line breaks once, including CRLF and Unicode line separators."""
    if not slots:
        return PromptRuns(_one_line(text))
    ranges = []
    offset = 0
    index = shift = 0
    for line in text.splitlines(keepends=True):
        stop = offset + len(line)
        while index < len(slots) and slots[index].end <= stop:
            if slots[index].start >= offset:
                ranges.append(slots[index].shifted(shift))
            index += 1
        offset = stop
        shift += 0 if line.endswith("\r\n") else 1
    return PromptRuns(_one_line(text), ranges)


def _one_line(text: str) -> str:
    """把内容压成一行：每个换行换成两个字符 反斜杠加 n，免得有人发多行消息伪造一句我说过的话。"""
    return "\\n".join(text.splitlines())


def _dialogue_lines(
    records: Sequence[TimelineRecord] | str, user_name: str, timezone: tzinfo | None
) -> str:
    """按原顺序渲染多条对话记录。"""
    return (
        records
        if isinstance(records, str)
        else DialogueText("", records).refresh(records, user_name, timezone)
    )


type _Location = tuple[int, int]

GIF_READING_HINT = (
    "同一张 GIF 动图的抽帧，按每行从左到右、各行从上到下看动作变化，"
    "忽略末尾空格，拼图布局不属于原画面"
)


@dataclass(frozen=True, slots=True)
class DialoguePlacement:
    """Insert the verified variant immediately after this label in a user message."""

    message_index: int
    offset: int
    location: _Location = field(repr=False)
    record_id: int
    kind: Literal["image", "sticker"]
    label: str


@dataclass(frozen=True, slots=True)
class DialogueLayout:
    """Only the final source order determines image ordinals (D530)."""

    texts: tuple[str, ...] = field(repr=False)
    placements: tuple[DialoguePlacement, ...]
    suppressed: frozenset[_Location] = field(repr=False)
    aliases: tuple[tuple[_Location, _Location], ...] = field(repr=False)


def earlier_media_row(
    record: TimelineRecord, positions: Collection[int], user_name: str, timezone: tzinfo | None
) -> DialogueText | None:
    """Retain only a safe header and direct image positions from the opening window."""
    source = media_source(record)
    identifier = record.metadata.get("inbox_message_id")
    if not source or type(identifier) is not int or record.actor_type is ActorType.ME:
        return None
    stamp = record.timestamp.astimezone(timezone)
    prefix = f"[较早图片 · {stamp:%m-%d %H:%M}] {_speaker(record, user_name)}："
    slots = []
    text = ""
    for position, item in enumerate(source.attachments):
        if position not in positions or item.kind != "image" or item.forward_sender:
            continue
        start = len(text)
        text += "【表情包】" if item.is_emoji else "[图片]"
        slots.append(
            PromptSlot(
                start,
                len(text),
                (identifier, position),
                record.id,
                "sticker" if item.is_emoji else "image",
                earlier=prefix,
            )
        )
    return DialogueText(PromptRuns(text, slots), ()) if slots else None


def _address(slot: PromptSlot) -> str:
    return f"m{slot.record_id}·附件{slot.location[1] + 1}"


def render_dialogue_media(
    messages: Sequence[tuple[str, str]],
    overrides: Mapping[str, Template],
    selected: Collection[_Location],
    aliases: Mapping[_Location, _Location] | None = None,
    *,
    gifs: Collection[_Location] = (),
) -> DialogueLayout:
    """Choose one complete occurrence, then replace only that occurrence in a request copy."""
    rendered = [
        render_prompt_runs(value, overrides)
        if role == "user"
        else PromptRuns(render_prompt(value, overrides))
        for role, value in messages
    ]
    owners: dict[_Location, tuple[int, PromptSlot]] = {}
    for index, body in enumerate(rendered):
        for slot in body.slots:
            if slot.location not in selected:
                continue
            previous = owners.get(slot.location)
            if previous is None or (previous[1].preview and not slot.preview):
                owners[slot.location] = index, slot

    placements = []
    texts = []
    hidden: set[_Location] = set()
    visible: set[_Location] = set()
    links: dict[_Location, _Location] = {}
    for index, body in enumerate(rendered):
        parts: list[str] = []
        cursor = offset = 0
        earlier: dict[int, list[PromptSlot]] = {}
        for slot in body.slots:
            if slot.earlier and owners.get(slot.location) == (index, slot):
                earlier.setdefault(slot.location[0], []).append(slot)
        for slot in body.slots:
            parts.append(body[cursor : slot.start])
            offset += slot.start - cursor
            cursor = slot.end
            original = body[slot.start : slot.end]
            location = slot.location
            own = owners.get(location) == (index, slot)
            if slot.earlier and not own:
                continue
            alias = owners.get(aliases[location]) if aliases and location in aliases else None
            if slot.described:
                (hidden if own or alias else visible).add(location)
            kind = "图片" if slot.kind == "image" else "表情包"
            label = f"[{kind} {_address(slot)}"
            if own:
                if slot.earlier and slot == earlier[location[0]][0]:
                    parts.append(slot.earlier)
                    offset += len(slot.earlier)
                if location in gifs:
                    label += f"｜{GIF_READING_HINT}"
                label += f"｜附图{len(placements) + 1}/{len(owners)}]"
                placements.append(
                    DialoguePlacement(
                        index,
                        offset + len(label),
                        location,
                        slot.record_id,
                        slot.kind,
                        label,
                    )
                )
                if slot.earlier and slot == earlier[location[0]][-1]:
                    label += "\n"
            elif alias:
                links[location] = alias[1].location
                label += f"｜同 {_address(alias[1])}]"
            elif owners and not slot.preview:
                label += f"｜{slot.description}]" if slot.described else "]"
            else:
                label = original
            parts.append(label)
            offset += len(label)
        parts.append(body[cursor:])
        texts.append("".join(parts))
    return DialogueLayout(
        tuple(texts), tuple(placements), frozenset(hidden - visible), tuple(links.items())
    )
