"""The cost of checking live originals should follow matches, not corpus size."""

import json
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from sqlite3 import Connection, Row, connect
from typing import Any

import pytest

from aureus.common.sqlite import write_transaction
from aureus.memory import LanguageContent, LanguageKind, LanguageStore, learning_workbench_ids
from aureus.memory.jargon_workbench import JargonFilters, read_jargon_page

KIND = LanguageKind.JARGON


class Evidence:
    def __init__(self) -> None:
        self.checked: list[str] = []
        self.withdrawn: set[str] = set()

    def __call__(self, scope: str, key: str, record_id: int, connection: Connection) -> bool:
        assert scope == "origin"
        assert key == f"inbox:{record_id}"
        self.checked.append(key)
        return key not in self.withdrawn


@pytest.fixture
def catalog(tmp_path: Path) -> tuple[LanguageStore, Evidence]:
    path = tmp_path / "language.db"
    store = LanguageStore(path)
    store.open()
    with write_transaction(path, operation="test.jargon_lookup") as connection:
        for term in range(100):
            word = f"Token {term:03}"
            connection.execute(
                "INSERT INTO language_online_terms VALUES (?, 'jargon', 'origin', ?, '', ?)",
                (term, word.lower(), word),
            )
            originals = range(term * 4 + 1, term * 4 + 5)
            keys = [f"inbox:{record}" for record in originals]
            connection.executemany(
                "INSERT INTO language_observations VALUES (?, ?, 'person')",
                zip(keys, originals, strict=True),
            )
            connection.executemany(
                "INSERT INTO language_online_evidence VALUES (?, ?, '')",
                ((term, key) for key in keys),
            )
            connection.execute(
                "INSERT INTO language_jargon_decisions VALUES (?, 4, 'accepted', ?)",
                (term, f"meaning-{term:03}"),
            )
            connection.execute(
                "INSERT INTO language_jargon_support VALUES (?, 4, ?)", (term, json.dumps(keys))
            )
        learning_workbench_ids.identify(connection, KIND, (f"online:{n}" for n in range(100)))
    evidence = Evidence()
    store.learning_evidence_current = evidence
    return store, evidence


def test_reference_only_checks_matching_terms(catalog: tuple[LanguageStore, Evidence]) -> None:
    store, evidence = catalog
    assert not store.jargon_reference(['<message id="Token 000">Token', "000"])
    assert not evidence.checked
    keys: list[str] = []
    assert "meaning-000" in store.jargon_reference(
        ["prefix\tTOKEN \u3000000suffix"], conversation_key="elsewhere", selected_keys=keys
    )
    assert keys == ["online:0"]
    assert sorted(evidence.checked) == ["inbox:1", "inbox:2", "inbox:3", "inbox:4"]
    evidence.withdrawn.add("inbox:1")
    assert not store.jargon_reference(["Token 000"])


def test_reference_uses_current_edits_and_global_frequency(
    catalog: tuple[LanguageStore, Evidence],
) -> None:
    store, evidence = catalog
    assert store.update_entry(KIND, "online:0", LanguageContent("Ōmega  石", "new"), True)
    assert store.update_entry(KIND, "online:1", None, False)
    with write_transaction(store.database_path, operation="test.ranking") as connection:
        connection.execute("INSERT INTO language_removed VALUES ('online:2')")
        connection.execute(
            "INSERT INTO language_frequency_terms VALUES ('other', 'ōmega 石', 'ōmega 石', 9, 5)"
        )
    evidence.withdrawn.add("inbox:1")
    evidence.checked.clear()
    assert not store.jargon_reference(["Token 000 Token 001 Token 002"])
    assert not evidence.checked
    keys: list[str] = []
    result = store.jargon_reference(["Token 003", "ōMEGA\n石"], selected_keys=keys)
    assert "new" in result and keys == ["online:0", "online:3"]
    assert len(evidence.checked) == 8


def test_workbench_only_checks_displayed_terms(catalog: tuple[LanguageStore, Evidence]) -> None:
    store, evidence = catalog
    rows, total = store.workbench_jargon_page([], "", 13, 10)
    assert total == 100 and len(rows) == 10
    assert len(evidence.checked) == 40
    assert len(set(evidence.checked)) == 40
    evidence.checked.clear()
    assert store.workbench_jargon_page([], "absent", 0, 10) == ([], 0)
    assert not evidence.checked
    assert store.workbench_jargon_page(["other"], "", 0, 10, is_complete=True) == ([], 0)
    assert not evidence.checked


def test_oversized_page_counts_missing_ids_without_checking_off_page_originals(
    catalog: tuple[LanguageStore, Evidence],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    store, evidence = catalog
    with write_transaction(store.database_path, operation="test.jargon_lookup") as connection:
        connection.execute(
            "INSERT INTO language_manual (kind, text, detail, example) "
            "VALUES ('jargon', 'legacy', 'no identifier', '')"
        )
    monkeypatch.setattr(learning_workbench_ids, "backfill_finished", lambda: True)
    assert store.workbench_jargon_page(["origin"], "", 2**63, 1) == ([], 100)
    assert "kind=jargon count=1" in caplog.text
    assert not evidence.checked


def test_unfiltered_page_skips_python_matching_but_rechecks_displayed_evidence(
    catalog: tuple[LanguageStore, Evidence],
) -> None:
    store, evidence = catalog
    evidence.withdrawn.add("inbox:1")
    calls = 0

    class CountingConnection(Connection):
        def create_function(
            self,
            name: str,
            narg: int,
            func: Callable[..., Any] | None,
            *,
            deterministic: bool = False,
        ) -> None:
            if name == "jargon_matches" and func is not None:
                original = func

                def counted(*args: Any) -> Any:
                    nonlocal calls
                    calls += 1
                    return original(*args)

                func = counted
            super().create_function(name, narg, func, deterministic=deterministic)

    with closing(
        connect(store.database_path.as_uri() + "?mode=ro", uri=True, factory=CountingConnection)
    ) as connection:
        connection.row_factory = Row
        with connection:
            rows, total = read_jargon_page(connection, [], "", 0, 1, check=evidence, ascending=True)
        assert total == 100 and len(rows) == 1
        assert rows[0].entry_key == "online:0" and rows[0].count == 3
        assert rows[0].jargon_status == "candidate" and not rows[0].detail
        assert sorted(evidence.checked) == ["inbox:1", "inbox:2", "inbox:3", "inbox:4"]
        assert calls == 0

        # The explicit false filter needs current support even for off-page terms.
        incomplete = JargonFilters(is_complete=False)
        filtered = read_jargon_page(connection, [], "", 0, 1, check=evidence, filters=incomplete)
        assert filtered == (rows, 1)
        assert calls > 0


def test_workbench_filters_depend_on_current_support(
    catalog: tuple[LanguageStore, Evidence],
) -> None:
    store, evidence = catalog
    rows, total = store.workbench_jargon_page([], "MEANING-000", 0, 10)
    assert total == 1 and rows[0].count == 4
    assert len(evidence.checked) == 4
    evidence.withdrawn.add("inbox:1")
    evidence.checked.clear()
    assert store.workbench_jargon_page([], "MEANING-000", 0, 10) == ([], 0)
    assert len(evidence.checked) == 4
    rows, total = store.workbench_jargon_page([], "token 000", 0, 10, is_jargon=False)
    assert total == 1 and rows[0].count == 3 and not rows[0].detail
    assert rows[0].jargon_status == "candidate"
    assert store.workbench_jargon_page([], "", 0, 3, is_complete=True)[1] == 99
    assert store.workbench_jargon_page([], "", 0, 3, jargon_status="confirmed")[1] == 99
    with write_transaction(store.database_path, operation="test.review") as connection:
        connection.execute(
            "INSERT INTO language_jargon_reviews VALUES (NULL, 'online:0', 'non_jargon', 'now')"
        )
    assert store.update_entry(KIND, "online:0", LanguageContent("Straße", "edited"), True)
    rows, total = store.workbench_jargon_page(
        [], "STRASSE edited", 0, 10, is_complete=True, jargon_status="non_jargon"
    )
    assert total == 1 and rows[0].count == 3 and rows[0].detail == "edited"
