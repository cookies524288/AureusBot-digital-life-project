"""3.208 精选工作记忆存储边界。"""

import sqlite3
from datetime import UTC, datetime

import pytest

from aureus.common import ManualClock
from aureus.timeline import TimelineDatabase
from aureus.timeline.focus_memory import FocusItemKey, FocusMemoryStore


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
