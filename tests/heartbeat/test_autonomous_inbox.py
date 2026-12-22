"""Autonomous inbox entry through the unified lobby."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest

from aureus.body import Body
from aureus.common import BodyConfig, BudgetCalendar, HeartbeatConfig, ManualClock
from aureus.heartbeat import Heartbeat, Perception, TrustLevel, thought_slot
from aureus.heartbeat.events import EVENT_REPLY_DELIVERED
from aureus.heartbeat.inbox_attention import InboxSelection
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore
from aureus.heartbeat.perception import MessageRoute
from aureus.heartbeat.planner_navigation import (
    EnterConversation,
    EnterPlatformConversation,
    LobbyAction,
)
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.platform_directory import ConversationKind, PlatformConversationEntry
from aureus.identity import Identity
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.safety import EmergencyStop, Ledger, PermissionChecker
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope
from tests.heartbeat.test_inbox_attention import Organs, _no_names

pytestmark = pytest.mark.asyncio


@asynccontextmanager
async def lobby(
    tmp_path: Path, *, enabled: bool = True, minutes: int = 1, patrol: int = 30
) -> AsyncIterator[tuple[Heartbeat, InboxStore, Organs, ManualClock, EmergencyStop]]:
    clock = ManualClock(datetime(2026, 11, 23, 10, tzinfo=UTC))
    database = tmp_path / "aureus.db"
    timeline = TimelineDatabase(database, clock)
    calendar = BudgetCalendar(UTC)
    ledger = Ledger(database, clock, calendar=calendar)
    timeline.open()
    ledger.open()
    store = InboxStore(database, clock)
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    organs = Organs()
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(
            {
                "facts": {"name": "Bot", "birthday": "2026-11-23"},
                "user": {"name": "Owner"},
                "persona": {"immutable": "Friendly."},
            }
        ),
        config=HeartbeatConfig(
            inbox_attention_enabled=enabled,
            unified_lobby_wakeup_enabled=True,
            lobby_idle_wakeup_minutes=minutes,
            inbox_idle_before_reading_seconds=patrol,
            message_debounce_mode="off",
        ),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
        body=Body(
            BodyConfig(sleep_enabled=False), None, ledger, clock, calendar, timeline=timeline
        ),
        timezone=UTC,
    )
    heart.attach_channel("qq", lambda _: None)
    heart._navigation.register_qq("bot", _no_names, _no_names)
    heart.wake_up()
    try:
        yield heart, store, organs, clock, stop
    finally:
        await heart.shut_down()
        ledger.close()
        timeline.close()


GROUP = Perception(
    "qq",
    "visitor",
    "ordinary message",
    VisibilityScope.GROUP,
    TrustLevel.VERIFIED_CONTACT,
    route=MessageRoute("bot", "group", "room", "1"),
)


@pytest.mark.parametrize("gate", ["disabled", "allowed", "platform", "muted", "halt"])
async def test_lobby_entry_rechecks_authorization(
    tmp_path: Path, gate: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with lobby(tmp_path, enabled=gate != "disabled") as (heart, store, organs, clock, stop):
        nav = heart._navigation
        message = store.add(GROUP)
        assert message is not None
        await nav.natural_lobby_wakeup()
        clock.advance(timedelta(minutes=1))
        await nav.natural_lobby_wakeup()
        assert nav.pending_lobby is not None
        action = await nav.tool(LobbyAction("exploration", topic="stars"))
        assert isinstance(action, Plan) and action.lobby_action is not None
        result = await nav.tool(EnterConversation(platform="qq", kind="group", recipient_id="room"))
        if gate == "disabled":
            assert isinstance(result, str)
            # A previously selected destination also has to pass the entry check.
            entry = EnterPlatformConversation(
                PlatformConversationEntry(message.conversation, "room"), 1
            )
        else:
            assert isinstance(result, Plan) and isinstance(
                result.navigation, EnterPlatformConversation
            )
            entry = result.navigation
        await nav.apply(entry)
        if gate == "platform":
            heart.set_inbox_route_filter(lambda _: False)
        if gate == "muted":
            monkeypatch.setattr(heart, "_session_enabled", lambda _: False)
        if gate == "halt":
            stop.engage()
        await nav.start()
        inbox = heart._platform_inbox
        assert inbox is not None
        if gate == "allowed":
            assert not store.list_unread_conversations()
            assert inbox.active_conversation == message.conversation
            await heart.wait_for_thought()
            assert any(request.context["task"] == "plan" for request in organs.requests)
        else:
            assert store.latest_unread(message.conversation, 1) == [message]
            assert inbox.active_conversation is None
            assert not heart.is_thinking and not heart._unanswered and not organs.requests


async def fatigue(heart: Heartbeat) -> None:
    for _ in range(4):
        heart._timeline.append(EVENT_REPLY_DELIVERED, "synthetic delivery", ActorType.ME)
    await heart._read_body()
    assert heart._reading is not None and heart._reading.fatigue.high


@pytest.mark.parametrize("path", ["patrol", "natural", "zero"])
async def test_fatigue_defers_autonomous_scan_until_recovery(
    tmp_path: Path, path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with lobby(tmp_path, minutes=0 if path == "zero" else 1) as (
        heart,
        store,
        organs,
        clock,
        _,
    ):
        nav = heart._navigation
        inbox = heart._platform_inbox
        assert inbox is not None
        await nav.natural_lobby_wakeup()
        await heart._maybe_select_inbox(inbox, had_thought=False)
        clock.advance(timedelta(minutes=1))
        message = store.add(GROUP)
        assert message is not None
        await fatigue(heart)
        with monkeypatch.context() as guard:
            guard.setattr(store, "list_unread_conversations", lambda: pytest.fail("idle scan"))
            guard.setattr(nav.directory, "local_entries", lambda **_: pytest.fail("lobby scan"))
            if path == "patrol":
                await heart._maybe_select_inbox(inbox, had_thought=False)
            else:
                await nav.natural_lobby_wakeup()
                if path == "zero":
                    assert nav.pending_lobby is None
                else:
                    assert nav.pending_lobby is not None
                    snapshot = await nav.render_lobby()
                    assert "未读 0 条" not in snapshot.body_text
                    action = await nav.tool(LobbyAction("exploration", topic="stars"))
                    assert isinstance(action, Plan) and action.lobby_action is not None
                    assert isinstance(
                        await nav.tool(
                            EnterConversation(platform="qq", kind="group", recipient_id="room")
                        ),
                        str,
                    )
                    nav.rest()
        assert store.latest_unread(message.conversation, 1) == [message]
        clock.advance(timedelta(minutes=2))
        await heart._read_body()
        assert heart._reading is not None and not heart._reading.fatigue.high
        await nav.natural_lobby_wakeup()
        assert nav.pending_lobby is not None
        plan = await nav.tool(EnterConversation(platform="qq", kind="group", recipient_id="room"))
        assert isinstance(plan, Plan) and isinstance(plan.navigation, EnterPlatformConversation)
        await nav.apply(plan.navigation)
        await nav.start()
        await heart.wait_for_thought()
        assert not store.list_unread_conversations()
        assert any(request.context["task"] == "plan" for request in organs.requests)


@pytest.mark.parametrize("kind", ["group", "private"])
async def test_fatigue_after_selection_preserves_unread(
    tmp_path: Path, kind: ConversationKind
) -> None:
    async with lobby(tmp_path) as (heart, store, organs, clock, _):
        nav = heart._navigation
        source = (
            GROUP
            if kind == "group"
            else replace(
                GROUP,
                visibility=VisibilityScope.PRIVATE,
                route=MessageRoute("bot", "private", "visitor", "1"),
            )
        )
        message = store.add(source)
        assert message is not None
        plan = await nav.tool(
            EnterConversation(
                platform="qq",
                kind=kind,
                recipient_id=message.conversation.recipient_id,
            )
        )
        assert isinstance(plan, Plan) and isinstance(plan.navigation, EnterPlatformConversation)
        await nav.apply(plan.navigation)
        await fatigue(heart)
        await nav.start()
        assert store.latest_unread(message.conversation, 1) == [message]
        assert not heart.is_thinking and not organs.requests
        assert heart._platform_inbox is not None and heart._platform_inbox.residence is None
        if kind == "private":
            store.add_delivered(
                replace(
                    source,
                    sender_id="bot",
                    route=MessageRoute("bot", "private", "visitor", "original"),
                ),
                sender_name="bot",
            )
            reply = store.add(
                replace(
                    source,
                    route=MessageRoute("bot", "private", "visitor", "reply"),
                    quoted_message_id="original",
                )
            )
            assert reply is not None
            heart.on_inbox_message(reply)
            await heart.beat()
            assert not store.list_unread_conversations()
            assert heart._unanswered and not heart.is_thinking
            assert heart._body is not None
            clock.advance(timedelta(seconds=heart._body.config.fatigue_batch_seconds))
            await heart.beat()
            await heart.wait_for_thought()
            assert any(request.context["task"] == "plan" for request in organs.requests)


@pytest.mark.parametrize("path", ["navigation", "legacy"])
async def test_fatigue_during_snapshot_prevents_confirmation(
    tmp_path: Path, path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with lobby(tmp_path) as (heart, store, organs, _, _):
        message = store.add(GROUP)
        assert message is not None
        key = message.conversation
        await heart._read_body()
        normal = heart._reading
        await fatigue(heart)
        high = heart._reading
        heart._reading = normal
        loop = asyncio.get_running_loop()
        latest = store.latest_unread

        def snapshot(conversation: ConversationKey, limit: int) -> list[InboxMessage]:
            rows = latest(conversation, limit)
            loop.call_soon_threadsafe(setattr, heart, "_reading", high)
            return rows

        monkeypatch.setattr(store, "latest_unread", snapshot)
        if path == "navigation":
            nav = heart._navigation
            await nav.apply(EnterPlatformConversation(PlatformConversationEntry(key, "room"), 1))
            await nav.start()
        else:

            async def selected() -> InboxSelection:
                return InboxSelection(key, 1)

            thought_slot.start(heart, selected(), name="inbox", strategy=heart._current_strategy())
            await heart.wait_for_thought()
            await heart._collect_finished_thought()
        assert heart._reading is high
        assert latest(key, 1) == [message]
        assert heart._platform_inbox is not None and heart._platform_inbox.residence is None
        assert not heart._unanswered and not organs.requests


def _schedule_lobby(
    monkeypatch: pytest.MonkeyPatch, organs: Organs, *, wait: bool = False
) -> list[str]:
    tasks: list[str] = []

    async def decide(request: OrganRequest) -> OrganResponse:
        tasks.append(request.context["task"])
        action = (
            ToolCall("wait", "pause", {"seconds": 180})
            if wait and len(tasks) == 1
            else ToolCall("stop", "rest", {})
        )
        return OrganResponse(request.organ_id, "", tool_calls=(action,))

    monkeypatch.setattr(organs, "call", decide)
    return tasks


async def _lobby_beats(heart: Heartbeat, count: int = 4) -> None:
    for _ in range(count):
        await heart.beat()
        if heart.is_thinking:
            await heart.wait_for_thought()


@pytest.mark.parametrize(("minutes", "patrol"), [(0, 60), (0, 0), (1, 60)])
async def test_stop_with_same_unread(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, minutes: int, patrol: int
) -> None:
    async with lobby(tmp_path, minutes=minutes, patrol=patrol) as (heart, store, organs, clock, _):
        tasks = _schedule_lobby(monkeypatch, organs)
        await heart.beat()
        first = store.add(GROUP)
        assert first and GROUP.route
        clock.advance(timedelta(seconds=60))
        await _lobby_beats(heart)
        assert tasks == ["lobby"]
        clock.advance(timedelta(seconds=60))
        await _lobby_beats(heart)
        assert tasks == ["lobby"] * (2 if minutes else 1)
        # Same count and timestamp, different original.
        store.mark_read([first.id])
        second = store.add(
            replace(
                GROUP,
                route=replace(GROUP.route, message_id="next"),
                source_timestamp=int(first.timestamp.timestamp()),
            )
        )
        assert second and second.id != first.id and second.timestamp == first.timestamp
        clock.advance(timedelta(seconds=60))
        await _lobby_beats(heart)
        assert tasks == ["lobby"] * (3 if minutes else 2)
        assert store.latest_unread(first.conversation, 1) == [second]


@pytest.mark.parametrize(("priority", "minutes"), [(False, 1), (False, 0), (True, 1)])
async def test_wait_outlasts_patrol(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, priority: bool, minutes: int
) -> None:
    async with lobby(tmp_path, minutes=minutes, patrol=60) as (heart, store, organs, clock, _):
        tasks = _schedule_lobby(monkeypatch, organs, wait=True)
        heart.attach_channel("web", lambda _: None)
        assert store.add(GROUP)
        nav = heart._navigation
        nav.open_lobby("合成等待")
        await _lobby_beats(heart)
        assert tasks == ["lobby"] and nav.remaining() == 180
        clock.advance(timedelta(seconds=60))
        if priority:
            assert heart.submit(
                Perception(
                    "web", "local", "priority", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER
                )
            )
            await _lobby_beats(heart, 1)
            assert tasks == ["lobby", "plan"]
            return
        await _lobby_beats(heart)
        assert tasks == ["lobby"] and nav.remaining() == 120
        clock.advance(timedelta(seconds=119, microseconds=999999))
        await _lobby_beats(heart)
        assert tasks == ["lobby"]
        clock.advance(timedelta(microseconds=1))
        await _lobby_beats(heart)
        assert tasks == ["lobby", "lobby"] and nav.lobby_due is None


@pytest.mark.parametrize("size", [0, 120])
async def test_unchanged_busy_group_does_not_rebuild_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, size: int
) -> None:
    async with lobby(tmp_path, minutes=0) as (heart, store, organs, clock, _):
        tasks = _schedule_lobby(monkeypatch, organs)
        await heart.beat()
        assert GROUP.route
        for i in range(size):
            assert store.add(replace(GROUP, route=replace(GROUP.route, message_id=str(i + 1))))
        await _lobby_beats(heart)
        expected = ["lobby"] if size else []
        assert tasks == expected
        counts = []
        for reader, name in (
            (store, "list_conversations"),
            (store.attention_queries, "list_mention_conversations"),
            (store, "list_unread_conversations"),
        ):
            probe = Mock(wraps=getattr(reader, name))
            monkeypatch.setattr(reader, name, probe)
            counts.append(probe)
        for _ in range(10):
            clock.advance(timedelta(seconds=6))
            await _lobby_beats(heart, 1)
        full, mentions, unread = [probe.call_count for probe in counts]
        assert full == mentions == 0 and unread <= 10 and tasks == expected, (
            full,
            mentions,
            unread,
            tasks,
        )


async def test_outgoing_and_recall_do_not_refresh_unread(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with lobby(tmp_path, minutes=0, patrol=0) as (heart, store, organs, _, _):
        tasks = _schedule_lobby(monkeypatch, organs)
        await heart.beat()
        first = store.add(GROUP)
        assert first and GROUP.route
        second = store.add(replace(GROUP, route=replace(GROUP.route, message_id="second")))
        assert second
        await _lobby_beats(heart)
        assert tasks == ["lobby"]
        sent = replace(GROUP, sender_id="bot", route=replace(GROUP.route, message_id="sent"))
        assert store.add_delivered(sent, sender_name="bot")
        await _lobby_beats(heart)
        assert tasks == ["lobby"]
        store.mark_recalled(first.conversation, "second")
        await _lobby_beats(heart)
        assert tasks == ["lobby"]
        assert store.latest_unread(first.conversation, 1) == [first]
