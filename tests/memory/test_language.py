"""统一语言库的证据、排序与整条裁剪。"""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from sqlite3 import Connection, OperationalError, connect
from threading import Barrier

import pytest

import aureus.memory.language as language_module
from aureus.background.models.language_stats import LanguageStatsReadModel
from aureus.common import ManualClock
from aureus.common.sqlite import WriteGateTimeoutError, open_connection, write_transaction
from aureus.memory import (
    LanguageContent,
    LanguageKind,
    LanguageProposal,
    LanguageSample,
    LanguageStore,
)
from aureus.memory.language import LanguagePackageRow, LanguageTargetError
from aureus.memory.language_import import EXPRESSION_TABLE, ImportedLanguageRow
from aureus.memory.language_matching import (
    ExpressionReviewStatus,
    JargonStatus,
    LanguageEntry,
    TermFrequency,
    format_language,
    match_jargons,
    select_expressions,
)
from aureus.timeline import TimelineDatabase


def test_publish_rejects_missing_and_uninitialized_targets(tmp_path: Path) -> None:
    missing = tmp_path / "missing.db"
    with pytest.raises(OperationalError, match="unable to open database file"):
        LanguageStore(missing).publish("fixture", "manifest", {}, ())
    assert not missing.exists()

    uninitialized = tmp_path / "uninitialized.db"
    with closing(connect(uninitialized)) as connection, connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("CREATE TABLE unrelated (id INTEGER PRIMARY KEY)")
    with pytest.raises(LanguageTargetError, match="language_target_not_runtime"):
        LanguageStore(uninitialized).publish("fixture", "manifest", {}, ())
    with closing(open_connection(uninitialized, read_only=True)) as connection:
        assert [row[0] for row in connection.execute("SELECT name FROM sqlite_schema")] == [
            "unrelated"
        ]


def test_publish_waits_for_gate_and_rolls_back_schema_and_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "合成 #语言.db"
    timeline = TimelineDatabase(database, ManualClock(datetime(2026, 11, 24, tzinfo=UTC)))
    timeline.open()
    timeline.close()
    store = LanguageStore(database)
    row = ImportedLanguageRow(EXPRESSION_TABLE, "first", {}, "received", text="合成表达")
    counts = {EXPRESSION_TABLE: 1}
    monkeypatch.setattr("aureus.common.sqlite.WRITE_GATE_TIMEOUT_SECONDS", 0.05)

    with (
        ThreadPoolExecutor(max_workers=1) as executor,
        write_transaction(database, operation="test.language_holder"),
    ):
        publication = executor.submit(store.publish, "fixture", "manifest", counts, [row])
        with pytest.raises(WriteGateTimeoutError) as error:
            publication.result(timeout=2)
        assert error.value.operation == "memory.language.publish"

    def broken_rows() -> Iterator[ImportedLanguageRow]:
        yield row
        raise ValueError("合成发布失败")

    with pytest.raises(ValueError, match="合成发布失败"):
        store.publish("fixture", "failed-manifest", counts, broken_rows())
    with closing(open_connection(database, read_only=True)) as connection:
        created = connection.execute("SELECT name FROM sqlite_schema WHERE name LIKE 'language_%'")
        assert created.fetchall() == []

    store.publish("fixture", "manifest", counts, [row])
    assert [entry.text for entry in store.entries(LanguageKind.EXPRESSION)] == ["合成表达"]


def test_record_usage_counts_only_selected_observed_entries_of_the_given_kind(
    tmp_path: Path,
) -> None:
    path = tmp_path / "language.sqlite"
    store = LanguageStore(path)
    store.open()
    for number in range(1, 5):
        sample = LanguageSample(f"timeline:{number}", number, "person:1", "小队集合 GO")
        store.observe(
            [sample],
            [
                LanguageProposal(LanguageKind.EXPRESSION, "小队集合", "集合时", (number,)),
                LanguageProposal(LanguageKind.JARGON, "GO", "出发", (number,)),
            ],
        )
    [expression] = store.entries(LanguageKind.EXPRESSION)
    [jargon] = store.entries(LanguageKind.JARGON)
    manual = store.add_entry(LanguageKind.EXPRESSION, LanguageContent("手工表达", "场景"))
    first = datetime(2026, 1, 1, tzinfo=UTC)
    later = first + timedelta(hours=2)
    store.record_usage(
        LanguageKind.EXPRESSION,
        [
            expression.entry_key,
            expression.entry_key,
            jargon.entry_key,
            manual,
            "package:synthetic",
            '["observed",999999]',
        ],
        first,
    )
    store.record_usage(LanguageKind.EXPRESSION, [expression.entry_key], later)
    store.record_usage(LanguageKind.JARGON, [jargon.entry_key], later)
    store.open()
    with closing(connect(path)) as connection, connection:
        rows = connection.execute(
            "SELECT entry_key, first_used_at, last_used_at, use_count, restored_at "
            "FROM language_usage"
        ).fetchall()
    assert set(rows) == {
        (expression.entry_key, first.isoformat(), later.isoformat(), 2, None),
        (jargon.entry_key, later.isoformat(), later.isoformat(), 1, None),
    }


def test_online_usage_unused_and_stats_share_learned_terms(tmp_path: Path) -> None:
    path = tmp_path / "language.sqlite"
    store = LanguageStore(path)
    store.open()
    model = LanguageStatsReadModel()
    kind = LanguageKind.JARGON
    now = datetime(2026, 1, 1, tzinfo=UTC)
    with closing(open_connection(path)) as conn:
        before = model.source_revision(conn)
    for number, text in enumerate(("GG", "HF"), 1):
        sample = LanguageSample(f"timeline:{number}", number, "runner", text)
        store.observe([sample], [])
        store.observe_extraction(
            kind,
            "group",
            [sample],
            {number: text},
            [
                LanguageProposal(kind, text, "", (number,)),
            ],
        )
    keys = {item.text: item.entry_key for item in store.entries(kind, include_disabled=True)}
    store.record_usage(kind, [keys["GG"], keys["GG"], "online:999"], now)
    store.record_usage(LanguageKind.EXPRESSION, [keys["HF"]], now)
    assert store.disable_unused(kind, 10, now) == 1
    assert {item.text: item.is_enabled for item in store.entries(kind, include_disabled=True)} == {
        "GG": True,
        "HF": False,
    }
    with closing(open_connection(path)) as conn:
        assert [
            (row[0], row[1])
            for row in conn.execute("SELECT entry_key, use_count FROM language_usage")
        ] == [(keys["GG"], 1)]
        assert model.source_revision(conn) != before
        stats = model.build(conn, now.timestamp())
        assert isinstance(stats, dict)
        assert stats["total_entries"] == stats["entries"]["jargon"] == stats["evidence"] == 2


def test_record_usage_without_selections_does_not_open_database(tmp_path: Path) -> None:
    path = tmp_path / "absent.sqlite"
    LanguageStore(path).record_usage(LanguageKind.EXPRESSION, [], datetime(2026, 1, 1, tzinfo=UTC))
    assert not path.exists()


def test_manual_entry_rejects_normalized_duplicate(tmp_path: Path) -> None:
    store = LanguageStore(tmp_path / "language.sqlite")
    store.open()
    store.add_entry(LanguageKind.EXPRESSION, LanguageContent("月兔冲线", "庆祝 跑步"))
    with pytest.raises(ValueError, match="这条表达/黑话已经存在"):
        store.add_entry(LanguageKind.EXPRESSION, LanguageContent("  月兔冲线 ", "庆祝   跑步"))
    assert len(store.entries(LanguageKind.EXPRESSION, include_disabled=True)) == 1


def test_deduplicate_keeps_manual_and_disables_observed_duplicate(tmp_path: Path) -> None:
    path = tmp_path / "language.sqlite"
    store = LanguageStore(path)
    store.open()
    manual = store.add_entry(LanguageKind.EXPRESSION, LanguageContent("月兔冲线", "庆祝 跑步"))
    with closing(connect(path)) as connection:
        connection.execute(
            "INSERT INTO language_manual (kind, text, detail, example) VALUES (?, ?, ?, ?)",
            (LanguageKind.EXPRESSION, "月兔冲线", "庆祝 跑步", "第二条手工记录"),
        )
        connection.commit()
    store.observe(
        [LanguageSample("timeline:1", 1, "person:1", "月兔冲线")],
        [LanguageProposal(LanguageKind.EXPRESSION, "月兔冲线", "庆祝 跑步", (1,))],
    )

    assert store.deduplicate(LanguageKind.EXPRESSION) == 2
    entries = store.entries(LanguageKind.EXPRESSION, include_disabled=True)
    assert [entry.entry_key for entry in entries if entry.is_enabled] == [manual]
    assert sum(not entry.is_enabled for entry in entries) == 2
    assert all(not entry.is_removed for entry in entries)


def test_deduplicate_uses_edited_values_and_preserves_a_restored_duplicate(tmp_path: Path) -> None:
    clock = ManualClock(datetime(2026, 1, 1, tzinfo=UTC))
    store = LanguageStore(tmp_path / "language.sqlite", clock=clock)
    store.open()
    kind = LanguageKind.EXPRESSION
    manual = store.add_entry(kind, LanguageContent("月兔冲线", "跑步"))
    store.observe(
        [LanguageSample("timeline:1", 1, "person:1", "月兔冲线")],
        [LanguageProposal(kind, "月兔冲线", "跑步", (1,))],
    )
    observed = next(entry.entry_key for entry in store.entries(kind) if entry.entry_key != manual)
    assert store.update_entry(kind, observed, LanguageContent("慢跑", "热身"), None)
    assert store.deduplicate(kind) == 0
    assert store.update_entry(kind, manual, LanguageContent("慢跑", "热身"), None)
    assert store.deduplicate(kind) == 1
    assert store.update_entry(kind, observed, None, True)
    clock.advance(timedelta(hours=23))
    assert store.deduplicate(kind) == 0
    clock.advance(timedelta(hours=1))
    assert store.deduplicate(kind) == 1
    assert [entry.entry_key for entry in store.entries(kind)] == [manual]


def test_deduplicate_merges_evidence_for_duplicate_observed_rows(tmp_path: Path) -> None:
    path = tmp_path / "language.sqlite"
    store = LanguageStore(path)
    store.open()
    store.observe(
        [LanguageSample("timeline:1", 1, "person:1", "月兔冲线")],
        [LanguageProposal(LanguageKind.EXPRESSION, "月兔冲线", "庆祝 跑步", (1,))],
    )
    with closing(connect(path)) as connection:
        connection.execute("ALTER TABLE language_entries RENAME TO language_entries_unique")
        connection.execute(
            """CREATE TABLE language_entries (
                id INTEGER PRIMARY KEY,
                kind TEXT NOT NULL,
                text TEXT NOT NULL,
                detail TEXT NOT NULL,
                example TEXT NOT NULL,
                text_key TEXT NOT NULL,
                detail_key TEXT NOT NULL
            )"""
        )
        connection.execute(
            """INSERT INTO language_entries
               SELECT id, kind, text, detail, example, text_key, detail_key
               FROM language_entries_unique"""
        )
        connection.execute("DROP TABLE language_entries_unique")
        original = connection.execute("SELECT * FROM language_entries").fetchone()
        connection.execute(
            """INSERT INTO language_entries
               (kind, text, detail, example, text_key, detail_key)
               VALUES (?, ?, ?, ?, ?, ?)""",
            tuple(original[index] for index in range(1, 7)),
        )
        duplicate_id = connection.execute("SELECT max(id) FROM language_entries").fetchone()[0]
        connection.execute(
            "INSERT INTO language_observations VALUES (?, ?, ?)",
            ("timeline:2", 2, "person:2"),
        )
        connection.execute(
            "INSERT INTO language_observations VALUES (?, ?, ?)",
            ("timeline:3", 3, "person:3"),
        )
        connection.execute(
            "INSERT INTO language_evidence VALUES (?, ?)", (duplicate_id, "timeline:2")
        )
        connection.execute(
            "INSERT INTO language_evidence VALUES (?, ?)", (duplicate_id, "timeline:3")
        )
        connection.commit()

    assert store.deduplicate(LanguageKind.EXPRESSION) == 1
    entries = store.entries(LanguageKind.EXPRESSION, include_disabled=True)
    enabled = [entry for entry in entries if entry.is_enabled]
    disabled = [entry for entry in entries if not entry.is_enabled]
    assert len(enabled) == len(disabled) == 1
    assert enabled[0].entry_key == '["observed",2]'
    assert enabled[0].evidence_ids == (1, 2, 3)
    assert disabled[0].evidence_ids == (1,)


def test_deduplicate_skips_reviewed_and_package_entries(tmp_path: Path) -> None:
    path = tmp_path / "language.sqlite"
    store = LanguageStore(path)
    store.open()
    kind = LanguageKind.EXPRESSION
    store.observe(
        [LanguageSample("timeline:1", 1, "person:1", "受保护表达")],
        [LanguageProposal(kind, "受保护表达", "保护场景", (1,))],
    )
    with closing(connect(path)) as connection:
        connection.execute("ALTER TABLE language_entries RENAME TO language_entries_unique")
        connection.execute(
            """CREATE TABLE language_entries (
                id INTEGER PRIMARY KEY,
                kind TEXT NOT NULL,
                text TEXT NOT NULL,
                detail TEXT NOT NULL,
                example TEXT NOT NULL,
                text_key TEXT NOT NULL,
                detail_key TEXT NOT NULL
            )"""
        )
        connection.execute(
            """INSERT INTO language_entries
               SELECT id, kind, text, detail, example, text_key, detail_key
               FROM language_entries_unique"""
        )
        connection.execute("DROP TABLE language_entries_unique")
        original = connection.execute("SELECT * FROM language_entries").fetchone()
        connection.execute(
            """INSERT INTO language_entries
               (kind, text, detail, example, text_key, detail_key)
               VALUES (?, ?, ?, ?, ?, ?)""",
            tuple(original[index] for index in range(1, 7)),
        )
        duplicate_id = connection.execute("SELECT max(id) FROM language_entries").fetchone()[0]
        connection.execute(
            "INSERT INTO language_observations VALUES (?, ?, ?)",
            ("timeline:2", 2, "person:2"),
        )
        connection.execute(
            "INSERT INTO language_evidence VALUES (?, ?)", (duplicate_id, "timeline:2")
        )
        connection.commit()
    [protected] = [entry for entry in store.entries(kind) if entry.evidence_ids == (1,)]
    store.review_expressions(
        [protected.entry_key],
        ExpressionReviewStatus.APPROVED,
        "",
        datetime(2026, 1, 1, tzinfo=UTC),
    )
    assert store.deduplicate(kind) == 0
    assert all(entry.is_enabled for entry in store.entries(kind, include_disabled=True))

    retained_manual = store.add_entry(kind, LanguageContent("已移除重复", "旧场景"))
    store.observe(
        [LanguageSample("timeline:4", 4, "person:1", "已移除重复")],
        [LanguageProposal(kind, "已移除重复", "旧场景", (4,))],
    )
    removed = next(
        entry
        for entry in store.entries(kind, include_disabled=True)
        if entry.text == "已移除重复" and entry.entry_key.startswith('["observed"')
    )
    assert store.set_removed(kind, [removed.entry_key], True)
    assert store.deduplicate(kind) == 0
    entries = store.entries(kind, include_disabled=True)
    assert next(entry for entry in entries if entry.entry_key == retained_manual).is_enabled
    assert next(entry for entry in entries if entry.entry_key == removed.entry_key).is_removed

    package = LanguagePackageRow(LanguageContent("包表达", "包场景"), 1, "合成包", "{}")
    assert store.save_package(kind, [package]) == 1
    store.observe(
        [LanguageSample("timeline:3", 3, "person:1", "包表达")],
        [LanguageProposal(kind, "包表达", "包场景", (3,))],
    )
    assert store.deduplicate(kind) == 0
    entries = store.entries(kind, include_disabled=True)
    assert any(entry.entry_key.startswith("package:") for entry in entries)
    assert any(
        entry.text == "包表达" and entry.entry_key.startswith('["observed"') for entry in entries
    )


def test_disable_unused_only_observed_empty_detail_without_usage(tmp_path: Path) -> None:
    path = tmp_path / "language.sqlite"
    store = LanguageStore(path)
    store.open()
    kind = LanguageKind.EXPRESSION
    keys = _insert_empty_observed_entries(
        path,
        kind,
        ("可停用甲", "可停用乙", "可停用丙", "有使用", "有释义", "已审核", "已移除"),
    )
    store.record_usage(kind, [keys["有使用"]], datetime(2026, 1, 1, tzinfo=UTC))
    with closing(connect(path)) as connection:
        connection.execute(
            "UPDATE language_entries SET detail = '有释义场景' WHERE text = '有释义'"
        )
        connection.commit()
    store.review_expressions(
        [keys["已审核"]],
        ExpressionReviewStatus.APPROVED,
        "",
        datetime(2026, 1, 1, tzinfo=UTC),
    )
    store.set_removed(kind, [keys["已移除"]], True)
    now = datetime(2026, 1, 2, tzinfo=UTC)

    assert store.disable_unused(kind, 2, now) == 2
    entries = {entry.entry_key: entry for entry in store.entries(kind, include_disabled=True)}
    assert not entries[keys["可停用甲"]].is_enabled
    assert not entries[keys["可停用乙"]].is_enabled
    assert entries[keys["可停用丙"]].is_enabled
    assert entries[keys["有使用"]].is_enabled
    assert entries[keys["有释义"]].is_enabled
    assert entries[keys["已审核"]].is_enabled
    assert entries[keys["已移除"]].is_removed
    assert store.disable_unused(kind, 10, now) == 1
    assert not store.entries(kind, include_disabled=True)[2].is_enabled


def test_disable_unused_respects_jargon_classification_and_excludes_manual_package(
    tmp_path: Path,
) -> None:
    path = tmp_path / "language.sqlite"
    store = LanguageStore(path)
    store.open()
    kind = LanguageKind.JARGON
    keys = _insert_empty_observed_entries(path, kind, ("候选黑话", "已定性黑话"), evidence_count=4)
    manual = store.add_entry(kind, LanguageContent("手工黑话", ""))
    package = LanguagePackageRow(LanguageContent("包内黑话", ""), 1, "合成包", "{}")
    assert store.save_package(kind, [package]) == 1
    store.classify_jargons(
        [keys["已定性黑话"]], JargonStatus.NON_JARGON, datetime(2026, 1, 1, tzinfo=UTC)
    )

    assert store.disable_unused(kind, 10, datetime(2026, 1, 2, tzinfo=UTC)) == 1
    entries = store.entries(kind, include_disabled=True)
    assert not next(entry for entry in entries if entry.entry_key == keys["候选黑话"]).is_enabled
    assert next(entry for entry in entries if entry.entry_key == keys["已定性黑话"]).is_enabled
    assert next(entry for entry in entries if entry.entry_key == manual).is_enabled
    assert any(entry.entry_key.startswith("package:") for entry in entries)


def test_restored_entry_gets_clock_timestamp_and_one_day_protection(tmp_path: Path) -> None:
    path = tmp_path / "language.sqlite"
    now = datetime(2026, 1, 1, tzinfo=UTC)
    clock = ManualClock(now)
    store = LanguageStore(path, clock=clock)
    store.open()
    keys = _insert_empty_observed_entries(
        path, LanguageKind.EXPRESSION, ("恢复后保护", "已有使用计数")
    )
    assert store.disable_unused(LanguageKind.EXPRESSION, 10, now) == 2
    assert store.update_entry(LanguageKind.EXPRESSION, keys["已有使用计数"], None, True)
    first_restored_at = clock.now().isoformat()
    with closing(connect(path)) as connection:
        initial = connection.execute(
            "SELECT first_used_at, use_count, restored_at FROM language_usage WHERE entry_key = ?",
            (keys["已有使用计数"],),
        ).fetchone()
    assert initial is not None
    assert initial[1] == 0 and initial[2] == first_restored_at
    store.record_usage(LanguageKind.EXPRESSION, [keys["已有使用计数"]], clock.now())
    assert store.update_entry(LanguageKind.EXPRESSION, keys["已有使用计数"], None, False)
    with closing(connect(path)) as connection:
        before = connection.execute(
            "SELECT first_used_at, use_count, restored_at FROM language_usage WHERE entry_key = ?",
            (keys["已有使用计数"],),
        ).fetchone()
    assert before is not None
    assert before[0] == initial[0]
    assert before[1] == 1 and before[2] == first_restored_at

    clock.advance(timedelta(hours=1))
    assert store.update_entry(LanguageKind.EXPRESSION, keys["已有使用计数"], None, True)
    with closing(connect(path)) as connection:
        after = connection.execute(
            "SELECT first_used_at, use_count, restored_at FROM language_usage WHERE entry_key = ?",
            (keys["已有使用计数"],),
        ).fetchone()
    assert after is not None
    assert after[0] == before[0]
    assert after[1] == before[1]
    assert after[2] == clock.now().isoformat()

    assert store.update_entry(LanguageKind.EXPRESSION, keys["恢复后保护"], None, True)
    assert store.disable_unused(LanguageKind.EXPRESSION, 10, clock.now()) == 0
    clock.advance(timedelta(days=1, seconds=1))
    assert store.disable_unused(LanguageKind.EXPRESSION, 10, clock.now()) == 1


def _insert_empty_observed_entries(
    path: Path,
    kind: LanguageKind,
    texts: tuple[str, ...],
    *,
    evidence_count: int = 1,
) -> dict[str, str]:
    keys: dict[str, str] = {}
    with closing(connect(path)) as connection, connection:
        for entry_index, text in enumerate(texts, start=1):
            cursor = connection.execute(
                """INSERT INTO language_entries
                   (kind, text, detail, example, text_key, detail_key)
                   VALUES (?, ?, '', '', ?, '')""",
                (kind, text, text.lower()),
            )
            entry_id = cursor.lastrowid
            key = f'["observed",{entry_id}]'
            keys[text] = key
            for evidence_index in range(evidence_count):
                source_key = f"synthetic:{entry_index}:{evidence_index}"
                record_id = entry_index * 10 + evidence_index
                connection.execute(
                    "INSERT INTO language_observations VALUES (?, ?, ?)",
                    (source_key, record_id, f"person:{evidence_index}"),
                )
                connection.execute(
                    "INSERT INTO language_evidence VALUES (?, ?)", (entry_id, source_key)
                )
    return keys


def test_jargon_match_keeps_senses_and_uses_frequency_and_position() -> None:
    entries = [
        LanguageEntry("XP", "本局胜负", "", 20, (31,), frozenset()),
        LanguageEntry("GO", "向前走", "", 4, (32,), frozenset()),
        LanguageEntry("gO", "现在开始", "", 4, (33,), frozenset()),
        LanguageEntry("GO", "向前走", "", 3, (34,), frozenset()),
        LanguageEntry("now", "此刻", "", 20, (35,), frozenset()),
        LanguageEntry("absent", "并未命中", "", 99, (36,), frozenset()),
    ]
    entries = [replace(entry, jargon_status=JargonStatus.CONFIRMED) for entry in entries]
    matches = match_jargons(
        ["<message id='1'> NOW", "xp", "gO"], entries, {"go": TermFrequency(2, 4)}
    )
    assert [match.evidence_ids for match in matches] == [(32, 34), (33,), (35,), (31,)]
    assert match_jargons(["<message tag='XP'> 空白"], entries, {}) == []
    assert format_language([], jargon=True) == ""
    block = format_language(matches, jargon=True)
    assert "- XP：本局胜负" in block
    assert "- GO：向前走" in block
    assert "- now：此刻" in block


def test_expression_topic_speaker_avoid_and_limit() -> None:
    entries = [
        LanguageEntry(f"说法{index}", "庆祝跑步", "", index + 1, (index,), frozenset({str(index)}))
        for index in range(5)
    ]
    hits = select_expressions(entries, "刚跑步回来", "庆祝", ("说法4",), "0")
    assert [entry.text for entry in hits] == ["说法0", "说法3", "说法2"]
    assert select_expressions(entries, "问候", "", (), "0") == []


def test_expression_block_has_no_char_budget() -> None:
    """选中的长表达完整进入参考块，不再按字数裁剪（D120）。"""
    entries = [
        LanguageEntry(
            f"说法{index}" + "长" * 300,
            f"场景{index}" + "景" * 300,
            "",
            1,
            (index,),
            frozenset(),
        )
        for index in range(5)
    ]
    block = format_language(entries, jargon=False)
    assert len(block) > 3000
    for entry in entries:
        assert f"可用「{entry.text}」" in block


def test_jargon_block_has_no_char_budget(tmp_path: Path) -> None:
    """超长黑话完整注入，只受 10 条上限约束（D120）。"""
    store = LanguageStore(tmp_path / "language.sqlite")
    store.open()
    details = [f"释义{index:02}" + "义" * 150 for index in range(11)]
    for index, detail in enumerate(details):
        store.add_entry(LanguageKind.JARGON, LanguageContent(f"黑话{index:02}", detail))
    block = store.jargon_reference([f"黑话{index:02}" for index in range(11)])
    assert len([line for line in block.splitlines() if line.startswith("- ")]) == 10
    assert len(block) > 700
    assert all(detail in block for detail in details[:10])
    assert details[10] not in block


def test_keyword_fallback_has_no_char_budget(tmp_path: Path) -> None:
    """关键词回退路径最多 3 条，长条目完整注入（D120）。"""
    store = LanguageStore(tmp_path / "language.sqlite")
    store.open()
    details = [f"庆祝跑步{index}" + "景" * 150 for index in range(3)]
    for index, detail in enumerate(details):
        store.add_entry(
            LanguageKind.EXPRESSION,
            LanguageContent(f"说法{index}" + "说" * 70, detail),
        )
    block = store.expression_reference("跑步", "庆祝", (), "合成人物")
    assert len([line for line in block.splitlines() if line.startswith("- 当「")]) == 3
    assert len(block) > 700
    assert all(detail in block for detail in details)


def test_observing_existing_expression_keeps_example_and_counts_unique_messages(
    tmp_path: Path,
) -> None:
    store = LanguageStore(tmp_path / "language.sqlite")
    store.open()
    initial = LanguageSample("timeline:1", 1, "person:1", "跑步时说月兔冲线")
    later = LanguageSample("from-channel", 2, "person:2", "又说月兔冲线")
    store.observe(
        [initial], [LanguageProposal(LanguageKind.EXPRESSION, "月兔冲线", "庆祝跑步", (1, 99))]
    )
    store.observe([later], [])
    store.observe([LanguageSample("from-channel", 3, "person:2", later.content)], [])
    [entry] = store.entries(LanguageKind.EXPRESSION)
    assert entry.detail == "庆祝跑步"
    assert entry.example == initial.content
    assert entry.count == 2
    assert entry.evidence_ids == (1, 2)
    assert entry.speakers == {"person:1", "person:2"}


def test_observe_prechecks_outside_gate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """存在性预查在写门闩外的只读连接上完成。"""
    path = tmp_path / "language.sqlite"
    store = LanguageStore(path)
    store.open()
    gate_depth = 0
    prechecked_in_gate: list[bool] = []
    observation = LanguageStore._observation

    @contextmanager
    def trace(database: Path, *, operation: str) -> Iterator[Connection]:
        nonlocal gate_depth
        gate_depth += 1
        try:
            with write_transaction(database, operation=operation) as connection:
                yield connection
        finally:
            gate_depth -= 1

    def spy(
        self: LanguageStore, connection: Connection, sample: LanguageSample
    ) -> tuple[str, int | None] | None:
        prechecked_in_gate.append(gate_depth > 0)
        return observation(self, connection, sample)

    monkeypatch.setattr(language_module, "write_transaction", trace)
    monkeypatch.setattr(LanguageStore, "_observation", spy)
    sample = LanguageSample("timeline:77", 77, "person:1", "门闩外预查")
    store.observe([sample], [])
    store.observe_extraction(
        LanguageKind.EXPRESSION,
        "synthetic-scope",
        [sample],
        {77: "门闩外预查"},
        [],
    )
    assert prechecked_in_gate == [False, False]


def test_observe_concurrent_duplicate_is_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """两个观察并发处理同一样本时只有一次生效。"""
    path = tmp_path / "language.sqlite"
    store = LanguageStore(path)
    store.open()
    barrier = Barrier(2)
    observation = LanguageStore._observation

    def wait_at_precheck(
        self: LanguageStore, connection: Connection, sample: LanguageSample
    ) -> tuple[str, int | None] | None:
        result = observation(self, connection, sample)
        barrier.wait(timeout=10)
        return result

    monkeypatch.setattr(LanguageStore, "_observation", wait_at_precheck)
    sample = LanguageSample("timeline:88", 88, "person:1", "并发去重")
    proposal = LanguageProposal(LanguageKind.EXPRESSION, "并发去重", "并发场景", (88,))
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(store.observe, [sample], [proposal]) for _ in range(2)]
        for future in futures:
            future.result(timeout=10)

    with closing(open_connection(path, read_only=True)) as connection:
        assert connection.execute("SELECT count(*) FROM language_observations").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM language_entries").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM language_evidence").fetchone()[0] == 1


def test_language_queries_use_indexes(tmp_path: Path) -> None:
    """预查和提案写入的关键查询都走索引，没有全表 SCAN。"""
    path = tmp_path / "language.sqlite"
    LanguageStore(path).open()
    queries = {
        "observations_by_source": (
            "SELECT record_id FROM language_observations WHERE source_key = ?",
            ("timeline:1",),
        ),
        "entries_by_kind": (
            "SELECT id, text_key FROM language_entries WHERE kind = ?",
            (LanguageKind.EXPRESSION,),
        ),
        "received_imports": (
            "SELECT instance, source_key, text FROM language_import_rows "
            "WHERE table_name = ? AND status = 'received'",
            (EXPRESSION_TABLE,),
        ),
        "entry_by_content": (
            "SELECT id FROM language_entries WHERE (kind, text_key, detail_key) = (?, ?, ?)",
            (LanguageKind.EXPRESSION, "a", "b"),
        ),
        "extraction_by_source": (
            "SELECT 1 FROM language_extractions WHERE kind = ? AND source_key = ?",
            (LanguageKind.EXPRESSION, "timeline:1"),
        ),
        "evidence_by_entry": (
            "SELECT 1 FROM language_evidence WHERE entry_id = ? AND source_key = ?",
            (1, "timeline:1"),
        ),
    }
    with closing(open_connection(path, read_only=True)) as connection:
        for name, (query, parameters) in queries.items():
            details = [
                row["detail"]
                for row in connection.execute("EXPLAIN QUERY PLAN " + query, parameters)
            ]
            assert details, name
            assert not any(detail.startswith("SCAN") for detail in details), (name, details)


def test_presented_evidence_must_be_a_prefix_of_the_original(tmp_path: Path) -> None:
    store = LanguageStore(tmp_path / "language.sqlite")
    store.open()
    sample = LanguageSample("timeline:51", 51, "person:1", "真实用语，另有参考")
    store.observe(
        [sample],
        [LanguageProposal(LanguageKind.EXPRESSION, "伪造词", "合成情景", (51,))],
        presented_content={51: "伪造词"},
    )
    assert not store.entries(LanguageKind.EXPRESSION)


def test_jargon_stays_out_of_retrieval_until_evidence_exists(tmp_path: Path) -> None:
    store = LanguageStore(tmp_path / "language.sqlite")
    store.open()
    for number in range(1, 4):
        sample = LanguageSample(f"timeline:{number}", number, "person:1", "小队集合 GO")
        store.observe(
            [sample], [LanguageProposal(LanguageKind.JARGON, "Go", "集合完成", (number,))]
        )
        assert not store.jargon_reference(["GO"])
    sample = LanguageSample("timeline:4", 4, "person:1", "集合，go")
    store.observe([sample], [LanguageProposal(LanguageKind.JARGON, "go", "集合完成", (4,))])
    assert "Go：集合完成" in store.jargon_reference(["GO"])


def _save_online_expression(
    store: LanguageStore, source_key: str, record_id: int, text: str, detail: str
) -> None:
    sample = LanguageSample(source_key, record_id, f"person:{record_id}", text)
    store.observe([sample], [])
    store.observe_extraction(
        LanguageKind.EXPRESSION,
        "synthetic-scope",
        [sample],
        {record_id: text},
        [LanguageProposal(LanguageKind.EXPRESSION, text, detail, (record_id,))],
    )


@pytest.mark.parametrize("operation", ["deduplicate", "curate_online", "curate_observed"])
def test_duplicate_operations_keep_original_evidence(tmp_path: Path, operation: str) -> None:
    store = LanguageStore(tmp_path / "language.sqlite")
    store.open()
    kind = LanguageKind.EXPRESSION
    text = "月兔冲线"
    _save_online_expression(store, "timeline:2", 2, text, "庆祝")
    store.observe(
        [LanguageSample("timeline:1", 1, "person:1", text)],
        [LanguageProposal(kind, text, "庆祝", (1,))],
    )
    before = store.expression_pool()
    observed = next(item for item in before if item.entry_key.startswith('["observed",'))
    online = next(item for item in before if item.entry_key.startswith("online:"))
    assert observed.evidence_ids == (1,) and online.evidence_ids == (2,)
    if operation == "deduplicate":
        assert store.deduplicate(kind) == 1
    elif operation == "curate_online":
        assert store.curate_expression(online, observed)
    else:
        assert store.curate_expression(observed, online)
    [active] = store.expression_pool()
    assert active.entry_key == (online if operation == "curate_observed" else observed).entry_key
    after = store.entries(kind, include_disabled=True)
    assert {item.entry_key: item.evidence_ids for item in after} == {
        observed.entry_key: (1,),
        online.entry_key: (2,),
    }
