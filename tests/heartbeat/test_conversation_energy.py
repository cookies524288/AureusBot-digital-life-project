"""D56 admission across planning, generation and review in real conversation turns."""

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

import pytest

from aureus.body import Body
from aureus.common import BodyConfig, BudgetCalendar, HeartbeatConfig, ManualClock, SafetyConfig
from aureus.heartbeat import Heartbeat, MessageRoute, Perception, TrustLevel
from aureus.heartbeat.heartbeat_navigation import WEB_KEY
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.planner_navigation import EnterPlatformConversation
from aureus.heartbeat.platform_directory import PlatformConversationEntry
from aureus.identity import Identity
from aureus.organs import CallAttempt, CallPurpose, OrganBus, OrganRequest, OrganResponse
from aureus.safety import (
    EVENT_CALL_REJECTED,
    EmergencyStop,
    Ledger,
    PermissionChecker,
    SafetyGateway,
)
from aureus.timeline import TimelineDatabase, TimelineQuery, VisibilityScope
from tests.heartbeat.test_autonomous_inbox import GROUP
from tests.heartbeat.test_chat_capabilities import received
from tests.heartbeat.test_planning_flow import review_reply
from tests.planner_fixtures import plan_response

pytestmark = pytest.mark.asyncio

type Entry = Literal["followup", "wait", "web_wait", "open", "user", "group"]
MONTHLY_LIMIT = 10_000  # The clock is on the last day of the month.
CEILING = 8_500
COST = 200


@dataclass
class _Organ:
    organ_id: str
    admitted: list[OrganRequest]
    review: bool

    async def process(self, request: OrganRequest) -> OrganResponse:
        task = request.context["task"]
        self.admitted.append(request)
        if task == "plan":
            decision = {"reply": True, "intent": "Hello"}
            if len(request.context.get("in_reply_to_inbox_ids", ())) > 1:
                decision["target_record_id"] = request.context["in_reply_to_inbox_ids"][0]
            response = plan_response(request, decision)
        else:
            text = "Hello"
            if self.review and len(self.admitted) == 2:
                text = review_reply("<{sentinel}>{reason}</{sentinel}>")(request)
            response = OrganResponse(self.organ_id, text)
        response.attempts.append(CallAttempt("fake", "fake", COST, 0))
        return response


async def _start(heart: Heartbeat, store: InboxStore, clock: ManualClock, entry: Entry) -> None:
    nav = heart._navigation
    if entry in ("followup", "wait"):
        chat = heart._conversation.chat_plugins
        assert chat is not None and await chat.recheck(entry, received(store), 5)
        clock.advance(timedelta(seconds=5))
        await heart.beat()
    elif entry == "user":
        assert heart.submit(
            Perception(
                "terminal", "local", "Hello", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER
            )
        )
        await heart.beat()
    else:
        if entry == "group":
            row = store.add(GROUP)
            assert row is not None
            other = replace(
                GROUP, sender_id="other", route=MessageRoute("bot", "group", "room", "2")
            )
            assert store.add(other) is not None
            selected = PlatformConversationEntry(row.conversation, "room", unread_count=2)
        else:
            selected = PlatformConversationEntry(WEB_KEY, "Owner")
        if entry == "web_wait":
            nav.current = selected
            assert nav.wait_conversation(WEB_KEY, 5)
            clock.advance(timedelta(seconds=5))
        else:
            await nav.apply(EnterPlatformConversation(selected, 2))
        await nav.start()
    await heart.wait_for_thought()


async def _check_turn(
    tmp_path: Path,
    entry: Entry,
    used: int,
    purpose: CallPurpose,
    admitted_count: int,
    rejection: str = "",
    *,
    limit: int | None = MONTHLY_LIMIT,
    enabled: bool = True,
    review: bool = False,
) -> None:
    clock = ManualClock(datetime(2026, 11, 30, 12, tzinfo=UTC))
    calendar = BudgetCalendar(UTC)
    db = tmp_path / "aureus.db"
    ledger = Ledger(db, clock, calendar=calendar)
    timeline = TimelineDatabase(db, clock)
    ledger.open()
    timeline.open()
    store = InboxStore(db, clock)
    ledger.record("planner", [CallAttempt("fake", "fake", used, 0)])
    body = Body(
        BodyConfig(energy_enabled=enabled), limit, ledger, clock, calendar, timeline=timeline
    )
    if enabled and limit:
        assert body.read_energy().optional_ceiling == CEILING
    attempted: list[tuple[str, CallPurpose]] = []
    admitted: list[OrganRequest] = []

    class Gateway(SafetyGateway):
        def _admit(self, request: OrganRequest) -> None:
            attempted.append((request.context["task"], request.purpose))
            super()._admit(request)

    bus = OrganBus()
    for name in ("planner", "replyer"):
        bus.register(_Organ(name, admitted, review))
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    permissions = PermissionChecker(stop)
    config = SafetyConfig(monthly_token_limit=limit)
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=Gateway(bus, ledger, timeline, clock, config, permissions, energy_gate=body),
        body=body,
        inbox_store=store,
        config=HeartbeatConfig(message_debounce_mode="off"),
        emergency_stop=stop,
        permissions=permissions,
        timezone=UTC,
        identity=Identity.model_validate(
            {
                "facts": {"name": "Bot", "birthday": "2026-11-23"},
                "user": {"name": "Owner"},
                "persona": {"immutable": "Friendly."},
            }
        ),
    )
    for channel in ("qq", "web", "terminal"):
        heart.attach_channel(channel, lambda _: None)
    heart.set_inbox_route_filter(lambda _: True)
    heart.wake_up()
    try:
        await _start(heart, store, clock, entry)
        tasks = ["plan", "reply"] * (2 if review else 1)
        attempts = tasks[: admitted_count + bool(rejection)]
        assert [request.context["task"] for request in admitted] == tasks[:admitted_count]
        assert attempted == [(task, purpose) for task in attempts]
        if entry == "group":
            first, _ = admitted[0].context["in_reply_to_inbox_ids"]
            assert admitted[1].context["in_reply_to_inbox_ids"] == [first]
        assert ledger.tokens_used_in_day(clock.now()) == used + admitted_count * COST
        rejected = timeline.query(TimelineQuery(event_type=EVENT_CALL_REJECTED))
        assert [row.metadata["kind"] for row in rejected] == ([rejection] if rejection else [])
    finally:
        await heart.shut_down()
        ledger.close()
        timeline.close()


@pytest.mark.parametrize("entry", ["followup", "wait", "web_wait", "open"])
@pytest.mark.parametrize(
    ("used", "count"),
    [(8_299, 2), (8_300, 1), (8_400, 1), (8_500, 0)],
    ids=["below", "reach", "cross", "already_at"],
)
async def test_optional_turn_respects_daily_reserve(
    tmp_path: Path, entry: Entry, used: int, count: int
) -> None:
    rejection = "EnergyDepletedError" if count < 2 else ""
    await _check_turn(tmp_path, entry, used, CallPurpose.OPTIONAL, count, rejection)


@pytest.mark.parametrize("entry", ["user", "group"])
async def test_incoming_turn_keeps_reply_purpose(tmp_path: Path, entry: Entry) -> None:
    await _check_turn(tmp_path, entry, CEILING, CallPurpose.USER_REPLY, 2)


@pytest.mark.parametrize(("enabled", "limit"), [(False, MONTHLY_LIMIT), (True, None)])
async def test_optional_turn_without_daily_gate(
    tmp_path: Path, enabled: bool, limit: int | None
) -> None:
    await _check_turn(
        tmp_path, "open", CEILING, CallPurpose.OPTIONAL, 2, enabled=enabled, limit=limit
    )


@pytest.mark.parametrize("enabled", [True, False])
async def test_reply_still_obeys_monthly_limit(tmp_path: Path, enabled: bool) -> None:
    await _check_turn(
        tmp_path,
        "user",
        MONTHLY_LIMIT - COST,
        CallPurpose.USER_REPLY,
        1,
        "BudgetExceededError",
        enabled=enabled,
    )


async def test_optional_rewrite_rechecks_daily_reserve(tmp_path: Path) -> None:
    await _check_turn(
        tmp_path, "open", 8_000, CallPurpose.OPTIONAL, 3, "EnergyDepletedError", review=True
    )
