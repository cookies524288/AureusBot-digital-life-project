"""Exercise D406 in the Planner lobby and proactive contact paths."""

import json
from contextlib import closing
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from aureus.common import HeartbeatConfig, InitiativeConfig, PeopleConfig
from aureus.heartbeat import MessageKind, MessageRoute, Perception, TrustLevel
from aureus.heartbeat.inbox_attention import InboxAttention
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.planner_navigation import ListConversations, ListPlatformConversations
from aureus.heartbeat.proactive_candidates import group_target
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.people import AffinityBook
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_initiative_flow import Env, env, finish
from tests.heartbeat.test_judging_flow import CALENDAR
from tests.heartbeat.test_residence import Organs, running_heart, save

__all__ = ["env"]

pytestmark = pytest.mark.asyncio


def _exchange(store: InboxStore, recipient: str, turns: int, *, kind: str = "group") -> Perception:
    route = MessageRoute("bot", kind, recipient, "0")
    first = Perception(
        "qq",
        "visitor" if kind == "group" else recipient,
        "Hello",
        VisibilityScope.GROUP if kind == "group" else VisibilityScope.PRIVATE,
        TrustLevel.VERIFIED_USER if recipient == "owner" else TrustLevel.VERIFIED_CONTACT,
        route,
    )
    assert store.add(first) is not None
    for number in range(1, turns + 1):
        message = replace(first, route=replace(route, message_id=str(number)))
        if number % 2:
            assert store.add_delivered(replace(message, sender_id="bot"), sender_name="Bot")
        else:
            assert store.add(message)
    return first


async def _empty_roster() -> list[tuple[str, str]]:
    return []


@pytest.mark.parametrize("enabled", [True, False])
async def test_quiet_lobby_lists_preferred_conversation_before_limit(
    tmp_path: Path, enabled: bool
) -> None:
    listed: list[str] = []

    class Browse(Organs):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") != "lobby":
                return await super().call(request)
            if not request.tool_history:
                assert ("优先考虑亲和度高的会话" in request.prompt) is enabled
                action = ToolCall("qq_list_conversations", "list", {"limit": 1})
            else:
                result = json.loads(request.tool_history[-1].results[0].content)
                [entry] = result["conversations"]
                assert entry.get("conversation_affinity") == (10 if enabled else None)
                assert ("会话亲和度 10" in result["screen"]) is enabled
                listed.append(entry["recipient_id"])
                action = ToolCall("stop", "rest", {})
            return OrganResponse("planner", "", tool_calls=(action,))

    config = HeartbeatConfig(conversation_affinity_enabled=enabled, lobby_idle_wakeup_minutes=1)
    async with running_heart(tmp_path, config, Browse()) as (heart, store, clock, sent):
        heart._navigation.register_qq("bot", _empty_roster, _empty_roster)
        heart.set_inbox_route_filter(lambda key: key.recipient_id != "disabled")
        for recipient, turns in (("familiar", 2), ("recent", 0), ("disabled", 4)):
            first = _exchange(store, recipient, turns)
            store.read_latest_and_clear(ConversationKey.from_perception(first), limit=10)
            clock.advance(timedelta(seconds=1))
        await heart.beat()
        clock.advance(timedelta(minutes=1))
        await heart.beat()
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        assert listed == ["familiar" if enabled else "recent"]
        assert not sent


async def test_priority_and_unread_stay_ahead_of_conversation_affinity(tmp_path: Path) -> None:
    async with running_heart(tmp_path, HeartbeatConfig(), Organs()) as (heart, store, clock, _):
        navigation = heart._navigation
        navigation.register_qq("bot", _empty_roster, _empty_roster)
        save(store, "priority", "Mention", mentioned=True)
        _exchange(store, "familiar", 1)
        clock.advance(timedelta(seconds=1))
        _exchange(store, "recent", 0)
        read = _exchange(store, "read", 2)
        store.read_latest_and_clear(ConversationKey.from_perception(read), limit=10)
        unscored = await navigation.directory.local_entries()
        assert all(entry.conversation_affinity is None for entry in unscored.values())
        result = await navigation.tool(ListPlatformConversations("qq", ListConversations()))
        assert isinstance(result, str)
        assert [
            (entry["recipient_id"], entry["conversation_affinity"])
            for entry in json.loads(result)["conversations"]
        ] == [("priority", 0), ("familiar", 5), ("recent", 0), ("read", 10)]


@pytest.mark.parametrize(
    ("enabled", "owner_turns", "threshold", "cooldown", "due", "expected"),
    [
        (True, 1, 55, False, False, "owner"),
        (True, 1, 30, False, False, "friend"),
        (True, 2, 30, False, False, "friend"),
        (True, 4, 30, False, False, "owner"),
        (True, 1, 55, True, False, "owner"),
        (True, 1, 30, False, True, "owner"),
        (False, 1, 30, False, False, "owner"),
    ],
)
async def test_real_outreach_respects_reasons_gates_and_affinity(
    env: Env,
    enabled: bool,
    owner_turns: int,
    threshold: int,
    cooldown: bool,
    due: bool,
    expected: str,
) -> None:
    rig = env.build(
        policy=InitiativeConfig(enabled=True, friend_min_affinity=threshold),
        heartbeat=HeartbeatConfig(
            inbox_attention_enabled=False, conversation_affinity_enabled=enabled
        ),
        due_reminder=due,
    )
    heart = rig.heartbeat
    heart.attach_channel("qq", rig.sent.append)
    path = env.path / "aureus.db"
    store = InboxStore(path, env.clock)
    heart._platform_inbox = InboxAttention(
        store,
        rig.timeline,
        env.people,
        (),
        enabled=False,
        read_limit=10,
        clock=env.clock,
        residence_seconds=0,
        mention_pull_enabled=False,
    )
    env.people.ensure_user("Owner", [("qq", "owner")])
    env.people.meet("qq", "friend")
    heart._last_user_contact = _exchange(store, "owner", owner_turns, kind="private")
    friend = _exchange(store, "friend", 3, kind="private")
    group = _exchange(store, "group", 2)
    for first in (heart._last_user_contact, friend, group):
        store.read_latest_and_clear(ConversationKey.from_perception(first), limit=10)
    await heart.beat()
    assert not heart.is_thinking
    env.clock.advance(timedelta(minutes=90))
    if expected == "friend" and owner_turns == 2:
        # A stale owner address must neither suppress the eligible friend nor share owner reasons.
        heart._last_user_contact = friend
        rig.timeline.append(
            "nightly_reflection",
            "主人专属分享",
            ActorType.ME,
            visibility=VisibilityScope.PRIVATE,
            metadata={"day": env.clock.now().date().isoformat()},
        )
    if cooldown:
        key = group_target(ConversationKey.from_perception(group))
        heart._initiative._update_target(key, last_sent_at=env.clock.now())
    with closing(
        AffinityBook(path, env.clock, PeopleConfig(), CALENDAR, min_confidence=0.5)
    ) as book:
        book.open()
        heart._affinity = heart._proactive._affinity = book
        assert await heart._maybe_start_initiative(forced_reasons=("Discuss the next event",))
        await finish(rig)
    [sent] = [item for item in rig.sent if item.kind is MessageKind.REPLY]
    assert sent.route is not None and sent.route.recipient_id == expected

    if expected == "friend":
        [draft] = [r for r in rig.records("message") if r.metadata.get("initiative")]
        assert draft.metadata["initiative_target"].startswith("friend:")
        assert draft.metadata["reasons"] == ["Discuss the next event"]
        assert not draft.metadata["to_user"]
        assert sent.confirm_delivery
        sent.confirm_delivery()
        await heart.flush_channel_records()
        assert not rig.records("proactive_shared")
