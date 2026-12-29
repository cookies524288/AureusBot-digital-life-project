"""验证心跳窗口的原件顺序、分页游标与普通回复历史。"""

import asyncio
import json
import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest
import pytest_asyncio

from aureus.common import HeartbeatConfig, ManualClock
from aureus.heartbeat import Heartbeat
from aureus.heartbeat.conversation_round import _Heard
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.navigation_enter import WEB_KEY, enter
from aureus.heartbeat.navigation_refresh import refresh_latest_page
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel
from aureus.heartbeat.planner_continuation import PlannerContinuation
from aureus.heartbeat.planner_navigation import EnterPlatformConversation
from aureus.heartbeat.platform_directory import PlatformConversationEntry
from aureus.heartbeat.pseudo_cli import ViewportPage
from aureus.identity import Identity
from aureus.organs import OrganCallError, OrganRequest, OrganResponse
from aureus.people import PeopleDirectory
from aureus.safety import EmergencyStop, PermissionChecker
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope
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
    older, _ = await navigation.pages.navigate_page("older")
    assert [r.id for r in older.messages] == [r.id for r in rows[:4]]
    delayed = store.add(message(15, int((clock.now() - timedelta(hours=2)).timestamp())))
    latest, _ = await navigation.pages.navigate_page("latest")
    await refresh_latest_page(navigation, entry.key)
    screen = heart.pseudo_cli_snapshot()
    assert screen is not None and screen.body_text.index("原件14") < screen.body_text.index(
        "原件15"
    )
    assert latest.messages[-1].id == delayed.id


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["timeline", "inbox"])
@pytest.mark.parametrize("change", ["reenter", "clear", "scroll"])
async def test_late_page_review_cannot_replace_reentered_window(
    room, monkeypatch: pytest.MonkeyPatch, change: str, source: str
) -> None:
    heart, store, _, entry, organs = room
    navigation = heart._navigation
    if source == "timeline":
        heart.attach_channel("web", lambda _: None)
        entry = PlatformConversationEntry(WEB_KEY, "网页")
        row = await heart._timeline.async_append(
            "message", "本轮", ActorType.USER, metadata={"channel": "web"}
        )
        if change != "scroll":
            await heart._timeline.async_append(
                "message", "留给下轮", ActorType.USER, metadata={"channel": "web"}
            )
    else:
        row = store.add(message(1))
        assert row is not None
    navigation.current = entry
    generation = navigation.window_generation
    heart.update_available_organs(frozenset({"focus"}))
    page = await navigation.pages.conversation_page(entry.key, through_id=row.id)
    assert [record.id for record in page.messages] == [row.id]
    started, release = asyncio.Event(), asyncio.Event()
    calls = 0

    async def select(request: OrganRequest) -> OrganResponse:
        nonlocal calls
        calls += 1
        started.set()
        await release.wait()
        item = {"source_kind": source, "id": row.id, "why": "test"}
        return OrganResponse(request.organ_id, json.dumps({"items": [item]}))

    monkeypatch.setattr(organs, "call", select)
    navigation.pages.review_page(page)
    await asyncio.wait_for(started.wait(), timeout=2)
    navigation.pages.review_page(page)
    if change == "reenter":
        navigation.current = replace(entry, key=replace(entry.key, recipient_id="other"))
        navigation.current = entry
    elif change == "clear":
        await navigation.refresh_after_clear(entry.key)
    else:
        result = await navigation.pages.navigate_page("latest")
        assert not isinstance(result, str)
    current = navigation.pages.render_page(page, "current", ())
    assert navigation.wait_conversation(entry.key, 90)
    waiting = navigation.conversation_wait
    publish = Mock()
    monkeypatch.setattr(heart, "_publish_pseudo_cli_change", publish)
    release.set()
    await asyncio.gather(*heart._focus_tasks)
    assert calls == 1 and not heart._focus_tasks
    assert navigation.conversation_wait == waiting and heart.pseudo_cli_snapshot() == current
    assert (
        navigation.window_generation == generation + {"reenter": 2, "clear": 1, "scroll": 0}[change]
    )
    if change == "scroll":
        publish.assert_called_once_with()
        assert [item["record_id"] for item in heart.focus_memory_store.items()] == [row.id]
    else:
        publish.assert_not_called()
        assert not heart.focus_memory_store.items()
        assert heart.focus_memory_store.unseen([(source, row.id)]) == [(source, row.id)]


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["refresh", "older"])
@pytest.mark.parametrize("change", ["reenter", "clear"])
async def test_late_page_read_keeps_replacement_snapshot(
    room, monkeypatch: pytest.MonkeyPatch, action: str, change: str
) -> None:
    heart, store, _, entry, _ = room
    navigation = heart._navigation
    navigation.current = entry
    for i in range(12):
        assert store.add(message(i))
    read = navigation.pages.conversation_page
    navigation.pages.render_page(await read(entry.key), "before", ())
    started, release = asyncio.Event(), asyncio.Event()

    async def delayed(key: ConversationKey) -> ViewportPage:
        page = await read(key)
        if not started.is_set():
            started.set()
            await release.wait()
        return page

    monkeypatch.setattr(navigation.pages, "conversation_page", delayed)
    if action == "refresh":
        pending = asyncio.create_task(refresh_latest_page(navigation, entry.key))
    else:
        pending = asyncio.create_task(navigation.pages.navigate_page("older"))
    await asyncio.wait_for(started.wait(), timeout=2)
    if change == "clear":
        await navigation.refresh_after_clear(entry.key)
    else:
        navigation.rest()
        navigation.current = entry
    assert store.add(message(12))
    current = navigation.pages.render_page(await read(entry.key), "after", ())
    release.set()
    result = await pending
    assert heart.pseudo_cli_snapshot() == current
    assert navigation.pages.page_index == navigation.pages.page_hops == 0
    assert navigation.pages.page_anchor is None
    if action == "older":
        assert isinstance(result, str)


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["error", "malformed", "writer"])
async def test_stale_focus_result_does_not_block_selection_in_new_window(
    room, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    heart, store, _, entry, organs = room
    navigation = heart._navigation
    navigation.current = entry
    heart.update_available_organs(frozenset({"focus"}))
    row = store.add(message(1))
    assert row is not None
    page = await navigation.pages.conversation_page(entry.key)
    started, release = asyncio.Event(), threading.Event()
    calls = 0

    async def select(request: OrganRequest) -> OrganResponse:
        nonlocal calls
        calls += 1
        if calls == 1 and failure != "writer":
            started.set()
            assert await asyncio.to_thread(release.wait, 3)
            if failure == "error":
                raise OrganCallError(request.organ_id, ["test"])
            return OrganResponse(request.organ_id, "{}")
        item = {"source_kind": "inbox", "id": row.id, "why": "test"}
        return OrganResponse(request.organ_id, json.dumps({"items": [item]}))

    if failure == "writer":
        loop = asyncio.get_running_loop()
        add_items = heart.focus_memory_store.add_items

        def blocked_write(*args, **kwargs) -> None:
            loop.call_soon_threadsafe(started.set)
            assert release.wait(3)
            add_items(*args, **kwargs)

        monkeypatch.setattr(heart.focus_memory_store, "add_items", blocked_write)
    monkeypatch.setattr(organs, "call", select)
    navigation.pages.review_page(page)
    await asyncio.wait_for(started.wait(), timeout=2)
    navigation.rest()
    navigation.current = entry
    publish = Mock()
    monkeypatch.setattr(heart, "_publish_pseudo_cli_change", publish)
    release.set()
    await asyncio.gather(*heart._focus_tasks)
    publish.assert_not_called()
    assert heart.focus_memory_store.unseen([("inbox", row.id)]) == [("inbox", row.id)]
    navigation.pages.review_page(page)
    await asyncio.gather(*heart._focus_tasks)
    assert calls == 2
    publish.assert_called_once_with()
    assert [item["record_id"] for item in heart.focus_memory_store.items()] == [row.id]


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ["unread", "read", "history"])
async def test_replaced_entry_keeps_new_continuation_and_wait(
    room, monkeypatch: pytest.MonkeyPatch, phase: str
) -> None:
    heart, store, _, entry, organs = room
    navigation = heart._navigation
    row = store.add(message(1))
    assert row is not None
    if phase != "unread":
        store.mark_read([row.id])
    continuation = PlannerContinuation(rounds=2)
    started, release = asyncio.Event(), asyncio.Event()
    title = navigation.title
    page = navigation.pages.conversation_page

    async def delayed_title(target: Perception) -> str:
        text = await title(target)
        started.set()
        await release.wait()
        return text

    async def delayed_history(key: ConversationKey) -> ViewportPage:
        result = await page(key)
        if heart.pseudo_cli_snapshot() is not None:
            started.set()
            await release.wait()
        return result

    if phase == "history":
        monkeypatch.setattr(navigation.pages, "conversation_page", delayed_history)
    else:
        monkeypatch.setattr(navigation, "title", delayed_title)
    pending = asyncio.create_task(enter(navigation, EnterPlatformConversation(entry, 10)))
    await asyncio.wait_for(started.wait(), timeout=3)
    navigation.rest()
    navigation.current = entry
    assert navigation.wait_conversation(entry.key, 90)
    waiting = navigation.conversation_wait
    navigation.continuation = continuation
    snapshot = navigation.pages.render_page(await page(entry.key), "new", ())
    release.set()
    await pending
    assert heart._thought is None and not organs.requests
    assert heart.pseudo_cli_snapshot() == snapshot
    assert navigation.continuation is continuation
    assert navigation.conversation_wait == waiting
    assert bool(heart._unanswered) is (phase == "unread")


@pytest.mark.asyncio
async def test_page_callbacks_survive_other_clear_only(room) -> None:
    heart, store, _, entry, _ = room
    row = store.add(message(1))
    assert row is not None
    navigation = heart._navigation
    job = await heart._reply_job((_Heard(row.perception, inbox_message_to_record(row), False),))
    assert job.viewport_navigate and job.viewport_render and job.viewport_page
    await navigation.refresh_after_clear(replace(entry.key, recipient_id="other"))
    assert navigation.window_generation == job.window_generation
    assert not isinstance(await job.viewport_navigate("latest"), str)
    await navigation.refresh_after_clear(entry.key)
    snapshot = navigation.pages.render_page(job.viewport_page, "new", ())
    job.viewport_render(job.viewport_page, "old", ())
    assert isinstance(await job.viewport_navigate("older"), str)
    assert heart.pseudo_cli_snapshot() == snapshot
    assert navigation.pages.title == "new" and navigation.pages.page_hops == 0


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
            if older:
                receipt = request.tool_history[-1].results[0].content
                assert "内容见当前页面信息" in receipt
                assert target.perception.content not in receipt
            assert request.prompt.count("【当前页面信息】") == 1
            screen = request.prompt.split("【当前页面信息】")[1].split("【本轮触发原因】")[0]
            assert target.perception.content in screen
            visible = rows[:2] if older else rows[2:]
            positions = [screen.index(row.perception.content) for row in visible]
            assert positions == sorted(positions)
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
