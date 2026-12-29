"""Render frozen memory evidence independently of storage and selection policy (D500)."""

from collections.abc import Sequence
from datetime import datetime, tzinfo

from aureus.attention.experience import Experience, SummaryText

_KINDS = {"qzone_post": "动态", "qzone_comment": "评论", "qzone_reply": "回复"}
_STATES = {
    "confirmed": "已确认",
    "unconfirmed": "平台未确认",
    "failed": "失败",
    "blocked": "未获准",
    "answered": "已获回应",
    "expired": "观察期结束，未获回应",
}


def _data(value: object) -> str:
    return "\n  ".join(str(value).splitlines())


def _time(value: object, timezone: tzinfo | None) -> str:
    if not value:
        return "时间未知"
    stamp = datetime.fromisoformat(str(value))
    return stamp.astimezone(timezone).isoformat(sep=" ", timespec="seconds")


def memory_row(row: dict[str, object], timezone: tzinfo | None) -> str:
    """Use the evidence metadata even when the displayed body is a fragment or reference."""
    kind = str(row.get("type", ""))
    fields = [f"[{row.get('source_kind', 'timeline')}:{row['record_id']}]"]
    if kind in _KINDS:
        fields.extend(
            (
                f"{_time(row.get('viewed_at'), timezone)} 看到",
                f"{_time(row.get('published_at'), timezone)} 发布",
                _KINDS[kind],
            )
        )
    elif row.get("time"):
        fields.append(_time(row["time"], timezone))
    speaker = str(row.get("speaker", ""))
    if speaker == "me":
        speaker = "我"
    for key in ("sender_id", "sender_group_card"):
        if row.get(key) and row[key] != speaker:
            speaker += f"（{row[key]}）"
    fields.extend((str(row.get("source", "")), speaker))
    for key, label in (
        ("account_id", "账号"),
        ("feed_id", "动态"),
        ("message_id", "评论编号"),
        ("recipient_id", "回复给"),
        ("post_id", "主帖记录"),
        ("branch_id", "上级记录"),
        ("observation_id", "对应记录"),
    ):
        if row.get(key):
            fields.append(f"{label} {row[key]}")
    if status := row.get("status"):
        fields.append(_STATES[str(status)])
    if row.get("why"):
        fields.append(f"入选缘由 {row['why']}")
    if "result_id" in row:
        fields.append(f"片段，共 {row['total_chars']} 字，result_id={row['result_id']}")
    fields.append(str(row.get("content", "")))
    return " | ".join(_data(field) for field in fields if field)


def render_memory(
    summary: str,
    rows: Sequence[dict[str, object]],
    activities: Sequence[Experience],
    *,
    omitted: int,
    timezone: tzinfo | None,
) -> str:
    """Describe the actual selection and keep the two summary sources distinct."""
    lines = []
    if summary:
        lines.append("【中期记忆】")
        rolling = summary.rolling if isinstance(summary, SummaryText) else summary
        if rolling:
            lines.append(f"[滚动摘要] {_data(rolling)}")
        if isinstance(summary, SummaryText) and summary.reflection:
            lines.append(f"[自主反思] {_data(summary.reflection)}")
    if rows or activities:
        lines.append("【短期记忆】")
    if omitted:
        lines.append(f"[略去精选消息数 {omitted}]")
    if any("result_id" in row for row in rows):
        lines.append("带 result_id 的片段可调用 read_tool_result 从 offset=0 读取完整原文。")
    for receipt, label in ((False, "[精选消息]"), (True, "[近期行动]")):
        selected = [row for row in rows if ("status" in row) == receipt]
        if selected:
            lines.append(label)
            lines.extend(memory_row(row, timezone) for row in selected)
    if activities:
        lines.append("[近期自我轨迹] 意向和尝试不能证明成功。")
        for item in activities:
            lines.append(
                " | ".join(
                    _data(value)
                    for value in (
                        _time(item.observed_at, timezone),
                        item.source_label,
                        item.kind,
                        item.text,
                    )
                    if value
                )
            )
    return "\n".join(lines)
