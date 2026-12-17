"""Exercise QQ Zone read and reply receipts with a temporary database and fake QQ."""

import asyncio
import json
from collections.abc import Iterator
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from alembic import command

from aureus.attention.focus_memory import FocusMemory
from aureus.channels.onebot_transport import OneBotError, OneBotUnsupportedError
from aureus.common import BudgetCalendar, ManualClock, QQConfig
from aureus.common.config import QzoneConfig
from aureus.common.sqlite import write_transaction
from aureus.core.migrations import _alembic_config
from aureus.heartbeat.events import EVENT_DIARY_WRITTEN, EVENT_QZONE_ACTION, EVENT_QZONE_FEED_READ
from aureus.heartbeat.qzone_platform import QzonePlatform
from aureus.people import PeopleDirectory
from aureus.safety import EmergencyStop, PermissionChecker
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery, VisibilityScope
from aureus.timeline.focus_memory import FocusMemoryStore

pytestmark = pytest.mark.asyncio
_START = datetime(2026, 12, 17, 8, tzinfo=UTC)
type Row = dict[str, Any]


def comment(number: int, author: int, content: str, **extra: Any) -> Row:
    return {
        "comment_id": number,
        "uin": author,
        "name": f"Friend {author}",
        "content": content,
        **extra,
    }


class Zone:
    def __init__(self, database: Path) -> None:
        self.database = database
        self.clock = ManualClock(_START)
        self.stop = EmergencyStop(database.with_suffix(".halt"), self.clock)
        self.pages: dict[int, list[Row]] = {}
        self.own: list[Row] | None = []
        self.details: dict[tuple[str, int], Row] = {}
        self.calls: list[tuple[str, Row]] = []
        self.reject = False
        self.focus = FocusMemoryStore(database)
        self.focus.open()
        self.open()

    def open(self, account: str = "1000") -> None:
        self.timeline = TimelineDatabase(self.database, self.clock)
        self.timeline.open()
        self.people = PeopleDirectory(self.database, self.clock)
        self.people.open()

        async def no_profile_like(target: str, times: int) -> None:
            pytest.fail("No profile-like request expected")

        self.platform = QzonePlatform(
            self.database,
            QzoneConfig(post_enabled=True, comment_enabled=True, comment_cooldown_seconds=60),
            QQConfig(account_id=account),
            self.timeline,
            self.clock,
            BudgetCalendar(UTC),
            PermissionChecker(self.stop),
            self.people,
            lambda: True,
            self.call,
            no_profile_like,
            (OneBotError,),
        )
        self.memory = FocusMemory(self.focus, self.timeline)
        self.platform.focus_memory = self.memory

    def close(self) -> None:
        self.people.close()
        self.timeline.close()

    async def call(self, action: str, params: Row) -> Row:
        self.calls.append((action, params))
        if action == "get_qzone_feeds":
            page = params["page_num"]
            return {"feeds": deepcopy(self.pages.get(page, [])), "has_more": page + 1 in self.pages}
        if action == "get_qzone_msg_list":
            if self.own is None:
                raise OneBotUnsupportedError("unsupported own posts")
            pos, num = params["pos"], params["num"]
            return {"total": len(self.own), "msglist": deepcopy(self.own[pos : pos + num])}
        if action == "get_qzone_msg_detail":
            key = params["tid"], params["pos"]
            if key not in self.details:
                raise OneBotUnsupportedError("unsupported detail")
            return deepcopy(self.details[key])
        if action == "send_qzone_msg":
            return {"tid": "mine"}
        if action == "comment_qzone":
            if self.reject:
                raise OneBotError("rejected comment")
            return {"comment_id": "0"}
        pytest.fail(f"Unexpected action {action}")

    async def view(self, page: int = 1, *, history: bool = False) -> list[Row]:
        return json.loads(await self.platform.browse(10, page, history))["feeds"]

    async def reply(self, key: str, message_id: str | None = None) -> str:
        return await self.platform.public_write(
            "comment",
            {"feed_id": key, "message_id": message_id, "content": "Response"},
            {},
            lambda: True,
        )

    @property
    def comments(self) -> list[Row]:
        return [params for action, params in self.calls if action == "comment_qzone"]


@pytest.fixture
def zone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Zone]:
    database = tmp_path / "zone.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(database))
    command.upgrade(_alembic_config(), "head")
    rig = Zone(database)
    try:
        yield rig
    finally:
        rig.close()


async def test_one_admission_for_all_pages_and_selected_originals_survive_restart(
    zone: Zone,
) -> None:
    zone.pages[1] = [
        {"tid": "a", "uin": 2000, "content": "Post", "comments": [comment(0, 3000, "First")]}
    ]
    zone.pages[2] = [{"tid": "b", "uin": 3000, "content": "Older"}]
    platform = zone.platform
    platform.config = QzoneConfig(max_browses_per_day=1, browse_cooldown_seconds=3600)
    platform.authorize_visit()
    page = json.loads(await platform.browse(1))
    assert page["page"] == 1 and page["has_more"]
    assert page["feeds"][0]["messages"][0]["text"] == "First"
    assert (await zone.view(2))[0]["text"] == "Older"
    assert await zone.view() == []
    assert (await zone.view(history=True))[0]["text"] == "Post"
    platform.finish_visit()
    assert "配额" in await platform.browse(1)
    assert len(zone.calls) == 4
    zone.close()
    zone.open()
    assert await zone.view() == []
    records = zone.timeline.query(TimelineQuery(event_type=EVENT_QZONE_FEED_READ))
    assert [r.content for r in records] == ["Post", "First", "Older"]
    assert all(r.visibility == VisibilityScope.PRIVATE for r in records)
    selected = json.loads((await zone.memory.context())[1])["精选消息"]
    assert [(item["record_id"], item["content"]) for item in selected] == [
        (r.id, r.content) for r in records
    ]
    assert all(item["source"] == "QQ空间" for item in selected)


async def test_followup_reopens_full_thread_and_only_new_target_is_answerable(zone: Zone) -> None:
    zone.pages[1] = [{"tid": "friend", "uin": 2000, "content": "Post"}]
    await zone.view()
    assert "确认" in await zone.reply("friend")
    zone.clock.advance(timedelta(minutes=1))
    zone.pages.clear()
    bot = comment(0, 1000, "Response", replies=[comment(7, 3000, "Unrelated", reply_uin=2000)])
    zone.details["friend", 0] = {"tid": "friend", "content": "Post", "comments": [bot]}
    assert await zone.view() == []
    bot["replies"].append(comment(8, 3000, "Follow-up"))
    [thread] = await zone.view()
    assert thread["answered"] and thread["text"] == "Post"
    assert [item["text"] for item in thread["messages"]] == ["Response", "Unrelated", "Follow-up"]
    mine, other, reply = thread["messages"]
    assert reply["to_me"] and not other["to_me"]
    assert await zone.platform.comment_context("friend", mine["message_id"]) is None
    assert await zone.platform.comment_context("friend") is None
    assert "未获准" in await zone.reply("friend")
    token = reply["message_id"]
    context = await zone.platform.comment_context("friend", token)
    assert context and json.loads(context) == {"thread": thread, "message_id": token}
    assert "确认" in await zone.reply("friend", token)
    assert zone.comments[-1] == {
        "tid": "friend",
        "target_uin": 2000,
        "content": "Response",
        "comment_id": "0",
        "comment_uin": 1000,
        "reply_uin": 3000,
        "reply_name": "Friend 3000",
    }
    zone.close()
    zone.open()
    zone.clock.advance(timedelta(minutes=1))
    assert await zone.view() == []
    assert await zone.platform.comment_context("friend", token) is None
    assert "未获准" in await zone.reply("friend", token)
    bot["replies"].append(comment(9, 3000, "Another reply"))
    [new] = await zone.view()
    assert new["text"] == "Post" and new["answered"]
    assert [item["text"] for item in new["messages"]] == [
        "Response",
        "Unrelated",
        "Follow-up",
        "Another reply",
    ]
    assert new["messages"][-2]["answered"] and not new["messages"][-1]["answered"]
    assert "确认" in await zone.reply("friend", new["messages"][-1]["message_id"])
    assert len(zone.comments) == 3


async def test_bot_answers_already_on_qq_close_only_the_exact_targets(zone: Zone) -> None:
    comments = [
        comment(0, 1000, "Existing response", replies=[comment(1, 2000, "Fresh")]),
        comment(1, 3000, "Answered", replies=[comment(1, 1000, "Confirmed by QQ")]),
        comment(
            2,
            4000,
            "Still open",
            replies=[
                comment(1, 3000, "Another participant"),
                comment(2, 1000, "Answer to someone else", reply_uin=3000),
            ],
        ),
    ]
    zone.pages[1] = [{"tid": "friend", "uin": 2000, "content": "Post", "comments": comments}]
    [thread] = await zone.view()
    assert thread["answered"]
    mine, fresh, answered, _, still_open, sibling, _ = thread["messages"]
    assert answered["answered"] and not still_open["answered"]
    assert fresh["to_me"] and not fresh["answered"] and not sibling["answered"]
    assert await zone.platform.comment_context("friend") is None
    assert await zone.platform.comment_context("friend", mine["message_id"]) is None
    assert "未获准" in await zone.reply("friend")
    assert "未获准" in await zone.reply("friend", answered["message_id"])
    assert await zone.platform.comment_context("friend", still_open["message_id"])
    assert await zone.platform.comment_context("friend", sibling["message_id"])
    assert "确认" in await zone.reply("friend", fresh["message_id"])
    assert len(zone.comments) == 1
    assert await zone.view() == []
    assert len(zone.timeline.query(TimelineQuery(event_type=EVENT_QZONE_FEED_READ))) == 8
    assert all(name in ("get_qzone_feeds", "comment_qzone") for name, _ in zone.calls)


async def test_lost_comment_receipt_can_be_confirmed_by_later_qq_evidence(zone: Zone) -> None:
    first = comment(0, 3000, "First")
    zone.pages[1] = [{"tid": "friend", "uin": 2000, "content": "Post", "comments": [first]}]
    [thread] = await zone.view()
    token = thread["messages"][0]["message_id"]
    zone.reject = True
    assert "未确认" in await zone.reply("friend")
    zone.clock.advance(timedelta(minutes=1))
    assert await zone.platform.comment_context("friend")
    first["replies"] = [comment(1, 1000, "Answered elsewhere")]
    zone.pages[1][0]["comments"].append(comment(1, 1000, "Response"))
    assert await zone.view() == []
    assert await zone.platform.comment_context("friend") is None
    assert await zone.platform.comment_context("friend", token) is None
    assert len(zone.timeline.query(TimelineQuery(event_type=EVENT_QZONE_FEED_READ))) == 2
    zone.close()
    zone.open()
    zone.pages[1][0]["comments"] = [comment(0, 3000, "First")]
    [again] = await zone.view(history=True)
    assert again["answered"] and again["messages"][0]["answered"]
    assert len(zone.timeline.query(TimelineQuery(event_type=EVENT_QZONE_FEED_READ))) == 2


async def test_own_feed_without_post_receipt_is_watched_but_never_deletable(zone: Zone) -> None:
    zone.pages[1] = [{"tid": "outside", "uin": 1000, "content": "My post", "comments": []}]
    assert await zone.view() == []
    assert zone.timeline.query(TimelineQuery(event_type=EVENT_QZONE_FEED_READ)) == []
    zone.close()
    zone.open()
    zone.pages[1] = [{"tid": "other", "uin": 2000, "content": "Other"}]
    zone.details["outside", 0] = {
        "tid": "outside",
        "content": "My post",
        "comments": [comment(0, 2000, "Fresh")],
    }
    other, mine = await zone.view()
    assert mine["text"] == "My post" and mine["messages"][0]["to_me"]
    assert other["id"] == "other"
    assert await zone.platform.own_posts() == []
    assert "未获准" in await zone.platform.public_write(
        "delete",
        {"feed_id": "outside"},
        {},
        lambda: True,
    )
    assert not any(name == "get_qzone_msg_list" for name, _ in zone.calls)
    assert len(zone.timeline.query(TimelineQuery(event_type=EVENT_QZONE_FEED_READ))) == 3


async def test_own_list_rotates_on_visits_filters_private_and_deduplicates_details(
    zone: Zone,
) -> None:
    zone.own = [
        {"tid": "private", "comment_num": 2, "is_private": True},
        {"tid": "recent", "comment_num": 1, "is_private": False},
        *[{"tid": str(i), "comment_num": 0} for i in range(3)],
        {"tid": "old", "comment_num": 1, "is_private": False},
    ]
    for key in ("old", "recent"):
        zone.details[key, 0] = {"tid": key, "content": key, "comments": [comment(0, 2000, "Hi")]}
    zone.platform.config = QzoneConfig()
    zone.platform.authorize_visit()
    [recent] = await zone.view()
    assert recent["id"] == "recent"
    assert await zone.view() == []
    assert await zone.view(2) == []
    zone.platform.finish_visit()
    assert [p for name, p in zone.calls if name == "get_qzone_msg_list"] == [{"pos": 0, "num": 5}]
    [old] = await zone.view()
    assert old["id"] == "old"
    assert [p["pos"] for name, p in zone.calls if name == "get_qzone_msg_list"] == [0, 5]
    zone.details["recent", 0]["comments"].append(comment(1, 2000, "Follow-up"))
    zone.calls.clear()
    [updated] = await zone.view()
    assert [m["text"] for m in updated["messages"]] == ["Hi", "Follow-up"]
    assert [p["tid"] for name, p in zone.calls if name == "get_qzone_msg_detail"].count(
        "recent"
    ) == 1
    assert all(p.get("tid") != "private" for name, p in zone.calls)
    assert not await zone.platform.write_available("comment")
    assert not await zone.platform.own_posts()


async def test_unsupported_own_list_preserves_documented_friend_feed(zone: Zone) -> None:
    zone.own = None
    zone.pages[1] = [{"key": "friend", "uin": 2000, "html": "<b>Post</b>"}]
    zone.details["friend", 0] = {"tid": "friend", "content": "Original", "comments": []}
    page = json.loads(await zone.platform.browse(1))
    assert page["warnings"] and "自己的说说" in page["warnings"][0]
    assert page["feeds"][0]["text"] == "Original"


async def test_private_own_post_does_not_return_via_watch_after_restart(zone: Zone) -> None:
    item = {"tid": "mine", "comment_num": 1, "is_private": False}
    zone.own = [item]
    zone.details["mine", 0] = {
        "tid": "mine",
        "content": "Original",
        "comments": [comment(0, 2000, "Comment")],
    }
    [thread] = await zone.view()
    token = thread["messages"][0]["message_id"]
    assert await zone.platform.comment_context("mine", token)
    zone.calls.clear()
    item["is_private"] = True
    assert await zone.view(history=True) == []
    assert not zone.platform.snapshot()["feeds"]
    zone.close()
    zone.open()
    zone.own = []
    zone.details["mine", 0]["comments"].append(comment(1, 2000, "Follow-up"))
    assert await zone.view(history=True) == []
    assert await zone.platform.comment_context("mine", token) is None
    assert "未获准" in await zone.reply("mine", token)
    assert "未获准" in await zone.platform.like("mine", False)
    assert not any(name == "get_qzone_msg_detail" for name, _ in zone.calls)
    zone.own = [{**item, "is_private": False}]
    [restored] = await zone.view()
    assert [m["text"] for m in restored["messages"]] == ["Comment", "Follow-up"]
    assert await zone.platform.comment_context("mine", token)
    assert len(zone.timeline.query(TimelineQuery(event_type=EVENT_QZONE_FEED_READ))) == 3


async def test_own_post_and_partial_detail_pages_retain_messages(zone: Zone) -> None:
    event = zone.timeline.append(EVENT_DIARY_WRITTEN, "Journal", ActorType.ME)
    await zone.platform.public_write(
        "post",
        {"source_id": event.id, "content": "Post"},
        await zone.platform.post_sources(),
        lambda: True,
    )
    zone.details["mine", 0] = {
        "tid": "mine",
        "content": "Post",
        "comment_num": 3,
        "comments": [comment(0, 2000, "Hi")],
    }
    zone.details["mine", 1] = {
        "tid": "mine",
        "content": "Post",
        "comment_num": 3,
        "comments": [comment(1, 3000, "Hello")],
    }
    zone.details["mine", 2] = zone.details["mine", 1]
    page = json.loads(await zone.platform.browse(10))
    assert page["warnings"]
    [thread] = page["feeds"]
    assert [item["text"] for item in thread["messages"]] == ["Hi", "Hello"]
    assert [params["pos"] for name, params in zone.calls if name == "get_qzone_msg_detail"] == [
        0,
        1,
        2,
    ]
    assert await zone.platform.comment_context("mine") is None
    token = thread["messages"][0]["message_id"]
    assert "确认" in await zone.reply("mine", token)
    assert zone.comments == [
        {
            "tid": "mine",
            "target_uin": 1000,
            "content": "Response",
            "comment_id": "0",
            "comment_uin": 2000,
        }
    ]
    assert await zone.view() == []
    zone.details["mine", 2] = {
        "tid": "mine",
        "content": "Post",
        "comment_num": 3,
        "comments": [comment(2, 2000, "New")],
    }
    [updated] = await zone.view()
    assert [item["text"] for item in updated["messages"]] == ["Hi", "Hello", "New"]
    assert updated["messages"][0]["answered"]


async def test_failed_receipt_does_not_close_target_and_duplicate_is_rejected(zone: Zone) -> None:
    zone.pages[1] = [{"tid": "a", "uin": 2000, "content": "Post"}]
    await zone.view()
    zone.reject = True
    assert "未确认" in await zone.reply("a")
    assert await zone.platform.comment_context("a") is None
    zone.clock.advance(timedelta(minutes=1))
    zone.reject = False
    assert await zone.platform.comment_context("a") is not None
    results = await asyncio.gather(zone.reply("a"), zone.reply("a"))
    assert sum("未获准" in result for result in results) == 1
    zone.clock.advance(timedelta(minutes=1))
    assert "未获准" in await zone.reply("a")
    assert len(zone.comments) == 2
    logs = zone.timeline.query(TimelineQuery(event_type=EVENT_QZONE_ACTION))
    assert [r.metadata["outcome"] for r in logs if r.metadata["action"] == "comment"] == [
        "failed",
        "success",
        "rejected",
        "rejected",
    ]


async def test_message_read_and_answer_markers_follow_the_qq_account(zone: Zone) -> None:
    zone.pages[1] = [
        {"tid": "a", "uin": 2000, "content": "Post", "comments": [comment(0, 3000, "Reply")]}
    ]
    await zone.view()
    assert "确认" in await zone.reply("a")
    zone.clock.advance(timedelta(minutes=1))
    zone.close()
    zone.open("4000")
    assert await zone.platform.comment_context("a") is None
    [other] = await zone.view()
    assert not other["answered"]
    assert await zone.platform.comment_context("a") is not None
    assert await zone.view() == []
    zone.close()
    zone.open()
    assert await zone.view() == []
    assert await zone.platform.comment_context("a") is None


async def test_reply_checks_rotate_to_threads_that_have_left_the_feed(zone: Zone) -> None:
    zone.platform.config = QzoneConfig(comment_enabled=True, max_comments_per_day=6)
    zone.pages[1] = [{"tid": str(index), "uin": 2000, "content": "Post"} for index in range(6)]
    for thread in await zone.view():
        key = thread["id"]
        assert "确认" in await zone.reply(key)
        zone.details[key, 0] = {
            "tid": key,
            "content": "Post",
            "comments": [comment(0, 1000, "Response", replies=[comment(1, 2000, key)])],
        }
        zone.clock.advance(timedelta(minutes=30))
    zone.pages.clear()
    first = await zone.view()
    second = await zone.view()
    assert len(first) == 5 and len(second) == 1
    assert {thread["id"] for thread in [*first, *second]} == {str(i) for i in range(6)}


async def test_unknown_or_removed_message_and_changed_friend_access_are_rejected(
    zone: Zone,
) -> None:
    first = comment(0, 3000, "Reply")
    zone.pages[1] = [
        {"tid": key, "uin": 2000, "content": key, "comments": [first]} for key in ("a", "b")
    ]
    a, b = await zone.view()
    token = a["messages"][0]["message_id"]
    assert token != b["messages"][0]["message_id"]
    assert "未获准" in await zone.reply("b", token)
    zone.pages[1][0]["comments"] = []
    await zone.view(history=True)
    assert await zone.platform.comment_context("a", token) is None
    zone.platform.config = QzoneConfig(comment_enabled=True, allowed_friend_account_ids=("2000",))
    assert "未获准" in await zone.reply("b", b["messages"][0]["message_id"])
    assert all(not thread["messages"] for thread in await zone.view(history=True))
    zone.platform.config = QzoneConfig(comment_enabled=True, allowed_friend_account_ids=("4000",))
    assert await zone.view(history=True) == []
    assert await zone.platform.comment_context("b") is None
    assert not zone.comments


async def test_unsupported_detail_preserves_only_the_real_visible_summary(zone: Zone) -> None:
    zone.pages[1] = [
        {"key": "a", "uin": 2000, "html": "<b>Real &amp; safe</b><script>hidden</script>"}
    ]
    page = json.loads(await zone.platform.browse(10))
    assert page["warnings"] and page["feeds"][0]["text"] == "Real & safe"
    assert page["feeds"][0]["messages"] == []
    assert zone.calls[-1] == (
        "get_qzone_msg_detail",
        {"tid": "a", "target_uin": 2000, "pos": 0, "num": 100},
    )
    zone.platform.authorize_visit()
    await zone.view()
    zone.stop.engage()
    assert "未获准" in await zone.platform.browse(10, page=2)
    assert await zone.platform.comment_context("a") is None


async def test_upgrade_keeps_legacy_read_and_answered_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "legacy.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(database))
    config = _alembic_config()
    command.upgrade(config, "0021_internal_thoughts")
    timeline = TimelineDatabase(database, ManualClock(_START))
    timeline.open()
    try:
        original = timeline.append(
            EVENT_QZONE_FEED_READ,
            "Post",
            ActorType.PERSON,
            metadata={"channel": "qzone", "id": "old", "author_id": "2000"},
        )
    finally:
        timeline.close()
    with write_transaction(database, operation="test.seed") as connection:
        connection.execute(
            "INSERT INTO qzone_feeds(feed_id,author_account_id,author_name,content,"
            "first_seen_at,commented_by_me) VALUES ('old','2000','Friend','Post','',1)"
        )
    command.upgrade(config, "head")
    zone = Zone(database)
    try:
        zone.details["old", 0] = {"tid": "old", "content": "Post", "comments": []}
        assert await zone.view() == []
        zone.details["old", 0]["comments"] = [
            comment(0, 1000, "Response", replies=[comment(1, 2000, "Follow-up")])
        ]
        [thread] = await zone.view()
        assert thread["answered"]
        selected = json.loads((await zone.memory.context())[1])["精选消息"]
        assert selected[0]["record_id"] == original.id
        assert [item["content"] for item in selected] == ["Post", "Response", "Follow-up"]
        assert len(zone.timeline.query(TimelineQuery(event_type=EVENT_QZONE_FEED_READ))) == 3
        assert "未获准" in await zone.reply("old")
        assert "确认" in await zone.reply("old", thread["messages"][-1]["message_id"])
    finally:
        zone.close()
    with pytest.raises(ValueError, match="无法保留"):
        command.downgrade(config, "0021_internal_thoughts")
