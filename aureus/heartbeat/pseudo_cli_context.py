"""伪 CLI 观察快照中使用的非人格入模上下文投影。"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from typing import TYPE_CHECKING, Literal

from aureus.common.prompt_text import PromptText, join_prompt, render_prompt
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.organs import OrganRequest
from aureus.organs.llm_tools import encode_tool_history, encode_tools
from aureus.organs.prompts import PromptStore

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat

type DispatchStatus = Literal["completed", "failed", "cancelled"]
type PrepareContext = Callable[[OrganRequest], Callable[[DispatchStatus], None] | None]


@dataclass(frozen=True)
class RequestOrigin:
    """Keep timing, status and authorization tied to the original request."""

    source: str
    started_at: datetime
    status: DispatchStatus
    key: ConversationKey | None


class DispatchRecorder:
    """Publish a redacted projection only when the recall path confirms an attempt."""

    def __init__(self, host: Heartbeat) -> None:
        self._host = host
        self._issued = 0
        self._retired = 0

    def clear(self) -> None:
        """Prevent a late result from restoring cleared text."""
        self._retired = self._issued

    def prepare(
        self, request: OrganRequest, *, private_offer: bool = False
    ) -> Callable[[DispatchStatus], None] | None:
        """Freeze the original view and return a completion callback."""
        host = self._host
        page = host.pseudo_cli_snapshot()
        if page is None:
            return None
        self._issued += 1
        serial = self._issued
        started = host._clock.now()
        entry = host._navigation.current
        key = entry.key if entry and page.mode == "in_conversation" else None
        source = " / ".join(page.layers) or page.title_bar
        if page.mode == "in_conversation":
            source += f" · 第 {page.page_index + 1} 页"
        text = (
            "本轮包含私聊素材，省略请求正文。"
            if private_offer
            else model_context_text(request, host._prompts)
        )

        def publish(status: DispatchStatus) -> None:
            current = host.pseudo_cli_snapshot()
            if current is None or serial <= self._retired:
                return
            self._retired = serial
            if key is not None and not host._navigation.allows(key):
                return
            host.set_pseudo_cli_snapshot(
                replace(
                    current,
                    model_context_text=text,
                    request=RequestOrigin(source, started, status, key),
                )
            )

        return publish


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
