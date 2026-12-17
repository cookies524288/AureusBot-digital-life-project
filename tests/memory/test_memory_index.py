"""真实临时 SQLite 的增量索引、转义、排序和事务行为（D80）。"""

import asyncio
import sqlite3
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from threading import Event

import pytest

from aureus.common import ManualClock
from aureus.common.sqlite import WriteGateTimeoutError, open_connection, write_transaction
from aureus.core.post_baseline_schema import POST_BASELINE_OBJECTS
from aureus.memory import (
    HistoricalMemory,
    MemoryEntry,
    MemoryGraphSource,
    MemoryIndex,
    MemorySource,
    parse_delta,
)
from aureus.memory import index_store as index_module
from aureus.memory.index_store import MemoryHit
from aureus.timeline import ActorType, TimelineDatabase, TimelineRecord
from tests.heartbeat.test_memory_summary import Rig, _answer
from tests.heartbeat.test_memory_summary import rig as rig


@pytest.fixture
def opened(tmp_path: Path) -> Iterator[tuple[TimelineDatabase, MemoryIndex]]:
    timeline = TimelineDatabase(
        tmp_path / "aureus.db", ManualClock(datetime(2026, 11, 20, tzinfo=UTC))
    )
    timeline.open()
    index = MemoryIndex(tmp_path / "aureus.db", timeline)
    index.open()
    yield timeline, index
    index.close()
    timeline.close()


def describe(record: TimelineRecord) -> MemoryEntry | None:
    return MemoryEntry("用户", record.content) if record.event_type == "diary_written" else None


def test_mixed_live_search_identifies_facts_by_event_type(
    opened: tuple[TimelineDatabase, MemoryIndex],
) -> None:
    timeline, index = opened
    interest = timeline.append("interest_changed", "astronomy", ActorType.ME)
    diary = timeline.append("diary_written", "astronomy", ActorType.ME)
    index.index_more(10, lambda record: MemoryEntry("我", record.content))

    hits = index.search(["astronomy"], (), 5)
    assert {hit.record_id: hit.is_fact for hit in hits} == {interest.id: True, diary.id: False}


@pytest.mark.parametrize("rig", [True], indirect=True)
@pytest.mark.asyncio
async def test_person_recall_filters_facts_profiles_and_history(rig: Rig) -> None:
    index = rig.index
    for number, sender in enumerate(("200", "201"), start=1):
        message = f"place-{number}"
        place = f"晴桂巷{number}号"
        excerpt = f"我住在{place}。"
        rig.add(message, excerpt, sender=sender)
        rig.add(f"context-{number}", "合成上下文")
        window = rig.window()
        delta = parse_delta(_answer(place, excerpt, message=message, sender=sender), window)
        assert await index.async_commit_summary(window, delta, rig.source.check_window)
    index.summary_person_for_claim = lambda _conn, _scope, sender: {"200": 1, "201": 2}.get(sender)
    keys = ("aureus:1", "maibot:fixture:one")
    for allows in (None, lambda scope: scope == rig.scope):
        index.summary_scope_allowed = allows
        hits = index.search(["晴桂巷"], (), 5, person_key=keys, summary_scope=rig.scope)
        assert [hit.text for hit in hits] == ["阿青：居住地点是晴桂巷1号。"]

    profiles = [(1, "甲", "甲画像"), (2, "乙", "乙画像")]
    index._profile_summaries = lambda person_ids: [
        profile for profile in profiles if person_ids is None or profile[0] in person_ids
    ]
    for number, key in enumerate((keys[1], "maibot:fixture:two"), start=1):
        source = MemorySource("fixture", "memory", "paragraphs", (number,))
        index.publish([HistoricalMemory(source, f"档案{number}", person_key=key)])
    batch = index.knowledge_missing("synthetic")
    await index.publish_knowledge_vectors("synthetic", batch, [(1.0,)] * len(batch))
    profile_source = MemorySource("aureus", "people", "profile_summary", (1,))
    with closing(open_connection(rig.path, read_only=True)) as connection:
        assert (
            connection.execute(
                "SELECT count(*) FROM memory_knowledge_vectors "
                "WHERE embedding_space='synthetic' AND item_kind='profile' AND item_key=?",
                (profile_source.encode(),),
            ).fetchone()[0]
            == 1
        )

    def search() -> set[str]:
        hits = index.search_knowledge_vectors(
            "synthetic", (1.0,), 20, summary_scope=rig.scope, person_keys=keys
        )
        return {hit.text for hit in hits}

    before_revocation = index.search_knowledge_vectors(
        "synthetic", (1.0,), 20, summary_scope=rig.scope, person_keys=keys
    )
    assert {hit.text for hit in before_revocation} == {
        "阿青：居住地点是晴桂巷1号。",
        "甲画像",
        "档案1",
    }
    profiles.clear()
    assert search() == {"阿青：居住地点是晴桂巷1号。", "档案1"}
    assert "甲画像" not in {hit.text for hit in index.recheck_profile_hits(before_revocation)}


def test_incremental_batches_skip_and_resume_cursor(
    opened: tuple[TimelineDatabase, MemoryIndex],
) -> None:
    timeline, index = opened
    first = timeline.append("diary_written", "木卫二有冰下海洋", ActorType.USER)
    skipped = timeline.append("state", "不收", ActorType.SYSTEM)
    assert index.index_more(1, describe) == 1
    assert [h.record_id for h in index.search(["冰下海洋"], (), 5)] == [first.id]
    assert index.index_more(1, describe) == 1
    index.close()
    index.open()
    seen: list[int] = []

    def counted(record: TimelineRecord) -> MemoryEntry | None:
        seen.append(record.id)
        return describe(record)

    second = timeline.append("diary_written", "今晚看海洋纪录片", ActorType.USER)
    assert index.index_more(10, counted) == 1
    assert seen == [second.id] and skipped.id not in seen
    assert [h.record_id for h in index.search(["海洋"], (), 5)] == [second.id, first.id]
    assert index.index_more(10, counted) == 0
    assert not index.search(["不收"], (), 5)


@pytest.mark.parametrize("keyword", ["木卫二", "海洋", 'a"b', "%木", "_木", "!木", '"木'])
def test_keywords_are_literal_and_searchable(
    opened: tuple[TimelineDatabase, MemoryIndex], keyword: str
) -> None:
    timeline, index = opened
    expected = timeline.append("diary_written", f"只有这里含有{keyword}字样", ActorType.USER)
    timeline.append("diary_written", "假木和别的字样", ActorType.USER)
    index.index_more(20, describe)
    hits = index.search([keyword], (), 5)
    assert [h.record_id for h in hits] == [expected.id]


def test_or_exclusion_newest_limit_and_truncation(
    opened: tuple[TimelineDatabase, MemoryIndex],
) -> None:
    timeline, index = opened
    first = timeline.append("diary_written", "木卫二" + "长" * 250, ActorType.USER)
    second = timeline.append("diary_written", "晚上海洋", ActorType.USER)
    third = timeline.append("diary_written", "海洋木卫二", ActorType.USER)
    index.index_more(100, describe)
    assert [h.record_id for h in index.search(["木卫二", "海洋"], (), 10)] == [
        third.id,
        second.id,
        first.id,
    ]
    hits = index.search(["木卫二", "海洋"], [third.id], 1)
    assert [h.record_id for h in hits] == [second.id]
    [hit] = index.search(["木卫二"], [third.id], 5)
    assert len(hit.text) == 180 and hit.actor_label == "用户" and hit.recorded_at == first.timestamp
    assert index.search([], (), 5) == []


def test_failed_description_rolls_back_entries_and_cursor(
    opened: tuple[TimelineDatabase, MemoryIndex],
) -> None:
    timeline, index = opened
    first = timeline.append("diary_written", "第一次木卫二", ActorType.USER)
    timeline.append("diary_written", "第二次木卫二", ActorType.USER)

    def broken(record: TimelineRecord) -> MemoryEntry:
        if record.id != first.id:
            raise OSError("假档案故障")
        return MemoryEntry("用户", record.content)

    with pytest.raises(OSError):
        index.index_more(20, broken)
    assert not index.search(["木卫二"], (), 5)
    assert index.index_more(20, describe) == 2
    assert len(index.search(["木卫二"], (), 5)) == 2


def test_index_write_waits_without_blocking_search(
    opened: tuple[TimelineDatabase, MemoryIndex], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    timeline, index = opened
    database = tmp_path / "aureus.db"
    committed = timeline.append("diary_written", "木卫二已有经验", ActorType.USER)
    assert index.index_more(1, describe) == 1
    pending = timeline.append("diary_written", "木卫二待保存经验", ActorType.USER)
    entered = Event()
    monkeypatch.setattr("aureus.common.sqlite.SQLITE_BUSY_TIMEOUT_SECONDS", 0.0)

    def index_pending() -> int:
        entered.set()
        return index.index_more(1, describe)

    with ThreadPoolExecutor(max_workers=2) as executor:
        with write_transaction(database, operation="test.memory_hold"):
            result = executor.submit(index_pending)
            assert entered.wait(2)
            snapshot = executor.submit(index.search, ["木卫二"], (), 5).result(timeout=2)
            assert [hit.record_id for hit in snapshot] == [committed.id]
            assert not result.done()
        assert result.result(timeout=2) == 1
    assert {hit.record_id for hit in index.search(["木卫二"], (), 5)} == {pending.id, committed.id}


def test_index_schema_and_publication_share_gate_but_history_reads_do_not(
    opened: tuple[TimelineDatabase, MemoryIndex], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    timeline, index = opened
    database = tmp_path / "aureus.db"
    second_index = MemoryIndex(database, timeline)
    source = MemorySource("fixture", "memory", "entities", (1,))
    original = HistoricalMemory(source, "合成原件")
    monkeypatch.setattr("aureus.common.sqlite.WRITE_GATE_TIMEOUT_SECONDS", 0.05)

    with (
        ThreadPoolExecutor(max_workers=1) as executor,
        write_transaction(database, operation="test.memory_holder"),
    ):
        initializing = executor.submit(second_index.open)
        with pytest.raises(WriteGateTimeoutError) as schema_error:
            initializing.result(timeout=2)
        assert schema_error.value.operation == "memory.index_schema"
        publishing = executor.submit(index.publish, [original])
        with pytest.raises(WriteGateTimeoutError) as publish_error:
            publishing.result(timeout=2)
        assert publish_error.value.operation == "memory.publish"
        assert executor.submit(index.get_history, source).result(timeout=2) is None

    second_index.open()
    try:
        assert index.publish([original]) == 1
        saved = second_index.get_history(source)
        assert saved is not None and saved.text == original.text
        assert second_index._conn is not None
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            second_index._conn.execute("CREATE TABLE unexpected (id INTEGER PRIMARY KEY)")
    finally:
        second_index.close()


def test_failed_publication_rolls_back_history_fts_graph_and_snapshot(
    opened: tuple[TimelineDatabase, MemoryIndex], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _timeline, index = opened
    database = tmp_path / "aureus.db"
    source = MemorySource("fixture", "memory", "entities", (1,))
    original = HistoricalMemory(source, "合成木卫二原件")
    paragraph = HistoricalMemory(
        MemorySource("fixture", "memory", "paragraphs", (2,)), "木卫二覆冰"
    )
    graph = MemoryGraphSource(source, "entity", "active", name="合成木卫二")
    register = index_module.register_bundle_source

    def broken_registration(
        conn: sqlite3.Connection, instance: str, sources: set[str], origin: str
    ) -> None:
        register(conn, instance, sources, origin)
        raise OSError("合成发布中断")

    with monkeypatch.context() as patch:
        patch.setattr(index_module, "register_bundle_source", broken_registration)
        with pytest.raises(OSError, match="合成发布中断"):
            index.publish(
                [original, paragraph], snapshot=("fixture", "failed"), graph_sources=[graph]
            )

    assert index.get_history(source) is None
    assert not index.search(["木卫二"], (), 5)
    with closing(open_connection(database, read_only=True)) as connection:
        graph_table = connection.execute(
            "SELECT name FROM sqlite_schema WHERE name = 'memory_graph_sources'"
        ).fetchone()
        assert graph_table is None
        assert connection.execute("SELECT count(*) FROM memory_graph_batches").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM memory_bundle_origins").fetchone()[0] == 0
    assert (
        index.publish([original, paragraph], snapshot=("fixture", "saved"), graph_sources=[graph])
        == 2
    )
    assert [hit.source for hit in index.search(["木卫二"], (), 5)] == [paragraph.source]
    assert len(index.read_graph(allowed_sources=[source]).nodes) == 1


@pytest.mark.asyncio
async def test_search_opens_connection_in_worker(
    opened: tuple[TimelineDatabase, MemoryIndex],
) -> None:
    timeline, index = opened
    timeline.append("diary_written", "后台查木卫二", ActorType.USER)
    index.index_more(20, describe)
    assert len(await asyncio.to_thread(index.search, ["木卫二"], (), 5)) == 1


def test_old_index_migration_and_rebuild_preserve_consolidation_progress(
    opened: tuple[TimelineDatabase, MemoryIndex], tmp_path: Path
) -> None:
    timeline, index = opened
    timeline.append("state", "未索引事件", ActorType.SYSTEM)
    first = timeline.append("diary_written", "第一条经历", ActorType.USER)
    index.index_more(10, describe)
    index.close()
    with closing(sqlite3.connect(tmp_path / "aureus.db")) as conn, conn:
        conn.execute("ALTER TABLE memory_index_state DROP COLUMN stable_rowid")
        conn.execute("UPDATE memory_index SET rowid=1 WHERE record_id=?", (first.id,))
    index.open()
    assert index.index_more(10, describe) == 0
    batch = index.consolidation_batch(1)
    assert batch is not None and batch.end == (0, first.id)
    assert index.save_consolidation(batch, [])
    assert not index.save_consolidation(batch, [])
    index.close()
    with closing(sqlite3.connect(tmp_path / "aureus.db")) as conn, conn:
        conn.execute("DROP TABLE memory_index")
    index.open()
    assert index.index_more(10, describe) == 2
    assert index.consolidation_batch(1) is None
    second = timeline.append("diary_written", "第二条经历", ActorType.USER)
    assert index.index_more(10, describe) == 1
    batch = index.consolidation_batch(1)
    assert batch is not None
    assert [item.reference for item in batch.items] == [f"timeline:{second.id}"]


@pytest.mark.parametrize(
    "person_keys, expected",
    [
        (("aureus:1",), (1,)),
        (("maibot:fixture:one", "aureus:invalid", "aureus:1:extra"), ()),
        ((), ()),
        (None, None),
    ],
)
def test_knowledge_vector_search_passes_profile_person_ids(
    opened: tuple[TimelineDatabase, MemoryIndex],
    person_keys: tuple[str, ...] | None,
    expected: tuple[int, ...] | None,
) -> None:
    _, index = opened
    with write_transaction(index._db_path, operation="test.knowledge_schema") as connection:
        connection.execute(POST_BASELINE_OBJECTS[("table", "memory_knowledge_vectors")])
    calls = []

    def profiles(person_ids: Sequence[int] | None) -> list[tuple[int, str, str]]:
        calls.append(person_ids)
        return []

    index._profile_summaries = profiles
    assert index.search_knowledge_vectors("synthetic", (1.0,), 5, person_keys=person_keys) == []
    assert calls == [expected]


def test_recheck_profile_hits_only_checks_hit_persons(
    opened: tuple[TimelineDatabase, MemoryIndex],
) -> None:
    _, index = opened
    calls = []
    profiles = [(1, "甲", "甲画像"), (2, "乙", "乙画像")]

    def provider(person_ids: Sequence[int] | None) -> list[tuple[int, str, str]]:
        calls.append(person_ids)
        assert person_ids is not None
        return [profile for profile in profiles if profile[0] in person_ids]

    index._profile_summaries = provider
    hits = [
        MemoryHit(
            None, None, name, text, MemorySource("aureus", "people", "profile_summary", (pid,))
        )
        for pid, name, text in profiles
    ]
    ordinary = MemoryHit(1, None, "普通", "正文")
    assert index.recheck_profile_hits([*hits, ordinary]) == [*hits, ordinary]
    assert calls == [(1, 2)]
    profiles[:] = [(1, "甲", "甲画像已变化")]
    assert index.recheck_profile_hits([*hits, ordinary]) == [ordinary]
    assert calls == [(1, 2), (1, 2)]
    assert index.recheck_profile_hits([ordinary]) == [ordinary]
    assert len(calls) == 2
