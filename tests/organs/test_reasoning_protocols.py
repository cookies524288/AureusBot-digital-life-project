"""离线检查 LiteLLM 转换后的服务商请求体，不连接服务商。"""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from aureus.organs.api_keys import KeyResolver
from aureus.organs.interface import OrganCallError, OrganRequest, VisionImage
from aureus.organs.llm_adapter import (
    LITELLM_PREFIX_BY_PROTOCOL,
    LLMOrgan,
    _import_litellm,
    close_shared_clients,
)
from aureus.organs.model_config import VERIFIED_REASONING_OFF, ModelsConfig, ProviderProtocol


@pytest.fixture
def captured_requests(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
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
    return requests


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
    captured_requests: list[httpx.Request],
) -> None:
    library = _import_litellm()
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
        assert not captured_requests
        return
    (request,) = captured_requests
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


def _wire_reasoning(body: dict[str, Any]) -> dict[str, Any]:
    fields = {
        key: body[key] for key in ("reasoning_effort", "reasoning", "thinking") if key in body
    }
    config = body.get("generationConfig", {})
    if "thinkingConfig" in config:
        fields["thinkingConfig"] = config["thinkingConfig"]
    return fields


@pytest.mark.parametrize(
    ("protocol", "identifier", "part_kind"),
    [
        ("openai", "gpt-4o", "image_url"),
        ("openai_responses", "gpt-4o", "input_image"),
        ("anthropic", "claude-sonnet-4-20250514", "base64"),
        ("gemini", "gemini-2.5-pro", "inline_data"),
    ],
)
@pytest.mark.asyncio
async def test_wire_vision_fallback(
    protocol: ProviderProtocol,
    identifier: str,
    part_kind: str,
    tmp_path: Path,
    captured_requests: list[httpx.Request],
) -> None:
    config = ModelsConfig.model_validate(
        {
            "providers": [
                {
                    "name": "fixture",
                    "protocol": protocol,
                    "api_key_env": "AUREUS_KEY_FIXTURE",
                    "max_retry": 0,
                }
            ],
            "models": [
                {"name": name, "identifier": identifier, "provider": "fixture", "vision": enabled}
                for name, enabled in [("vision", True), ("text", False)]
            ],
            "organs": {"planner": {"models": ["vision", "text"]}},
        }
    )
    organ = LLMOrgan.from_config(
        "planner",
        config,
        KeyResolver(tmp_path / "absent", {"AUREUS_KEY_FIXTURE": "synthetic"}),
        token_counter=lambda _: 1,
    )
    try:
        with pytest.raises(OrganCallError):
            await organ.process(
                OrganRequest(
                    "planner",
                    "[图片]",
                    vision_images=(VisionImage(b"synthetic", "image/png", 5, "fixture"),),
                )
            )
    finally:
        await close_shared_clients()
    vision, text = [
        json.dumps(json.loads(request.content), ensure_ascii=False) for request in captured_requests
    ]
    if protocol == "gemini":
        vision = vision.replace('"inlineData"', '"inline_data"')
    assert part_kind in vision and "c3ludGhldGlj" in vision and "[图片 1/1 · fixture]" in vision
    assert "[图片]" in text and "c3ludGhldGlj" not in text and "[图片 1/1" not in text


def _expected_level(protocol: ProviderProtocol, level: str) -> dict[str, Any]:
    if protocol == "openai":
        return {"reasoning_effort": level}
    if protocol == "openai_responses":
        return {"reasoning": {"effort": level}}
    budget = {"medium": 2048, "high": 4096, "none": 0}[level]
    if protocol == "anthropic":
        return {
            "thinking": (
                {"type": "enabled", "budget_tokens": budget} if budget else {"type": "disabled"}
            )
        }
    return {"thinkingConfig": {"includeThoughts": bool(budget), "thinkingBudget": budget}}


@pytest.mark.parametrize("protocol", VERIFIED_REASONING_OFF)
@pytest.mark.parametrize(
    ("legacy", "model_level", "organ_level", "expected"),
    [
        (False, None, None, None),
        (True, "default", None, None),
        (True, None, None, "medium"),
        (True, "high", None, "high"),
        (True, "medium", "high", "high"),
        (True, "high", "default", None),
        (False, "none", None, "none"),
        (True, "high", "none", "none"),
    ],
)
@pytest.mark.asyncio
async def test_organ_serializes_reasoning_at_the_transport_boundary(
    protocol: ProviderProtocol,
    legacy: bool,
    model_level: str | None,
    organ_level: str | None,
    expected: str | None,
    tmp_path: Path,
    captured_requests: list[httpx.Request],
) -> None:
    hostname, identifiers = VERIFIED_REASONING_OFF[protocol]
    (identifier,) = identifiers
    await _invoke_organ(
        protocol,
        identifier,
        tmp_path,
        legacy=legacy,
        organ_level=organ_level,
        extra={"reasoning_effort": model_level} if model_level else {},
    )
    (request,) = captured_requests
    assert request.url.host == hostname
    assert _wire_reasoning(json.loads(request.content)) == (
        _expected_level(protocol, expected) if expected else {}
    )


@pytest.mark.parametrize(
    ("protocol", "identifier"),
    [
        ("openai", "gpt-4o"),
        ("openai_responses", "gpt-4o"),
        ("anthropic", "claude-sonnet-4-20250514"),
        ("gemini", "gemini-2.5-pro"),
    ],
)
@pytest.mark.parametrize("send_temperature", [False, True])
@pytest.mark.asyncio
async def test_temperature_control_reaches_the_wire(
    protocol: ProviderProtocol,
    identifier: str,
    send_temperature: bool,
    tmp_path: Path,
    captured_requests: list[httpx.Request],
) -> None:
    extra: dict[str, Any] = {"extra_body": {"temperature": 0.8}}
    if protocol == "gemini":
        extra["generationConfig"] = {"temperature": 0.7}
        extra["extra_body"]["generationConfig"] = {"temperature": 0.9, "topK": 2}
    await _invoke_organ(
        protocol,
        identifier,
        tmp_path,
        extra=extra,
        temperature=0,
        send_temperature=send_temperature,
    )
    (request,) = captured_requests
    body = json.loads(request.content)
    generation = body.get("generationConfig", {}) if protocol == "gemini" else body
    if protocol == "gemini":
        assert generation["topK"] == 2
    if send_temperature:
        assert generation["temperature"] == 0
    else:
        assert "temperature" not in generation
        assert "temperature" not in body


async def _invoke_organ(
    protocol: ProviderProtocol,
    identifier: str,
    tmp_path: Path,
    *,
    legacy: bool = False,
    organ_level: str | None = None,
    extra: dict[str, Any],
    temperature: float | None = None,
    send_temperature: bool = True,
    base_url: str | None = None,
    failure: str = "请求被拒绝",
) -> None:
    config = ModelsConfig.model_validate(
        {
            "providers": [
                {
                    "name": "fixture",
                    "protocol": protocol,
                    "base_url": base_url,
                    "api_key_env": "AUREUS_KEY_TEST",
                    "max_retry": 0,
                }
            ],
            "models": [
                {
                    "name": "fixture",
                    "identifier": identifier,
                    "provider": "fixture",
                    "thinking": legacy,
                    "temperature": temperature,
                    "send_temperature": send_temperature,
                    "reasoning_levels": ["high", "none"],
                    "extra_params": extra,
                }
            ],
            "organs": {"replyer": {"models": ["fixture"], "reasoning_effort": organ_level}},
        }
    )
    resolver = KeyResolver(tmp_path / ".env", {"AUREUS_KEY_TEST": "synthetic"})
    organ = LLMOrgan.from_config("replyer", config, resolver, token_counter=lambda _: 1)
    try:
        with pytest.raises(OrganCallError, match=failure):
            await organ.process(OrganRequest(organ_id="replyer", prompt="fixture", stream=False))
    finally:
        await close_shared_clients()


@pytest.mark.parametrize(
    ("protocol", "endpoint"), [("openai", "/chat/completions"), ("openai_responses", "/responses")]
)
@pytest.mark.parametrize(
    ("base_url", "override", "expected"),
    [
        (None, None, "aureus:replyer"),
        ("https://api.openai.com/v1", "explicit", "explicit"),
        ("https://fixture.invalid/v1", None, None),
    ],
)
@pytest.mark.asyncio
async def test_wire_openai_prompt_cache_key(
    protocol: ProviderProtocol,
    endpoint: str,
    base_url: str | None,
    override: str | None,
    expected: str | None,
    tmp_path: Path,
    captured_requests: list[httpx.Request],
) -> None:
    await _invoke_organ(
        protocol,
        "gpt-4o",
        tmp_path,
        extra={"prompt_cache_key": override} if override else {},
        base_url=base_url,
    )
    (request,) = captured_requests
    assert request.url.path == "/v1" + endpoint
    body = json.loads(request.content)
    if expected is None:
        assert "prompt_cache_key" not in body
    else:
        assert body["prompt_cache_key"] == expected


@pytest.mark.parametrize(
    ("protocol", "identifier", "base_url"),
    [
        ("openai", "o3", None),
        ("openai_responses", "o3", None),
        ("anthropic", "claude-opus-4-7", None),
        ("gemini", "gemini-2.5-pro", None),
        ("openai", "gpt-5.1", "http://127.0.0.1:12345/v1"),
    ],
)
@pytest.mark.asyncio
async def test_unverified_off_is_rejected_before_sending(
    protocol: ProviderProtocol,
    identifier: str,
    base_url: str | None,
    tmp_path: Path,
    captured_requests: list[httpx.Request],
) -> None:
    await _invoke_organ(
        protocol,
        identifier,
        tmp_path,
        extra={"reasoning_effort": "none"},
        base_url=base_url,
        failure="未验证支持关闭思考",
    )
    assert not captured_requests


@pytest.mark.parametrize(
    ("protocol", "raw", "expected"),
    [
        ("openai", {"extra_body": {"reasoning_effort": "high"}}, {"reasoning_effort": "high"}),
        ("openai_responses", {"reasoning": {"effort": "high"}}, {"reasoning": {"effort": "high"}}),
        (
            "anthropic",
            {"thinking": {"type": "enabled", "budget_tokens": 3072}},
            {"thinking": {"type": "enabled", "budget_tokens": 3072}},
        ),
        (
            "gemini",
            {"thinking": {"type": "enabled", "budget_tokens": 1234}},
            {"thinkingConfig": {"includeThoughts": True, "thinkingBudget": 1234}},
        ),
    ],
)
@pytest.mark.asyncio
async def test_legacy_true_does_not_replace_native_reasoning_on_the_wire(
    protocol: ProviderProtocol,
    raw: dict[str, Any],
    expected: dict[str, Any],
    tmp_path: Path,
    captured_requests: list[httpx.Request],
) -> None:
    _, identifiers = VERIFIED_REASONING_OFF[protocol]
    (identifier,) = identifiers
    await _invoke_organ(protocol, identifier, tmp_path, legacy=True, extra=raw)
    (request,) = captured_requests
    assert _wire_reasoning(json.loads(request.content)) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ({}, {"reasoning_effort": "medium"}),
        ({"thinking": {"type": "enabled"}}, {"thinking": {"type": "enabled"}}),
    ],
)
@pytest.mark.asyncio
async def test_local_transport_preserves_explicit_native_parameters(
    raw: dict[str, Any],
    expected: dict[str, Any],
    tmp_path: Path,
    captured_requests: list[httpx.Request],
) -> None:
    await _invoke_organ(
        "openai",
        "fixture-local",
        tmp_path,
        legacy=True,
        extra=raw,
        base_url="http://127.0.0.1:12345/v1",
    )
    (request,) = captured_requests
    assert request.url.path == "/v1/chat/completions"
    assert _wire_reasoning(json.loads(request.content)) == expected
