"""黑话分页与原全量投影的逐字段对照。"""

from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from sqlite3 import Connection, Row, connect
from typing import Any

import pytest

from aureus.common import ManualClock
from aureus.common.sqlite import write_transaction
from aureus.memory import (
    LanguageContent,
    LanguageKind,
    LanguageStore,
    jargon_workbench,
    learning_workbench_ids,
)
from aureus.memory.language import LanguagePackageRow
from aureus.memory.language_import import JARGON_TABLE, import_entry_key
from aureus.memory.language_matching import format_language, match_jargons
from aureus.web.learning_workbench_service import LearningWorkbench

KIND = LanguageKind.JARGON
NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _fixtures(path: Path) -> LearningWorkbench:
    store = LanguageStore(path)
    store.open()
    manual = store.add_entry(
        KIND, LanguageContent("Straße", "路"), origin_scope="origin", recorded_at=NOW
    )
    removed = store.add_entry(KIND, LanguageContent("待移除", "意思"))
    empty = store.add_entry(KIND, LanguageContent("无义项", ""))
    adopted = LanguagePackageRow(
        LanguageContent("可复用", "共享释义"), 8, "共享", '{"is_jargon":true}'
    )
    pending = LanguagePackageRow(
        LanguageContent("待维护", "待维护释义"),
        2,
        "来源",
        '{"is_jargon":true,"aureus_jargon_status":"candidate"}',
    )
    store.save_package(KIND, [adopted, pending])
    imported = import_entry_key(JARGON_TABLE, "来源", "7")
    with write_transaction(path, operation="test.seed_jargon") as connection:
        connection.executemany(
            "INSERT INTO language_observations VALUES (?, ?, '人')",
            [(f"sample:{number}", number) for number in range(1, 5)],
        )
        connection.execute(
            "INSERT INTO language_entries VALUES "
            "(1, 'jargon', '观察词', '观察义', '', '观察词', '观察义')"
        )
        connection.execute(
            "INSERT INTO language_evidence SELECT 1, source_key FROM language_observations"
        )
        connection.execute(
            "INSERT INTO language_online_terms VALUES "
            "(1, 'jargon', 'online', '在线词', '', '在线词')"
        )
        connection.execute(
            "INSERT INTO language_online_evidence "
            "SELECT 1, source_key, '' FROM language_observations"
        )
        connection.executemany(
            "INSERT INTO language_jargon_decisions VALUES (1, ?, ?, ?)",
            [(1, "accepted", "已接受"), (2, "similar", "相似义"), (3, "rejected", "")],
        )
        connection.execute("INSERT INTO language_imports VALUES ('来源', '{}')")
        connection.execute("""INSERT INTO language_import_rows VALUES ('来源', 'jargons', '7',
            '{"content":"导入词","meaning":" 导入义 ","is_jargon":1}', 'pending',
            'missing_word_or_meaning', '', '', '', 3, 0, '[]')""")
        connection.execute(
            "INSERT INTO language_import_observations VALUES ('来源', 'jargons', '7', 'sample:1')"
        )
        connection.executemany(
            "INSERT INTO language_package_scopes VALUES (?, ?)",
            [(adopted.digest, "one"), (adopted.digest, "two")],
        )
        connection.execute(
            "INSERT INTO language_edits VALUES (?, 'Straße', '改义', '', 0)", (manual,)
        )
        connection.execute("INSERT INTO language_removed VALUES (?)", (removed,))
        connection.executemany(
            "INSERT INTO language_jargon_reviews VALUES (NULL, ?, ?, 'now')",
            [(manual, "confirmed"), (manual, "non_jargon"), (empty, "confirmed")],
        )
        learning_workbench_ids.identify(connection, KIND, ['["observed",1]', "online:1", imported])
    return LearningWorkbench(
        store,
        None,
        ManualClock(NOW),
        lambda: {"origin": "来源", "online": "在线", "two": "第二个群"},
    )


def test_reference_matches_the_full_mixed_catalog(tmp_path: Path) -> None:
    path = tmp_path / "memory.db"
    _fixtures(path)
    store = LanguageStore(path)
    store.add_entry(KIND, LanguageContent("new word", "first sense"))
    store.add_entry(KIND, LanguageContent("new word", "second sense"))
    messages = ["观察词 在线词 导入词 可复用 待维护 Straße 待移除 无义项 NEW\tword"]

    def check_reference(texts: list[str]) -> None:
        expected = match_jargons(texts, store.entries(KIND), {})
        keys: list[str] = []
        result = store.jargon_reference(texts, selected_keys=keys)
        assert result == format_language(expected, jargon=True)
        assert keys == [entry.entry_key for entry in expected]

    check_reference(messages)
    originals = store.entries(KIND)
    assert len(originals) == 6
    assert {row.text for row in originals} == {"观察词", "在线词", "导入词", "可复用", "new word"}
    for index, row in enumerate(originals):
        assert store.update_entry(
            KIND, row.entry_key, LanguageContent("Mixed term", f"corrected {index}"), True
        )
    check_reference(messages)
    check_reference(["MIXED\nterm"])
    assert not store.jargon_reference(messages)


def test_jargon_page_matches_previous_projection(tmp_path: Path) -> None:
    workbench = _fixtures(tmp_path / "memory.db")
    previous = workbench.language_payloads(KIND)
    assert len(previous) == 7
    for removed in (False, True):
        rows = workbench.language_payloads(KIND, removed=removed)
        for ascending in (False, True):
            for targets, search, options in [
                (set(), "", {}),
                ({"two"}, "", {}),
                ({"origin", "online"}, "", {}),
                ({"one"}, "共享", {"is_global": True}),
                ({"missing"}, "", {}),
                (set(), "  STRASSE", {}),
                (set(), "在线词 相似", {}),
                (set(), "", {"is_complete": False}),
                (set(), "", {"is_global": False}),
                (set(), "", {"is_jargon": False}),
                (set(), "", {"is_jargon": True, "is_complete": True}),
                *(
                    (set(), "", {"jargon_status": status})
                    for status in ("confirmed", "non_jargon", "candidate", "")
                ),
            ]:
                expected = sorted(
                    (
                        row
                        for row in rows
                        if (not targets or targets.intersection(row["session_ids"]))
                        and search.casefold()
                        in ("  " + row["content"] + " " + row["meaning"]).casefold()
                        and all(row[key] == value for key, value in options.items())
                    ),
                    key=lambda row: row["id"],
                    reverse=not ascending,
                )
                for offset in (0, 2, 8):
                    assert workbench.jargon_page(
                        targets, search, offset, 2, ascending=ascending, removed=removed, **options
                    ) == (expected[offset : offset + 2], len(expected))


def test_jargon_page_hydrates_only_current_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "memory.db"
    store = LanguageStore(path)
    store.open()
    with write_transaction(path, operation="test.seed_jargon") as connection:
        connection.executemany(
            "INSERT INTO language_manual VALUES (?, 'jargon', '词', '义', '')",
            [(number,) for number in range(1, 1001)],
        )
        learning_workbench_ids.identify(
            connection, KIND, [f'["manual",{number}]' for number in range(1, 1001)]
        )
    original = jargon_workbench.WorkbenchJargon
    hydrated = []

    def project(*args: Any) -> jargon_workbench.WorkbenchJargon:
        hydrated.append(args[0])
        return original(*args)

    def forbidden(*args: Any, **kwargs: Any) -> None:
        pytest.fail("列表不能载入整类学习条目")

    monkeypatch.setattr(jargon_workbench, "WorkbenchJargon", project)
    monkeypatch.setattr(store, "entries", forbidden)
    page, total = store.workbench_jargon_page(set(), "", 40, 20)
    assert total == 1000
    assert len(page) == len(hydrated) == 20
    assert [entry.identifier for entry in page] == hydrated


def test_jargon_page_indexes(tmp_path: Path) -> None:
    path = tmp_path / "memory.db"
    _fixtures(path)
    plan: list[str] = []

    class ExplainConnection(Connection):
        def execute(self, sql, parameters=(), /):
            if sql.startswith("\nWITH observed AS"):
                plan.extend(
                    row["detail"]
                    for row in super().execute("EXPLAIN QUERY PLAN " + sql, parameters)
                )
            return super().execute(sql, parameters)

    with closing(
        connect(path.as_uri() + "?mode=ro", uri=True, factory=ExplainConnection)
    ) as connection:
        connection.row_factory = Row
        jargon_workbench.read_jargon_page(
            connection,
            {"two"},
            "",
            0,
            20,
        )
    for index in ("language_manual_kind", "language_package_kind", "language_jargon_reviews_entry"):
        assert any(index in step for step in plan), plan
    # The activity maximum includes the imported timestamp as a single constant row.
    assert any("SEARCH language_usage USING INDEX" in step for step in plan), plan
    scans = {
        step.split()[1] for step in plan if step.startswith("SCAN ") and step != "SCAN CONSTANT ROW"
    }
    assert scans <= {"sources", "matches", "counts", "page", "json_each"}, plan


@pytest.mark.parametrize(
    "backfill_finished", [False, True], ids=["before-backfill", "after-backfill"]
)
def test_jargon_page_hides_missing_ids(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    backfill_finished: bool,
) -> None:
    path = tmp_path / "memory.db"
    workbench = _fixtures(path)
    with write_transaction(path, operation="test.seed_jargon") as connection:
        connection.execute(
            "INSERT INTO language_manual VALUES (100, 'jargon', '缺编号', '释义', '')"
        )
    monkeypatch.setattr(learning_workbench_ids, "backfill_finished", lambda: backfill_finished)
    assert workbench.jargon_page(set(), "缺编号", 0, 20) == ([], 0)
    assert ("kind=jargon count=1" in caplog.text) is backfill_finished
    rows, total = workbench.jargon_page(set(), "", 0, 20)
    assert len(rows) == total == 7
