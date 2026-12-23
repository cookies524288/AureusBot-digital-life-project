"""按对话上下文原格式渲染单条时间线记录。"""

from collections.abc import Sequence
from datetime import datetime, tzinfo

from aureus.common.qq_names import normalize_qq_name, qq_sender_label
from aureus.common.web_identity import WEB_CHANNEL_NAME
from aureus.heartbeat.inbox_projection import reply_handle
from aureus.timeline import ActorType, TimelineRecord


class DialogueText(str):
    """Bind only complete rendered originals to the lifetime of this exact prompt leaf."""

    records: tuple[TimelineRecord, ...]

    def __new__(cls, text: str, records: Sequence[TimelineRecord]) -> "DialogueText":
        """Keep the source IDs and version separate from potentially untrusted prose."""
        value = super().__new__(cls, text)
        value.records = tuple(records)
        return value


def planning_trigger(
    messages: Sequence[TimelineRecord], now: datetime, navigation_opened: bool, is_recheck: bool
) -> str:
    """按真实来信时间说明本轮因何触发。"""
    if is_recheck:
        return "【本轮触发原因】定时回看。"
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
            return f"【本轮触发原因】距今约 {int(age // 60)} 分钟前的未读消息。"
    return "【本轮触发原因】收到新消息。"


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
        "（这是一种友好的弱提醒方式，你通常喜欢戳回去，啥也不说）"
        if record.actor_type in (ActorType.USER, ActorType.PERSON)
        and record.metadata.get("channel") == "qq"
        and isinstance(message_id, str)
        and message_id.startswith("poke:")
        else ""
    )
    return "\n".join(
        [
            f"{prefix}：{_one_line(record.content)}{poke_hint}",
            *(_one_line(line) for line in record.metadata.get("chat_references", ())),
        ]
    )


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
        else DialogueText(
            "\n".join(_dialogue_line(record, user_name, timezone) for record in records), records
        )
    )


def viewport_messages(
    body: str,
    records: Sequence[TimelineRecord],
    user_name: str,
    timezone: tzinfo | None,
    *,
    displayed: Sequence[TimelineRecord] | None = None,
) -> str:
    """Supplement the admitted Web batch only on its original page."""
    included = list(body.records) if isinstance(body, DialogueText) else []
    if (
        displayed is not None
        and records
        and records[-1].metadata.get("channel") == WEB_CHANNEL_NAME
    ):
        visible = {row.id for row in displayed}
        missing = [
            row
            for row in records
            if row.id > 0 and row.id not in visible and row.actor_type is ActorType.USER
        ]
        if missing:
            included.extend(missing)
            body += "\n\n[本轮未在当前页显示的来信]\n" + _dialogue_lines(
                missing, user_name, timezone
            )
    notices = [record for record in records if reply_handle(record) < 0]
    if not notices:
        return DialogueText(body, included)
    lines = "\n".join(
        f"候选记录 {reply_handle(row)} {_dialogue_line(row, user_name, timezone)}"
        for row in notices
    )
    return DialogueText(f"{body}\n\n[本轮通知]\n{lines}", [*included, *notices])
