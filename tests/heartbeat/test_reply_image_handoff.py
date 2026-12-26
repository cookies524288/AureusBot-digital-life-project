"""Exercise the validated visual handoff and captions completed during planning."""

import asyncio
import json
from collections.abc import Collection
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from aureus.common import HeartbeatConfig, ManualClock, SafetyConfig, VisionConfig
from aureus.heartbeat import Heartbeat, MediaReference, MessageComponent, Perception, TrustLevel
from aureus.heartbeat.events import (
    EVENT_INNER_MONOLOGUE,
    EVENT_PLANNING_INTERRUPTED,
    EVENT_REPLY_DELIVERED,
)
from aureus.heartbeat.image_recognition import Position, RecognitionTicket
from aureus.heartbeat.inbox_store import InboxImageNote, InboxStore
from aureus.heartbeat.media_wait import MediaWaitBudget, WaitResult
from aureus.heartbeat.perception import MessageRoute
from aureus.heartbeat.planner_budget import PlannerBudget
from aureus.identity import Identity
from aureus.memory.emoji import EmojiStore, EmojiTags
from aureus.organs import KeyResolver, LLMOrgan, OrganRequest, OrganResponse, ToolCall
from aureus.safety import EmergencyStop, PermissionChecker
from aureus.timeline import TimelineDatabase, TimelineQuery, VisibilityScope
from tests.heartbeat.test_busy_group_debounce import _IDENTITY
from tests.heartbeat.test_inbox_attention import Organs
from tests.heartbeat.test_vision_selection import image_bytes
from tests.organs.test_vision_messages import _forbid_remote, _result, route
from tests.prompt_assertions import dialogue_text
from tests.safety.test_gateway import Harness
from tests.safety.test_gateway import harness as harness


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    [
        "no-vlm",
        "recorded",
        "ordinary",
        "image-file",
        "scoped",
        "catalog",
        "legacy",
        "history",
        "history-banned",
        "known",
        "blocked",
        "labels",
        "banned",
        "mixed-route",
        "denied",
        "withdrawn",
    ],
)
async def test_reply_tool_hands_off_visual_facts_and_only_completed_scenes(
    tmp_path: Path, case: str
) -> None:
    clock = ManualClock(datetime(2026, 11, 28, tzinfo=UTC))
    database = tmp_path / "synthetic.db"
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    store = InboxStore(database, clock)
    catalog = EmojiStore(database, tmp_path / "memory", clock)
    catalog.open()
    stop = EmergencyStop(tmp_path / "stop.json", clock)
    payload = image_bytes("green", size=(16, 8))
    scene = "纯绿色铺满长方形画面。"
    direction = "告诉对方来信 m1 的图是绿色的。"
    ignored = "不交给回复器的普通输出。"
    sticker = case not in ("ordinary", "image-file")
    historical = case.startswith("history")
    expect_vlm = not historical and case not in ("no-vlm", "recorded", "known")
    started, release = asyncio.Event(), asyncio.Event()
    allowed = True
    digest = None
    if historical or case in ("legacy", "banned"):
        digest = catalog.collect(payload).digest
        assert digest and catalog.register_recognition(digest, EmojiTags(("平静",), ("绿色",)))
    if case == "known":
        catalog.upload(payload, registration_description=scene)

    class DelayedCaption(Organs):
        async def call(self, request: OrganRequest) -> OrganResponse:
            nonlocal allowed
            if request.organ_id == "vlm":
                self.requests.append(request)
                started.set()
                await release.wait()
                tags: dict[str, object] = {"emotion_tags": ["平静"], "content_tags": ["绿色"]}
                if case != "labels":
                    tags["description"] = scene
                return OrganResponse("vlm", json.dumps(tags) if sticker else scene)
            if request.context.get("task") != "plan":
                return await super().call(request)
            self.requests.append(request)
            if expect_vlm:
                await started.wait()
                if case != "blocked":
                    release.set()
                    await heart._wait_for_background_images()
            if historical:
                assert digest and catalog.fill_missing_scene(digest, scene)
            if case in ("banned", "history-banned"):
                [entry] = catalog.browse("", 0, 1)
                assert entry.digest and catalog.update_catalog(entry.digest, is_banned=True)
            if case == "denied":
                allowed = False
            if case == "withdrawn":
                assert message
                store.mark_recalled(message.conversation, "source")
            return OrganResponse(
                "planner",
                ignored,
                tool_calls=(ToolCall("reply", "visual", {"monologue": direction}),),
            )

    organs = DelayedCaption()
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(
            message_debounce_mode="off",
            split_reply_enabled=False,
            inner_monologue_enabled=case == "recorded",
            qq_emoji_collection_enabled=case in ("catalog", "legacy", "banned"),
        ),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
        emoji_store=catalog,
        vision=VisionConfig(background_descriptions=True),
    )
    sent = []
    heart.attach_channel("qq", sent.append)
    heart.set_inbox_route_filter(lambda key: allowed and key.recipient_id == "room")
    available = {"planner", "replyer"} | ({"vlm"} if expect_vlm else set())
    routes = {"planner", "replyer"} if case == "mixed-route" else {"planner"}
    heart.update_available_organs(frozenset(available), vision_organs=frozenset(routes))

    async def read(_source: Perception, _attachment: MediaReference) -> tuple[bytes, str]:
        return payload, "image/png"

    heart.set_inbox_attachment_reader(read)
    heart.wake_up()
    try:
        attachment = MediaReference("file" if case == "image-file" else "image", "a.png", sticker)
        if historical:
            previous = store.add(
                Perception(
                    "qq",
                    "owner",
                    "【表情包】",
                    VisibilityScope.GROUP,
                    TrustLevel.VERIFIED_CONTACT,
                    route=MessageRoute("bot", "group", "room", "previous"),
                    attachments=(attachment,),
                )
            )
            assert previous and digest
            assert store.save_image_note(
                previous.id,
                previous.perception,
                0,
                InboxImageNote("emoji_catalog", digest, exact_emoji=True),
            )
            store.mark_read([previous.id])
        message = store.add(
            Perception(
                "qq",
                "owner",
                "什么颜色？",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "room", "source"),
                attachments=() if historical else (attachment,),
                components=()
                if historical
                else (MessageComponent(attachment.kind, 0, attachment_index=0),),
            )
        )
        assert message
        async with asyncio.timeout(8):
            heart.on_inbox_message(message)
            await heart.beat()
            await heart.wait_for_thought()
            await heart.beat()
        assert sum(req.organ_id == "vlm" for req in organs.requests) == int(expect_vlm)
        [plan] = [req for req in organs.requests if req.context.get("task") == "plan"]
        [tool] = [tool for tool in plan.tools if tool.name == "reply"]
        assert "monologue" in tool.parameters["required"]
        assert "来信编号" in tool.parameters["properties"]["monologue"]["description"]
        assert "实际看见的关键细节" in plan.system_context
        assert bool(plan.vision_images) == (case not in ("known", "image-file"))
        assert (scene in dialogue_text(plan)) == (case == "known")
        replies = [req for req in organs.requests if req.context.get("task") == "reply"]
        if case in ("withdrawn", "denied"):
            assert all(scene not in dialogue_text(req) for req in replies)
            return
        if case in ("banned", "history-banned"):
            assert "【表情包】平静，绿色" in dialogue_text(plan)
            await heart.flush_channel_records()
            [interruption] = timeline.query(TimelineQuery(event_type=EVENT_PLANNING_INTERRUPTED))
            assert any(
                action.get("reason") == "已读媒体说明或来源已变化"
                for action in interruption.metadata["actions"]
            )
            assert not replies and not sent
            assert not timeline.query(TimelineQuery(event_type=EVENT_REPLY_DELIVERED))
            return
        [reply] = replies
        text = dialogue_text(reply)
        assert direction in text and ignored not in text
        assert bool(reply.vision_images) == (case == "mixed-route")
        assert bool(timeline.query(TimelineQuery(event_type=EVENT_INNER_MONOLOGUE))) == (
            case == "recorded"
        )
        added = case in (
            "ordinary",
            "image-file",
            "scoped",
            "catalog",
            "legacy",
            "history",
            "mixed-route",
        )
        assert text.count(scene) == int(added or case == "known")
        assert ("来信 m1 附件 1" in text) == added
        if case == "blocked":
            assert not release.is_set()
    finally:
        release.set()
        await heart.shut_down()
        timeline.close()


def _tool_result(name: str, arguments: dict[str, str]) -> httpx.Response:
    message = {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "type": "function",
                "id": "test-" + name,
                "function": {"name": name, "arguments": json.dumps(arguments)},
            }
        ],
    }
    return httpx.Response(
        200,
        json={
            "choices": [{"message": message, "finish_reason": "tool_calls"}],
            "usage": {"prompt_tokens": 4, "completion_tokens": 1},
        },
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    [
        "text",
        "sticker",
        "visual-plan",
        "both-visual",
        "direct-off",
        "direct-off-text",
        "queued",
        "tight",
        "tight-initial",
        "serial",
        "zero",
        "timeout",
        "tool",
        "mixed",
        "late",
        "no-timing",
    ],
)
async def test_recognition_across_actual_roles(
    tmp_path: Path, harness: Harness, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Exercise real gateway admission and both conversation adapters without paid calls."""
    tight = case in ("tight", "tight-initial")
    visual = tight or case in ("visual-plan", "both-visual", "direct-off", "late")
    serial = case == "serial"
    gateway = harness.build(SafetyConfig(max_concurrent_organ_calls=1 if serial else 2))
    reply_budget = PlannerBudget()
    store = InboxStore(harness.db_path, harness.clock)
    seen: list[tuple[str, str, int]] = []
    submitted = asyncio.Event()
    release = asyncio.Event()
    reserved, foreground, queued, free = (asyncio.Event() for _ in range(4))

    async def reserve() -> None:
        reserved.set()
        await free.wait()

    blocker = None
    if case == "queued":
        harness.add_organ([OrganResponse("judge", "占用并发位置")], "judge", reserve)
        blocker = asyncio.create_task(gateway.call(OrganRequest("judge", "独立工作")))
        await asyncio.wait_for(reserved.wait(), timeout=2)
    scene = "一只白鹭站在水中凝望倒影。"
    voice = "声音来自河对岸。"
    direction = "简短地回答水中的动物。"
    result = json.dumps({"emotion_tags": ["平静"], "content_tags": ["白鹭"], "description": scene})
    observed: list[tuple[MediaWaitBudget, bool, WaitResult]] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        model = body["model"]
        if model == "vlm":
            submitted.set()
            await release.wait()
            return _result(result if case == "sticker" else scene)
        text = json.dumps(body["messages"], ensure_ascii=False)
        seen.append((model, text, text.count('"type": "image_url"')))
        if model == "planner":
            if case == "queued":
                assert queued.is_set() and not submitted.is_set()
                free.set()
            if case in ("late", "queued", "tight-initial"):
                release.set()
                await heart._wait_for_background_images()
            if case == "tool" and len(seen) == 1:
                return _tool_result("read_platform_history", {"keyword": "寻找水鸟"})
            return _tool_result("reply", {"monologue": direction})
        assert model == "replyer"
        return _result("我知道啦。")

    models = {"planner": visual, "replyer": case == "both-visual", "vlm": True}
    for name, enabled in models.items():
        harness.bus.register(
            LLMOrgan(
                name,
                [route(name, enabled)],
                KeyResolver(tmp_path / "unused", {}),
                _forbid_remote,
                token_counter=lambda _: 7,
                clock=harness.clock,
                transport=httpx.MockTransport(respond),
            )
        )
    before = gateway.call

    async def synchronized_call(request: OrganRequest, **kwargs: Any) -> OrganResponse:
        if case == "queued" and request.organ_id == "vlm":
            await foreground.wait()
            queued.set()
        if request.organ_id == "planner" and not serial and case != "queued":
            await submitted.wait()
        if case == "tight" and request.organ_id == "replyer":
            reply_budget.limit = reply_budget.target = reply_budget.estimate(request)
        return await before(request, **kwargs)

    monkeypatch.setattr(gateway, "call", synchronized_call)

    now = 0.0

    async def progress(changed: asyncio.Event, remaining: float) -> bool:
        nonlocal now
        assert remaining == 2
        if case == "timeout":
            now += remaining
            return False
        now += 0.4
        release.set()
        await changed.wait()
        return True

    wait = MediaWaitBudget.wait

    async def observe(
        budget: MediaWaitBudget,
        ticket: RecognitionTicket | None,
        positions: Collection[Position],
        *,
        visual: bool,
        resolved: bool = False,
    ) -> WaitResult:
        if case == "queued" and not observed:
            foreground.set()
            await queued.wait()
        budget.clock = lambda: now
        budget.wait_for_change = progress
        outcome = await wait(budget, ticket, positions, visual=visual, resolved=resolved)
        observed.append((budget, visual, outcome))
        return outcome

    monkeypatch.setattr(MediaWaitBudget, "wait", observe)
    heart = Heartbeat(
        clock=harness.clock,
        timeline=harness.timeline,
        organs=gateway,
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(
            message_debounce_mode="off",
            planner_message_steering=False,
            inner_monologue_enabled=False,
            split_reply_enabled=False,
            qq_emoji_collection_enabled=False,
        ),
        serial_organ_calls=serial,
        permissions=PermissionChecker(harness.emergency_stop),
        emergency_stop=harness.emergency_stop,
        inbox_store=store,
        vision=VisionConfig(
            enabled=case not in ("direct-off", "direct-off-text"),
            background_descriptions=True,
            text_image_wait_seconds=0 if case == "zero" else 2,
        ),
    )
    if tight:
        monkeypatch.setattr(heart._conversation.delivery, "_reply_budget", lambda _: reply_budget)
    if case == "tight-initial":
        fit = reply_budget.fit

        def limit_to_original(request: OrganRequest, *args: Any, **kwargs: Any) -> OrganRequest:
            if reply_budget.limit is None:
                assert scene in request.prompt and "补充画面说明" in request.prompt
                stripped = kwargs["without_new_media"]()
                assert scene not in stripped.prompt
                reply_budget.limit = reply_budget.target = reply_budget.estimate(stripped)
            return fit(request, *args, **kwargs)

        monkeypatch.setattr(reply_budget, "fit", limit_to_original)

    sent = []
    heart.attach_channel("qq", sent.append)
    heart.set_inbox_route_filter(lambda key: key.recipient_id == "room")
    heart.update_available_organs(
        frozenset(models),
        vision_organs=frozenset(
            name for name, enabled in models.items() if enabled and name != "vlm"
        ),
    )

    async def read(_source: Perception, _attachment: MediaReference) -> tuple[bytes, str]:
        return image_bytes("green", size=(16, 8)), "image/png"

    heart.set_inbox_attachment_reader(read)
    heart.wake_up()
    try:
        original = "这是什么？[图片]是我写的"
        attachments = [MediaReference("image", "bird.png", case == "sticker")]
        components = [
            MessageComponent("text", 0, original),
            MessageComponent("image", 1, attachment_index=0),
        ]
        if case == "mixed":
            attachments.append(MediaReference("record", "sample.ogg"))
            components.extend(
                (
                    MessageComponent("record", 2, attachment_index=1),
                    MessageComponent(
                        "forward",
                        3,
                        "引用正文",
                        forward_preview="[合并转发] 浅滩",
                        forward_id="copy",
                    ),
                )
            )
        message = store.add(
            Perception(
                "qq",
                "owner",
                original,
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "room", "source"),
                attachments=tuple(attachments),
                components=tuple(components),
            )
        )
        assert message
        if case == "mixed":
            assert store.save_image_note(
                message.id, message.perception, 1, InboxImageNote("voice", voice)
            )
        async with asyncio.timeout(8):
            heart.on_inbox_message(message)
            await heart.beat()
            assert heart._thought is not None
            trace = heart._thought.round_trace
            assert trace is not None
            if case == "no-timing":
                trace.timing = None
            await heart.wait_for_thought()
            await heart.beat()
            release.set()
            await heart._wait_for_background_images()
            await heart.beat()
        assert [model for model, _, _ in seen] == ["planner"] * (1 + int(case == "tool")) + [
            "replyer"
        ]
        assert len(sent) == 1 and len(observed) == len(seen)
        assert all(budget is observed[0][0] for budget, _, _ in observed)
        waits = [outcome for _, _, outcome in observed if outcome.elapsed_ms]
        if case == "queued":
            assert observed[0][-1] == WaitResult("skipped", reason="not_admitted")
        if case in ("queued", "late", "both-visual", "serial", "zero", "tight-initial"):
            assert waits == []
        elif case == "timeout":
            assert waits == [WaitResult("timed_out", 2000)]
            assert observed[-1][-1].reason == "used"
        else:
            assert waits == [WaitResult("ready", 400)]
        assert [image_count for _, _, image_count in seen] == [
            int(models[model] and case != "direct-off") for model, _, _ in seen
        ]
        for model, text, _ in seen:
            assert original in text
            if case == "mixed":
                assert (text.count(voice), text.count("浅滩"), text.count("收件箱编号")) == (
                    1,
                    1,
                    1,
                )
            if model == "replyer":
                assert direction in text
            visible = (
                not tight
                and case not in ("both-visual", "zero", "serial", "timeout")
                and not (model == "planner" and (visual or case == "queued"))
            )
            assert text.count(scene) == int(visible)
        assert harness.ledger.tokens_used_in_month(harness.clock.now()) == 5 * (len(seen) + 1)
        if trace.timing is not None:
            attempts = [a.snapshot() for call in trace.timing.calls for a in call.media_attempts]
            assert len(attempts) == len(seen)
            assert sum(int(str(a["media_wait_ms"])) for a in attempts) == round(now * 1000)
            assert all(a["dispatched"] for a in attempts)
            for attempt, (_, text, count) in zip(attempts, seen, strict=True):
                assert attempt["images_sent"] == count
                if scene in text:
                    assert attempt["caption_origins"] == ["direct"]
                if tight:
                    assert attempt["caption_origins"] == []
                    assert "[图片]" in text
            if tight:
                assert reply_budget.limit is not None
                assert [d.task for d in heart._conversation.recall.status.dispatches] == [
                    "plan",
                    "reply",
                ]
        if case == "serial":
            assert all(item.reason == "serial" for _, _, item in observed)
        if visual:
            assert observed[0][-1].reason == "visual"
    finally:
        foreground.set()
        free.set()
        release.set()
        if blocker is not None:
            await blocker
        await heart.shut_down()
