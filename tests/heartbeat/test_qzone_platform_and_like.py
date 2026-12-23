"""D300 的平台回执、动态去重及真实账号配额。"""

import asyncio
import sqlite3
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, timedelta
from pathlib import Path

import pytest
from alembic import command

from aureus.channels.onebot_transport import OneBotError
from aureus.common import BudgetCalendar, QQConfig
from aureus.common.config import QzoneConfig
from aureus.common.sqlite import write_transaction
from aureus.core.migrations import _alembic_config
from aureus.heartbeat.events import (
    EVENT_DIARY_WRITTEN,
    EVENT_QQ_PROFILE_LIKE,
    EVENT_QZONE_ACTION,
    EVENT_QZONE_FEED_READ,
)
from aureus.heartbeat.qzone_operations import QzoneOperations
from aureus.heartbeat.qzone_platform import QzonePlatform
from aureus.people import PeopleDirectory
from aureus.safety import PermissionChecker
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery, TimelineRecord
from tests.heartbeat.test_memory_journey import Rover
from tests.heartbeat.test_qzone_threads import Row
from tests.safety.test_gateway import Harness

pytest_plugins = ("tests.safety.test_gateway",)


@pytest.mark.asyncio
async def test_space_browsing_deduplicates_and_checks_cooldown(
    harness: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "qzone.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(database))
    command.upgrade(_alembic_config(), "head")
    requests = []

    async def space(action, parameters):
        requests.append((action, parameters))
        if action == "get_qzone_feeds":
            return [{"tid": "feed", "uin": 2000, "nickname": "朋友", "content": "合成动态"}]
        return None

    profile_error: Exception | None = None

    async def profile_like(target: str, times: int) -> None:
        requests.append((target, times))
        if profile_error is not None:
            raise profile_error

    timeline = TimelineDatabase(database, harness.clock)
    timeline.open()
    people = PeopleDirectory(database, harness.clock)
    people.open()
    try:
        platform = QzonePlatform(
            database,
            QzoneConfig(enabled=True, browse_cooldown_seconds=300, max_browses_per_day=2),
            QQConfig(account_id="1000", profile_like_max_per_target_per_day=2),
            timeline,
            harness.clock,
            BudgetCalendar(UTC),
            PermissionChecker(harness.emergency_stop),
            people,
            QzoneOperations(
                connected=lambda: True,
                space=space,
                profile_like=profile_like,
                platform_errors=(OneBotError,),
            ),
        )
        assert "合成动态" in await platform.browse(2)
        assert "冷却" in await platform.browse(2)
        harness.clock.advance(timedelta(minutes=5))
        assert "合成动态" not in await platform.browse(2)
        harness.clock.advance(timedelta(minutes=5))
        assert "配额" in await platform.browse(2)
        [entry] = timeline.query(TimelineQuery(event_type=EVENT_QZONE_FEED_READ))
        person = people.find("qq", "2000")
        assert person and entry.metadata["person_id"] == person.id
        assert "确认点赞" in await platform.like("feed", False)
        assert "确认取消" in await platform.like("feed", True)
        assert "目标未知" in await platform.profile_like("9999", 1, frozenset())
        assert "平台确认" in await platform.profile_like("2000", 2, frozenset())
        assert "配额" in await platform.profile_like("2000", 1, frozenset())
        assert requests == [
            ("get_qzone_feeds", {"page_num": 1, "count": 2}),
            ("get_qzone_feeds", {"page_num": 1, "count": 2}),
            ("like_qzone", {"tid": "feed", "target_uin": 2000}),
            ("unlike_qzone", {"tid": "feed", "target_uin": 2000}),
            ("2000", 2),
        ]
        assert len(platform.snapshot()["feeds"]) == 1

        harness.clock.advance(timedelta(days=1))
        requests.clear()
        for error in (OneBotError(), TimeoutError(), OSError()):
            profile_error = error
            receipt = await platform.profile_like_receipt("2000", 2, frozenset(), lambda: True)
            assert receipt.status == "failed"
        profile_error = None
        for authorized, expected in ((False, "rejected"), (True, "completed"), (True, "rejected")):
            receipt = await platform.profile_like_receipt(
                "2000", 2, frozenset(), lambda allowed=authorized: allowed
            )
            assert receipt.status == expected
        assert requests == [("2000", 2)] * 4
        events = timeline.query(TimelineQuery(event_type=EVENT_QQ_PROFILE_LIKE))
        assert [event.metadata["outcome"] for event in events][-6:] == [
            "failed",
            "failed",
            "failed",
            "rejected",
            "success",
            "rejected",
        ]
    finally:
        people.close()
        timeline.close()


@pytest.fixture
def rover(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Rover]:
    path = tmp_path / "receipts.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(path))
    command.upgrade(_alembic_config(), "head")
    zone = Rover(path)
    try:
        yield zone
    finally:
        zone.close()


def _receipts(zone: Rover) -> list[TimelineRecord]:
    return [
        event
        for event in zone.timeline.query(TimelineQuery(event_type=EVENT_QZONE_ACTION))
        if event.metadata["action"] != "browse"
    ]


@pytest.mark.asyncio
async def test_receipts_bound_what_can_be_claimed(rover: Rover) -> None:
    await rover.visit()
    root, comment = rover.timeline.query(TimelineQuery(event_type=EVENT_QZONE_FEED_READ))
    assert "已是" in await rover.platform.like("rover", False)
    assert "确认取消" in await rover.platform.like("rover", True)
    like, reply, unlike = _receipts(rover)
    outcomes = [event.metadata["action_memory"] for event in (like, reply, unlike)]
    assert [row["status"] for row in outcomes] == ["confirmed", "unconfirmed", "confirmed"]
    assert [row["observation_id"] for row in outcomes] == [root.id, comment.id, root.id]
    assert all(row["account_id"] == "1000" and row["target"] == "rover" for row in outcomes)
    assert [event.metadata.get("lived_episode") for event in (like, reply, unlike)] == [1, None, 1]
    assert [name for name, _ in rover.calls if name.endswith("like_qzone")] == [
        "like_qzone",
        "unlike_qzone",
    ]
    activities = rover.focus.activities()
    assert [row.get("receipt_id") for row in activities] == [like.id, reply.id, None, unlike.id]
    assert all(row["kind"] == "tool" and "Response" not in row["summary"] for row in activities)
    snapshot = await rover.memory.snapshot()
    assert len(snapshot.activities) == 1 and "状态未变" in snapshot.activities[0].text
    assert "Response" not in str(snapshot.rows)
    assert "receipt_id" not in str(await rover.memory.context())
    with write_transaction(rover.database, operation="test.clear") as connection:
        rover.focus.clear_active(connection)
    rover.memory.invalidate_pending()
    _, context = await rover.memory.context()
    assert "尝试" in context and "小车已经装好" not in context and "平台已确认" not in context
    assert "receipt_id" not in context and "Response" not in context


@pytest.mark.asyncio
async def test_post_without_identifier_cannot_recall_an_argument(rover: Rover) -> None:
    async def missing_id(action: str, params: Row) -> Row:
        assert action == "send_qzone_msg"
        return {}

    platform = rover.platform
    platform._operations = replace(platform._operations, space=missing_id)
    source = rover.timeline.append(EVENT_DIARY_WRITTEN, "Synthetic diary", ActorType.ME)
    arguments = {"source_id": source.id, "content": "private-draft", "feed_id": "made-up-id"}
    await platform.public_write("post", arguments, await platform.post_sources(), lambda: True)
    await platform.reject_write("comment", {"feed_id": "untrusted-target"}, "private-rejection")
    post, blocked = _receipts(rover)
    assert post.metadata["action_memory"]["status"] == "confirmed"
    assert post.metadata["action_memory"]["target"] == post.metadata["target_id"] == ""
    assert blocked.metadata["action_memory"]["status"] == "blocked"
    assert "lived_episode" not in blocked.metadata
    _, context = await rover.memory.context()
    for private in ("private-draft", "private-rejection", "untrusted-target", "made-up-id"):
        assert private not in context


@pytest.mark.asyncio
async def test_remote_success_does_not_retry_on_local_write_error(rover: Rover) -> None:
    await rover.visit()
    with write_transaction(rover.database, operation="test.fail") as connection:
        connection.execute(
            "CREATE TRIGGER reject_link BEFORE INSERT ON working_memory_activity_log "
            "BEGIN SELECT RAISE(ABORT, 'synthetic write failure'); END"
        )
    with pytest.raises(sqlite3.IntegrityError, match="synthetic write failure") as error:
        await rover.platform.like("rover", True)
    assert any("请勿重发" in note for note in error.value.__notes__)
    assert sum(name == "unlike_qzone" for name, _ in rover.calls) == 1
    assert len(_receipts(rover)) == 2 and len(rover.focus.items()) == 4


@pytest.mark.asyncio
async def test_late_receipt_after_clear_belongs_to_original_account(rover: Rover) -> None:
    await rover.visit()
    pending, finish = asyncio.Event(), asyncio.Event()

    async def delayed(action: str, params: Row) -> Row:
        assert action == "unlike_qzone"
        pending.set()
        await finish.wait()
        return {}

    platform = rover.platform
    platform._operations = replace(platform._operations, space=delayed)
    running = asyncio.create_task(platform.like("rover", True))
    await asyncio.wait_for(pending.wait(), 5)
    rover.memory.invalidate_pending()
    with write_transaction(rover.database, operation="test.clear") as connection:
        rover.focus.clear_active(connection)
    platform.qq = QQConfig(account_id="9000")
    finish.set()
    await running
    [entry] = rover.focus.items()
    late = _receipts(rover)[-1]
    assert entry["record_id"] == late.id
    assert late.metadata["account_id"] == late.metadata["action_memory"]["account_id"] == "1000"
    _, context = await rover.memory.context()
    assert "取消点赞" in context and "小车已经装好" not in context
