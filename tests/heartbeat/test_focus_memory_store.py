"""3.208 精选工作记忆存储边界。"""

from datetime import UTC, datetime

from aureus.timeline.focus_memory import FocusMemoryStore


def test_focus_store_deduplicates_records_and_keeps_activity_order(tmp_path) -> None:
    database = tmp_path / "focus.db"
    store = FocusMemoryStore(database)
    store.open()
    now = datetime(2026, 12, 8, tzinfo=UTC)

    store.add_items([(7, "有约定"), (7, "重复")], source="focus", scope_label="群聊", now=now)
    assert store.items() == [
        {
            "record_id": 7,
            "source": "focus",
            "why": "有约定",
            "scope_label": "群聊",
            "created_at": now.isoformat(),
        }
    ]
    assert store.unseen([7, 8]) == [7, 8]
    store.mark_seen([7], now)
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
