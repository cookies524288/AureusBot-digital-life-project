"""用合成数据库验证启动只收尾原定但无回执的回复段（D154、D162）。"""

import asyncio
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from aureus.common import HeartbeatConfig, ManualClock
from aureus.heartbeat import heartbeat_lifecycle
from aureus.heartbeat.chat_history import ChatHistory
from aureus.heartbeat.conversation import _ReplyJob, _ThoughtOutcome
from aureus.heartbeat.events import (
    EVENT_MESSAGE,
    EVENT_REPLY_DELIVERED,
    EVENT_REPLY_DELIVERY_FAILED,
)
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.reply_outbox import EmojiReplyPart
from aureus.heartbeat.reply_records import (
    INTERNAL_REPLY_RECORD,
    PLANNED_REPLY_EMOJI,
    RECONCILED_REPLY,
    delivery_callbacks,
)
from aureus.memory.emoji_types import EmojiTags
from aureus.organs import OrganRequest, OrganResponse
from aureus.timeline import ActorType, TimelineDatabase, TimelineRecord, VisibilityScope
from tests.channels.test_qq_behavior_replay import START, open_replay
from tests.channels.test_qq_emoji_replay import receive_mention
from tests.channels.test_qq_runtime import ACCOUNT, GROUP
from tests.channels.test_sticker_play_replay import MEDIA, FollowupEmbedding, frame
from tests.heartbeat.test_main_loop import Factory

ROUTE = {"channel": "qq", "account_id": "1000", "message_type": "group", "recipient_id": "3200"}
BODY = "合成的草稿原句"


@pytest.fixture
def factory(tmp_path: Path) -> Iterator[Factory]:
    made = Factory(tmp_path / "reconciliation.db")
    yield made
    made.close()


def append_draft(
    timeline: TimelineDatabase, *, mixed: bool = False, nontext: bool = False, total: int = 1
) -> TimelineRecord:
    metadata = {**ROUTE, INTERNAL_REPLY_RECORD: True, "round_id": 42, "temporary_group_id": None}
    if total > 1:
        metadata["reply_segments"] = [f"{BODY}{index}" for index in range(1, total + 1)]
    if mixed:
        metadata[PLANNED_REPLY_EMOJI] = True
    if nontext:
        metadata["nontext_reply"] = True
    return timeline.append(
        EVENT_MESSAGE,
        "" if nontext else BODY,
        ActorType.ME,
        visibility=VisibilityScope.GROUP,
        metadata=metadata,
    )


@pytest.mark.asyncio
async def test_incomplete_draft_is_reconciled_on_startup(factory: Factory) -> None:
    before = factory.make()
    draft = append_draft(before.timeline, total=3)
    first, _ = delivery_callbacks(before.timeline, draft, "已发文字", 1)
    _, failed = delivery_callbacks(before.timeline, draft, "已报失败的文字", 2)
    first("7711")
    first("7711")
    failed("平台明确拒收第二段。")
    before.timeline.append(EVENT_MESSAGE, "普通事件，不参与收尾", ActorType.USER)
    original = before.all_records()
    before.timeline.close()

    factory.clock.advance(timedelta(minutes=11))
    after = factory.make()
    after.heartbeat.wake_up()
    assert after.all_records()[: len(original)] == original
    assert len(after.all_records()) == len(original) + 2  # 醒来、终态各一条。
    _, terminal = after.records(EVENT_REPLY_DELIVERY_FAILED)
    assert terminal.actor_type is ActorType.SYSTEM
    assert terminal.visibility is draft.visibility
    assert terminal.timestamp == factory.clock.now()
    assert terminal.content == "进程中断，未确认全部段。"
    assert terminal.metadata == {
        **ROUTE,
        "round_id": 42,
        "temporary_group_id": None,
        "reply_id": draft.id,
        RECONCILED_REPLY: True,
        "missing_segments": [3],
        "missing_nontext": False,
    }
    [delivered] = after.records(EVENT_REPLY_DELIVERED)
    history = ChatHistory(after.timeline, None, lambda _: True)
    assert await history.project(draft) is None
    conversation = ConversationKey("qq", "1000", "group", "3200")
    assert await history.pending(conversation, draft.visibility, 10) == []
    projected_text = await history.project(delivered)
    assert projected_text is not None and projected_text.content == "已发文字"
    projected_failure = await history.project(terminal)
    assert projected_failure is not None
    assert projected_failure.content == terminal.content
    assert projected_failure.metadata["delivery_status"] is True
    denied = ChatHistory(after.timeline, None, lambda _: False)
    assert await denied.project(terminal) is None
    await after.heartbeat.beat()
    assert not after.sent and not after.organs.requests
    after.timeline.close()

    factory.clock.advance(timedelta(minutes=20))
    again = factory.make()
    again.heartbeat.wake_up()
    assert again.records(EVENT_REPLY_DELIVERY_FAILED) == [original[2], terminal]
    assert again.records(EVENT_REPLY_DELIVERED) == [delivered]
    assert not again.sent


@pytest.mark.asyncio
async def test_run_reconciles_replies_off_the_event_loop(
    factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = factory.make(tick_interval_seconds=3600)
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    release = threading.Event()
    reconcile = heartbeat_lifecycle.reconcile_incomplete_replies

    def observe(timeline: TimelineDatabase, cutoff: datetime) -> None:
        loop.call_soon_threadsafe(started.set)
        assert release.wait(timeout=5), "核对期间核心事件循环无法继续运行"
        reconcile(timeline, cutoff)

    monkeypatch.setattr(heartbeat_lifecycle, "reconcile_incomplete_replies", observe)
    running = asyncio.create_task(harness.heartbeat.run())
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        harness.heartbeat.request_stop()
    finally:
        release.set()
        await asyncio.wait_for(running, timeout=5)


@pytest.mark.asyncio
@pytest.mark.parametrize(("age", "grace", "closed"), [(2, 3, False), (3, 3, False), (4, 3, True)])
async def test_incomplete_draft_grace_is_applied_only_on_startup(
    factory: Factory, age: int, grace: int, closed: bool
) -> None:
    before = factory.make()
    append_draft(before.timeline)
    before.timeline.close()
    factory.clock.advance(timedelta(minutes=age))

    after = factory.make(incomplete_reply_grace_minutes=grace)
    after.heartbeat.wake_up()
    assert bool(after.records(EVENT_REPLY_DELIVERY_FAILED)) is closed
    factory.clock.advance(timedelta(minutes=20))
    await after.heartbeat.beat()
    assert bool(after.records(EVENT_REPLY_DELIVERY_FAILED)) is closed
    assert not after.sent


@pytest.mark.parametrize(("accepted", "invalid"), [(1, 0), (1440, 1441)])
def test_incomplete_reply_grace_accepts_only_supported_minutes(accepted: int, invalid: int) -> None:
    assert HeartbeatConfig().incomplete_reply_grace_minutes == 10
    config = HeartbeatConfig(incomplete_reply_grace_minutes=accepted)
    assert config.incomplete_reply_grace_minutes == accepted
    with pytest.raises(ValidationError, match="incomplete_reply_grace_minutes"):
        HeartbeatConfig(incomplete_reply_grace_minutes=invalid)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kind", "extra", "closed_at_startup"),
    [
        ("legacy", "absent", False),
        ("legacy", "confirmed", False),
        ("mixed", "absent", True),
        ("mixed", "confirmed", False),
        ("mixed", "failed", False),
        ("nontext", "absent", True),
        ("nontext", "confirmed", False),
    ],
)
async def test_startup_checks_only_originally_recorded_parts(
    factory: Factory, kind: str, extra: str, closed_at_startup: bool
) -> None:
    before = factory.make()
    draft = append_draft(before.timeline, mixed=kind == "mixed", nontext=kind == "nontext")
    if kind != "nontext":
        confirm, _ = delivery_callbacks(before.timeline, draft, "已发文字", 1)
        confirm()
    confirm_extra, fail_extra = delivery_callbacks(before.timeline, draft, "一份表情或动作", None)
    if extra == "confirmed":
        confirm_extra()
    elif extra == "failed":
        fail_extra("平台明确拒收附带的表情。")
    failures_before = before.records(EVENT_REPLY_DELIVERY_FAILED)
    if kind == "mixed" and extra == "absent":
        history = ChatHistory(before.timeline, None, lambda _: True)
        projected = await history.project(draft)
        assert projected is not None and "表情待确认" in projected.content
        assert BODY not in projected.content
    before.timeline.close()
    factory.clock.advance(timedelta(minutes=11))

    after = factory.make()
    after.heartbeat.wake_up()
    failures = after.records(EVENT_REPLY_DELIVERY_FAILED)
    assert failures[: len(failures_before)] == failures_before
    if closed_at_startup:
        [terminal] = failures[len(failures_before) :]
        assert terminal.metadata["reply_id"] == draft.id
        assert terminal.metadata["missing_segments"] == []
        assert terminal.metadata["missing_nontext"] is True
    else:
        assert failures == failures_before
    assert not after.sent


@pytest.mark.asyncio
@pytest.mark.parametrize("planned", [True, False])
@pytest.mark.qq_integration
async def test_only_a_preselected_emoji_is_written_to_the_draft(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, planned: bool
) -> None:
    async with open_replay(
        tmp_path, monkeypatch, ManualClock(START), qq_test_group=str(GROUP)
    ) as replay:
        store = replay.core.emoji_store
        assert store is not None
        replay.planner.plan = {"reply": True, "intent": "回应群友的招呼"}
        entry = store.collect(MEDIA, description="挥手", register=True)
        assert entry.digest is not None
        emoji = EmojiReplyPart(entry.digest, before_text=True)
        flow = replay.core.heartbeat._conversation
        original = flow._finish_reply

        async def finish(
            job: _ReplyJob, outcome: _ThoughtOutcome, response: OrganResponse
        ) -> _ThoughtOutcome:
            result = await original(job, outcome, response)
            if planned:
                return replace(result, emoji=emoji)
            return replace(result, emoji_task=asyncio.create_task(asyncio.sleep(0, result=emoji)))

        monkeypatch.setattr(flow, "_finish_reply", finish)
        await receive_mention(replay, monkeypatch, 31, "合成群友打招呼")
        await replay.step()
        [draft] = [
            row for row in replay.records(EVENT_MESSAGE) if row.metadata.get(INTERNAL_REPLY_RECORD)
        ]
        assert (PLANNED_REPLY_EMOJI in draft.metadata) is planned
        assert draft.metadata["account_id"] == str(ACCOUNT)
        first = await frame(replay)
        if not planned:
            await replay.core.heartbeat._sticker_followups.wait()
            await replay.core.heartbeat.beat()
        second = await frame(replay)
        assert [first[0]["type"], second[0]["type"]] == (
            ["image", "text"] if planned else ["text", "image"]
        )
        receipts = replay.records(EVENT_REPLY_DELIVERED)
        assert all(row.metadata["reply_id"] == draft.id for row in receipts)
        assert [row.metadata.get("segment") for row in receipts] == (
            [None, 1] if planned else [1, None]
        )


@pytest.mark.asyncio
@pytest.mark.qq_integration
@pytest.mark.parametrize(
    ("mode", "platform_result"),
    [
        ("planned", "timeout"),
        ("planned", "ok"),
        ("planned", "failed"),
        ("optional", "timeout"),
        ("unmatched", "timeout"),
        ("discarded", "timeout"),
    ],
)
async def test_restarts_only_reconcile_a_late_emoji_adopted_from_the_plan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, platform_result: str
) -> None:
    clock = ManualClock(START)
    sends_emoji = mode in ("planned", "optional")
    interrupted = sends_emoji and platform_result == "timeout"
    missing_emoji = mode == "planned" and interrupted
    async with open_replay(tmp_path, monkeypatch, clock, emoji_followup_enabled=True) as replay:
        store, channel = replay.core.emoji_store, replay.core.qq
        assert store is not None and channel is not None
        entry = store.collect(MEDIA, description="高兴", register=True)
        replay.planner.plan = {"reply": True, "intent": "回应群友"}
        embedding = None
        if mode == "optional":
            assert entry.digest and store.fill_missing_tags(
                entry.digest, EmojiTags(("高兴",), ("挥手",))
            )
            embedding = FollowupEmbedding(replay)
            started, release = embedding.pending, embedding.release
        else:
            replay.planner.plan["select_emoji"] = {"emotion": "高兴", "before_text": False}
            started, release = asyncio.Event(), asyncio.Event()

        async def reply(request: OrganRequest) -> OrganResponse:
            if request.context.get("task") == "emoji":
                assert mode != "optional"
                started.set()
                await release.wait()
                result = '{"selected":0}' if mode == "unmatched" else '{"selected":1}'
                return OrganResponse("replyer", result)
            if mode != "optional":
                await started.wait()
            return OrganResponse("replyer", "太好了！")

        monkeypatch.setattr(replay.replyer, "process", reply)
        replay.fake.reply_with[:] = ["ok", platform_result]
        replay.fake.receipt_ids[:] = [7101, 7102]
        await receive_mention(replay, monkeypatch, 31, "合成群友打招呼")
        await replay.step()
        assert (await frame(replay))[0]["type"] == "text"
        if embedding:
            assert not embedding.queries
            clock.advance(timedelta(seconds=4))
            await replay.core.heartbeat.beat()
        await asyncio.wait_for(started.wait(), 2)
        if mode == "discarded":
            clock.advance(timedelta(minutes=1))
        release.set()
        heart = replay.core.heartbeat
        await heart._sticker_followups.wait()
        if embedding:
            assert embedding.queries == ["合成群友打招呼\n太好了！", "高兴"]
        await heart.beat()
        if interrupted:
            sent = await asyncio.wait_for(replay.fake.messages.get(), 2)
            assert sent["message"][0]["type"] == "image"
        elif sends_emoji:
            assert (await frame(replay))[0]["type"] == "image"
        else:
            assert replay.fake.messages.empty()
        [draft] = [row for row in replay.records() if row.metadata.get(INTERNAL_REPLY_RECORD)]
        assert PLANNED_REPLY_EMOJI not in draft.metadata
        delivered = replay.records(EVENT_REPLY_DELIVERED)
        assert len(delivered) == 1 + int(platform_result == "ok")
        assert all(row.metadata["reply_id"] == draft.id for row in delivered)
        assert {row.metadata.get("segment"): row.metadata["message_id"] for row in delivered} == (
            {1: "7101", None: "7102"} if platform_result == "ok" else {1: "7101"}
        )
        original_failures = replay.records(EVENT_REPLY_DELIVERY_FAILED)
        if platform_result == "failed":
            [failure] = original_failures
            assert failure.metadata["reply_id"] == draft.id
            assert failure.metadata.get("segment") is None
            assert not failure.metadata.get(RECONCILED_REPLY)
        else:
            assert original_failures == []
        history = ChatHistory(replay.core.timeline, None, lambda _: True)
        projected = await history.project(draft)
        if missing_emoji:
            assert projected is not None and "一份表情待确认" in projected.content
        else:
            assert projected is None
        database = tmp_path / "interrupted.db"
        with (
            closing(sqlite3.connect(replay.core.paths.database_file)) as source,
            closing(sqlite3.connect(database)) as snapshot,
        ):
            source.backup(snapshot)
        if interrupted:
            sending = tuple(channel._sending)
            for task in sending:
                task.cancel()
            await asyncio.gather(*sending, return_exceptions=True)

    factory = Factory(database)
    clock.advance(timedelta(minutes=11))
    try:
        after = factory.make(clock=clock)
        after.heartbeat.wake_up()
        failures = after.records(EVENT_REPLY_DELIVERY_FAILED)
        if missing_emoji:
            [failure] = failures
            assert failure.metadata["reply_id"] == draft.id
            assert failure.metadata["missing_segments"] == []
            assert failure.metadata["missing_nontext"] is True
            assert failure.metadata[RECONCILED_REPLY] is True
        else:
            assert failures == original_failures
        await after.heartbeat.beat()
        assert not after.sent
        assert after.records(EVENT_REPLY_DELIVERED) == delivered
        after.timeline.close()
        again = factory.make(clock=clock)
        again.heartbeat.wake_up()
        assert again.records(EVENT_REPLY_DELIVERY_FAILED) == failures
        assert not again.sent
    finally:
        factory.close()
