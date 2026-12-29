"""D517. Indexed effective short terms, coexistence with trigram and bounded rebuilds."""

from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from sqlite3 import Connection

import pytest

from aureus.common import AureusPaths, ManualClock
from aureus.common.memory_token_schema import TOKEN_OBJECTS, TOKEN_SHADOWS
from aureus.common.sqlite import open_connection
from aureus.core.migration_schema import create_schema, validate_schema
from aureus.core.migrations import _upgrade_database, prepare_database
from aureus.memory import HistoricalMemory, MemoryEntry, MemoryIndex, MemorySource
from aureus.memory.fact_supports import RESOURCE_ROWS
from aureus.memory.sparse import ranked_matches, topic_terms
from aureus.memory.token_index import REBUILD_BATCH, TOKENIZER_REVISION, TokenCoverage
from aureus.timeline import ActorType, TimelineDatabase

NOW = datetime(2026, 12, 20, tzinfo=UTC)


@pytest.fixture
def store(tmp_path: Path) -> Iterator[tuple[Path, TimelineDatabase, MemoryIndex]]:
    path = tmp_path / "synthetic.db"
    clock = ManualClock(NOW)
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    index = MemoryIndex(path, timeline, clock)
    index.open()
    try:
        yield path, timeline, index
    finally:
        index.close()
        timeline.close()


def _paragraph(key: int, text: str) -> HistoricalMemory:
    return HistoricalMemory(MemorySource("synthetic", "memory", "paragraphs", (key,)), text)


def _assert_plan(db: Connection) -> None:
    for kind, source in (
        ("history", "memory_history ON memory_history.id=matches.entry_id"),
        ("summary", f"({RESOURCE_ROWS}) candidate ON candidate.id=matches.entry_id"),
    ):
        matches = ranked_matches(("海棠", "天文馆"), kind)
        plan = [
            row[3]
            for row in db.execute(
                "EXPLAIN QUERY PLAN "
                + matches.prefix
                + "SELECT * FROM matches CROSS JOIN "
                + source,
                matches.parameters,
            )
        ]
        assert any("memory_token_fts VIRTUAL TABLE INDEX" in step and ":M" in step for step in plan)
        assert not any(
            step.startswith(("SCAN memory_history ", "SCAN fact ", "SCAN delta ", "SCAN d "))
            for step in plan
        )
        if kind == "history":
            assert any(
                "memory_history_fts VIRTUAL TABLE INDEX" in step and ":M" in step for step in plan
            )
            assert any(
                "memory_edits_fts VIRTUAL TABLE INDEX" in step and ":M" in step for step in plan
            )
            assert any("SEARCH memory_history USING INTEGER PRIMARY KEY" in step for step in plan)
        else:
            assert any("SEARCH fact USING INTEGER PRIMARY KEY" in step for step in plan)
            assert any("SEARCH s USING INTEGER PRIMARY KEY" in step for step in plan)
            assert f"LIMIT {REBUILD_BATCH}" in matches.prefix


@pytest.mark.parametrize("missing", [True, False])
def test_short_term_index_plan(
    store: tuple[Path, TimelineDatabase, MemoryIndex], missing: bool
) -> None:
    path, _, index = store
    assert index.token_coverage() == TokenCoverage(TOKENIZER_REVISION, 0, 0, True)
    assert not index.search(("海棠",), (), 4)
    total = REBUILD_BATCH + 5
    index.publish(_paragraph(i, f"海棠天文馆 {i}") for i in range(total))
    [mixed] = index.search(("海棠", "天文馆"), (), 1)
    assert mixed.relevance == 2 and mixed.sparse_score < 0
    index.close()
    with closing(open_connection(path)) as db, db:
        if missing:
            db.execute("DROP TABLE memory_token_fts")
        else:
            db.execute("UPDATE memory_token_coverage SET tokenizer='obsolete'")
    index.open()
    assert index.token_coverage() == TokenCoverage(TOKENIZER_REVISION, 0, total, False)
    with index.read_connection() as db:
        _assert_plan(db)
        assert db.execute("SELECT count(*) FROM memory_token_documents").fetchone()[0] == total
    assert not index.search(("海棠",), (), 2)
    [long_term] = index.search(("海棠", "天文馆"), (), 1)
    assert long_term.relevance == 1 and long_term.sparse_score < 0
    # An edit made during coverage must survive the later cursor pass.
    assert index.update_resource("history", total, "港口码头", None)
    assert index.token_coverage().pending == total - 1
    assert index.index_more(999, lambda _: None) == 0
    assert index.token_coverage().pending == total - REBUILD_BATCH - 1
    index.close()
    index.open()
    assert index.index_more(999, lambda _: None) == 0
    assert index.token_coverage() == TokenCoverage(TOKENIZER_REVISION, total, 0, True)
    [edited] = index.search(("港口",), (), 1)
    assert edited.text == "港口码头"
    assert len(index.search(("海棠",), (), total)) == total - 1
    with index.read_connection() as db:
        _assert_plan(db)


def test_effective_projection_and_literal_tokens(
    store: tuple[Path, TimelineDatabase, MemoryIndex],
) -> None:
    path, timeline, index = store
    index.publish([_paragraph(1, 'ＡＢ光谱 a" OR * 迷雾 Straße')])
    for term in ("ab", "ａＢ", 'a"', "* ", "ＯＲ", "STRASSE"):
        [hit] = index.search((term,), (), 2)
        assert hit.relevance == 1
    assert not index.search(('" OR "',), (), 2)
    assert not index.search(("_%",), (), 2)
    assert not index.search(("a\x00b",), (), 2)
    assert index.update_resource("history", 1, "宇宙飞船", None)
    assert not index.search(("光谱", "Straße"), (), 2)
    [updated] = index.search(("宇宙", "宇宙飞船"), (), 2)
    assert updated.relevance == 2 and updated.sparse_score < 0
    assert index.update_resource("history", 1, None, False)
    assert not index.search(("宇宙",), (), 2)
    assert index.update_resource("history", 1, None, True)
    assert index.search(("宇宙",), (), 2)
    assert index.set_resources_removed([("history", 1)], True)
    assert not index.search(("宇宙",), (), 2)
    assert index.set_resources_removed([("history", 1)], False)
    [resource], _, _ = index.browse_text_resources("宇宙", "", "", "", 0, 10)
    assert index.permanently_remove([("history", 1, resource["removal_version"])])
    assert not index.search(("宇宙",), (), 2)
    with closing(open_connection(path)) as db:
        assert not db.execute("SELECT 1 FROM memory_token_documents").fetchone()
        assert not db.execute("SELECT 1 FROM memory_token_fts").fetchone()
    event = timeline.append("diary_written", "海豚跃出海面", ActorType.ME)
    assert index.index_more(2, lambda row: MemoryEntry("我", row.content)) == 1
    assert index.search(("海豚",), (), 2)
    assert index.update_resource("live", event.id, "岸边礁石", None)
    assert not index.search(("海豚",), (), 2)
    assert index.search(("礁石",), (), 2)


def test_mixed_terms_and_noise() -> None:
    assert topic_terms("我喜欢R2机器人")[0] == "R2机器人"
    assert topic_terms("花花整理了行李", names=("花花",))[0] == "花花"
    assert "熵焓" in topic_terms("熵焓！")
    assert not topic_terms("嗯嗯，咱们继续吧。")
    assert not topic_terms("***！？ the ok")
    assert len(topic_terms("天体 海洋 海豚 足球 羽毛球", limit=99)) == 3


def test_legacy_migration_leaves_coverage_to_the_store(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path)
    paths.data_dir.mkdir(parents=True)
    _upgrade_database(paths.database_file, "0036_fact_versions")
    with closing(open_connection(paths.database_file)) as db, db:
        db.execute(
            """INSERT INTO memory_summary_deltas VALUES(
            2,'synthetic','group','历史段落','[]','[]',?)""",
            (NOW.isoformat(),),
        )
    result = prepare_database(paths, ManualClock(NOW))
    assert result.from_version == "0036_fact_versions" and result.backup_path
    with closing(open_connection(paths.database_file)) as db:
        for key in (*TOKEN_OBJECTS, *TOKEN_SHADOWS):
            assert db.execute("SELECT 1 FROM sqlite_schema WHERE type=? AND name=?", key).fetchone()
        assert not db.execute("SELECT 1 FROM memory_token_documents").fetchone()
        assert db.execute("SELECT summary FROM memory_summary_deltas").fetchone()[0] == "历史段落"

    with closing(open_connection(tmp_path / "unversioned.db")) as db:
        create_schema(db)
        for statement in TOKEN_OBJECTS.values():
            db.execute(statement)
        validate_schema(db)
