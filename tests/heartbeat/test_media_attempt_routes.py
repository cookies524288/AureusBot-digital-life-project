"""D523 and D517 through a real turn, the safety gateway and mock provider retries."""

import asyncio
import json
from dataclasses import replace
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest

from aureus.common import HeartbeatConfig, MemoryConfig, SafetyConfig, VisionConfig
from aureus.heartbeat import (
    Heartbeat,
    MediaReference,
    MessageComponent,
    Perception,
    TrustLevel,
    media_wait,
)
from aureus.heartbeat.conversation_recall_status import source_id
from aureus.heartbeat.events import EVENT_PLANNING_INTERRUPTED, EVENT_REPLY_DELIVERED
from aureus.heartbeat.inbox_store import InboxImageNote, InboxStore
from aureus.heartbeat.perception import MessageRoute
from aureus.heartbeat.round_trace import BackgroundImageTrace
from aureus.identity import Identity
from aureus.memory import HistoricalMemory, MemorySource
from aureus.organs import KeyResolver, LLMOrgan, OrganBus, OrganRequest, OrganResponse
from aureus.safety import EVENT_CALL_FAILED, EmergencyStop, Ledger, PermissionChecker, SafetyGateway
from aureus.timeline import VisibilityScope
from tests.heartbeat.test_busy_group_debounce import _IDENTITY
from tests.heartbeat.test_image_recognition import OTHER, _note, _row, _start
from tests.heartbeat.test_recall_dispatch import _FACT
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.heartbeat.test_vision_selection import image_bytes
from tests.organs.test_vision_messages import _forbid_remote, _result, route
from tests.safety.test_gateway import Harness, ok
from tests.safety.test_gateway import harness as harness


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "withdraw", ["during-wait", "after-text", "after-fallback", "revoke-grant"]
)
async def test_withdrawn_media_cannot_reach_the_next_attempt(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, withdraw: str
) -> None:
    visual = withdraw in {"during-wait", "after-fallback", "revoke-grant"}
    stop = EmergencyStop(env.path / "halt.json", env.clock)
    permissions = PermissionChecker(stop)
    store = InboxStore(env.database, env.clock)
    ledger = Ledger(env.database, env.clock, calendar=env.calendar)
    ledger.open()
    person = env.people.meet("qq", "alice")
    source = MemorySource("fixture", "memory", "fact_claims", (1,))
    assert (
        env.index.publish([HistoricalMemory(source, _FACT, person_key=f"aureus:{person.id}")]) == 1
    )
    reinforcement = AsyncMock(wraps=env.index.reinforce_recall)
    monkeypatch.setattr(env.index, "reinforce_recall", reinforcement)

    pixels = image_bytes("green", size=(16, 8))
    scene = "画面是一块完整的绿色矩形。"
    started, waiting = asyncio.Event(), asyncio.Event()
    permitted = True
    bodies: list[dict[str, Any]] = []
    waits: list[bool] = []
    begin_wait = media_wait.begin_media_wait

    def observe_wait() -> None:
        begin_wait()
        waits.append(True)
        waiting.set()

    monkeypatch.setattr(media_wait, "begin_media_wait", observe_wait)

    async def read(_source: Perception, _item: MediaReference) -> tuple[bytes, str]:
        return pixels, "image/png"

    async def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        if body["model"] == "vlm":
            started.set()
            await waiting.wait()
            if withdraw == "during-wait":
                store.mark_recalled(message.conversation, "source")
            return _result(scene)
        if body["model"] == "visual":
            return httpx.Response(400, json={"error": {"message": "synthetic fallback"}})
        return httpx.Response(503, json={"error": {"message": "synthetic retry"}})

    async def retry_delay(_seconds: float) -> None:
        nonlocal permitted
        if withdraw == "revoke-grant":
            permitted = False
        else:
            store.mark_recalled(message.conversation, "source")

    bus = OrganBus()
    text = route("text", False)
    text = replace(text, provider=text.provider.model_copy(update={"max_retry": 1}))
    routes = [route("visual", True), text] if visual else [text]
    for role, models in (("planner", routes), ("vlm", [route("vlm", True)])):
        bus.register(
            LLMOrgan(
                role,
                models,
                KeyResolver(env.path / "absent", {}),
                _forbid_remote,
                token_counter=lambda _: 7,
                sleep=retry_delay,
                clock=env.clock,
                transport=httpx.MockTransport(respond),
            )
        )
    gateway = SafetyGateway(
        bus,
        ledger,
        env.timeline,
        env.clock,
        SafetyConfig(max_concurrent_organ_calls=2),
        permissions,
    )
    call = gateway.call

    async def ordered(request: OrganRequest, **kwargs: Any) -> OrganResponse:
        # Put VLM on the first permit before the Planner competes for its own.
        if request.organ_id == "planner":
            await started.wait()
        return await call(request, **kwargs)

    monkeypatch.setattr(gateway, "call", ordered)
    heart = Heartbeat(
        clock=env.clock,
        timeline=env.timeline,
        organs=gateway,
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(message_debounce_mode="off", split_reply_enabled=False),
        timezone=env.calendar.timezone,
        calendar=env.calendar,
        people=env.people,
        findings=env.findings,
        memory=env.index,
        memory_config=MemoryConfig(knowledge_vector_enabled=False),
        vision=VisionConfig(background_descriptions=True, text_image_wait_seconds=2),
        permissions=permissions,
        emergency_stop=stop,
        inbox_store=store,
    )
    heart.attach_channel("qq", env.sent.append)
    heart.set_inbox_route_filter(lambda key: permitted and key.recipient_id == "room")
    heart.set_inbox_attachment_reader(read)
    heart.update_available_organs(
        frozenset(bus.list_organs()),
        vision_organs=frozenset({"planner"}) if visual else frozenset(),
    )
    heart.wake_up()
    try:
        question = "还记得我喜欢什么吗？"
        row = store.add(
            Perception(
                "qq",
                "alice",
                question + "[图片]",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "room", "source"),
                mentioned=True,
                attachments=(MediaReference("image", "a.png"),),
                components=(
                    MessageComponent("text", 0, text=question),
                    MessageComponent("image", 1, attachment_index=0),
                ),
            )
        )
        assert row
        message = row
        async with asyncio.timeout(6):
            heart.on_inbox_message(message)
            await heart.beat()
            await heart.wait_for_thought()
            await heart._wait_for_background_images()
            await heart.beat()
        expected = (["visual"] if visual else []) + ([] if withdraw == "during-wait" else ["text"])
        assert [body["model"] for body in bodies] == ["vlm", *expected]
        assert waits == [True]
        for body in bodies[1:]:
            dialogue = json.dumps(body["messages"], ensure_ascii=False)
            assert _FACT in dialogue and question in dialogue
            assert dialogue.count(scene) == int(body["model"] == "text")
            assert ("data:image/png;base64" in dialogue) == (body["model"] == "visual")
        status = heart._conversation.recall.status
        assert [(entry.task, entry.natural) for entry in status.dispatches] == [
            ("plan", (source_id(source.encode()),)) for _ in expected
        ]
        reinforcement.assert_awaited_once_with({source.encode()})
        entries = ledger.latest_entries(8)
        assert sorted(entry.model for entry in entries) == sorted(["vlm", *expected])
        assert all(entry.succeeded == (entry.model == "vlm") for entry in entries)
        if "text" in expected:
            [paid] = [entry for entry in entries if entry.model == "text"]
            assert paid.estimated and paid.budget_tokens > 0
        assert not env.records(EVENT_CALL_FAILED)
        assert not env.sent and not env.records(EVENT_REPLY_DELIVERED)
        [event] = env.records(EVENT_PLANNING_INTERRUPTED)
        [planner] = [call for call in event.metadata["organ_calls"] if call["organ"] == "planner"]
        attempts = planner["media_attempts"]
        assert [a["model"] for a in attempts if a["dispatched"]] == expected
        assert attempts[-1]["wait_outcome"] == "invalidated" and not attempts[-1]["dispatched"]
        if visual:
            assert attempts[0]["skip_reason"] == "visual" and attempts[0]["images_sent"] == 1
        if "text" in expected:
            assert attempts[-2]["wait_outcome"] == "ready" and attempts[-2]["images_sent"] == 0
    finally:
        waiting.set()
        await heart.shut_down()
        ledger.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ["queued", "backoff", "fallback"])
@pytest.mark.parametrize("joined", [False, True])
async def test_vlm_rechecks_surviving_subscribers_before_every_upload(
    harness: Harness, monkeypatch: pytest.MonkeyPatch, phase: str, joined: bool
) -> None:
    store = InboxStore(harness.db_path, harness.clock)
    owner = _row(store, "first")
    other = _row(store, "second", OTHER)
    queued, occupied, release, shared = (asyncio.Event() for _ in range(4))
    scene = "深绿色方块"
    pixels = image_bytes("green", size=(16, 8))
    uploads: list[str] = []
    traces: list[BackgroundImageTrace] = []

    async def read(_source: Perception, _item: MediaReference) -> tuple[bytes, str]:
        return pixels, "image/png"

    async def hold_permit() -> None:
        occupied.set()
        await release.wait()

    def observe(trace: BackgroundImageTrace) -> None:
        if trace.joined_count:
            shared.set()
        if trace.status != "running":
            traces.append(trace)

    async def backoff(_seconds: float) -> None:
        store.mark_recalled(owner.conversation, "first")

    def respond(request: httpx.Request) -> httpx.Response:
        uploads.append(json.loads(request.content)["model"])
        if len(uploads) == 1 and phase != "queued":
            if phase == "fallback":
                store.mark_recalled(owner.conversation, "first")
            return httpx.Response(
                503 if phase == "backoff" else 400, json={"error": {"message": "synthetic failure"}}
            )
        return _result(scene)

    first = route("first", True)
    if phase == "backoff":
        first = replace(first, provider=first.provider.model_copy(update={"max_retry": 1}))
    routes = [first, route("fallback", True)] if phase == "fallback" else [first]
    harness.bus.register(
        LLMOrgan(
            "vlm",
            routes,
            KeyResolver(harness.db_path.parent / "absent", {}),
            _forbid_remote,
            token_counter=lambda _: 7,
            sleep=backoff,
            clock=harness.clock,
            transport=httpx.MockTransport(respond),
        )
    )
    harness.add_organ([ok(organ_id="judge")], "judge", hold_permit)
    gateway = harness.build(SafetyConfig(max_concurrent_organ_calls=1))
    call = gateway.call

    async def announced(request: OrganRequest, **kwargs: Any) -> OrganResponse:
        if request.organ_id == "vlm":
            queued.set()
        return await call(request, **kwargs)

    monkeypatch.setattr(gateway, "call", announced)
    heart = Heartbeat(
        clock=harness.clock,
        timeline=harness.timeline,
        organs=gateway,
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(),
        permissions=PermissionChecker(harness.emergency_stop),
        emergency_stop=harness.emergency_stop,
        inbox_store=store,
    )
    heart.attach_channel("qq", lambda _: None)
    heart.set_inbox_route_filter(lambda _: True)
    heart.set_inbox_attachment_reader(read)
    heart.update_available_organs(frozenset(harness.bus.list_organs()))
    heart.wake_up()
    worker = heart._background_image_worker
    assert worker
    monkeypatch.setattr(worker, "_on_update", observe)
    pending = asyncio.create_task(gateway.call(harness.request("judge")))
    try:
        async with asyncio.timeout(4):
            await occupied.wait()
            ticket = _start(worker, owner)
            await queued.wait()
            if joined:
                _start(worker, other)
                await shared.wait()
            assert not ticket.admitted
            if phase == "queued":
                store.mark_recalled(owner.conversation, "first")
            release.set()
            await worker.wait()
        expected = ["first"] if phase != "queued" else []
        if joined:
            expected.append("fallback" if phase == "fallback" else "first")
        assert uploads == expected
        assert ticket.done.is_set() and not ticket.pending and not ticket.admitted
        assert ticket.outcomes[(owner.id, 0)] == "invalidated"
        assert [trace.status for trace in traces] == ["cancelled"] + (
            ["completed"] if joined else []
        )
        note = _note(store, other)
        assert note == (InboxImageNote("vlm_direct", scene) if joined else None)
        entries = [e for e in harness.ledger.latest_entries(4) if e.organ_id == "vlm"]
        assert [e.model for e in reversed(entries)] == expected
        assert sum(trace.inference_count for trace in traces) == len(uploads)
        assert sum(trace.joined_count for trace in traces) == int(joined)
        assert not harness.events(EVENT_CALL_FAILED)
    finally:
        release.set()
        await pending
        await heart.shut_down()


@pytest.mark.asyncio
@pytest.mark.parametrize("first_visual", [False, True])
async def test_inline_attempt_isolation(harness: Harness, first_visual: bool) -> None:
    from tests.heartbeat.test_reply_image_handoff import inline_turn

    assert await inline_turn(harness, (first_visual, not first_visual), True) == [
        ("planner0", "BCDEFG" if first_visual else "", "EFG" if first_visual else ""),
        ("planner1", "" if first_visual else "BCDEFG", "" if first_visual else "EFG"),
        ("replyer0", "ACDEFG", "AFG"),
    ]
