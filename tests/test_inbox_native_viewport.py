"""验证心跳窗口的原件顺序、分页游标与普通回复历史。"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio

from aureus.common import HeartbeatConfig, ManualClock
from aureus.heartbeat import Heartbeat
from aureus.heartbeat.conversation_round import _Heard
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.navigation_enter import enter
from aureus.heartbeat.navigation_refresh import refresh_latest_page
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel
from aureus.heartbeat.planner_navigation import EnterPlatformConversation
from aureus.heartbeat.platform_directory import PlatformConversationEntry
from aureus.identity import Identity
from aureus.people import PeopleDirectory
from aureus.safety import EmergencyStop, PermissionChecker
from aureus.timeline import TimelineDatabase, VisibilityScope
from tests.heartbeat.test_judging_flow import ScriptedOrgans


@pytest_asyncio.fixture
async def room(tmp_path: Path):
    clock = ManualClock(datetime(2026, 12, 10, tzinfo=UTC))
    path = tmp_path / "room.db"
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    store = InboxStore(path, clock)
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    organs = ScriptedOrgans(None)
    people = PeopleDirectory(path, clock)
    people.open()
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(
            {
                "facts": {"name": "助手", "birthday": "2000-01-01"},
                "user": {"name": "维护者"},
                "persona": {"immutable": "温和。"},
            }
        ),
        config=HeartbeatConfig(viewport_page_size=10, message_debounce_mode="off"),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
        people=people,
    )
    heart.attach_channel("qq", lambda _: None)
    heart.set_inbox_route_filter(lambda _: True)
    heart.wake_up()
    key = ConversationKey("qq", "bot", "group", "room")
    entry = PlatformConversationEntry(key, "测试群")
    try:
        yield heart, store, clock, entry, organs
    finally:
        await heart.shut_down()
        timeline.close()
        people.close()


def message(number: int, timestamp: int | None = None) -> Perception:
    return Perception(
        "qq",
        "guest",
        f"原件{number:02}",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "group", "room", f"id-{number}"),
        source_timestamp=timestamp,
    )


@pytest.mark.asyncio
async def test_navigation_pages_and_refresh_follow_inbox_sequence(room) -> None:
    heart, store, clock, entry, _ = room
    navigation = heart._navigation
    navigation.current = entry
    rows = [store.add(message(i)) for i in range(14)]
    outgoing = store.add_delivered(message(14), sender_name="助手")
    store.mark_recalled(entry.key, "id-12")
    page = await navigation.pages.conversation_page(entry.key)
    assert [r.id for r in page.messages] == [r.id for r in (*rows[4:12], rows[13], outgoing)]
    assert page.has_older and all(r.id > 0 for r in page.messages)
    older, _ = await navigation.navigate_page("older")
    assert [r.id for r in older.messages] == [r.id for r in rows[:4]]
    delayed = store.add(message(15, int((clock.now() - timedelta(hours=2)).timestamp())))
    latest, _ = await navigation.navigate_page("latest")
    await refresh_latest_page(navigation, entry.key)
    screen = heart.pseudo_cli_snapshot()
    assert screen is not None and screen.body_text.index("原件14") < screen.body_text.index(
        "原件15"
    )
    assert latest.messages[-1].id == delayed.id


@pytest.mark.asyncio
async def test_enter_read_room_and_reply_history_keep_earlier_originals(room, monkeypatch) -> None:
    heart, store, _, entry, _ = room
    rows = [store.add(message(i)) for i in range(14)]
    store.mark_read([row.id for row in rows])
    jobs = []
    original = heart._conversation._think

    async def capture(job):
        jobs.append(job)
        return await original(job)

    monkeypatch.setattr(heart._conversation, "_think", capture)
    await enter(heart._navigation, EnterPlatformConversation(entry, 10))
    await heart.wait_for_thought()
    assert [r.content for r in jobs[0].history] == [r.perception.content for r in rows[-10:]]
    new = store.add(message(14))
    job = await heart._reply_job((_Heard(new.perception, inbox_message_to_record(new), False),))
    assert job.history[-1].content == "原件13"
    assert "原件14" not in [r.content for r in job.history]


@pytest.mark.asyncio
async def test_group_window_resolves_only_visible_speakers(room) -> None:
    heart, store, _, entry, _ = room
    people = heart._people
    alice = people.meet("qq", "alice", "小艾")
    bob = people.meet("qq", "bob", "小博")
    absent = people.meet("qq", "outside", "窗口外")
    assert store.add(replace(message(0), sender_id="outside"))
    for number in range(1, 21):
        sender = "alice" if number % 2 else "bob"
        assert store.add(replace(message(number), sender_id=sender))
    navigation = heart._navigation
    navigation.current = entry
    page = await navigation.pages.conversation_page(entry.key)
    assert {row.metadata["person_name"] for row in page.messages} == {"小艾", "小博"}
    new = store.add(replace(message(21), sender_id="bob"))
    record = inbox_message_to_record(new, person=bob)
    job = await heart._reply_job((_Heard(new.perception, record, False),))
    assert set(job.window_people) == {alice.id, bob.id}
    assert absent.id not in job.window_people
    assert {row.metadata["person_id"] for row in job.history} == {alice.id, bob.id}


@pytest.mark.asyncio
@pytest.mark.parametrize("older", [False, True])
async def test_planner_recalls_own_messages_across_pages(room, monkeypatch, older) -> None:
    from aureus.heartbeat.qq_native_actions import QQNativePlatform
    from aureus.organs import OrganResponse, ToolCall

    heart, store, _, entry, organs = room
    rows = [
        store.add_delivered(replace(message(i), sender_id="bot"), sender_name="助手")
        for i in range(12)
    ]
    target = rows[0] if older else rows[-1]
    receipts = []

    async def plan(request):
        if older and not request.tool_history:
            action = ToolCall("scroll_page", "scroll", {"direction": "older"})
        else:
            screen = request.tool_history[-1].results[0].content if older else request.prompt
            assert target.perception.content in screen
            action = ToolCall("qq_recall", "recall", {"target_record_id": target.id})
            return OrganResponse("planner", "", tool_calls=(action, ToolCall("stop", "end", {})))
        return OrganResponse("planner", "", tool_calls=(action,))

    async def send(message):
        assert message.qq_action.kind == "recall" and message.can_deliver()
        receipts.append(message.qq_action.target_id)
        return ""

    async def unexpected(*args):
        pytest.fail("撤回无须查询好友或群成员")

    heart.enable_qq_actions(True)
    heart._navigation.qq_native = QQNativePlatform(
        send, unexpected, unexpected, heart._navigation.open_private, ()
    )
    monkeypatch.setattr(organs, "call", plan)
    await enter(heart._navigation, EnterPlatformConversation(entry, 10))
    await heart.wait_for_thought()
    assert receipts == [target.perception.route.message_id]
