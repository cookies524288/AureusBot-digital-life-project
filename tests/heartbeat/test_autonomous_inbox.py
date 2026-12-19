"""Autonomous inbox entry through the unified lobby."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from aureus.body import Body
from aureus.common import BodyConfig, BudgetCalendar, HeartbeatConfig, ManualClock
from aureus.heartbeat import Heartbeat, Perception, TrustLevel
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.perception import MessageRoute
from aureus.heartbeat.planner_navigation import (
    EnterConversation,
    EnterPlatformConversation,
    LobbyAction,
)
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.platform_directory import PlatformConversationEntry
from aureus.identity import Identity
from aureus.safety import EmergencyStop, Ledger, PermissionChecker
from aureus.timeline import TimelineDatabase, VisibilityScope
from tests.heartbeat.test_inbox_attention import Organs, _no_names

pytestmark = pytest.mark.asyncio


@asynccontextmanager
async def lobby(
    tmp_path: Path, *, enabled: bool = True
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
            lobby_idle_wakeup_minutes=1,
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
