"""T3. Paid compensation through the real optional gateway and a fake transport."""

import asyncio
import json
import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from sqlite3 import Connection

import httpx
import pytest

from aureus.common.write_queue import DatabaseWriteQueue
from aureus.heartbeat import image_compensation
from aureus.heartbeat.image_memory_source import ImageMemorySource
from aureus.heartbeat.inbox_media_archive import InboxMediaArchive
from aureus.heartbeat.inbox_store import InboxImageNote
from aureus.memory.image_compensation import needs_proposal
from aureus.memory.image_occurrences import record_occurrence
from aureus.memory.image_work import (
    Claim,
    Outcome,
    caption_generation,
    claim,
    enqueue,
    observe_caption,
    settle,
)
from aureus.memory.summary_candidates import validate_candidates
from aureus.organs import KeyResolver, LLMOrgan, OrganRequest, OrganResponse
from aureus.safety import BudgetExceededError, SafetyGateway
from tests.heartbeat.image_memory_cases import pixels
from tests.heartbeat.test_memory_summary import _EMPTY, _PREFERENCE, Rig, _proposal
from tests.heartbeat.test_memory_summary import rig as rig
from tests.organs.test_vision_messages import _forbid_remote, _result, route
from tests.safety.test_gateway import Harness
from tests.safety.test_gateway import harness as harness

pytestmark = pytest.mark.asyncio
_NAME = "青石巷"
_CAPTION = "古街招牌上写着蓝桥街"
_TEXT = "这张图是我住的地方，我现在住在青石巷。"


def _late(rig: Rig, *, limit: int = 3, supported: bool = False, text: str = _TEXT) -> None:
    rig.runner.config = rig.runner.config.model_copy(
        update={"image_paid_compensation_enabled": True, "consolidation_attempt_limit": 3}
    )
    source = ImageMemorySource(rig.inbox, lambda _: True, lambda _: True)
    rig.runner.image_source = source
    rig.add("picture", text, image=True)
    rig.add("other", "无关正文不能重新提取")
    row = rig.inbox.get_messages_by_ids([1])[1]
    archive = InboxMediaArchive(
        rig.path,
        rig.path.parent / "images",
        rig.clock,
        max_bytes=4096,
        total_bytes=8192,
        retention_days=30,
    )
    archive.save(row, row.perception.attachments[0], pixels("photo"), "image/png")
    (witness,) = source.capture_many([row])
    assert witness.digest
    now = rig.clock.now()
    with rig.inbox.write_tx("test.capture") as conn:
        assert not needs_proposal(conn, witness)
        enqueue(conn, "enabled", witness, "acquire", now)
        (work,) = claim(conn, now)
        ref = record_occurrence(conn, witness, now)
        assert settle(conn, work, Outcome("done"), now).state == "done"
    window = rig.window()
    window, delta = validate_candidates(_proposal(_NAME) if supported else _EMPTY, window)
    assert rig.index.commit_summary(window, delta, rig.source.check_window)
    assert rig.inbox.save_image_note(1, row.perception, 0, InboxImageNote("vlm_direct", _CAPTION))
    with rig.inbox.write_tx("test.caption") as conn:
        assert needs_proposal(conn, witness) != supported
        assert observe_caption(
            conn,
            ref,
            witness,
            _CAPTION,
            "vlm_direct",
            caption_generation(_CAPTION, "vlm_direct"),
            now,
            compensation_limit=limit,
        )


def _status(rig: Rig) -> tuple[str, int, str]:
    with rig.index.read_connection() as conn:
        row = conn.execute(
            "SELECT state,attempts,reason FROM memory_image_work WHERE stage='compensate'"
        ).fetchone()
        return row[0], row[1], row[2]


def _gateway(
    harness: Harness,
    respond: Callable[[httpx.Request], httpx.Response],
) -> SafetyGateway:
    model = route("first", False)
    model = replace(model, provider=model.provider.model_copy(update={"max_retry": 1}))

    async def backoff(seconds: float) -> None:
        pass

    harness.bus.register(
        LLMOrgan(
            "summarizer",
            [route("backup", False), model],  # CHEAPEST starts with the last configured route.
            KeyResolver(harness.db_path.parent / "absent", {}),
            _forbid_remote,
            sleep=backoff,
            token_counter=lambda _: 7,
            clock=harness.clock,
            transport=httpx.MockTransport(respond),
        )
    )
    return harness.build()


@pytest.mark.parametrize("limit", [1, 2, 3])
async def test_provider_retry_and_fallback_share_the_review_cap(
    rig: Rig, harness: Harness, limit: int
) -> None:
    _late(rig, limit=limit)
    models = []

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        models.append(body["model"])
        assert _status(rig)[1] == len(models)
        prompt = body["messages"][-1]["content"]
        assert _CAPTION in prompt and "无关正文" not in prompt
        if body["model"] == "first":
            return httpx.Response(503, json={"error": {"message": "temporary"}})
        return _result(_proposal(_NAME, image="0"))

    gateway = _gateway(harness, respond)
    result = await rig.runner.run(gateway.call, _PREFERENCE, daytime=True)
    assert models == ["first", "first", "backup"][:limit]
    assert len(harness.ledger.latest_entries(5)) == limit
    assert rig.index.summary_reference(rig.scope)[0] == 2
    assert result.completed == (limit == 3)
    assert bool(rig.runner.daytime_gate(rig.clock.now())) == result.completed
    assert _status(rig) == (
        ("done", 3, "") if result.completed else ("failed", limit, "attempt_limit")
    )
    with rig.index.read_connection() as conn:
        assert not conn.execute("SELECT 1 FROM memory_person_receipts").fetchone()
        supports = conn.execute("SELECT locations FROM memory_fact_supports").fetchall()
        assert len(supports) == int(result.completed)
        if supports:
            assert json.loads(supports[0][0]) == [[1, "picture", ["0"]]]
    assert (await rig.runner.run(gateway.call, _PREFERENCE)).reason == "idle"


@pytest.mark.parametrize("during", ["retry", "commit", "grant", "preempt"])
async def test_recheck_before_dispatch_and_publish(rig: Rig, harness: Harness, during: str) -> None:
    _late(rig)
    sent = 0
    available = True

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal sent, available
        sent += 1
        if during == "preempt":
            available = False
        elif during == "grant":
            rig.source.allows = lambda _: False
        else:
            with rig.inbox.write_tx("test.replace") as conn:
                conn.execute("UPDATE inbox_messages SET image_notes='{}' WHERE id=1")
        if during in ("retry", "grant"):
            return httpx.Response(503, json={"error": {"message": "temporary"}})
        return _result(_proposal(_NAME, image="0"))

    gateway = _gateway(harness, respond)
    run = rig.runner.run(gateway.call, _PREFERENCE, available=lambda: available)
    if during == "preempt":
        with pytest.raises(asyncio.CancelledError):
            await run
        assert _status(rig) == ("deferred", 1, "cancelled")
    else:
        assert not (await run).completed
        assert _status(rig) == ("stale", 1, "source_changed")
    assert sent == len(harness.ledger.latest_entries(5)) == 1
    with rig.index.read_connection() as conn:
        assert not conn.execute("SELECT 1 FROM memory_fact_supports").fetchone()


@pytest.mark.parametrize("blocked", ["disabled", "supported", "budget", "no_route", "switch"])
async def test_no_spend_before_dispatch(rig: Rig, blocked: str) -> None:
    _late(rig, limit=0 if blocked == "disabled" else 2, supported=blocked == "supported")
    rig.runner.has_organ = blocked != "no_route"
    if blocked == "switch":
        rig.runner.config = rig.runner.config.model_copy(
            update={"image_paid_compensation_enabled": False}
        )

    async def denied(request: OrganRequest) -> OrganResponse:
        assert blocked == "budget"
        raise BudgetExceededError(request.organ_id, "测试预算")

    assert not (await rig.runner.run(denied, _PREFERENCE)).completed
    assert (
        _status(rig)
        == {
            "disabled": ("deferred", 0, "paid_disabled"),
            "supported": ("stale", 0, "source_changed"),
            "budget": ("deferred", 0, "budget"),
            "no_route": ("pending", 0, ""),
            "switch": ("pending", 0, ""),
        }[blocked]
    )
    rig.clock.advance(timedelta(seconds=15))
    assert (await rig.runner.run(denied, _PREFERENCE)).reason == "idle"


@pytest.mark.parametrize(
    "answer", [_proposal("蓝桥街", image="0"), _proposal(_NAME), _proposal(_NAME, image="1")]
)
async def test_no_caption_value_or_unrelated_fact(rig: Rig, harness: Harness, answer: str) -> None:
    _late(rig)
    gateway = _gateway(harness, lambda _: _result(answer))
    assert not (await rig.runner.run(gateway.call, _PREFERENCE)).completed
    assert _status(rig) == ("failed", 1, "evidence")
    with rig.index.read_connection() as conn:
        assert not conn.execute("SELECT 1 FROM memory_fact_supports").fetchone()


@pytest.mark.parametrize("text", ["我住在青石巷。", "它叫青石巷。", "我在青石巷买了第一张票。"])
async def test_unrelated_speech_never_reaches_the_gateway(rig: Rig, text: str) -> None:
    _late(rig, text=text)

    async def forbidden(request: OrganRequest) -> OrganResponse:
        raise AssertionError("Unrelated original reached paid compensation")

    result = await rig.runner.run(forbidden, _PREFERENCE)
    assert not result.completed and result.reason == "no_image_reference"
    assert _status(rig) == ("stale", 0, "no_image_reference")


async def test_cancel_during_publication_cannot_reissue_a_completed_key(
    rig: Rig, harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    _late(rig)
    gateway = _gateway(harness, lambda _: _result(_proposal(_NAME, image="0")))
    started = asyncio.Event()
    release = threading.Event()
    loop = asyncio.get_running_loop()

    def hold(conn: Connection, items: tuple[Claim, ...], result: Outcome, now: datetime) -> Outcome:
        assert conn.in_transaction and result.state == "done"
        loop.call_soon_threadsafe(started.set)
        if not release.wait(5):
            raise TimeoutError("test publication did not resume")
        return settle(conn, items, result, now)

    queue = DatabaseWriteQueue(rig.path)
    try:
        with monkeypatch.context() as changes:
            changes.setattr(rig.timeline, "_write_queue", queue)
            changes.setattr(image_compensation, "settle", hold)
            async with asyncio.timeout(5):
                task = asyncio.create_task(rig.runner.run(gateway.call, _PREFERENCE, daytime=True))
                await started.wait()
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
                assert not rig.runner.due(rig.clock.now())
                release.set()
                await rig.timeline.audited_change(lambda _: (None, []))
                assert rig.runner.daytime_gate(rig.clock.now())
    finally:
        release.set()
        await asyncio.to_thread(queue.close)
    assert _status(rig) == ("done", 1, "")
    rig.clock.advance(timedelta(hours=2))
    assert (await rig.runner.run(gateway.call, _PREFERENCE)).reason == "idle"
    assert len(harness.ledger.latest_entries(5)) == 1
