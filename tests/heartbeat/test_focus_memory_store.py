"""3.208 精选工作记忆存储边界。"""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from aureus.common import ManualClock
from aureus.timeline import ActorType, TimelineDatabase, TimelineRecord
from aureus.timeline.database import PrivateEvent
from aureus.timeline.focus_memory import FocusItemKey, FocusMemoryStore


@pytest.mark.asyncio
async def test_failed_admission_rolls_back_original_seen_and_notification(tmp_path: Path) -> None:
    database = tmp_path / "focus.db"
    clock = ManualClock(datetime(2026, 12, 8, tzinfo=UTC))
    timeline = TimelineDatabase(database, clock)
    store = FocusMemoryStore(database)
    timeline.open()
    store.open()
    notified: list[TimelineRecord] = []
    timeline.add_append_listener(notified.append)

    def fail(connection: sqlite3.Connection, records: list[TimelineRecord]) -> None:
        [event] = records
        store.add_items_in_transaction(
            connection,
            [(event.id, "测试")],
            source="rule",
            scope_label="web",
            now=clock.now(),
            seen_ids=[event.id],
        )
        assert (
            connection.execute("SELECT record_id FROM working_memory_focus_seen").fetchone()[0]
            == event.id
        )
        raise sqlite3.IntegrityError("admission interrupted")

    try:
        with pytest.raises(sqlite3.IntegrityError, match="admission interrupted"):
            await timeline.audited_change(
                lambda _: (None, [PrivateEvent("message", "测试", ActorType.USER, {})]),
                after_insert=fail,
            )
        assert timeline.count_records() == 0 and store.items() == []
        assert store.unseen([1]) == [1]
        valid = timeline.append("message", "下一条", ActorType.USER)
        assert notified == [valid]
    finally:
        timeline.close()


def test_focus_store_deduplicates_records_and_keeps_activity_order(tmp_path) -> None:
    database = tmp_path / "focus.db"
    store = FocusMemoryStore(database)
    store.open()
    now = datetime(2026, 12, 8, tzinfo=UTC)

    store.add_items([(7, "有约定"), (7, "重复")], source="focus", scope_label="群聊", now=now)
    assert store.items() == [
        {
            "record_id": 7,
            "source_kind": "timeline",
            "source": "focus",
            "why": "有约定",
            "scope_label": "群聊",
            "created_at": now.isoformat(),
        }
    ]
    assert store.unseen([7, 8]) == [7, 8]
    store.mark_seen([7], now)
    store.add_items(
        [(("inbox", 7), "收件箱原件")],
        source="focus",
        scope_label="群聊",
        now=now,
    )
    keys: list[FocusItemKey] = [("inbox", 7), ("timeline", 7)]
    assert store.unseen(keys) == [("inbox", 7)]
    assert store.unseen([7, 8]) == [8]

    store.add_activity("navigation", "进入群聊", scope_label="群聊", now=now)
    assert store.activities() == [
        {
            "id": 1,
            "timestamp": now.isoformat(),
            "kind": "navigation",
            "summary": "进入群聊",
            "scope_label": "群聊",
        }
    ]


def test_focus_store_closes_connections_after_read_queries(tmp_path, monkeypatch) -> None:
    database = tmp_path / "focus.db"
    store = FocusMemoryStore(database)
    store.open()
    clock = ManualClock(datetime(2026, 12, 8, tzinfo=UTC))
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    timeline.close()
    opened = []
    connection = store._connection

    def track_connection():
        result = connection()
        opened.append(result)
        return result

    monkeypatch.setattr(store, "_connection", track_connection)
    store.unseen([1])
    store.items()
    store.activities()
    store.summaries()

    assert len(opened) == 4
    for item in opened:
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            item.execute("SELECT 1")
