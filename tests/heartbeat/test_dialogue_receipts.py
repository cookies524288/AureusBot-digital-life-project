"""Drive QQ receipts independently from heartbeat persistence and later inbox traffic."""

import asyncio
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, timedelta
from pathlib import Path
from typing import Any, cast

import pytest

from aureus.body import Body
from aureus.channels.qq import QQChannel
from aureus.common import (
    BodyConfig,
    FeedbackConfig,
    HeartbeatConfig,
    HormonesConfig,
    InitiativeConfig,
    ManualClock,
    MoodConfig,
    QQConfig,
)
from aureus.common.write_queue import DatabaseWriteQueue
from aureus.feedback import PROACTIVE_CONTACT, FeedbackStore, Outcome
from aureus.feedback.store import SELF_TALK_CONTINUATION, STICKER_FOLLOWUP
from aureus.heartbeat import (
    Heartbeat,
    MessageRoute,
    OutgoingMessage,
    Perception,
    TrustLevel,
    heartbeat_flow,
)
from aureus.heartbeat.conversation_round import _Heard, _Thought, _ThoughtOutcome
from aureus.heartbeat.events import EVENT_HORMONE_TRIGGERED
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.proactive_candidates import group_target
from aureus.heartbeat.reply_outbox import EmojiReplyPart
from aureus.heartbeat.reply_records import DeliveryStamp
from aureus.hormones import Hormones
from aureus.mood import Mood
from aureus.organs import OrganResponse
from aureus.people import PeopleDirectory
from aureus.safety import EmergencyStop, Ledger, PermissionChecker
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery, VisibilityScope
from tests.heartbeat.test_agenda_flow import Env
from tests.heartbeat.test_agenda_flow import env as env
from tests.heartbeat.test_chat_capabilities import GROUP_KEY, NOW, received
from tests.heartbeat.test_judging_flow import CALENDAR, MONTHLY_LIMIT
from tests.heartbeat.test_main_loop import ScriptedOrgans, make_identity
from tests.heartbeat.test_tired_reminder import _raise_fatigue

pytestmark = pytest.mark.asyncio
WINDOW = 60


@pytest.fixture
def queue(tmp_path: Path) -> Iterator[DatabaseWriteQueue]:
    writes = DatabaseWriteQueue(tmp_path / "test.db")
    try:
        yield writes
    finally:
        writes.close()


async def send_followup(
    heartbeat: Heartbeat,
    inbox: InboxStore,
    clock: ManualClock,
    category: str,
    sent: list[OutgoingMessage],
    source: Perception,
) -> OutgoingMessage:
    if category == SELF_TALK_CONTINUATION:
        chat = heartbeat._conversation.chat_plugins
        assert chat is not None and await chat.recheck("followup", source, 300)
        clock.advance(timedelta(seconds=300))
        await heartbeat.beat()
        await heartbeat.wait_for_thought()
        await heartbeat.beat()
    else:
        original = inbox.last_incoming(GROUP_KEY)
        assert original is not None
        heard = _Heard(source, inbox_message_to_record(original), False)

        async def result() -> _ThoughtOutcome:
            return _ThoughtOutcome(
                response=OrganResponse("replyer", "好呀"),
                reply_segments=("好呀",),
                emoji_task=asyncio.create_task(asyncio.sleep(0, result=EmojiReplyPart("digest"))),
            )

        task = asyncio.create_task(result())
        await task
        await heartbeat._collect_outcome(_Thought(task, [heard], heartbeat._current_strategy()))
        text = sent.pop()
        assert text.confirm_platform_delivery is not None
        text.confirm_platform_delivery("text")
        await heartbeat.flush_channel_records()
        await heartbeat._sticker_followups.wait()
        await heartbeat.beat()
    [message] = sent
    assert bool(message.emoji_digest) == (category == STICKER_FOLLOWUP)
    return message


@pytest.mark.parametrize("category", [SELF_TALK_CONTINUATION, STICKER_FOLLOWUP])
@pytest.mark.parametrize("delay", [0, WINDOW, WINDOW + 1, None])
async def test_qq_followup_observes_only_responses_after_confirmation(
    tmp_path: Path, category: str, delay: int | None, queue: DatabaseWriteQueue
) -> None:
    clock = ManualClock(NOW)
    path = tmp_path / "test.db"
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    inbox = InboxStore(path, clock, write_queue=queue if category == STICKER_FOLLOWUP else None)
    feedback = FeedbackStore(path, FeedbackConfig(dialogue_feedback_window_seconds=WINDOW), clock)
    feedback.open()
    stop = EmergencyStop(tmp_path / "stop.json", clock)
    heartbeat = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=ScriptedOrgans(),
        identity=make_identity(),
        config=HeartbeatConfig(message_debounce_mode="off", typing_delay_enabled=False),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        timezone=UTC,
        inbox_store=inbox,
        feedback=feedback,
        initiative=InitiativeConfig(enabled=True, group_silent_minutes=5.0),
    )
    sent: list[OutgoingMessage] = []
    heartbeat.attach_channel("qq", sent.append, confirms_delivery=True)
    heartbeat.set_inbox_route_filter(lambda key: key == GROUP_KEY)
    heartbeat.wake_up()
    try:
        source = received(inbox)
        route = source.route
        assert route is not None
        outgoing = await send_followup(heartbeat, inbox, clock, category, sent, source)
        assert outgoing.confirm_platform_delivery is not None

        def reply(identifier: str) -> Perception:
            return replace(source, route=replace(route, message_id=identifier))

        assert inbox.add(reply("before"))
        outgoing.confirm_platform_delivery("confirmed")
        if delay is not None:
            clock.advance(timedelta(seconds=delay))
            assert inbox.add(reply("response"))
        else:
            assert inbox.add(replace(reply("sender"), sender_id="other"))
            assert inbox.add(replace(source, route=replace(route, account_id="other")))
            assert inbox.add(replace(source, route=replace(route, recipient_id="other")))
            assert inbox.add(reply("recalled"))
            inbox.mark_recalled(GROUP_KEY, "recalled")
            assert inbox.add_delivered(reply("outgoing"), sender_name="")
            assert inbox.archive(reply("notice"), sender_name="", conversation_name="", notice=True)
        outgoing.confirm_platform_delivery("duplicate")
        assert not feedback.pending_dialogue()
        clock.advance(timedelta(seconds=2))
        await heartbeat.flush_channel_records()
        [anchor] = timeline.query(TimelineQuery(event_type="dialogue_feedback_delivered"))
        [pending] = feedback.pending_dialogue()
        assert pending.source_id == anchor.id and pending.category == category
        await heartbeat.beat()
        if delay is None:
            assert feedback.pending_dialogue() == [pending]
            clock.advance(timedelta(seconds=WINDOW - 2))
            await heartbeat.beat()
        settled = feedback.get(pending.id)
        assert settled is not None
        assert settled.outcome is (Outcome.SUCCESS if delay in (0, WINDOW) else Outcome.FAILURE)
        await heartbeat.beat()
        assert feedback.confidence(category).samples == 1
    finally:
        await heartbeat.shut_down()
        feedback.close()
        timeline.close()


async def test_qq_captures_confirmation_before_typo_archive(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig, _, _ = env.build([])
    heartbeat = rig.heartbeat
    heartbeat.attach_channel("qq", rig.sent.append, confirms_delivery=True)
    channel = QQChannel(
        QQConfig(account_id="10000"), None, heartbeat, lambda _: False, clock=env.clock
    )
    socket = cast(Any, object())
    monkeypatch.setattr(channel._transport, "socket", socket)
    route = MessageRoute("10000", "private", "20000", "30000")
    peer = Perception(
        "qq", "20000", "Hi", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_CONTACT, route
    )
    record = rig.timeline.append("message", "Test", ActorType.ME, metadata={"channel": "qq"})
    seen: list[DeliveryStamp] = []
    after_archive: list[str] = []

    async def observe(stamp: DeliveryStamp) -> None:
        seen.append(stamp)

    async def confirm(*_args: object) -> dict[str, int]:
        return {"message_id": 42}

    async def archive(*_args: object) -> None:
        assert not after_archive
        env.clock.advance(timedelta(seconds=10))

    monkeypatch.setattr(channel._transport, "call", confirm)
    monkeypatch.setattr(channel, "_save_delivered", archive)
    assert heartbeat._send_reply_part(
        peer,
        "Test",
        record,
        False,
        1,
        None,
        on_receipt=lambda _, accepted: observe if accepted else None,
        on_platform_receipt=lambda _, message_id: after_archive.append(message_id),
    )
    before_archive = env.clock.now()
    [message] = rig.sent
    await channel._send(socket, message, route, None, None)
    assert after_archive == ["42"] and env.clock.now() > before_archive
    await heartbeat.flush_channel_records()
    assert seen == [DeliveryStamp(before_archive, None)]


async def test_local_followup_keeps_timeline_order(env: Env) -> None:
    rig, _, feedback = env.build([])
    dialogue = rig.heartbeat._dialogue_feedback
    assert dialogue is not None
    stamp = DeliveryStamp(env.clock.now(), None)
    window = feedback.dialogue_window_seconds
    assert window is not None
    env.clock.advance(timedelta(seconds=window + 1))

    async def incoming() -> None:
        await rig.timeline.async_append(
            "message",
            "Hello",
            ActorType.USER,
            "local",
            VisibilityScope.USER_ONLY,
            {"channel": "terminal", "trust": TrustLevel.VERIFIED_USER.value},
        )

    await incoming()
    await dialogue.delivered(
        SELF_TALK_CONTINUATION,
        channel="terminal",
        account_id=None,
        recipient=None,
        conversation_kind=None,
        person_account="local",
        visibility=VisibilityScope.USER_ONLY,
        stamp=stamp,
    )
    await dialogue.settle()
    [pending] = feedback.pending_dialogue()
    await incoming()
    await dialogue.settle()
    settled = feedback.get(pending.id)
    assert settled is not None and settled.outcome is Outcome.SUCCESS


async def _warm_group(
    heart: Heartbeat, inbox: InboxStore, sent: list[OutgoingMessage], organs: ScriptedOrgans
) -> None:
    """Four real turns build interest before an independently admitted continuation."""
    source = received(inbox, message="seed")
    assert source.route is not None
    for i, response in enumerate(("嗯。", "好呀。", "行。", "我听着。")):
        message = inbox.add(
            replace(
                source,
                route=replace(source.route, message_id=f"warm{i}"),
                mentioned=True,
                content=f"来信{i}",
            )
        )
        assert message is not None
        organs.outcomes.append(response)
        heart.on_inbox_message(message)
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        [reply] = sent
        assert reply.confirm_platform_delivery
        reply.confirm_platform_delivery(f"reply{i}")
        await heart.flush_channel_records()
        if heart._thought is not None:
            await heart.wait_for_thought()
            await heart.beat()
        assert sent == [reply]
        sent.clear()
    assert sum(request.context.get("task") == "reply" for request in organs.requests) == 4
    assert heartbeat_flow.expression(heart, GROUP_KEY).flow.high


@pytest.mark.parametrize(
    "case",
    [
        "early",
        "reverse",
        "late",
        "timeout",
        "other",
        "partial",
        "rejected",
        "restart",
        "delayed",
        "tired_timeout",
    ],
)
async def test_one_receipt_two_windows(tmp_path: Path, case: str) -> None:
    clock = ManualClock(NOW)
    path = tmp_path / "test.db"
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    people = PeopleDirectory(path, clock)
    people.open()
    people.ensure_user("owner", [("qq", "300")])
    inbox = InboxStore(path, clock)
    feedback = FeedbackStore(path, FeedbackConfig(dialogue_feedback_window_seconds=600), clock)
    feedback.open()
    stop = EmergencyStop(tmp_path / "stop.json", clock)
    sent: list[OutgoingMessage] = []
    joint = case == "tired_timeout"
    ledger = None
    if joint:
        case = "timeout"
        ledger = Ledger(path, clock, calendar=CALENDAR)
        ledger.open()
    organs = ScriptedOrgans()

    def wake() -> Heartbeat:
        heartbeat = Heartbeat(
            clock=clock,
            timeline=timeline,
            organs=organs,
            identity=make_identity(),
            config=HeartbeatConfig(
                message_debounce_mode="off", typing_delay_enabled=False, split_reply_enabled=True
            ),
            permissions=PermissionChecker(stop),
            emergency_stop=stop,
            timezone=UTC,
            inbox_store=inbox,
            feedback=feedback,
            people=people,
            body=Body(BodyConfig(), MONTHLY_LIMIT, ledger, clock, CALENDAR, timeline=timeline)
            if ledger
            else None,
            hormones=Hormones(HormonesConfig()),
            mood=Mood(MoodConfig()),
            initiative=InitiativeConfig(enabled=True, group_silent_minutes=5.0),
        )
        heartbeat.attach_channel("qq", sent.append, confirms_delivery=True)
        heartbeat.set_inbox_route_filter(lambda key: key == GROUP_KEY)
        heartbeat.wake_up()
        return heartbeat

    heartbeat = wake()
    try:
        if joint:
            await _warm_group(heartbeat, inbox, sent, organs)
        initial_calls = len(organs.requests)
        organs.outcomes.append("第一段///第二段")
        source = received(inbox)
        outgoing = await send_followup(
            heartbeat, inbox, clock, SELF_TALK_CONTINUATION, sent, source
        )
        assert outgoing.report_delivery_failure and outgoing.confirm_platform_delivery
        if case == "rejected":
            outgoing.report_delivery_failure("offline")
            await heartbeat.beat()
            await heartbeat.flush_channel_records()
            assert heartbeat._initiative.state.contacts_today == 0
            assert not feedback.pending_dialogue()
            return
        if joint:
            # Generate while splitting is permitted. Raise actual load before confirmation.
            before = heartbeat_flow.expression(heartbeat, GROUP_KEY)
            assert before.flow.high and not before.affect.fatigue_high
            assert before.max_segments(3) == 3 and outgoing.content == "第一段"
            _raise_fatigue(heartbeat)
            await heartbeat.beat()
            tired = heartbeat_flow.expression(heartbeat, GROUP_KEY)
            assert tired.affect.fatigue_high and tired.flow == before.flow
            assert tired.max_segments(3) == 1 and tired.pace(1) > 1
            assert not feedback.pending_dialogue()
        outgoing.confirm_platform_delivery("first")
        if case == "restart":
            await heartbeat.flush_channel_records()
            await heartbeat.shut_down()
            heartbeat = wake()
        clock.advance(timedelta(seconds=10))
        if case != "restart":
            await heartbeat.beat()
            second = sent[1]
            assert second.report_delivery_failure and second.confirm_platform_delivery
            if case == "partial":
                second.report_delivery_failure("offline")
            else:
                second.confirm_platform_delivery("second")
        await heartbeat.flush_channel_records()
        assert heartbeat._initiative.state.contacts_today == 1
        [anchor] = feedback.pending_dialogue()
        if joint:
            assert [item.content for item in sent] == ["第一段", "第二段"]
            assert heartbeat_flow.expression(heartbeat, GROUP_KEY).flow.level == pytest.approx(
                0.5 ** (310 / (60 * BodyConfig().flow_half_life_minutes))
            )
        assert outgoing.timeline_id is not None
        contact = feedback.find_by_source(PROACTIVE_CONTACT, outgoing.timeline_id)
        assert contact is not None
        dialogue = heartbeat._dialogue_feedback
        assert dialogue is not None
        if case in ("late", "timeout"):
            clock.advance(timedelta(seconds=589))
            await dialogue.settle()
            assert feedback.pending_dialogue() == [anchor]
            clock.advance(timedelta(seconds=1))
            await dialogue.settle()
            assert not feedback.pending_dialogue()
            if joint:
                assert feedback.confidence(PROACTIVE_CONTACT).samples == 0
                assert feedback.confidence(SELF_TALK_CONTINUATION).samples == 1
                adverse = heartbeat_flow.expression(heartbeat, GROUP_KEY).affect
                assert adverse.surprise == -0.4 and adverse.positive == 0.0
                assert adverse.negative >= 0.4 and not await heartbeat._surprised()
            if case == "late":
                clock.advance(timedelta(seconds=1))
        if case == "timeout":
            clock.advance(timedelta(hours=6))
            await heartbeat._initiative.settle_timeout(clock.now())
        else:
            route = source.route
            assert route is not None
            if case == "other":
                first = inbox.add(
                    replace(source, route=replace(route, message_id="other"), sender_id="401")
                )
                assert first is not None
                await heartbeat._initiative.note_user_message_async(
                    clock.now(), group_target(GROUP_KEY), original=first
                )
            response = inbox.add(replace(source, route=replace(route, message_id="answer")))
            assert response is not None
            if case != "reverse":
                await dialogue.settle()
            if case == "delayed":
                clock.advance(timedelta(hours=6))
                await heartbeat._initiative.settle_timeout(clock.now())
            elif case == "partial":
                await heartbeat.shut_down()
                heartbeat = wake()
            else:
                await heartbeat._initiative.note_user_message_async(
                    clock.now(), group_target(GROUP_KEY), original=response
                )
                if case == "reverse":
                    await dialogue.settle()
        assert feedback.confidence(PROACTIVE_CONTACT).samples == 1
        assert feedback.confidence(SELF_TALK_CONTINUATION).samples == 1
        outcomes = [feedback.get(key) for key in (contact.id, anchor.id)]
        assert [item.outcome for item in outcomes if item] == [
            Outcome.FAILURE if case == "timeout" else Outcome.SUCCESS,
            Outcome.FAILURE if case in ("late", "timeout") else Outcome.SUCCESS,
        ]
        mood = await heartbeat._async_read_mood(None, viewer_is_user=True)
        assert mood is not None and heartbeat._hormones is not None
        count = 2 if case in ("late", "timeout", "other") else 1
        events = timeline.query(TimelineQuery(event_type=EVENT_HORMONE_TRIGGERED))
        assert len(events) == 2 * count
        assert sum(event.metadata["kind"] == "surprise" for event in events) == count
        assert all(event.visibility is VisibilityScope.PRIVATE for event in events)
        expected = {
            "late": 0.175 - 0.20 * 2 ** (-1 / MoodConfig().half_life_seconds),
            "timeout": -0.30,
            "other": 0.35,
            "delayed": 0.175 / 2,
        }.get(case, 0.175)
        assert [r.context.get("task") for r in organs.requests[initial_calls:]] == ["plan", "reply"]
        assert mood.valence == pytest.approx(expected)
        live_levels = heartbeat._hormone_levels(())
        if joint:
            assert heartbeat_flow.expression(heartbeat, GROUP_KEY).affect.surprise == -0.4
            assert {event.metadata["feedback_id"] for event in events} == {contact.id, anchor.id}
        await heartbeat.shut_down()
        heartbeat = wake()
        assert await heartbeat._async_read_mood(None, viewer_is_user=True) == mood
        if joint:
            replay = heartbeat_flow.expression(heartbeat, GROUP_KEY)
            assert replay.affect.surprise == -0.4 and replay.affect.positive == 0.0
            assert replay.flow.level == 0 and not heartbeat._flow.active()
            assert heartbeat._hormone_levels(()) == live_levels
            assert len(timeline.query(TimelineQuery(event_type=EVENT_HORMONE_TRIGGERED))) == 4
        assert heartbeat._initiative.state.contacts_today == 1
        assert feedback.confidence(PROACTIVE_CONTACT).samples == 1
        assert feedback.confidence(SELF_TALK_CONTINUATION).samples == 1
    finally:
        await heartbeat.shut_down()
        if ledger:
            ledger.close()
        feedback.close()
        people.close()
        timeline.close()
