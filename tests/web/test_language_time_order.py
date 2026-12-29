"""Exercise workbench timestamp ordering over mixed synthetic sources."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from aureus.memory import LanguageContent, LanguageKind, LanguageProposal
from aureus.memory.language import LanguageSample
from aureus.memory.language_import import EXPRESSION_TABLE, JARGON_TABLE, ImportedLanguageRow
from aureus.timeline import TimelineDatabase
from tests.web.test_learning_workbench_api import _client


@pytest.mark.parametrize("kind", list(LanguageKind))
def test_timestamp_order_precedes_pagination_and_uses_real_activity(
    tmp_path: Path, kind: LanguageKind
) -> None:
    client, service, _ = _client(tmp_path)
    store = service.language
    assert store is not None
    timeline = TimelineDatabase(tmp_path / "shared.db", service.clock)
    timeline.open()
    timeline.close()
    expression = kind == LanguageKind.EXPRESSION
    table = EXPRESSION_TABLE if expression else JARGON_TABLE
    text = "style" if expression else "content"
    created = "create_time" if expression else "created_timestamp"
    activity = "last_active_time" if expression else "updated_timestamp"
    rows = [
        ImportedLanguageRow(
            table, name, {created: birth, activity: latest}, "received", text=name, detail="说明"
        )
        for name, birth, latest in [("old", 10, 40.5), ("unknown", None, "invalid"), ("new", 30, 5)]
    ]
    store.publish("synthetic", "fixture", {table: len(rows)}, rows)
    for name in ("tie-a", "tie-b"):
        store.add_entry(
            kind, LanguageContent(name, "说明"), recorded_at=datetime.fromtimestamp(20, UTC)
        )

    with client:
        for sort, names in {
            "created": ["new", "tie-b", "tie-a", "old", "unknown"],
            "created_asc": ["old", "tie-a", "tie-b", "new", "unknown"],
            "time": ["old", "new", "tie-b", "tie-a", "unknown"],
            "time_asc": ["tie-a", "tie-b", "new", "old", "unknown"],
        }.items():
            results = []
            for page in (1, 2, 3):
                response = (
                    client.get(
                        f"/api/webui/{kind}/list",
                        params={"sort_by": sort, "page": page, "page_size": 2},
                    )
                    .raise_for_status()
                    .json()
                )
                assert response["total"] == 5
                results.extend(response["data"])
            assert [row[text] for row in results] == names
            assert next(row[activity] for row in results if row[text] == "old") == 40.5
            assert {row["id"]: row for row in results} == {
                row["id"]: row for row in service.language_payloads(kind)
            }


def test_expression_activity_distinguishes_real_usage_from_restore(tmp_path: Path) -> None:
    client, service, _ = _client(tmp_path)
    store = service.language
    assert store is not None
    kind = LanguageKind.EXPRESSION
    store.observe(
        [LanguageSample("sample:1", 1, "person:test", "早安")],
        [LanguageProposal(kind, "早安", "打招呼", (1,))],
    )
    [entry] = store.entries(kind)
    assert store.update_entry(kind, entry.entry_key, None, False)
    assert store.update_entry(kind, entry.entry_key, None, True)
    with client:
        endpoint = "/api/webui/expression/list"
        [restored] = client.get(endpoint).raise_for_status().json()["data"]
        assert restored["last_active_time"] == 0
        store.record_usage(kind, [entry.entry_key], service.clock.now())
        [used] = client.get(endpoint).raise_for_status().json()["data"]
        assert used["last_active_time"] == service.clock.now().timestamp()
