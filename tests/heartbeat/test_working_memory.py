"""工作记忆的滚动、全局焦点、恢复及心跳接入。"""

import asyncio
import json
import sqlite3
import threading
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from aureus.attention import WorkingMemory, summarize
from aureus.body import Body
from aureus.common import HeartbeatConfig, ManualClock
from aureus.heartbeat import Heartbeat, MessageRoute, Perception, TrustLevel
from aureus.heartbeat.chat_history import ChatHistory
from aureus.heartbeat.events import EVENT_CONTEXT_TRIMMED
from aureus.heartbeat.history_retention import HistoryRetention
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore
from aureus.identity import Identity
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from aureus.safety import EmergencyStop, PermissionChecker
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery, VisibilityScope
from aureus.timeline.platform_history import LegacyPlatformHistory
from aureus.web.timeline_api import register_timeline_routes
from tests.prompt_assertions import dialogue_text

NOW = datetime(2026, 11, 23, 12, tzinfo=UTC)


def _append(timeline: TimelineDatabase, text: str) -> None:
    timeline.append("message", text, ActorType.USER, visibility=VisibilityScope.USER_ONLY)


def cleanup_history(
    store: InboxStore, clock: ManualClock, message: InboxMessage | None = None
) -> None:
    """Confirm one real cleanup without advancing the simulated conversation clock."""
    if message is None:
        message = store.add(
            Perception(
                "qq",
                "sender",
                "old message",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "cleanup", str(store.global_history_revision())),
            )
        )
        assert message is not None
    store.mark_read([message.id])
    later = ManualClock(clock.now() + timedelta(days=1))
    retention = HistoryRetention(store, LegacyPlatformHistory(store.database_path), later, None)
    preview = retention.preview(
        message.conversation, message.perception.visibility, later.now().date()
    )
    assert preview is not None and preview.originals == 1
    retention.publish(preview)
    assert retention.confirm(preview, lambda: True) == "completed"


@pytest.mark.asyncio
async def test_draft_does_not_shrink_learning_window(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    timeline = TimelineDatabase(tmp_path / "aureus.db", clock)
    timeline.open()
    try:
        memory = WorkingMemory(
            timeline, HeartbeatConfig(working_memory_capacity=3, working_memory_retain=1)
        )
        memory.restore()
        _append(timeline, "第一位群友的样本")
        timeline.append(
            "message", "不会提前变成第二个样本", ActorType.ME, metadata={"outbox_internal": True}
        )
        _append(timeline, "第二位群友的样本")
        assert await memory.prepare(clock.now(), ModelPreference.PREFERRED) is None
        timeline.append("reply_delivered", "说出口后才算一次", ActorType.ME)
        batch = await memory.prepare(clock.now(), ModelPreference.PREFERRED)
        assert batch is not None
        assert [record.content for record in batch.trimmed] == [
            "第一位群友的样本",
            "第二位群友的样本",
        ]
    finally:
        timeline.close()


async def _summary(request: OrganRequest) -> OrganResponse:
    assert request.organ_id == "utils"
    content = json.loads(request.prompt)["经历"][0]["content"]
    return OrganResponse(request.organ_id, f"摘要：{content}")


@pytest.mark.asyncio
async def test_default_window_rolls_and_restores(tmp_path: Path) -> None:
    path = tmp_path / "aureus.db"
    clock = ManualClock(NOW)
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    _append(timeline, "迁移历史")
    memory = WorkingMemory(timeline, HeartbeatConfig())
    memory.restore()
    for index in range(49):
        _append(timeline, str(index))
    assert await memory.prepare(clock.now(), ModelPreference.PREFERRED) is None
    _append(timeline, "49")
    first = await memory.prepare(clock.now(), ModelPreference.PREFERRED)
    assert first is not None
    material = json.loads(first.requests[0][1].prompt)
    assert material["旧摘要"] == ""
    assert [entry["content"] for entry in material["经历"]] == list(map(str, range(30)))
    await memory.finish(await summarize(first, _summary), clock.now())
    data = json.loads((await memory.context(exclude=())).split("\n", 1)[1])
    assert data["滚动摘要"] == ["摘要：0"]
    assert [entry["content"] for entry in data["近期焦点"]] == list(map(str, range(30, 50)))
    timeline.close()

    timeline = TimelineDatabase(path, clock)
    timeline.open()
    try:
        restored = WorkingMemory(timeline, HeartbeatConfig())
        restored.restore()
        assert await restored.summaries() == {"all": "摘要：0"}
        for index in range(50, 80):
            _append(timeline, str(index))
        second = await restored.prepare(clock.now(), ModelPreference.PREFERRED)
        assert second is not None
        material = json.loads(second.requests[0][1].prompt)
        assert material["旧摘要"] == "摘要：0"
        assert [entry["content"] for entry in material["经历"]] == list(map(str, range(30, 60)))
    finally:
        timeline.close()


@pytest.mark.asyncio
async def test_prepare_builds_single_summary_request(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    timeline = TimelineDatabase(tmp_path / "aureus.db", clock)
    timeline.open()
    memory = WorkingMemory(
        timeline, HeartbeatConfig(working_memory_capacity=13, working_memory_retain=1)
    )
    memory.restore()
    groups = [f"群聊 {index}" for index in range(10)]
    for recipient in groups:
        timeline.append(
            "message",
            recipient,
            ActorType.PERSON,
            visibility=VisibilityScope.GROUP,
            metadata={
                "channel": "qq",
                "account_id": "bot",
                "message_type": "group",
                "recipient_id": recipient,
            },
        )
    _append(timeline, "用户的私事")
    timeline.append("agenda_due", "内部日程", ActorType.ME)
    _append(timeline, "保留的焦点")

    async def invalid(request: OrganRequest) -> OrganResponse:
        return OrganResponse(request.organ_id, " \n ")

    try:
        batch = await memory.prepare(clock.now(), ModelPreference.PREFERRED)
        assert batch is not None
        [(key, request)] = batch.requests
        assert key == "all"
        assert [item["content"] for item in json.loads(request.prompt)["经历"]] == [
            *groups,
            "用户的私事",
            "内部日程",
        ]
        assert "目标约 1000 字，最多 1600 字" in request.system_context
        assert "本分区" not in request.system_context
        await memory.finish(await summarize(batch, invalid), clock.now())
        assert await memory.summaries() == {}
        assert await memory.prepare(clock.now(), ModelPreference.PREFERRED) is None
        clock.advance(timedelta(minutes=5))
        assert await memory.prepare(clock.now(), ModelPreference.PREFERRED) == batch
        calls = []

        async def compress(request: OrganRequest) -> OrganResponse:
            calls.append(request)
            return await _summary(request)

        await memory.finish(await summarize(batch, compress), clock.now())
        assert calls == [request]
        assert await memory.summaries() == {"all": "摘要：群聊 0"}
    finally:
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid", ["", "摘" * 1601, None], ids=["empty", "too-long", "failed"])
async def test_legacy_summary_is_preserved_until_success(
    tmp_path: Path, invalid: str | None, caplog: pytest.LogCaptureFixture
) -> None:
    clock = ManualClock(NOW)
    timeline = TimelineDatabase(tmp_path / "aureus.db", clock)
    timeline.open()
    summaries = {"用户私聊": "旧" * 1200, "内部经历": "内部", "公开经历": "公开"}
    old = "\n\n".join(summaries.values())
    prior = timeline.append(
        "working_memory_checkpoint",
        "已有摘要",
        ActorType.ME,
        metadata={"through": 0, "summaries": summaries, "revisions": {"旧会话": 11}},
    )
    memory = WorkingMemory(
        timeline, HeartbeatConfig(working_memory_capacity=2, working_memory_retain=1)
    )
    memory.restore()
    _append(timeline, "本轮新约定")
    _append(timeline, "保留的焦点")

    async def invalid_result(request: OrganRequest) -> OrganResponse:
        if invalid is None:
            raise RuntimeError("模拟器官失败")
        return OrganResponse(request.organ_id, invalid)

    async def at_limit(request: OrganRequest) -> OrganResponse:
        return OrganResponse(request.organ_id, f" {'新' * 1600}\n")

    try:
        batch = await memory.prepare(clock.now(), ModelPreference.PREFERRED)
        assert batch is not None
        assert json.loads(batch.requests[0][1].prompt)["旧摘要"] == old
        await memory.finish(await summarize(batch, invalid_result), clock.now())
        if invalid is not None:
            reason = "empty" if not invalid else "too_long"
            assert f"through={batch.through} reason={reason} chars={len(invalid)}" in caplog.text
        assert await memory.summaries() == {"all": old}
        data = json.loads((await memory.context(exclude=())).split("\n", 1)[1])
        assert data["滚动摘要"] == [old]
        query = TimelineQuery(event_type="working_memory_checkpoint", latest=True, limit=1)
        assert timeline.query(query)[0].id == prior.id
        clock.advance(timedelta(minutes=5))
        assert await memory.prepare(clock.now(), ModelPreference.PREFERRED) == batch
        await memory.finish(await summarize(batch, at_limit), clock.now())
        assert await memory.summaries() == {"all": "新" * 1600}
        assert timeline.query(query)[0].metadata == {
            "through": batch.through,
            "summaries": {"all": "新" * 1600},
            "revision": None,
            "batch_after": 0,
        }
        assert timeline.get(prior.id) == prior
    finally:
        timeline.close()


@pytest.mark.asyncio
async def test_working_memory_summary_respects_configured_max_chars(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    timeline = TimelineDatabase(tmp_path / "aureus.db", clock)
    timeline.open()
    memory = WorkingMemory(
        timeline,
        HeartbeatConfig(
            working_memory_capacity=2,
            working_memory_retain=1,
            working_memory_summary_max_chars=1200,
        ),
    )
    memory.restore()
    _append(timeline, "第一条")
    _append(timeline, "第二条")

    async def over_limit(request: OrganRequest) -> OrganResponse:
        assert "目标约 750 字，最多 1200 字。" in request.system_context
        return OrganResponse(request.organ_id, "超" * 1201)

    async def at_limit(request: OrganRequest) -> OrganResponse:
        assert "目标约 750 字，最多 1200 字。" in request.system_context
        return OrganResponse(request.organ_id, "合" * 1200)

    try:
        batch = await memory.prepare(clock.now(), ModelPreference.PREFERRED)
        assert batch is not None
        assert batch.max_chars == 1200
        await memory.finish(await summarize(batch, over_limit), clock.now())
        assert await memory.summaries() == {}
        clock.advance(timedelta(minutes=5))
        retry_batch = await memory.prepare(clock.now(), ModelPreference.PREFERRED)
        assert retry_batch is not None and retry_batch == batch
        await memory.finish(await summarize(retry_batch, at_limit), clock.now())
        assert await memory.summaries() == {"all": "合" * 1200}
    finally:
        timeline.close()


@pytest.mark.asyncio
async def test_cleanup_invalidates_summary_and_in_flight_compression(
    tmp_path: Path,
) -> None:
    clock = ManualClock(NOW)
    path = tmp_path / "aureus.db"
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    store = InboxStore(path, clock)
    history = ChatHistory(timeline, store, lambda key: True)
    config = HeartbeatConfig(working_memory_capacity=2, working_memory_retain=1)
    memory = WorkingMemory(timeline, config)
    memory.revision = history.global_revision
    memory.restore()
    try:
        _append(timeline, "已压缩的经历")
        _append(timeline, "未压缩的经历")
        first = await memory.prepare(clock.now(), ModelPreference.PREFERRED)
        assert first is not None
        await memory.finish(await summarize(first, _summary), clock.now())
        assert await memory.summaries() == {"all": "摘要：已压缩的经历"}
        checkpoint_id = timeline.get_latest_id()
        _append(timeline, "下一批经历")
        pending = await memory.prepare(clock.now(), ModelPreference.PREFERRED)
        assert pending is not None
        pending_result = await summarize(pending, _summary)

        store.mark_recalled(ConversationKey("qq", "bot", "group", "another-group"), "withdrawn")
        assert await memory.summaries() == {"all": "摘要：已压缩的经历"}
        cleanup_history(store, clock)
        assert await memory.summaries() == {}
        assert "摘要：已压缩的经历" not in await memory.context(exclude=())
        assert await memory.finish(pending_result, clock.now()) == ()
        assert timeline.query(TimelineQuery(event_type="working_memory_checkpoint"))[-1].id == (
            checkpoint_id
        )

        restored = WorkingMemory(timeline, config)
        restored.revision = history.global_revision
        restored.restore()
        assert await restored.summaries() == {}
        rebuilt = await restored.prepare(clock.now(), ModelPreference.PREFERRED)
        assert rebuilt is not None
        assert json.loads(rebuilt.requests[0][1].prompt)["旧摘要"] == ""
        await restored.finish(await summarize(rebuilt, _summary), clock.now())
        assert await restored.summaries() == {"all": "摘要：未压缩的经历"}
    finally:
        timeline.close()


@pytest.mark.asyncio
async def test_legacy_summary_uses_first_restore_version(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    timeline = TimelineDatabase(tmp_path / "aureus.db", clock)
    timeline.open()
    config = HeartbeatConfig(working_memory_capacity=2, working_memory_retain=1)
    prior = timeline.append(
        "working_memory_checkpoint",
        "旧格式摘要",
        ActorType.ME,
        metadata={"through": 0, "summaries": {"内部经历": "甲", "用户私聊": "乙"}},
    )
    revision = 10
    memory = WorkingMemory(timeline, config)
    memory.revision = lambda: revision
    try:
        memory.restore()
        assert await memory.summaries() == {"all": "甲\n\n乙"}
        revision += 1
        assert await memory.summaries() == {}
        memory.restore()
        assert await memory.summaries() == {}
        _append(timeline, "可重新压缩")
        _append(timeline, "保留焦点")
        batch = await memory.prepare(clock.now(), ModelPreference.PREFERRED)
        assert batch is not None
        assert json.loads(batch.requests[0][1].prompt)["旧摘要"] == ""
        assert timeline.get(prior.id) == prior
    finally:
        timeline.close()


class _Organs:
    def __init__(self) -> None:
        self.requests: list[OrganRequest] = []
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def call(self, request: OrganRequest) -> OrganResponse:
        self.requests.append(request)
        if request.context.get("task") == "working_memory_summary":
            assert request.organ_id == "utils"
            self.started.set()
            await self.release.wait()
            sources = json.loads(request.prompt)["经历"]
            content = next(item["content"] for item in sources if item["type"] == "message")
            return OrganResponse(request.organ_id, f"摘要：{content}")
        if request.organ_id == "planner":
            from tests.planner_fixtures import plan_response

            return plan_response(request, {"reply": True, "intent": "回应", "length": "短"})
        return OrganResponse(request.organ_id, "收到。")


def _heartbeat(
    tmp_path: Path,
    clock: ManualClock,
    timeline: TimelineDatabase,
    config: HeartbeatConfig,
    organs: _Organs,
    inbox_store: InboxStore | None = None,
    *,
    body: Body | None = None,
) -> Heartbeat:
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        config=config,
        inbox_store=inbox_store,
        body=body,
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        identity=Identity.model_validate(
            {
                "facts": {"name": "测试助手", "birthday": "2026-11-23"},
                "user": {"name": "维护员"},
                "persona": {"immutable": "温和。"},
            }
        ),
        working_memory=WorkingMemory(timeline, config),
    )
    heart.attach_channel("web", lambda _: None)
    return heart


async def _assert_timeline_focus(
    heart: Heartbeat,
    timeline: TimelineDatabase,
    clock: ManualClock,
    boundary_id: int,
    capacity: int,
) -> None:
    app = FastAPI()

    async def signed_in() -> str:
        return "test-session"

    register_timeline_routes(
        app,
        timeline=timeline,
        heartbeat=heart,
        clock=clock,
        visibility=VisibilityScope.USER_ONLY,
        require_ready=signed_in,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        for params in ({}, {"limit": 1, "before_id": boundary_id, "types": "message"}):
            response = await client.get("/api/timeline", params=params)
            assert response.status_code == 200
            data = response.json()
            assert data["context"] == {
                "message_limit": capacity,
                "boundary_id": boundary_id,
                "working_memory": True,
            }
            assert data["summary"] == {"all": "摘要：已压缩的对话"}


@pytest.mark.asyncio
async def test_focus_boundary_reads_one_batch_off_loop_and_rechecks_permission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ManualClock(NOW)
    path = tmp_path / "aureus.db"
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    store = InboxStore(path, clock)
    config = HeartbeatConfig(working_memory_retain=2)
    heart = _heartbeat(tmp_path, clock, timeline, config, _Organs(), store)
    heart.wake_up()
    memory = heart._working_memory
    assert memory is not None
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    release = threading.Event()
    allowed = {"first", "second"}
    batches: list[list[str]] = []
    read = store.find_platform_messages

    def permits(key: ConversationKey) -> bool:
        assert asyncio.get_running_loop() is loop
        return key.recipient_id in allowed

    def blocked_read(
        requests: Iterable[tuple[ConversationKey, str]],
    ) -> dict[tuple[ConversationKey, str], InboxMessage]:
        items = list(requests)
        batches.append([key.recipient_id for key, _ in items])
        result = read(items)
        loop.call_soon_threadsafe(started.set)
        assert release.wait(timeout=5)
        return result

    try:
        identifiers = {}
        for group in ("first", "denied", "second"):
            original = store.add(
                Perception(
                    "qq",
                    "user",
                    group,
                    VisibilityScope.GROUP,
                    TrustLevel.VERIFIED_CONTACT,
                    route=MessageRoute("bot", "group", group, "same"),
                )
            )
            assert original is not None
            identifiers[group] = timeline.append(
                "message",
                group,
                ActorType.PERSON,
                visibility=VisibilityScope.GROUP,
                metadata=inbox_message_to_record(original).metadata,
            ).id
        _append(timeline, "最后一条本机发言")
        monkeypatch.setattr(heart._conversation.chat_history, "allows", permits)
        monkeypatch.setattr(store, "find_platform_messages", blocked_read)
        boundary = asyncio.create_task(memory.focus_boundary())
        try:
            await asyncio.wait_for(started.wait(), timeout=3)
            assert not boundary.done()
            allowed.remove("first")
        finally:
            release.set()
        assert await boundary == identifiers["second"]
        assert batches == [["first", "second"]]

        error = sqlite3.OperationalError("批读失败")

        def broken_read(requests: object) -> None:
            raise error

        monkeypatch.setattr(store, "find_platform_messages", broken_read)
        with pytest.raises(sqlite3.OperationalError) as raised:
            await memory.focus_boundary()
        assert raised.value is error
    finally:
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
async def test_project_many_checks_originals_and_reaction_targets_in_full_route(
    tmp_path: Path,
) -> None:
    clock = ManualClock(NOW)
    path = tmp_path / "aureus.db"
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    store = InboxStore(path, clock)
    history = ChatHistory(timeline, store, lambda _: True)
    try:
        original = store.add(
            Perception(
                "qq",
                "peer",
                "来信",
                VisibilityScope.PRIVATE,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "private", "peer", "in", "group"),
            )
        )
        assert original is not None
        incoming = inbox_message_to_record(original)
        for group in ("group", "other"):
            reply = store.add_delivered(
                Perception(
                    "qq",
                    "bot",
                    "回信",
                    VisibilityScope.PRIVATE,
                    TrustLevel.VERIFIED_CONTACT,
                    route=MessageRoute("bot", "private", "peer", "out", group),
                ),
                sender_name="bot",
            )
            assert reply is not None
        outgoing = incoming.model_copy(
            update={
                "event_type": "reply_delivered",
                "metadata": {**incoming.metadata, "message_id": "out"},
            }
        )
        reaction = incoming.model_copy(
            update={
                "metadata": {
                    **incoming.metadata,
                    "qq_social_notice": "reaction",
                    "quoted_message_id": "out",
                },
            }
        )
        hidden = [
            incoming.model_copy(update={"metadata": {**incoming.metadata, **changes}})
            for changes in (
                {"inbox_message_id": original.id + 1},
                {"message_id": "missing"},
                {"temporary_group_id": "other"},
                {"account_id": "other"},
                {"message_id": "out"},
                {"qq_social_notice": "reaction", "quoted_message_id": "in"},
            )
        ]
        hidden.append(incoming.model_copy(update={"visibility": VisibilityScope.GROUP}))
        records = [reaction, incoming, *hidden, outgoing, incoming]
        delivered = await history.project(outgoing)
        assert delivered is not None and delivered.event_type == "message"
        assert await history.project_many(records) == [reaction, incoming, delivered, incoming]
        store.mark_recalled(original.conversation, "out")
        assert await history.project_many(records) == [incoming, incoming]
        assert await history.project(reaction) is None
        store.mark_recalled(original.conversation, "in")
        assert await history.project_many(records) == []
    finally:
        timeline.close()


@pytest.mark.asyncio
async def test_summary_visible_in_every_conversation_with_route_local_dialogue(
    tmp_path: Path,
) -> None:
    clock = ManualClock(NOW)
    path = tmp_path / "aureus.db"
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    store = InboxStore(path, clock)
    config = HeartbeatConfig(working_memory_capacity=10, working_memory_retain=4)
    timeline.append(
        "working_memory_checkpoint",
        "总摘要",
        ActorType.ME,
        metadata={"through": 0, "summaries": {"all": "所有会话共享摘要"}, "revision": 0},
    )
    heart = _heartbeat(tmp_path, clock, timeline, config, _Organs(), store)
    heart.wake_up()
    memory = heart._working_memory
    assert memory is not None
    group = Perception(
        "qq",
        "peer",
        "群内原话",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "group", "group-one", "10"),
    )
    private = Perception(
        "qq",
        "peer",
        "私聊原话",
        VisibilityScope.PRIVATE,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "private", "peer", "11"),
    )
    owner = Perception(
        "web",
        "user",
        "维护员原话",
        VisibilityScope.USER_ONLY,
        TrustLevel.VERIFIED_USER,
    )
    try:
        _append(timeline, "早于近期焦点的本机发言")
        earlier_owner_id = timeline.get_latest_id()
        for source in (group, private):
            saved = store.add(source)
            assert saved is not None
            route = source.route
            assert route is not None
            timeline.append(
                "message",
                source.content,
                ActorType.PERSON,
                visibility=source.visibility,
                metadata={
                    "channel": source.channel,
                    "account_id": route.account_id,
                    "message_type": route.kind,
                    "recipient_id": route.recipient_id,
                    "message_id": route.message_id,
                    "inbox_message_id": saved.id,
                },
            )
        _append(timeline, owner.content)
        internal = timeline.append("agenda_due", "内部焦点", ActorType.ME)
        focus = await memory.dialogue_focus(exclude=())
        assert [record.content for record in focus] == [
            group.content,
            private.content,
            owner.content,
            internal.content,
        ]
        assert await memory.focus_boundary() == focus[0].id
        assert [record.id for record in await memory.dialogue_focus(exclude={internal.id})] == [
            earlier_owner_id,
            *(record.id for record in focus[:-1]),
        ]

        memory.note_nightly_reflection("当前有效的反思")
        for target in (group, private, owner):
            chat, material, _ = await heart._conversation._working_context(
                memory, target, set(), 10
            )
            expected_chat = (
                ["早于近期焦点的本机发言", owner.content] if target is owner else [target.content]
            )
            assert [record.content for record in chat] == expected_chat
            context = json.loads(material.split("\n", 1)[1])
            assert context["滚动摘要"] == ["所有会话共享摘要"]
            assert context["自主反思"] == "当前有效的反思"
            assert [item["content"] for item in context["近期焦点"]] == [
                record.content for record in focus if record.content != target.content
            ]
    finally:
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("interrupt", [False, True])
async def test_actual_planner_and_replyer_get_saved_summary(
    tmp_path: Path, interrupt: bool
) -> None:
    clock = ManualClock(NOW)
    timeline = TimelineDatabase(tmp_path / "aureus.db", clock)
    timeline.open()
    capacity = 6
    config = HeartbeatConfig(
        working_memory_capacity=capacity,
        working_memory_retain=3,
        recent_message_limit=3,
    )
    organs = _Organs()
    heart = _heartbeat(tmp_path, clock, timeline, config, organs)
    heart.update_available_organs(frozenset({"summarizer", "planner", "replyer"}))
    heart.wake_up()
    try:
        for text in ("已压缩的对话", "第一段旧对话", "第二段旧对话"):
            _append(timeline, text)
        _append(timeline, "压缩后剩下的第一条焦点")
        boundary_id = timeline.get_latest_id()
        _append(timeline, "压缩后剩下的第二条焦点")
        _append(timeline, "保留焦点的对话")
        latest_dialogue_id = timeline.get_latest_id()
        await heart._focus_memory.record_rule_items(
            timeline.query(TimelineQuery(event_type="message")),
            reason="test",
            scope_label="web",
            now=clock.now(),
        )
        await heart.beat()
        await asyncio.sleep(0)
        assert not organs.requests
        heart.update_available_organs(frozenset({"utils", "summarizer", "planner", "replyer"}))
        await heart.beat()
        await asyncio.wait_for(organs.started.wait(), 1)
        await heart.beat()
        assert await heart.working_memory_summaries() == {}
        if not interrupt:
            organs.release.set()
            assert heart._focus_compaction_task is not None
            await heart._focus_compaction_task
            await heart.beat()
            assert await heart.working_memory_summaries() == {"all": "摘要：已压缩的对话"}
            await _assert_timeline_focus(heart, timeline, clock, boundary_id, capacity)
            await heart.shut_down()
            timeline.close()
            timeline.open()
            heart = _heartbeat(tmp_path, clock, timeline, config, organs)
            heart.update_available_organs(frozenset({"planner", "replyer"}))
            heart.wake_up()
            await _assert_timeline_focus(heart, timeline, clock, latest_dialogue_id, capacity)
        assert heart.submit(
            Perception("web", "user", "请回我", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER)
        )
        await heart.beat()
        await heart.wait_for_thought()
        if interrupt:
            await heart.beat()
            await heart.wait_for_thought()
            assert await heart.working_memory_summaries() == {}
        requests = [req for req in organs.requests if req.organ_id in {"planner", "replyer"}]
        assert {req.organ_id for req in requests} == {"planner", "replyer"}
        assert all(
            ("摘要：已压缩的对话" in dialogue_text(req)) is not interrupt for req in requests
        )
        if not interrupt:
            for request in requests:
                text = dialogue_text(request)
                assert text.count("摘要：已压缩的对话") == 1
                assert "第一段旧对话" not in text
                assert "第二段旧对话" not in text
    finally:
        organs.release.set()
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
async def test_pending_replies_above_working_memory_capacity_drop_the_oldest(
    tmp_path: Path,
) -> None:
    """D146：每轮只把最新 capacity 条放进上下文，更早的丢弃出上下文，不排队到下一轮。"""
    clock = ManualClock(NOW)
    timeline = TimelineDatabase(tmp_path / "aureus.db", clock)
    timeline.open()
    config = HeartbeatConfig(
        working_memory_capacity=2,
        working_memory_retain=1,
    )
    organs = _Organs()
    inbox_store = InboxStore(tmp_path / "aureus.db", clock)
    heart = _heartbeat(tmp_path, clock, timeline, config, organs, inbox_store)
    heart.update_available_organs(frozenset({"planner", "replyer"}))
    heart.attach_channel("qq", lambda _: None)
    heart.wake_up()
    messages = [f"排队来信{index:02d}" for index in range(5)]
    try:
        for message in messages:
            saved = inbox_store.add(
                Perception(
                    "qq",
                    "user",
                    message,
                    VisibilityScope.GROUP,
                    TrustLevel.VERIFIED_CONTACT,
                    route=MessageRoute("bot", "group", "synthetic-group", f"id-{message}"),
                )
            )
            assert saved is not None
            heart._submit_inbox([saved])
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        await heart.wait_for_thought()
        key = ConversationKey("qq", "bot", "group", "synthetic-group")
        rows, _ = inbox_store.list_viewport_page(key)
        originals = [row for row in rows if row.direction == "incoming"]
        assert [row.perception.content for row in originals] == messages
        message_ids = [row.id for row in originals]
        [trimmed] = timeline.query(TimelineQuery(event_type=EVENT_CONTEXT_TRIMMED))
        assert trimmed.content == "超出工作记忆容量，未进入本轮"
        assert trimmed.visibility is VisibilityScope.GROUP
        assert trimmed.metadata == {
            "round_id": message_ids[-2],
            "trimmed_record_ids": message_ids[:-2],
        }
        assert not any(message in trimmed.content for message in messages)
        expected = [message_ids[-2:]]
        for organ_id in ("planner", "replyer"):
            requests = [request for request in organs.requests if request.organ_id == organ_id]
            assert [request.context["in_reply_to_inbox_ids"] for request in requests] == expected
            for request, batch in zip(requests, expected, strict=True):
                text = dialogue_text(request)
                assert all(row.perception.content in text for row in originals if row.id in batch)
                assert sum(message in text for message in messages) == 5
                assert "超出工作记忆容量，未进入本轮" not in text
        # 更早的 3 条已经丢弃出上下文，下一拍不会重新开始一轮。
        await heart.beat()
        await heart.wait_for_thought()
        assert len([request for request in organs.requests if request.organ_id == "planner"]) == 1
        assert len([request for request in organs.requests if request.organ_id == "replyer"]) == 1
    finally:
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
async def test_context_trimmed_event_uses_private_visibility_and_only_exceeds_platform_capacity(
    tmp_path: Path,
) -> None:
    clock = ManualClock(NOW)
    timeline = TimelineDatabase(tmp_path / "aureus.db", clock)
    timeline.open()
    config = HeartbeatConfig(working_memory_capacity=2, working_memory_retain=1)
    organs = _Organs()
    inbox_store = InboxStore(tmp_path / "aureus.db", clock)
    heart = _heartbeat(tmp_path, clock, timeline, config, organs, inbox_store)
    heart.update_available_organs(frozenset({"planner", "replyer"}))
    heart.attach_channel("qq", lambda _: None)
    heart.wake_up()
    messages = ["私聊甲", "私聊乙", "私聊丙"]
    try:
        for number, text in enumerate(messages):
            saved = inbox_store.add(
                Perception(
                    "qq",
                    "contact",
                    text,
                    VisibilityScope.USER_ONLY,
                    TrustLevel.VERIFIED_CONTACT,
                    route=MessageRoute("bot", "private", "contact", str(number)),
                )
            )
            assert saved is not None
            heart._submit_inbox([saved])
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        await heart.wait_for_thought()
        [trimmed] = timeline.query(TimelineQuery(event_type=EVENT_CONTEXT_TRIMMED))
        assert trimmed.visibility is VisibilityScope.USER_ONLY
        key = ConversationKey("qq", "bot", "private", "contact")
        first = inbox_store.find_platform_message(key, "0")
        assert first is not None and first.perception.content == messages[0]
        assert trimmed.metadata["trimmed_record_ids"] == [first.id]
        assert not any(text in trimmed.content for text in messages)
    finally:
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("page_size", [10, 50])
async def test_capacity_bounds_each_owner_batch_without_loss(
    tmp_path: Path, page_size: int
) -> None:
    """D453 gives every owner message one planning opportunity within capacity."""
    clock = ManualClock(NOW)
    timeline = TimelineDatabase(tmp_path / "aureus.db", clock)
    timeline.open()
    config = HeartbeatConfig(
        working_memory_capacity=50,
        working_memory_retain=20,
        viewport_page_size=page_size,
    )
    organs = _Organs()
    heart = _heartbeat(tmp_path, clock, timeline, config, organs)
    heart.update_available_organs(frozenset({"planner", "replyer"}))
    heart.wake_up()
    messages = [f"积压来信{index:02d}" for index in range(60)]
    try:
        for message in messages:
            assert heart.submit(
                Perception(
                    "web", "user", message, VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER
                )
            )
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        await heart.wait_for_thought()
        records = timeline.query(TimelineQuery(event_type="message"))
        message_ids = [record.id for record in records if record.content in messages]
        assert len(message_ids) == 60  # 丢弃不删除原件：时间线仍有全部 60 条
        expected = [message_ids[:50], message_ids[50:]]
        for organ_id in ("planner", "replyer"):
            requests = [request for request in organs.requests if request.organ_id == organ_id]
            assert [request.context["in_reply_to"] for request in requests] == expected
            for request, batch in zip(requests, (messages[:50], messages[50:]), strict=True):
                text = dialogue_text(request)
                missing = [message for message in batch if message not in text]
                assert not missing, (organ_id, missing)
            assert all(message not in dialogue_text(requests[0]) for message in messages[50:])
        # No third planning opportunity for either batch.
        await heart.beat()
        await heart.wait_for_thought()
        assert len([request for request in organs.requests if request.organ_id == "planner"]) == 2
        assert len([request for request in organs.requests if request.organ_id == "replyer"]) == 2
    finally:
        await heart.shut_down()
        timeline.close()
