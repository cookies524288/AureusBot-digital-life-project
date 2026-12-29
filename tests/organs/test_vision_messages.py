"""Capture actual route-specific requests with a synthetic provider.

Retained-image sequence adapted from MaiBot 1.4.8 (GPL-3.0),
pytests/maisaka/test_deferred_images.py. Aureus checks encoding at dispatch
after per-attempt fitting under the existing gateway and image budget.
"""

import asyncio
import base64
import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from typing import Any

import httpx
import pytest
from PIL import Image

from aureus.common import SafetyConfig
from aureus.organs import (
    KeyResolver,
    LLMOrgan,
    MediaUpdate,
    OrganCallCancelled,
    OrganRequest,
    PromptStore,
    PromptTemplate,
    ToolCall,
    ToolDefinition,
    ToolExchange,
    ToolResult,
    VisionImage,
)
from aureus.organs.model_breaker import ModelCircuitBreaker
from aureus.organs.model_config import CircuitBreakerConfig, ModelConfig, ModelRoute, ProviderConfig
from aureus.safety import EVENT_CALL_FAILED, BudgetExceededError
from tests.safety.test_gateway import Harness, make_attempt, ok
from tests.safety.test_gateway import harness as harness


def route(name: str, vision: bool) -> ModelRoute:
    provider = ProviderConfig(
        name="local", protocol="openai", base_url="http://127.0.0.1:12345/v1", max_retry=0
    )
    model = ModelConfig(name=name, identifier=name, provider="local", vision=vision)
    return ModelRoute(model, provider, None, None, None)


@pytest.mark.asyncio
@pytest.mark.parametrize("organ_id", ["planner", "replyer", "judge", "vlm"])
@pytest.mark.parametrize("routing", ["vision", "fallback", "text-first"])
async def test_actual_route_images(tmp_path: Path, organ_id: str, routing: str) -> None:
    bodies: list[dict[str, Any]] = []
    fallback = routing == "fallback"

    def respond(req: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(req.content))
        if fallback and len(bodies) == 1:
            return httpx.Response(400, json={"error": {"message": "无效测试模型"}})
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"role": "assistant", "content": "OK"}}],
                "usage": {"prompt_tokens": 4, "completion_tokens": 1},
            },
        )

    async def forbidden_completion(**kwargs: Any) -> Any:
        raise AssertionError("只允许假 HTTP 传输")

    routes = [route("vision", True), route("backup", organ_id == "vlm")]
    if routing == "text-first":
        routes.reverse()
    organ = LLMOrgan(
        organ_id,
        routes,
        KeyResolver(tmp_path / "absent", {}),
        forbidden_completion,
        transport=httpx.MockTransport(respond),
    )
    images = tuple(VisionImage(bytes([idx]), "image/png", idx, f"来源 {idx}") for idx in range(3))
    request = OrganRequest(
        organ_id,
        "有说明或[图片]",
        preceding_messages=(("user", "之前"), ("assistant", "收到")),
        vision_images=images,
    )
    if organ_id == "vlm":
        request = replace(request, media_bytes=b"single", media_type="image/png")
    result = await organ.process(request)
    assert len(bodies) == (2 if fallback else 1)
    for number, body in enumerate(bodies):
        assert body["model"] == routes[number].model.identifier
        messages = body["messages"]
        assert all(isinstance(item["content"], str) for item in messages[:-1])
        assert messages[-1]["role"] == "user"
        content = messages[-1]["content"]
        if organ_id == "vlm":
            assert len(content) == 2 and content[1]["image_url"]["url"].endswith("c2luZ2xl")
        elif organ_id == "judge" or not routes[number].model.vision:
            assert content == "有说明或[图片]"
        else:
            assert content[0] == {"type": "text", "text": "有说明或[图片]"}
            assert len(content) == 7
            for idx, image in enumerate(images):
                assert content[2 * idx + 1]["text"] == f"[图片 {idx + 1}/3 · {image.source_label}]"
                assert content[2 * idx + 2] == {
                    "type": "image_url",
                    "image_url": {
                        "url": "data:image/png;base64,"
                        + base64.b64encode(image.data).decode("ascii")
                    },
                }
    assert result.metadata["vision_images_sent"] == (
        3 if organ_id in ("planner", "replyer") and routing == "vision" else 0
    )


async def _forbid_remote(**kwargs: Any) -> Any:
    raise AssertionError("only mock HTTP transport is permitted")


def _result(content: str = "OK") -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"role": "assistant", "content": content}}],
            "usage": {"prompt_tokens": 4, "completion_tokens": 1},
        },
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["planner", "replyer"])
@pytest.mark.parametrize(
    "mode", ["text-visual", "visual-text", "retry", "circuit", "tools", "off", "empty-fit"]
)
async def test_fitted_media_by_attempt(
    tmp_path: Path, harness: Harness, role: str, mode: str
) -> None:
    first = route("first", mode in {"visual-text", "empty-fit"})
    second = route("second", mode in {"text-visual", "circuit", "tools"})
    if mode == "retry":
        first = replace(first, provider=first.provider.model_copy(update={"max_retry": 1}))
    breaker = ModelCircuitBreaker(CircuitBreakerConfig(failure_threshold=1), harness.clock)
    if mode == "circuit":
        with breaker.attempt(role, first) as permit:
            permit.succeeded = False
    expected = {
        "empty-fit": [first],
        "retry": [first, first],
        "circuit": [second],
    }.get(mode, [first, second])
    bodies: list[dict[str, Any]] = []
    fits: list[bool] = []
    dispatched: list[tuple[int, int]] = []
    observations: list[tuple[list[dict[str, Any]], tuple[VisionImage, ...]]] = []
    timing: list[tuple[str, bool, int]] = []
    trace_open = False
    delays: list[float] = []
    template = PromptTemplate("scene", "图片", "原始 $label")
    prompts = PromptStore(tmp_path / "prompts.toml", [template])
    prompts.write("scene", "已绑定 $label")
    images = (VisionImage(b"kept", "image/png", 1, "本轮"),)

    @contextmanager
    def observe_attempt(model: str, visual: bool) -> Iterator[Callable[[int], None]]:
        nonlocal trace_open
        assert not trace_open
        trace_open = True
        try:
            yield lambda count: timing.append((model, visual, count))
        finally:
            trace_open = False

    async def backoff(delay: float) -> None:
        assert not trace_open
        delays.append(delay)

    def respond(req: httpx.Request) -> httpx.Response:
        assert trace_open == (mode != "off")
        bodies.append(json.loads(req.content))
        if len(bodies) == 1 and len(expected) == 2:
            return httpx.Response(
                503 if mode == "retry" else 400, json={"error": {"message": "fixture"}}
            )
        return _result()

    async def prepare(*, visual: bool) -> MediaUpdate:
        assert trace_open == (mode != "off")
        fits.append(visual)
        attempt = len(fits)
        if attempt == 1:
            # A template edit during a suspension must not change this call's snapshot.
            prompts.write("scene", "新模板 $label")
        return MediaUpdate(
            template.fill(label=f"第{attempt}次" + ("看图" if visual else "图注")),
            preceding_messages=None if visual else (("user", f"重拟合{attempt}"),),
            system_suffix=None if visual else f"文字后缀{attempt}",
            vision_images=() if mode == "empty-fit" else None,
            on_dispatch=lambda sent: dispatched.append((attempt, sent)),
        )

    organ = LLMOrgan(
        role,
        [first, second],
        KeyResolver(tmp_path / "absent", {}),
        _forbid_remote,
        token_counter=lambda _: 7,
        sleep=backoff,
        clock=harness.clock,
        prompts=prompts,
        circuit_breaker=breaker,
        transport=httpx.MockTransport(respond),
    )
    harness.bus.register(organ)
    request = OrganRequest(
        role,
        "原始未拟合",
        context={"task": "plan" if role == "planner" else "reply"},
        prepare_media=prepare,
        observe_dispatch=lambda messages, _, sent: observations.append((messages, sent)),
        observe_media_attempt=None if mode == "off" else observe_attempt,
        vision_images=images,
        preceding_messages=(("user", "原始历史"),),
        system_context="固定前缀",
        system_suffix="原始后缀",
    )
    if mode == "tools":
        request.tools = (ToolDefinition("read", "展开", {"type": "object"}),)
        request.tool_history = (
            ToolExchange((ToolCall("read", "call-1", {}),), (ToolResult("call-1", "已展开"),)),
        )
    response = await harness.build().call(request)
    assert not trace_open
    assert len(delays) == int(mode == "retry")
    assert [body["model"] for body in bodies] == [item.model.identifier for item in expected]
    assert [attempt.model for attempt in response.attempts] == [
        item.model.name for item in expected
    ]
    assert [item.model for item in reversed(harness.ledger.latest_entries(5))] == [
        item.model.name for item in expected
    ]
    assert [item.succeeded for item in response.attempts] == [False] * (len(expected) - 1) + [True]
    assert fits == [item.model.vision for item in expected]
    counts = [int(visual and mode != "empty-fit") for visual in fits]
    assert dispatched == list(enumerate(counts, 1))
    assert timing == (
        []
        if mode == "off"
        else [
            (item.model.name, item.model.vision, count)
            for item, count in zip(expected, counts, strict=True)
        ]
    )
    assert response.metadata["vision_images_sent"] == counts[-1]
    assert request.prompt == "原始未拟合" and request.vision_images is images
    for number, (body, observed, visual, sent) in enumerate(
        zip(bodies, observations, fits, counts, strict=True), 1
    ):
        messages, submitted = observed
        assert messages == body["messages"] and submitted == images[:sent]
        assert messages[0]["content"] == "固定前缀\n\n" + (
            "原始后缀" if visual else f"文字后缀{number}"
        )
        assert messages[1]["content"] == ("原始历史" if visual else f"重拟合{number}")
        content = messages[2]["content"]
        text = content[0]["text"] if sent else content
        assert text == f"已绑定 第{number}次" + ("看图" if visual else "图注")
        if mode == "tools":
            assert body["tools"][0]["function"]["name"] == "read"
            assert messages[-1] == {"role": "tool", "tool_call_id": "call-1", "content": "已展开"}


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", [0, 1, 2, 6, 10])
@pytest.mark.parametrize("visual", [True, False])
@pytest.mark.parametrize("fmt", ["PNG", "BMP"])
async def test_identical_items_and_only_retained_images_encoded(
    tmp_path: Path,
    harness: Harness,
    monkeypatch: pytest.MonkeyPatch,
    limit: int,
    visual: bool,
    fmt: str,
) -> None:
    output = BytesIO()
    Image.new("RGB", (8, 8), "red").save(output, format=fmt)
    raw = output.getvalue()
    images = tuple(
        VisionImage(raw, f"image/{fmt.lower()}", row, f"第{row}条-第{position}图")
        for row in range(3)
        for position in range(2)
    )
    kept = images[-limit:] if limit else ()
    encoded: list[bytes] = []
    expected = base64.b64encode(raw).decode("ascii")
    encode = base64.b64encode
    bodies: list[list[dict[str, Any]]] = []

    def count(data: bytes) -> bytes:
        encoded.append(data)
        return encode(data)

    def respond(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content)["messages"])
        return _result()

    async def prepare(*, visual: bool) -> MediaUpdate:
        assert not encoded
        return MediaUpdate("前[图片][图片]后", vision_images=kept)

    monkeypatch.setattr("aureus.organs.llm_organ.base64.b64encode", count)
    harness.bus.register(
        LLMOrgan(
            "planner",
            [route("model", visual)],
            KeyResolver(tmp_path / "absent", {}),
            _forbid_remote,
            clock=harness.clock,
            transport=httpx.MockTransport(respond),
        )
    )
    request = OrganRequest(
        "planner",
        "前[图片][图片]后",
        context={"task": "plan"},
        vision_images=images,
        prepare_media=prepare,
    )
    gateway = harness.build()
    await gateway.call(request)
    assert encoded == [raw] * (min(limit, 6) if visual else 0)
    assert all(item.data == raw for item in images)
    assert request.vision_images is images
    await gateway.call(replace(request, prepare_media=None, vision_images=kept))
    assert bodies[0] == bodies[1]
    if visual and kept:
        parts = bodies[0][-1]["content"]
        for index, item in enumerate(kept):
            assert parts[2 * index + 1]["text"] == item.label(index + 1, len(kept))
            assert parts[2 * index + 2]["image_url"]["url"] == f"data:{item.mime};base64,{expected}"
    else:
        assert bodies[0][-1]["content"] == "前[图片][图片]后"


@pytest.mark.asyncio
@pytest.mark.parametrize("after_sent", [False, True])
@pytest.mark.parametrize("cancel", [False, True])
async def test_invalidated_preparation_only_settles_the_requests_already_sent(
    tmp_path: Path, harness: Harness, after_sent: bool, cancel: bool
) -> None:
    class ChangedSourceError(Exception):
        pass

    error = ChangedSourceError("来源变更")
    dispatched: list[int] = []
    observed: list[str] = []
    sent: list[str] = []
    blocked = asyncio.Event()
    fits = 0
    model = route("model", False)
    breaker = ModelCircuitBreaker(CircuitBreakerConfig(failure_threshold=1), harness.clock)
    model = replace(model, provider=model.provider.model_copy(update={"max_retry": 1}))

    async def backoff(_seconds: float) -> None:
        pass

    def respond(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content)["messages"][-1]["content"])
        return httpx.Response(503, json={"error": {"message": "temporary"}})

    async def prepare(*, visual: bool) -> MediaUpdate:
        nonlocal fits
        fits += 1
        if after_sent and fits == 1:
            return MediaUpdate("确实发出的事实", on_dispatch=lambda _count: dispatched.append(19))
        blocked.set()
        if cancel:
            await asyncio.Event().wait()
        raise error

    harness.bus.register(
        LLMOrgan(
            "planner",
            [model],
            KeyResolver(tmp_path / "absent", {}),
            _forbid_remote,
            sleep=backoff,
            token_counter=lambda _: 7,
            clock=harness.clock,
            circuit_breaker=breaker,
            transport=httpx.MockTransport(respond),
        )
    )
    gateway = harness.build(SafetyConfig(max_consecutive_failures=1))
    request = OrganRequest(
        "planner",
        "证据已失效",
        context={"task": "plan"},
        prepare_media=prepare,
        observe_dispatch=lambda messages, *_: observed.append(messages[-1]["content"]),
    )
    call = asyncio.create_task(gateway.call(request))
    await asyncio.wait_for(blocked.wait(), 3)
    if cancel:
        call.cancel()
        with pytest.raises(asyncio.CancelledError) as aborted:
            await call
        if after_sent:
            assert (
                isinstance(aborted.value, OrganCallCancelled) and len(aborted.value.attempts) == 1
            )
    else:
        with pytest.raises(ChangedSourceError) as stale:
            await call
        assert stale.value is error
    assert observed == sent == (["确实发出的事实"] if after_sent else [])
    assert dispatched == ([19] if after_sent else [])
    assert harness.events(EVENT_CALL_FAILED) == []
    entries = harness.ledger.latest_entries(5)
    assert len(entries) == int(after_sent)
    if entries:
        [entry] = entries
        assert entry.model == "model" and entry.estimated and not entry.succeeded
        assert entry.prompt_tokens == 7 and entry.completion_tokens > 0
        assert harness.ledger.tokens_used_in_month(harness.clock.now()) == entry.budget_tokens
    # A local source invalidation is neither a model failure nor a failed probe.
    with breaker.attempt("planner", model) as permit:
        assert not permit.probing


@pytest.mark.asyncio
async def test_empty_stream_retry_refits_but_retains_original_stream_policy(
    tmp_path: Path, harness: Harness
) -> None:
    from tests.organs.test_llm_adapter import sse_response

    bodies: list[dict[str, Any]] = []

    async def prepare(*, visual: bool) -> MediaUpdate:
        return MediaUpdate(f"第{len(bodies) + 1}次重新拟合")

    def respond(req: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(req.content))
        if len(bodies) == 1:
            return sse_response({"choices": [{"delta": {"content": None}}]})
        return _result()

    harness.bus.register(
        LLMOrgan(
            "replyer",
            [route("text", False)],
            KeyResolver(tmp_path / "absent", {}),
            _forbid_remote,
            token_counter=lambda _: 7,
            clock=harness.clock,
            transport=httpx.MockTransport(respond),
        )
    )
    request = OrganRequest(
        "replyer", "原始", stream=True, context={"task": "reply"}, prepare_media=prepare
    )
    response = await harness.build().call(request)
    first, retry = bodies
    assert request.stream and first["stream"] and first["stream_options"]["include_usage"]
    assert "stream" not in retry and "stream_options" not in retry
    assert first["messages"][-1]["content"] == "第1次重新拟合"
    assert retry["messages"][-1]["content"] == "第2次重新拟合"
    assert [attempt.succeeded for attempt in response.attempts] == [False, True]


@pytest.mark.asyncio
@pytest.mark.parametrize("permits", [1, 2])
@pytest.mark.parametrize("quota_exhausted", [True, False])
async def test_vlm_admission_requires_a_free_permit_and_budget(
    tmp_path: Path, harness: Harness, permits: int, quota_exhausted: bool
) -> None:
    plan_entered, queued, admitted, standby, release = (asyncio.Event() for _ in range(5))
    order: list[str] = []

    async def standby_call() -> None:
        standby.set()
        await release.wait()

    async def vlm_call() -> None:
        assert admitted.is_set()
        order.append("vlm")

    def respond(_request: httpx.Request) -> httpx.Response:
        order.append("plan")
        return _result()

    harness.bus.register(
        LLMOrgan(
            "planner",
            [route("text", False)],
            KeyResolver(tmp_path / "absent", {}),
            _forbid_remote,
            clock=harness.clock,
            transport=httpx.MockTransport(respond),
        )
    )
    harness.add_organ([ok(make_attempt(1, 1), organ_id="vlm")], "vlm", vlm_call)
    harness.add_organ([ok(organ_id="judge")], "judge", standby_call)
    gateway = harness.build(
        SafetyConfig(
            max_concurrent_organ_calls=permits, monthly_token_limit=4 if quota_exhausted else 100
        )
    )

    async def run_vlm() -> None:
        queued.set()
        await gateway.call(OrganRequest("vlm", "看图", on_vlm_admitted=admitted.set))

    async def prepare(*, visual: bool) -> MediaUpdate:
        plan_entered.set()
        await queued.wait()
        assert not visual and not admitted.is_set()
        return MediaUpdate("排队识别不可等待")

    async with asyncio.timeout(3):
        pending = None
        if permits == 2:
            pending = asyncio.create_task(gateway.call(OrganRequest("judge", "占用另一个许可")))
            await standby.wait()
        plan = asyncio.create_task(
            gateway.call(
                OrganRequest(
                    "planner",
                    "原始",
                    context={"task": "plan"},
                    prepare_media=prepare,
                    on_vlm_admitted=admitted.set,
                )
            )
        )
        await plan_entered.wait()
        waiting = asyncio.create_task(run_vlm())
        try:
            assert (await plan).suggestion == "OK"
            if quota_exhausted:
                with pytest.raises(BudgetExceededError):
                    await waiting
            else:
                await waiting
        finally:
            release.set()
            if pending:
                await pending
    assert admitted.is_set() is not quota_exhausted
    assert order == (["plan"] if quota_exhausted else ["plan", "vlm"])
    assert harness.ledger.tokens_used_in_month(harness.clock.now()) == (5 if quota_exhausted else 7)


@pytest.mark.asyncio
async def test_non_conversation_organ_never_refreshes_media(
    tmp_path: Path, harness: Harness
) -> None:
    async def unexpected(*, visual: bool) -> MediaUpdate:
        raise AssertionError("only planner and replyer own a conversation turn")

    harness.bus.register(
        LLMOrgan(
            "judge",
            [route("text", False)],
            KeyResolver(tmp_path / "absent", {}),
            _forbid_remote,
            clock=harness.clock,
            transport=httpx.MockTransport(lambda _: _result()),
        )
    )
    request = OrganRequest("judge", "核查", prepare_media=unexpected)
    assert (await harness.build().call(request)).suggestion == "OK"


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["planner", "replyer"])
@pytest.mark.parametrize("mode", ["adjacent", "repeat", "history"])
async def test_interleaved_payload_and_template_order(tmp_path: Path, role: str, mode: str) -> None:
    from datetime import UTC, datetime
    from hashlib import sha256

    from aureus.common import ManualClock
    from aureus.common.prompt_text import PromptRuns, PromptSlot
    from aureus.heartbeat.inbox_store import InboxStore
    from aureus.heartbeat.inline_vision import bind_vision
    from aureus.heartbeat.perception import MediaReference
    from aureus.heartbeat.vision_image import prepare_vision_variant
    from aureus.heartbeat.vision_selection import SelectedImage, VisionSelection
    from tests.heartbeat.test_vision_selection import source

    now = datetime(2026, 12, 26, tzinfo=UTC)
    store = InboxStore(tmp_path / "inbox.db", ManualClock(now))
    original = replace(
        source("inline", "fixture"),
        attachments=(
            MediaReference("image", "ordinary"),
            MediaReference("image", "sticker", is_emoji=True),
        ),
    )
    row = store.add(original, sender_name="甲")
    assert row
    selected = []
    for position, color in enumerate(("red", "green")):
        output = BytesIO()
        Image.new("RGB", (192, 160), color).save(output, "PNG", compress_level=0)
        data = output.getvalue()
        variant = prepare_vision_variant(data, "image/png", "high", 512, sticker=position == 1)
        selected.append(
            SelectedImage(
                VisionImage(variant.data, variant.mime, row.id, "fixture"),
                row.id,
                position,
                row.perception,
                row.perception.attachments[position],
                sha256(data).hexdigest(),
                "high",
                variant.width,
                variant.height,
                position,
            )
        )
    photo = PromptRuns("[图片]", (PromptSlot(0, 4, (row.id, 0), row.id, "image"),))
    sticker = PromptRuns("【表情包】", (PromptSlot(0, 5, (row.id, 1), row.id, "sticker"),))
    template = PromptTemplate("inline_fixture", "fixture", "$photo$sticker")
    prompt = template.fill(photo=photo, sticker=sticker)
    prompts = PromptStore(tmp_path / "prompts.toml", [template])
    if mode == "repeat":
        prompts.write(template.key, '😀 $sticker 中 $$ $photo 保留 "$photo" 后续指令')
    observed: list[list[dict[str, Any]]] = []
    request = OrganRequest(
        role,
        "后续指令" if mode == "history" else prompt,
        preceding_messages=(
            (("user", prompt), ("assistant", "之前"))
            if mode == "history"
            else (("assistant", "之前"),)
        ),
        system_context="规则",
        system_suffix="说话人",
        tools=(ToolDefinition("read", "展开", {"type": "object"}),),
        tool_history=(
            ToolExchange((ToolCall("read", "call-1", {}),), (ToolResult("call-1", "已展开"),)),
        ),
        observe_dispatch=lambda messages, _, images: observed.append(messages),
    )
    bound = await bind_vision(request, VisionSelection(tuple(selected)), prompts.snapshot())
    prompts.write(template.key, "新版本 $photo$sticker")
    captured: list[dict[str, Any]] = []

    def respond(outgoing: httpx.Request) -> httpx.Response:
        captured.append(json.loads(outgoing.content))
        return _result()

    async def fake_adapter(**kwargs: Any) -> Any:
        from types import SimpleNamespace

        captured.append(kwargs)
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content="ok", tool_calls=[]), finish_reason="stop"
                )
            ],
            usage=SimpleNamespace(prompt_tokens=4, completion_tokens=1),
        )

    visual = route("vision", True)
    if mode == "history":
        visual = replace(
            visual, provider=visual.provider.model_copy(update={"protocol": "anthropic"})
        )
    organ = LLMOrgan(
        role,
        [visual],
        KeyResolver(tmp_path / "absent", {}),
        fake_adapter if mode == "history" else _forbid_remote,
        prompts=prompts,
        transport=httpx.MockTransport(respond),
    )
    await organ.process(bound)
    [messages] = observed
    [wire] = captured
    if mode == "history":
        assert messages[2:4] == [
            {"role": "assistant", "content": "之前"},
            {"role": "user", "content": "后续指令"},
        ]
        content = messages[1]["content"]
        assert messages[0]["content"][0]["cache_control"] == {"type": "ephemeral"}
        assert "cache_control" not in messages[0]["content"][1]
        assert wire["tools"][-1]["cache_control"] == {"type": "ephemeral"}
        assert wire["messages"] == messages
        assert wire["messages"][-1]["cache_control"] == {"type": "ephemeral"}
    else:
        assert messages == wire["messages"]
        assert messages[1] == {"role": "assistant", "content": "之前"}
        content = messages[2]["content"]
    assert messages[-1]["role"] == "tool" and messages[-1]["content"] == "已展开"
    assert isinstance(content, list)
    if mode == "repeat":
        expected = [
            "😀 [表情包 m1·附件2｜附图1/2]",
            " 中 $ [图片 m1·附件1｜附图2/2]",
            ' 保留 "[图片 m1·附件1]" 后续指令',
        ]
        selected.reverse()
    else:
        expected = ["[图片 m1·附件1｜附图1/2]", "[表情包 m1·附件2｜附图2/2]"]
    assert [part["text"] for part in content if part["type"] == "text"] == expected
    assert len(content) == len(expected) + 2
    for index, image in enumerate(selected):
        text_part = content[index * 2]
        image_part = content[index * 2 + 1]
        assert text_part["type"] == "text" and image_part["type"] == "image_url"
        raw = base64.b64decode(image_part["image_url"]["url"].split(",", 1)[1], validate=True)
        assert raw == image.image.data
        with Image.open(BytesIO(raw)) as decoded:
            assert decoded.size == (image.width, image.height)
