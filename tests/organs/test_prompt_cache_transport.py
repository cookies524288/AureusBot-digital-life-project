"""Tests for provider prompt-cache markers, usage extraction, and prefix tags (D434)."""

from __future__ import annotations

import asyncio
import base64
import json
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from loguru import logger

from aureus.common.clock import Clock
from aureus.common.prompt_text import PromptTemplate
from aureus.organs.api_keys import KeyResolver
from aureus.organs.http_transport import _chat_kwargs, _is_official_openai_endpoint
from aureus.organs.interface import (
    CallPurpose,
    OrganRequest,
    ToolCall,
    ToolDefinition,
    ToolExchange,
    ToolResult,
    VisionImage,
)
from aureus.organs.llm_organ import LLMOrgan, assemble_messages
from aureus.organs.llm_tools import encode_tool_history
from aureus.organs.llm_usage import extract_usage
from aureus.organs.model_config import ModelsConfig, ProviderProtocol
from aureus.organs.prompts import PromptStore
from tests.organs.test_llm_adapter import make_image_bytes


def _make_config(
    protocol: ProviderProtocol,
    identifier: str,
    *,
    base_url: str | None = None,
    extra_params: dict[str, Any] | None = None,
) -> ModelsConfig:
    provider: dict[str, Any] = {
        "name": "test-provider",
        "protocol": protocol,
        "api_key_env": "AUREUS_KEY_TEST",
        "max_retry": 0,
    }
    if base_url is not None:
        provider["base_url"] = base_url
    model: dict[str, Any] = {
        "name": "test-model",
        "provider": "test-provider",
        "identifier": identifier,
        "kind": "llm",
    }
    if extra_params is not None:
        model["extra_params"] = extra_params
    return ModelsConfig.model_validate(
        {
            "providers": [provider],
            "models": [model],
            "organs": {"planner": {"models": ["test-model"]}},
        }
    )


def _keys() -> KeyResolver:
    return KeyResolver(Path("nonexistent.env"), environ={"AUREUS_KEY_TEST": "synthetic-key"})


def _json_response(body: dict[str, Any], request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=body, request=request)


class PlannerTransport:
    """Independent, offline comparison against the actual OpenAI-compatible payload."""

    def __init__(self, path: Path, clock: Clock, outcome: str = "completed") -> None:
        self.received: list[dict[str, Any]] = []
        self.outcome = outcome
        self.persona = PromptTemplate("fixture_persona", "合成身份", "默认身份")
        self.store = PromptStore(path / "fixture.toml", [self.persona])
        self.store.write(self.persona.key, "发出时的身份与人格")
        config = _make_config("openai", "text", base_url="http://127.0.0.1:8001/v1")
        text = config.routes_for("planner")[0]
        vision = replace(
            text,
            model=text.model.model_copy(
                update={"name": "image", "identifier": "image", "vision": True}
            ),
        )
        self.organ = LLMOrgan(
            "planner",
            (vision, text) if outcome == "fallback" else (vision,),
            _keys(),
            clock=clock,
            transport=httpx.MockTransport(self._respond),
            token_counter=lambda _: 1,
            prompts=self.store,
        )

    def _respond(self, request: httpx.Request) -> httpx.Response:
        self.received.append(json.loads(request.content))
        self.store.write(self.persona.key, "返回前已变更")
        if self.outcome == "cancelled":
            raise asyncio.CancelledError
        if self.outcome == "failed" or (self.outcome == "fallback" and len(self.received) == 1):
            return httpx.Response(503, json={"error": "synthetic failure"})
        return httpx.Response(
            200, json={"choices": [{"message": {"role": "assistant", "content": "ok"}}]}
        )

    def request(self, task: str) -> OrganRequest:
        return OrganRequest(
            "planner",
            "【短期记忆】\n合成私聊 <script>示例</script>\n" + "长" * 5000 + "\n原文末尾",
            context={"task": task},
            system_context=self.persona.fill(),
            system_suffix="合成发言人",
            preceding_messages=(("user", "前文"), ("assistant", "已回复")),
            vision_images=(
                VisionImage(make_image_bytes("PNG"), "image/png", 1, "合成图甲"),
                VisionImage(make_image_bytes("JPEG"), "image/jpeg", 2, "合成图乙"),
            ),
            tools=(
                ToolDefinition(
                    "read",
                    "读取原件",
                    {"type": "object", "properties": {"id": {"type": "integer"}}},
                ),
            ),
            tool_history=(
                ToolExchange(
                    (ToolCall("read", "read-01", {"id": 21}),),
                    (ToolResult("read-01", "【片段】\n合成结果"),),
                ),
            ),
        )

    def expected(self) -> tuple[str, list[tuple[str, str, bytes]]]:
        payload = self.received[-1]
        system, first, reply, user, assistant, result = payload["messages"]
        assert system == {"role": "system", "content": "发出时的身份与人格\n\n合成发言人"}
        assert first == {"role": "user", "content": "前文"}
        assert reply == {"role": "assistant", "content": "已回复"}
        assert [user["role"], assistant["role"], result["role"]] == ["user", "assistant", "tool"]
        assert assistant["tool_calls"][0]["id"] == result["tool_call_id"] == "read-01"
        content = user["content"]
        images = []
        if self.outcome == "fallback":
            assert [body["model"] for body in self.received] == ["image", "text"]
            assert self.received[0]["messages"][3]["content"][2]["type"] == "image_url"
            assert isinstance(content, str)
        else:
            assert len(self.received) == 1 and len(content) == 5
            for index in (1, 3):
                image = content[index + 1]["image_url"]["url"]
                mime, data = image.removeprefix("data:").split(";base64,")
                images.append((content[index]["text"], mime, base64.b64decode(data)))
            content = "\n".join([content[0]["text"], images[0][0], images[1][0]])
        text = (
            f"【system】\n{system['content']}\n\n【user】\n前文\n\n【assistant】\n已回复\n\n"
            f"【user】\n{content}\n\n【assistant】\n"
            f"{json.dumps(assistant['tool_calls'], ensure_ascii=False)}"
            f"\n\n【tool · read-01】\n{result['content']}\n\n【tools】\n"
            f"{json.dumps(payload['tools'], ensure_ascii=False)}"
        )
        return text, images


@pytest.mark.asyncio
async def test_anthropic_wire_request_marks_static_system_tools_and_tool_history(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[dict[str, Any]] = []

    async def fake_send(
        self: httpx.AsyncClient, request: httpx.Request, *args: Any, **kwargs: Any
    ) -> httpx.Response:
        captured.append(json.loads(request.content))
        return _json_response(
            {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "claude-sonnet-4-20250514",
                "content": [{"type": "text", "text": "ok"}],
                "stop_reason": "end_turn",
                "usage": {
                    "input_tokens": 100,
                    "output_tokens": 10,
                    "cache_read_input_tokens": 60,
                },
            },
            request,
        )

    monkeypatch.setattr(httpx.AsyncClient, "send", fake_send)
    config = _make_config(
        "anthropic",
        "claude-sonnet-4-20250514",
        base_url="https://fixture.invalid",
    )
    organ = LLMOrgan("planner", config.routes_for("planner"), _keys())
    tools = (
        ToolDefinition("first", "first tool", {"type": "object", "properties": {}}),
        ToolDefinition("second", "second tool", {"type": "object", "properties": {}}),
    )

    # Round 1: no tool history yet.
    await organ.process(
        OrganRequest(
            "planner",
            "hello",
            system_context="static persona and rules",
            system_suffix="speaker is qq:12345",
            tools=tools,
        )
    )
    # Round 2: multi-round tool loop with tool history.
    await organ.process(
        OrganRequest(
            "planner",
            "hello",
            system_context="static persona and rules",
            system_suffix="speaker is qq:12345",
            tools=tools,
            tool_history=(
                ToolExchange(
                    calls=(ToolCall("first", "call_1", {"b": 2, "a": 1}),),
                    results=(ToolResult("call_1", "tool output"),),
                ),
            ),
        )
    )

    await organ.process(OrganRequest("planner", "hello", system_suffix="speaker only"))
    round1, round2, suffix_only = captured
    assert suffix_only["system"] == [{"type": "text", "text": "speaker only"}]

    assert round1["system"] == [
        {
            "type": "text",
            "text": "static persona and rules",
            "cache_control": {"type": "ephemeral"},
        },
        {"type": "text", "text": "speaker is qq:12345"},
    ]
    assert "cache_control" not in round1["tools"][0]
    assert round1["tools"][1]["cache_control"] == {"type": "ephemeral"}
    assert "cache_control" not in round1["messages"][-1]
    assert "cache_control" not in round1["messages"][-1]["content"][0]

    # Round 2 attaches a breakpoint to the trailing tool_result block.
    trailing_user = round2["messages"][-1]
    assert trailing_user["role"] == "user"
    assert trailing_user["content"][-1]["type"] == "tool_result"
    assert trailing_user["content"][-1]["cache_control"] == {"type": "ephemeral"}


@pytest.mark.parametrize(
    ("protocol", "base_url", "expected"),
    [
        ("openai", None, True),
        ("openai", "https://api.openai.com/v1", True),
        ("openai_responses", None, True),
        ("openai_responses", "https://api.openai.com/v1", True),
        ("openai", "https://proxy.invalid/v1", False),
        ("openai", "http://127.0.0.1:8080/v1", False),
        ("openai", "http://api.openai.com/v1", False),
        ("anthropic", None, False),
        ("gemini", None, False),
    ],
)
def test_official_openai_endpoint_detection(
    protocol: ProviderProtocol, base_url: str | None, expected: bool
) -> None:
    assert _is_official_openai_endpoint(protocol, base_url) is expected


def test_chat_kwargs_sets_prompt_cache_key_only_on_official_openai_and_respects_override() -> None:
    official = _make_config("openai", "gpt-4o", base_url="https://api.openai.com/v1")
    route = official.routes_for("planner")[0]
    kwargs = _chat_kwargs(
        route,
        {},
        [{"role": "user", "content": "hi"}],
        prompt_cache_key="aureus:planner",
    )
    assert kwargs["prompt_cache_key"] == "aureus:planner"

    custom = _make_config(
        "openai",
        "gpt-4o",
        base_url="https://api.openai.com/v1",
        extra_params={"prompt_cache_key": "custom:key"},
    )
    custom_kwargs = _chat_kwargs(
        custom.routes_for("planner")[0],
        {},
        [{"role": "user", "content": "hi"}],
        prompt_cache_key="aureus:planner",
    )
    assert custom_kwargs["prompt_cache_key"] == "custom:key"

    proxy = _make_config("openai", "gpt-4o", base_url="https://proxy.invalid/v1")
    proxy_kwargs = _chat_kwargs(
        proxy.routes_for("planner")[0],
        {},
        [{"role": "user", "content": "hi"}],
        prompt_cache_key="aureus:planner",
    )
    assert "prompt_cache_key" not in proxy_kwargs

    loopback = _make_config("openai", "gpt-4o", base_url="http://127.0.0.1:8080/v1")
    loopback_kwargs = _chat_kwargs(
        loopback.routes_for("planner")[0],
        {},
        [{"role": "user", "content": "hi"}],
        prompt_cache_key="aureus:planner",
    )
    assert "prompt_cache_key" not in loopback_kwargs


def test_extract_usage_reads_anthropic_cache_read_input_tokens_fallback() -> None:
    response = SimpleNamespace(
        usage=SimpleNamespace(
            prompt_tokens=200,
            completion_tokens=20,
            prompt_tokens_details=None,
            cache_read_input_tokens=150,
        )
    )
    usage = extract_usage(response)
    assert usage.known is True
    assert usage.cache_reported is True
    assert usage.cached_tokens == 150

    capped = SimpleNamespace(
        usage=SimpleNamespace(
            prompt_tokens=100,
            completion_tokens=10,
            prompt_tokens_details=None,
            cache_read_input_tokens=500,
        )
    )
    assert extract_usage(capped).cached_tokens == 100


def test_encode_tool_history_is_deterministic() -> None:
    first = encode_tool_history(
        (
            ToolExchange(
                calls=(ToolCall("search", "c1", {"z": "中文", "a": 1}),),
                results=(ToolResult("c1", "ok"),),
            ),
        )
    )
    second = encode_tool_history(
        (
            ToolExchange(
                calls=(ToolCall("search", "c1", {"a": 1, "z": "中文"}),),
                results=(ToolResult("c1", "ok"),),
            ),
        )
    )
    assert first == second
    assert first[0]["tool_calls"][0]["function"]["arguments"] == '{"a": 1, "z": "中文"}'


def test_assemble_messages_joins_system_context_and_suffix() -> None:
    request = OrganRequest(
        "planner",
        "hi",
        {},
        "static block",
        CallPurpose.USER_REPLY,
        system_suffix="dynamic contact",
    )
    assert request.purpose is CallPurpose.USER_REPLY
    messages = assemble_messages(request)
    assert messages[0] == {"role": "system", "content": "static block\n\ndynamic contact"}


@pytest.mark.asyncio
@pytest.mark.parametrize("static", ["shared static prefix", ""])
async def test_prompt_measurement_tags_stay_stable_across_system_suffix_changes(
    static: str,
) -> None:
    config = _make_config("openai", "gpt-4o")
    route = config.routes_for("planner")[0]

    async def fake_completion(**kwargs: Any) -> Any:
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))],
            usage=SimpleNamespace(
                prompt_tokens=100,
                completion_tokens=10,
                prompt_tokens_details=SimpleNamespace(cached_tokens=80),
            ),
        )

    organ = LLMOrgan("planner", (route,), _keys(), fake_completion)
    tools = (ToolDefinition("stop", "stop turn", {"type": "object", "properties": {}}),)
    rows: list[str] = []
    sink = logger.add(
        lambda message: rows.append(message.record["message"]),
        level="DEBUG",
        filter=lambda record: record["message"].startswith("model_prompt_measurement "),
    )
    try:
        for suffix in ("speaker qq:111", "speaker qq:222"):
            await organ.process(
                OrganRequest(
                    "planner",
                    "hello",
                    system_context=static,
                    system_suffix=suffix,
                    tools=tools,
                )
            )
    finally:
        logger.remove(sink)

    assert len(rows) == 2
    fields = [dict(item.split("=", 1) for item in row.split()[1:]) for row in rows]
    assert fields[0]["prefix_tag"] == fields[1]["prefix_tag"]
    assert fields[0]["tools_tag"] == fields[1]["tools_tag"]
    assert fields[0]["tools_tag"] != "-"
    assert fields[0]["prefix_bytes"] == str(len(static.encode()))
    assert fields[0]["cached_tokens"] == fields[1]["cached_tokens"] == "80"


@pytest.mark.asyncio
async def test_anthropic_stream_does_not_mutate_caller_tools_or_messages() -> None:
    config = _make_config(
        "anthropic", "claude-sonnet-4-20250514", base_url="https://fixture.invalid"
    )
    route = config.routes_for("planner")[0]
    seen: list[dict[str, Any]] = []

    async def fake_completion(**kwargs: Any) -> AsyncIterator[Any]:
        seen.append(kwargs)

        async def _stream() -> AsyncIterator[Any]:
            yield SimpleNamespace(
                choices=[
                    SimpleNamespace(delta=SimpleNamespace(content="ok"), finish_reason="stop")
                ],
                usage=None,
            )

        return _stream()

    organ = LLMOrgan("planner", (route,), _keys(), fake_completion)
    request = OrganRequest(
        "planner",
        "hi",
        system_context="static",
        system_suffix="suffix",
        tools=(ToolDefinition("stop", "stop", {"type": "object", "properties": {}}),),
        stream=True,
    )
    await organ.process(request)
    assert len(seen) == 1
    assert seen[0]["tools"][0]["cache_control"] == {"type": "ephemeral"}
    assert "cache_control" not in request.tools[0].parameters
