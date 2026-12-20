"""通过合成会话验证回复批次边界和回执语义。"""

import asyncio
from datetime import timedelta
from pathlib import Path

import pytest

from aureus.heartbeat.conversation import _ThoughtOutcome
from aureus.heartbeat.events import EVENT_PLANNING_INTERRUPTED, EVENT_TOOL_CALLED
from aureus.heartbeat.perception import MessageRoute, Perception, QQChatAction, TrustLevel
from aureus.heartbeat.planning import Commitment, Plan
from aureus.heartbeat.reply_outbox import EmojiReplyPart
from aureus.organs import OrganRequest, OrganResponse
from aureus.safety import CallRejectedError
from aureus.timeline import TimelineQuery, VisibilityScope
from aureus.timeline.focus_memory import TOOL_PROJECTION, ActivityKind
from tests.heartbeat.test_agenda_flow import Env
from tests.heartbeat.test_residence import (
    Organs,
    active_inbox,
    finish_round,
    immediate_config,
    running_heart,
    save,
)

pytestmark = pytest.mark.asyncio


async def test_incoming_message_records_the_cancelled_tool_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = immediate_config(planner_message_steering=True, planner_steering_max_interrupts=1)
    async with running_heart(tmp_path, config, Organs()) as (heart, store, _, sent):
        entered = asyncio.Event()

        async def hold_first_monologue(*_args: object) -> None:
            if not entered.is_set():
                entered.set()
                await asyncio.Future()

        monkeypatch.setattr(heart._conversation.feedback, "_record_monologue", hold_first_monologue)
        heart.on_inbox_message(save(store, "group", "问题", mentioned=True))
        await heart.beat()
        async with asyncio.timeout(3):
            await entered.wait()
            heart.on_inbox_message(save(store, "group", "补充"))
            await finish_round(heart)

        [interrupted] = heart._timeline.query(TimelineQuery(event_type=EVENT_PLANNING_INTERRUPTED))
        [tool] = interrupted.metadata["planner_tools"]
        assert (tool["action"], tool["status"]) == ("reply", "cancelled")
        assert interrupted.metadata["actions"] == [
            {"action": "reply", "status": "requested"},
            {"action": "reply", "status": "cancelled"},
        ]
        [event] = heart._timeline.query(
            TimelineQuery(event_type=EVENT_TOOL_CALLED, metadata={"status": "cancelled"})
        )
        assert event.metadata["tool"] == "reply" and event.id < interrupted.id
        assert event.visibility is VisibilityScope.PRIVATE
        await finish_round(heart)
        assert len(sent) == 1


async def test_active_residence_batch_respects_working_memory_capacity(tmp_path: Path) -> None:
    organs = Organs()
    config = immediate_config()
    async with running_heart(tmp_path, config, organs) as (heart, store, _, _):
        first = save(store, "group", "入场", mentioned=True)
        heart.on_inbox_message(first)
        await finish_round(heart)
        assert active_inbox(heart).active_conversation == first.conversation

        organs.wait = asyncio.Event()
        heart.on_inbox_message(save(store, "group", "思考中"))
        await heart.beat()
        await asyncio.wait_for(organs.entered.wait(), timeout=2)
        messages = [f"间隔消息 #{number:02d}" for number in range(60)]
        for start in range(0, len(messages), 15):
            for message in messages[start : start + 15]:
                heart.on_inbox_message(save(store, "group", message))
            await heart.beat()
        organs.wait.set()
        await heart.wait_for_thought()
        await finish_round(heart)

        originals = store.list_messages(first.conversation, limit=100)
        source_ids = {row.perception.content: row.id for row in originals}
        assert all(content in source_ids for content in messages)
        assert store.find_platform_message(first.conversation, messages[0]) is not None
        assert organs.plans[-1].context["in_reply_to_inbox_ids"] == [
            source_ids[content] for content in messages[-config.working_memory_capacity :]
        ]
        assert not list(heart._unanswered)


@pytest.mark.parametrize("resident", [False, True])
@pytest.mark.parametrize("completed", [False, True])
async def test_maintenance_captures_only_the_unfinished_tool_as_cancelled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, resident: bool, completed: bool
) -> None:
    async with running_heart(tmp_path, immediate_config(), Organs()) as (heart, store, _, sent):
        if resident:
            heart.on_inbox_message(save(store, "group", "入场", mentioned=True))
            await finish_round(heart)
            sent.clear()
        entered, release = asyncio.Event(), asyncio.Event()

        async def hold(*_args: object, **_kwargs: object) -> None:
            entered.set()
            try:
                await asyncio.Future()
            except asyncio.CancelledError:
                await release.wait()
                raise

        async def hold_tool(kind: ActivityKind, *_args: object, **_kwargs: object) -> None:
            if kind == TOOL_PROJECTION:
                await hold()

        if completed:
            monkeypatch.setattr(heart._focus_memory, "record_activity", hold_tool)
        else:
            monkeypatch.setattr(heart._conversation.feedback, "_record_monologue", hold)
        heart.on_inbox_message(save(store, "group", "问题", mentioned=not resident))
        await heart.beat()
        await asyncio.wait_for(entered.wait(), timeout=3)
        thought = heart._thought
        assert thought is not None and thought.round_trace is not None
        expected = "completed" if completed else "cancelled"
        try:
            heart.set_maintenance_paused(True)
            await heart.flush_channel_records()
            assert heart._maintenance_task is thought.task and not thought.task.done()
            assert thought.task.cancelling() == 1
            assert len(heart._unanswered) == int(not resident)
            query = TimelineQuery(event_type=EVENT_PLANNING_INTERRUPTED)
            [interrupted] = heart._timeline.query(query)
            [tool] = interrupted.metadata["planner_tools"]
            assert (tool["action"], tool["status"]) == ("reply", expected)
            assert [a["status"] for a in interrupted.metadata["actions"]] == ["requested", expected]
        finally:
            release.set()
            await asyncio.wait_for(asyncio.wait({thought.task}), timeout=3)
        await heart.beat()
        assert heart._timeline.query(query) == [interrupted]
        assert [a.status for a in thought.round_trace.actions] == ["requested", expected]
        assert not sent


async def test_budget_expires_while_recording_a_completed_reply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    organs = Organs()
    organs.stay = None
    config = immediate_config(planner_tool_budget_seconds=15.5)
    async with running_heart(tmp_path, config, organs) as (heart, store, _, sent):
        budget: asyncio.Timeout | None = None
        timeout = asyncio.timeout

        def track_budget(seconds: float | None) -> asyncio.Timeout:
            nonlocal budget
            timer = timeout(seconds)
            if seconds == config.planner_tool_budget_seconds:
                budget = timer
            return timer

        async def expire_during_activity(
            kind: ActivityKind, *_args: object, **_kwargs: object
        ) -> None:
            if kind == TOOL_PROJECTION and budget is not None and not budget.expired():
                budget.reschedule(asyncio.get_running_loop().time())
                await asyncio.Future()

        monkeypatch.setattr(asyncio, "timeout", track_budget)
        monkeypatch.setattr(heart._focus_memory, "record_activity", expire_during_activity)
        heart.on_inbox_message(save(store, "group", "问题", mentioned=True))
        await heart.beat()
        thought = heart._thought
        assert thought is not None and thought.round_trace is not None
        trace = thought.round_trace
        await heart.wait_for_thought()
        await heart.beat()
        assert len(organs.plans) == 1 and not sent
        assert [(item.action, item.status) for item in trace.actions] == [
            ("reply", "requested"),
            ("reply", "completed"),
            ("planner", "failed"),
        ]
        assert trace.timing is not None
        [tool] = trace.timing.tools_snapshot()
        assert tool["status"] == "completed"


@pytest.mark.parametrize(
    ("scenario", "reason"),
    [
        ("model-error", "规划调用失败"),
        ("target-missing", "目标不在本批"),
        ("gateway-rejected", "合成额度不足"),
        ("stop", ""),
    ],
)
async def test_multi_message_failure_records_interrupted_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scenario: str, reason: str
) -> None:
    organs = Organs()
    async with running_heart(tmp_path, immediate_config(), organs) as (heart, store, _, sent):
        heart.on_inbox_message(save(store, "group", "入场", mentioned=True))
        await finish_round(heart)
        sent.clear()

        if scenario == "target-missing":

            async def wrong_target(*args: object) -> _ThoughtOutcome:
                return _ThoughtOutcome(target_record_id=-1)

            monkeypatch.setattr(heart._conversation, "_think", wrong_target)
        elif scenario == "stop":
            organs.reply = False
        else:

            async def failed_model(request: OrganRequest) -> OrganResponse:
                if scenario == "gateway-rejected":
                    raise CallRejectedError(request.organ_id, reason)
                raise OSError("合成模型不可用")

            monkeypatch.setattr(organs, "call", failed_model)
        for text in ("问题一", "问题二"):
            heart.on_inbox_message(save(store, "group", text))
        await finish_round(heart)

        interrupted = heart._timeline.query(TimelineQuery(event_type="planning_interrupted"))
        if reason:
            [record] = interrupted
            assert len(record.metadata["in_reply_to_inbox_ids"]) == 2
            assert reason in record.content
        else:
            assert not interrupted
        assert not sent


@pytest.mark.parametrize("sticker", [True, False], ids=["sticker", "poke"])
@pytest.mark.parametrize("accepted", [True, False], ids=["delivered", "failed"])
async def test_nontext_reply_records_platform_delivery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sticker: bool, accepted: bool
) -> None:
    env = Env(tmp_path)
    rig, agenda, _ = env.build([])
    assert agenda is not None
    heart = rig.heartbeat
    assert heart._people is not None
    heart._people.ensure_user("阿明", [("qq", "owner")])
    plan = Plan(True, "回应", None, "", commit=Commitment("明天提醒", None))

    async def nontext(*args: object) -> _ThoughtOutcome:
        return _ThoughtOutcome(
            plan=plan,
            emoji=EmojiReplyPart("a" * 64) if sticker else None,
            qq_action=None if sticker else QQChatAction("poke", target_id="owner"),
        )

    monkeypatch.setattr(heart._conversation, "_think", nontext)
    heart.attach_channel("qq", rig.sent.append, confirms_delivery=True)
    try:
        assert heart.submit(
            Perception(
                "qq",
                "owner",
                "合成来信",
                VisibilityScope.USER_ONLY,
                TrustLevel.VERIFIED_USER,
                route=MessageRoute("bot", "private", "owner", "123"),
            )
        )
        await finish_round(heart)
        [message] = rig.sent
        assert not message.content and bool(message.emoji_digest) == sticker
        env.clock.advance(timedelta(seconds=3))
        if accepted:
            assert message.confirm_platform_delivery is not None
            message.confirm_platform_delivery("321")
        else:
            assert message.report_delivery_failure is not None
            message.report_delivery_failure("平台拒绝")
        await heart.beat()
        assert len(rig.records("reply_delivered")) == int(accepted)
        assert len(rig.records("reply_delivery_failed")) == int(not accepted)
        assert not agenda.open_items() and not rig.records("agenda_added")
    finally:
        await heart.shut_down()
        env.close()
