"""离线检查 LiteLLM 转换后的服务商请求体，不连接服务商。"""

import json
from typing import Any

import httpx
import pytest

from aureus.organs.llm_adapter import LITELLM_PREFIX_BY_PROTOCOL, _import_litellm
from aureus.organs.model_config import ProviderProtocol


@pytest.mark.parametrize(
    ("protocol", "identifier", "endpoint"),
    [
        ("openai", "o3", "/chat/completions"),
        ("openai_responses", "o3", "/responses"),
        ("anthropic", "claude-sonnet-4-20250514", "/v1/messages"),
        ("gemini", "gemini-2.5-pro", "/models/gemini-2.5-pro:generateContent"),
    ],
)
@pytest.mark.parametrize("bare_thinking", [False, True])
@pytest.mark.parametrize("effort", [None, "high"])
@pytest.mark.asyncio
async def test_provider_request_mapping(
    protocol: ProviderProtocol,
    identifier: str,
    endpoint: str,
    bare_thinking: bool,
    effort: str | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    library = _import_litellm()
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            400, json={"error": {"message": "synthetic rejection"}}, request=request
        )

    transport = httpx.MockTransport(respond)

    async def send(
        client: httpx.AsyncClient, request: httpx.Request, **kwargs: Any
    ) -> httpx.Response:
        return await transport.handle_async_request(request)

    def reject_sync(*args: Any, **kwargs: Any) -> None:
        pytest.fail("不应有同步网络请求")

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    monkeypatch.setattr(httpx.Client, "send", reject_sync)
    options: dict[str, Any] = {}
    if bare_thinking:
        options["thinking"] = {"type": "enabled"}
    if effort:
        options["reasoning_effort"] = effort
    rejected = protocol.startswith("openai") and bare_thinking
    with pytest.raises(library.UnsupportedParamsError if rejected else library.BadRequestError):
        await library.acompletion(
            model=LITELLM_PREFIX_BY_PROTOCOL[protocol] + identifier,
            api_base="https://fixture.invalid",
            api_key="synthetic",
            messages=[{"role": "user", "content": "fixture"}],
            num_retries=0,
            **options,
        )
    if rejected:
        assert not requests
        return
    (request,) = requests
    assert request.url.path == endpoint
    body = json.loads(request.content)
    sent = {
        key: body[key]
        for key in ("reasoning_effort", "reasoning", "thinking", "generationConfig")
        if key in body
    }
    if not (effort or bare_thinking):
        assert sent == {}
    elif protocol == "openai":
        assert sent == {"reasoning_effort": effort}
    elif protocol == "openai_responses":
        assert sent == {"reasoning": {"effort": effort}}
    elif protocol == "anthropic":
        thinking = {"type": "enabled", **({} if bare_thinking else {"budget_tokens": 4096})}
        assert sent == {"thinking": thinking}
    else:
        config = {"includeThoughts": True, **({} if bare_thinking else {"thinkingBudget": 4096})}
        assert sent == {"generationConfig": {"thinkingConfig": config}}
