"""伪 CLI 观察快照中使用的非人格入模上下文投影。"""

import json

from aureus.common.prompt_text import PromptText, join_prompt, render_prompt
from aureus.organs import OrganRequest
from aureus.organs.llm_tools import encode_tool_history, encode_tools
from aureus.organs.prompts import PromptStore

_PERSONA_KEYS = frozenset(
    {
        "persona_intro",
        "identity_name",
        "identity_aliases",
        "identity_gender",
        "identity_birthday",
        "identity_age",
        "persona_layer",
    }
)


def model_context_text(request: OrganRequest, prompts: PromptStore | None = None) -> str:
    """保留实际请求正文与系统状态，去除身份事实和人格层。"""
    overrides = prompts.snapshot() if prompts is not None else {}
    system_parts = (
        render_prompt(_without_persona(request.system_context), overrides).strip(),
        render_prompt(_without_persona(request.system_suffix), overrides).strip(),
    )
    system = "\n\n".join(part for part in system_parts if part)
    preceding = [render_prompt(text, overrides) for _, text in request.preceding_messages]
    history = [
        message["content"]
        if message["role"] == "tool"
        else json.dumps(message["tool_calls"], ensure_ascii=False)
        for message in encode_tool_history(request.tool_history)
        if request.tools
    ]
    tools = json.dumps(encode_tools(request.tools), ensure_ascii=False) if request.tools else ""
    return "\n\n".join(
        part
        for part in (
            system,
            *preceding,
            render_prompt(request.prompt, overrides),
            *history,
            tools,
        )
        if part
    )


def _without_persona(text: str) -> str:
    if not isinstance(text, PromptText):
        return text
    if text.template is not None:
        return "" if text.template.key in _PERSONA_KEYS else text
    if not text.parts:
        return str(text)
    parts = [_without_persona(part) for part in text.parts]
    return join_prompt([part for part in parts if part], text.separator)
