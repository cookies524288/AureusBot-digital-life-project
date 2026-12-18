"""Expression pagination keeps catalog counts and missing-ID diagnostics together."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from aureus.common import ManualClock
from aureus.common.sqlite import write_transaction
from aureus.memory import LanguageContent, LanguageKind, LanguageStore, learning_workbench_ids
from aureus.memory.language import LanguagePackageRow
from aureus.memory.language_matching import ExpressionReviewStatus

KIND = LanguageKind.EXPRESSION
NOW = datetime(2026, 11, 29, tzinfo=UTC)


@pytest.fixture
def store(tmp_path: Path) -> LanguageStore:
    language = LanguageStore(tmp_path / "language.db", clock=ManualClock(NOW))
    language.open()
    return language


def test_missing_identifiers_follow_removal_state_even_on_filtered_and_empty_pages(
    store: LanguageStore, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    keys = [
        store.add_entry(KIND, LanguageContent(name, "Straße"), origin_scope="room", recorded_at=NOW)
        for name in ("first", "second", "third")
    ]
    assert store.update_entry(KIND, keys[1], None, False)
    with write_transaction(store.database_path, operation="test.expression_page") as connection:
        # Simulate a legacy catalog before the missing identifiers have been assigned.
        for name in ("old", "older", "removed"):
            [key] = connection.execute(
                "INSERT INTO language_manual (kind, text, detail, example) "
                "VALUES (?, ?, 'legacy', '') RETURNING json_array('manual', id)",
                (KIND, name),
            ).fetchone()
            if name == "removed":
                connection.execute("INSERT INTO language_removed VALUES (?)", (key,))

    monkeypatch.setattr(learning_workbench_ids, "backfill_finished", lambda: True)
    rows, total = store.workbench_expression_page(
        ["room"], "STRASSE", 1, 1, ascending=True, removed=False
    )
    assert total == 3 and len(rows) == 1
    assert rows[0].entry_key == keys[1] and not rows[0].enabled
    assert rows[0].created_at == NOW.timestamp()
    assert "kind=expression count=2" in caplog.text

    for offset, search, removed, expected_total in (
        (3, "", False, 3),
        (2**63, "", False, 3),
        (0, "absent", False, 0),
        (0, "", True, 0),
    ):
        caplog.clear()
        assert store.workbench_expression_page(
            (), search, offset, 2, ascending=False, removed=removed
        ) == ([], expected_total)
        assert f"kind=expression count={1 if removed else 2}" in caplog.text


def test_secondary_package_scope_and_latest_review_survive_paging(store: LanguageStore) -> None:
    manual = store.add_entry(
        KIND, LanguageContent("first", "scene"), origin_scope="b", recorded_at=NOW
    )
    package = LanguagePackageRow(
        LanguageContent("second", "scene"), 1, "source", '{"checked":true}'
    )
    assert store.save_package(KIND, [package]) == 1
    key = f"package:{package.digest}"
    assert store.package_scope(KIND, key, ["a", "b"], confirm=True) == ()
    rows, total = store.workbench_expression_page(["b"], "", 0, 1, ascending=False, removed=False)
    assert total == 2 and len(rows) == 1
    assert rows[0].entry_key == key and rows[0].scope == "a" and rows[0].approved
    assert store.review_expressions([key], ExpressionReviewStatus.APPROVED, "", NOW) == 1
    assert store.review_expressions([key], ExpressionReviewStatus.REJECTED, "reason", NOW) == 1
    rows, total = store.workbench_expression_page(["b"], "", 0, 2, ascending=True, removed=False)
    assert total == 2 and [row.entry_key for row in rows] == [manual, key]
    assert not rows[1].approved
    assert store.set_removed(KIND, [key], True)
    rows, total = store.workbench_expression_page(["b"], "", 0, 2, ascending=True, removed=True)
    assert total == 1 and rows[0].entry_key == key
    assert rows[0].removed and not rows[0].enabled
