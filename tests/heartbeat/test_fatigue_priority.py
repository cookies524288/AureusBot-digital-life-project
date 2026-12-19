"""H03: priority intake must survive fatigue without elevating QQ group trust."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from aureus.attention.inbox import Priority
from aureus.body import Body
from aureus.common import BodyConfig, BudgetCalendar, HeartbeatConfig, ManualClock
from aureus.heartbeat import Heartbeat, Perception, TrustLevel
from aureus.heartbeat.events import EVENT_REPLY_DELIVERED
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.maintainer_commands import accept_qq_command, local_maintainer
from aureus.heartbeat.perception import MessageRoute
from aureus.identity import Identity
from aureus.people import PeopleDirectory
from aureus.safety import EmergencyStop, Ledger, PermissionChecker
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope
from tests.heartbeat.test_inbox_attention import Organs
from tests.prompt_assertions import dialogue_text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("case", "override"),
    [
        ("owner", True),
        ("mixed", True),
        ("owner", False),
        ("mixed", False),
        ("ordinary", True),
        ("mention", True),
        ("special", True),
        ("quote", True),
    ],
)
async def test_fatigued_group_intake(tmp_path: Path, case: str, override: bool) -> None:
    clock = ManualClock(datetime(2026, 11, 23, 10, tzinfo=UTC))
    database = tmp_path / "aureus.db"
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    calendar = BudgetCalendar(UTC)
    ledger = Ledger(database, clock, calendar=calendar)
    ledger.open()
    people = PeopleDirectory(database, clock)
    people.open()
    people.ensure_user("Owner", [("qq", "owner")])
    friend = people.meet("qq", "friend")
    timeline.append(
        "special_contact_changed",
        "Follow",
        ActorType.ME,
        metadata={"person_id": friend.id, "add": True},
    )
    store = InboxStore(database, clock)
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    organs = Organs()
    organs.plan = '{"reply":false,"intent":"silent"}'
    config = BodyConfig(stress_enabled=False, fatigue_batch_user_override=override)
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(
            {
                "facts": {"name": "Bot", "birthday": "2026-11-23"},
                "user": {"name": "Owner", "accounts": [{"platform": "qq", "id": "owner"}]},
                "persona": {"immutable": "Calm."},
            }
        ),
        config=HeartbeatConfig(message_debounce_mode="off"),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
        people=people,
        body=Body(config, None, ledger, clock, calendar, timeline=timeline),
    )
    heart.attach_channel("qq", lambda _: None)

    async def groups(_: Perception) -> list[tuple[str, str]]:
        return []

    heart.set_chat_group_reader(groups, is_owner=lambda sender: sender == "owner")
    heart.wake_up()
    try:
        for _ in range(6):
            timeline.append(EVENT_REPLY_DELIVERED, "Synthetic delivery", ActorType.ME)
        bound = case in ("owner", "mixed")
        sender = "owner" if bound else "friend" if case == "special" else "visitor"
        source = Perception(
            "qq",
            sender,
            "fresh group input",
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("bot", "group", "room", "incoming"),
            mentioned=case == "mention",
            quoted_message_id="original" if case == "quote" else None,
        )
        if case == "quote":
            store.add_delivered(
                replace(
                    source,
                    sender_id="bot",
                    content="prior reply",
                    quoted_message_id=None,
                    route=MessageRoute("bot", "group", "room", "original"),
                ),
                sender_name="Bot",
            )
        if case == "mixed":
            earlier = store.add(
                replace(
                    source,
                    sender_id="visitor",
                    content="earlier group input",
                    route=MessageRoute("bot", "group", "room", "earlier"),
                )
            )
            assert earlier is not None
            heart.on_inbox_message(earlier)
        message = store.add(source)
        assert message is not None
        heart.on_inbox_message(message)
        assert store.list_unread(message.conversation)
        inbox = heart._platform_inbox
        assert inbox is not None
        await heart._take_inbox_priority(inbox)
        await heart._take_in_perceptions()
        if case == "ordinary":
            await heart.beat()
            assert store.list_unread(message.conversation) == [message]
            assert not heart.is_thinking
            return
        assert not store.list_unread(message.conversation)
        first = heart._unanswered.peek_first()
        assert first is not None and first.perception.sender_id == sender
        assert not first.is_user
        assert first.perception.trust is TrustLevel.VERIFIED_CONTACT
        assert first.perception.visibility is VisibilityScope.GROUP
        assert not local_maintainer(first.perception)
        assert not accept_qq_command(heart, replace(first.perception, content="/clear_soft"))
        if bound:
            private = replace(
                first.perception,
                content="/clear_soft",
                route=MessageRoute("bot", "private", "owner", "command"),
                trust=TrustLevel.VERIFIED_USER,
                visibility=VisibilityScope.USER_ONLY,
            )
            assert accept_qq_command(heart, private)
        expected = Priority.USER if bound else Priority.MENTION
        assert first.priority is expected
        assert heart._reply_priority(first.perception, people.find("qq", sender)) is expected
        await heart.beat()
        assert heart._reading and heart._reading.fatigue.high
        if not (bound and override):
            assert not heart.is_thinking
            assert heart._unanswered.peek_first() is first
            clock.advance(timedelta(seconds=config.fatigue_batch_seconds))
            await heart.beat()
        assert heart.is_thinking
        await heart.wait_for_thought()
        plans = [request for request in organs.requests if request.context.get("task") == "plan"]
        assert len(plans) == 1
        text = dialogue_text(plans[0])
        assert source.content in text
        if case == "mixed":
            assert "earlier group input" in text
    finally:
        await heart.shut_down()
        people.close()
        ledger.close()
        timeline.close()
