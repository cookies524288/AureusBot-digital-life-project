"""D420 accounting at the boundary of a sent request."""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from aureus.common import ManualClock
from aureus.organs import OrganCallCancelled, OrganRequest, embedding_organ, model_probe
from aureus.organs.api_keys import KeyResolver
from aureus.organs.llm_adapter import (
    CALL_CANCELLED_REASON,
    EmbeddingOrgan,
    LLMOrgan,
    probe_model,
)
from tests.organs.test_llm_adapter import (
    FakeCompletion,
    SleepRecorder,
    ask,
    fixed_counter,
    image_embedding_route,
    make_config,
    make_image_bytes,
    make_response,
)
from tests.organs.test_llm_adapter import (
    keys as keys,
)

pytestmark = pytest.mark.asyncio


def price_clock() -> ManualClock:
    # D134 uses the machine's local time for rate periods.
    start = datetime(2026, 9, 8, 9, 59, 59).astimezone(UTC)
    return ManualClock(start)


def rate() -> dict[str, Any]:
    return {
        "start": "10:00",
        "end": "12:00",
        "price_in": 10.0,
        "price_out": 20.0,
        "price_cache_in": 5.0,
    }


async def test_retry_and_probe_always_use_send_time(
    keys: KeyResolver, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = make_config(price_periods=[rate()], cloud_max_retry=1)
    clock = price_clock()

    async def chunks() -> AsyncIterator[Any]:
        yield SimpleNamespace(choices=[], usage=make_response(None, 1000, 0).usage)

    async def complete(**kwargs: Any) -> Any:
        clock.advance(timedelta(seconds=2))
        if kwargs.get("stream"):
            return chunks()
        return make_response("收到", 1000, 0)

    organ = LLMOrgan.from_config(
        "replyer", config, keys, complete, fixed_counter, SleepRecorder(), clock=clock
    )
    request = ask()
    request.stream = True
    result = await organ.process(request)
    assert [a.cost for a in result.attempts] == pytest.approx([0.004, 0.010])
    clock = price_clock()
    monkeypatch.setattr(
        model_probe, "_import_litellm", lambda: SimpleNamespace(acompletion=complete)
    )
    result = await probe_model(config.models[0], config.providers[0], keys, clock=clock)
    assert [a.cost for a in result.attempts] == pytest.approx([0.004, 0.010])


async def test_embedding_cost_uses_send_time(keys: KeyResolver) -> None:
    clock = price_clock()
    route = make_config(price_periods=[rate()]).routes_for("replyer")[0]
    picture = image_embedding_route()
    model = picture.model.model_copy(
        update={"price_periods": route.model.price_periods, "price_in": 4.0, "price_out": 8.0}
    )

    def respond(_: httpx.Request) -> httpx.Response:
        clock.advance(timedelta(seconds=2))
        return httpx.Response(
            200, json={"data": [{"embedding": [1]}], "usage": {"total_tokens": 1000}}
        )

    organ = EmbeddingOrgan(
        "image_embedding",
        [replace(picture, model=model)],
        keys,
        transport=httpx.MockTransport(respond),
        clock=clock,
    )
    result = await organ.process(
        OrganRequest("image_embedding", "", embedding_inputs=(make_image_bytes("PNG"),))
    )
    assert result.attempts[0].cost == pytest.approx(0.004)


async def test_embedding_cancel_preserves_sent_routes(keys: KeyResolver) -> None:
    entered = asyncio.Event()
    calls = 0

    async def respond(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503)
        entered.set()
        await asyncio.Event().wait()
        raise AssertionError("cancelled before response")

    organ = EmbeddingOrgan(
        "image_embedding",
        [image_embedding_route(), image_embedding_route()],
        keys,
        transport=httpx.MockTransport(respond),
        clock=price_clock(),
    )
    task = asyncio.create_task(
        organ.process(
            OrganRequest("image_embedding", "", embedding_inputs=(make_image_bytes("PNG"),))
        )
    )
    await asyncio.wait_for(entered.wait(), timeout=3)
    task.cancel()
    with pytest.raises(OrganCallCancelled) as caught:
        await task
    failed, cancelled = caught.value.attempts
    assert not failed.succeeded and failed.estimated
    assert cancelled.succeeded and cancelled.failure_reason == CALL_CANCELLED_REASON
    assert cancelled.budget_tokens > 0 and cancelled.estimated and cancelled.cost is None


async def test_embedding_cancel_during_preparation_does_not_bill(
    keys: KeyResolver, monkeypatch: pytest.MonkeyPatch
) -> None:
    def stop_before_send(*_args: Any, **_kwargs: Any) -> None:
        raise asyncio.CancelledError()

    monkeypatch.setattr(embedding_organ, "_embedding_images", stop_before_send)
    organ = EmbeddingOrgan("image_embedding", [image_embedding_route()], keys, clock=price_clock())
    with pytest.raises(asyncio.CancelledError) as caught:
        await organ.process(
            OrganRequest("image_embedding", "", embedding_inputs=(make_image_bytes("PNG"),))
        )
    assert not isinstance(caught.value, OrganCallCancelled)


@pytest.mark.parametrize("cancel", [False, True])
async def test_text_probe_missing_usage_and_cancellation(
    keys: KeyResolver, monkeypatch: pytest.MonkeyPatch, cancel: bool
) -> None:
    async def chunks() -> AsyncIterator[Any]:
        if cancel:
            raise asyncio.CancelledError()
        yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="OK"))])

    completion = FakeCompletion(chunks())
    monkeypatch.setattr(
        model_probe, "_import_litellm", lambda: SimpleNamespace(acompletion=completion)
    )
    config = make_config()
    try:
        result = await probe_model(config.models[0], config.providers[0], keys, clock=price_clock())
    except OrganCallCancelled as error:
        assert cancel
        [attempt] = error.attempts
        assert attempt.failure_reason == CALL_CANCELLED_REASON
    else:
        assert not cancel
        [attempt] = result.attempts
    assert attempt.succeeded and attempt.estimated and attempt.budget_tokens > 0
    assert attempt.cost is None


async def test_probe_cancel_on_fallback_keeps_the_failed_stream(
    keys: KeyResolver, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def empty() -> AsyncIterator[Any]:
        yield SimpleNamespace(choices=[], usage=make_response(None, 17, 3).usage)

    async def complete(**params: Any) -> Any:
        if params.get("stream"):
            return empty()
        raise asyncio.CancelledError()

    monkeypatch.setattr(
        model_probe, "_import_litellm", lambda: SimpleNamespace(acompletion=complete)
    )
    config = make_config()
    with pytest.raises(OrganCallCancelled) as caught:
        await probe_model(config.models[0], config.providers[0], keys, clock=price_clock())
    failed, cancelled = caught.value.attempts
    assert not failed.succeeded and failed.budget_tokens == 20
    assert cancelled.succeeded and cancelled.failure_reason == CALL_CANCELLED_REASON
    assert cancelled.estimated and cancelled.budget_tokens > 0
