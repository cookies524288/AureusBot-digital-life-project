"""Convert OpenAI-compatible chat payloads to the objects read by the adapter."""

from types import SimpleNamespace
from typing import Any


def _tool_call_object(raw: Any) -> Any:
    """Keep tool call fields available for collector validation (D131)."""
    if not isinstance(raw, dict):
        return raw
    function = raw.get("function")
    function_object = SimpleNamespace(name=None, arguments=None)
    if isinstance(function, dict):
        function_object = SimpleNamespace(
            name=function.get("name"), arguments=function.get("arguments")
        )
    fields = {key: raw[key] for key in ("id", "index", "type") if key in raw}
    return SimpleNamespace(**fields, function=function_object)


def _usage_object(raw: Any) -> SimpleNamespace | None:
    """Represent missing counts as None for extract_usage."""
    if not isinstance(raw, dict):
        return None
    details = raw.get("prompt_tokens_details")
    return SimpleNamespace(
        prompt_tokens=raw.get("prompt_tokens"),
        completion_tokens=raw.get("completion_tokens"),
        prompt_tokens_details=(
            SimpleNamespace(cached_tokens=details.get("cached_tokens"))
            if isinstance(details, dict)
            else None
        ),
    )


def _chat_message(message: dict[str, Any]) -> SimpleNamespace:
    """Convert a message or delta to the LiteLLM attribute layout (D131)."""
    fields: dict[str, Any] = {"content": message.get("content")}
    for name in ("reasoning_content", "reasoning"):
        if name in message:
            fields[name] = message[name]
    calls = message.get("tool_calls")
    if calls is not None:
        fields["tool_calls"] = (
            [_tool_call_object(call) for call in calls] if isinstance(calls, list) else calls
        )
    return SimpleNamespace(**fields)


def _chat_response(result: dict[str, Any]) -> Any:
    """Convert a complete chat response to the LiteLLM layout (D131)."""
    choices: list[SimpleNamespace] = []
    raw_choices = result.get("choices")
    if isinstance(raw_choices, list):
        for raw in raw_choices:
            if not isinstance(raw, dict):
                continue
            message = raw.get("message")
            choices.append(
                SimpleNamespace(message=_chat_message(message if isinstance(message, dict) else {}))
            )
    response = SimpleNamespace(choices=choices)
    usage = _usage_object(result.get("usage"))
    if usage is not None:
        response.usage = usage
    return response


def _stream_chunk(result: dict[str, Any]) -> Any:
    """Convert one chat stream event, including usage-only chunks (D131)."""
    choices: list[SimpleNamespace] = []
    raw_choices = result.get("choices")
    if isinstance(raw_choices, list):
        for raw in raw_choices:
            if not isinstance(raw, dict):
                continue
            delta = raw.get("delta")
            choices.append(
                SimpleNamespace(
                    delta=_chat_message(delta if isinstance(delta, dict) else {}),
                    finish_reason=raw.get("finish_reason"),
                )
            )
    chunk = SimpleNamespace(choices=choices)
    usage = _usage_object(result.get("usage"))
    if usage is not None:
        chunk.usage = usage
    return chunk
