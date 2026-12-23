"""为对话流测试读取模型看到的消息正文。"""

from aureus.attention.focus_memory import FocusContext
from aureus.heartbeat.prompt_sources import _sections
from aureus.organs import OrganRequest, assemble_messages


def dialogue_text(request: OrganRequest) -> str:
    """按发送顺序拼出所有非 system 消息，方便检查具体材料。"""
    return "\n".join(message["content"] for message in assemble_messages(request)[1:])


def current_state(request: OrganRequest) -> str:
    """Read the D500 state section from its dispatched user message, before activity or page."""
    messages = assemble_messages(request)
    if request.context["task"] == "reply":
        role, material = request.preceding_messages[0]
        assert role == "user"
    else:
        assert request.context["task"] == "plan"
        material = request.prompt
    assert messages[1] == {"role": "user", "content": material}
    assert sum(message["content"].count("【当前状态】") for message in messages) == 1
    _, state = messages[1]["content"].split("【当前状态】")
    return state.partition("【当前活动】")[0].partition("【当前页面信息】")[0]


def selected_memory(request: OrganRequest) -> FocusContext:
    """Check both the retained source metadata and independently assembled message text."""
    [focus] = [
        part
        for body in (request.prompt, *(text for _, text in request.preceding_messages))
        for part in _sections(body)
        if isinstance(part, FocusContext)
    ]
    text = dialogue_text(request)
    assert focus in text
    if focus.rows:
        assert text.index("【短期记忆】") < text.index(
            "[精选消息]" if any("status" not in row for row in focus.rows) else "[近期行动]"
        )
    for row in focus.rows:
        key = f"[{row.get('source_kind', 'timeline')}:{row['record_id']}]"
        assert key in text and "\n  ".join(str(row["content"]).splitlines()) in text
        if "result_id" in row:
            assert f"result_id={row['result_id']}" in text
    return focus
