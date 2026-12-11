"""更正、回滚与派生记忆排序专项。"""

from contextlib import closing
from datetime import timedelta

import pytest
from alembic import command

from aureus.common.sqlite import open_connection
from aureus.core.migrations import _alembic_config
from aureus.memory import HistoricalMemory, MemoryHit, MemorySource, parse_delta
from aureus.memory.consolidation import feedback_weight, reinforced_retention_weight
from tests.heartbeat.test_memory_summary import Rig, _answer
from tests.heartbeat.test_memory_summary import rig as rig


@pytest.mark.asyncio
async def test_correction_rollback_restores_exact_state(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AUREUS_DB_PATH", str(rig.path))
    config = _alembic_config()
    command.stamp(config, "0003_expression_runtime_versions")
    command.upgrade(config, "0004_hybrid_memory")
    rig.index.summary_person_for_claim = lambda _conn, _scope, _account: 17
    for offset, excerpt, place, replaces in (
        (1, "我目前住在晴桂巷。", "晴桂巷", None),
        (3, "我搬到梧桐路。", "梧桐路", 1),
    ):
        message = f"m{offset}"
        rig.add(message, excerpt)
        rig.add(f"m{offset + 1}", "合成上下文")
        window = rig.window()
        delta = parse_delta(_answer(place, excerpt, message=message, replaces=replaces), window)
        assert await rig.index.async_commit_summary(window, delta, rig.source.check_window)

    def read_state() -> tuple[list[tuple[int, int | None]], list[tuple[str, str, str | None]]]:
        with closing(open_connection(rig.path, read_only=True)) as conn:
            return (
                [
                    tuple(row)
                    for row in conn.execute(
                        "SELECT id, superseded_by FROM memory_summary_facts ORDER BY id"
                    )
                ],
                [
                    tuple(row)
                    for row in conn.execute(
                        "SELECT target_kind,target_key,resolved_at FROM memory_stale_marks "
                        "ORDER BY target_kind"
                    )
                ],
            )

    facts, marks = read_state()
    assert facts == [(1, 2), (2, None)]
    assert marks == [("profile", "17", None), ("summary", "1", None)]
    with closing(open_connection(rig.path, read_only=True)) as conn:
        applied = conn.execute("SELECT * FROM memory_correction_audits").fetchone()
    assert applied["status"] == "applied" and applied["affected_person_ids"] == "[17]"
    operation = applied["operation_id"]
    assert await rig.index.rollback_memory_correction(operation)
    assert not await rig.index.rollback_memory_correction(operation)
    facts, marks = read_state()
    assert facts == [(1, None), (2, 2)] and all(mark[-1] for mark in marks)
    assert [
        hit.text for hit in rig.index.search_graph_recall(("阿青",), 3, summary_scope=rig.scope)
    ] == ["阿青：居住地点是晴桂巷。"]


@pytest.mark.asyncio
async def test_reinforcement_extends_effective_half_life_with_fake_clock(
    rig: Rig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUREUS_DB_PATH", str(rig.path))
    config = _alembic_config()
    command.stamp(config, "0003_expression_runtime_versions")
    command.upgrade(config, "0004_hybrid_memory")
    now = rig.clock.now()
    first = MemorySource("aureus", "memory", "summary_facts", (1,))
    second = MemorySource("aureus", "memory", "summary_facts", (2,))
    hits = [MemoryHit(None, now, "", "同龄甲", first), MemoryHit(None, now, "", "同龄乙", second)]
    assert rig.index.fuse_recall(hits, (), (), 2) == hits
    await rig.index.reinforce_recall([second.encode()])
    rig.clock.advance(timedelta(days=45))
    assert rig.index.fuse_recall(hits, (), (), 2) == hits[::-1]
    assert (
        reinforced_retention_weight(rig.clock.now().timestamp(), now.timestamp(), 30, 180, 1) == 0.5
    )
    assert feedback_weight(100, 0) == 1.5
    assert feedback_weight(0, 100) == 0.5


@pytest.mark.parametrize("rig", [True], indirect=True)
@pytest.mark.parametrize("table", ["paragraphs", "episodes", "fact_claims"])
@pytest.mark.asyncio
async def test_planner_recall_ranks_all_memory_types_without_expiring_sources(
    rig: Rig, table: str
) -> None:
    old = MemorySource("fixture", "memory", table, (1,))
    recent = MemorySource("fixture", "memory", table, (2,))
    stamp = rig.clock.now()
    rig.index.publish([HistoricalMemory(old, "上次星图只有南门二", recorded_at=stamp)])
    rig.clock.advance(timedelta(days=3650))
    rig.index.publish([HistoricalMemory(recent, "本次星图", recorded_at=rig.clock.now())])
    hits = rig.index.search(["星图"], (), 2)
    assert [hit.source for hit in hits] == [recent, old]
    assert [hit.source for hit in rig.index.search(["南门二"], (), 1)] == [old]
    assert rig.index.rank_recalled(list(reversed(hits))) == hits

    await rig.index.reinforce_recall([old.encode(), old.encode()])
    rig.clock.advance(timedelta(days=45))
    rig.index.close()
    rig.index.open()
    assert rig.index.search(["星图"], (), 1)[0].source == old
    assert rig.index.fuse_recall(hits, (), (), 2) == hits[::-1]
    assert rig.index.rank_recalled(hits) == hits[::-1]
    assert rig.index.get_history(old) == HistoricalMemory(
        old, "上次星图只有南门二", recorded_at=stamp
    )


@pytest.mark.parametrize("rig", [True], indirect=True)
@pytest.mark.asyncio
async def test_undated_source_and_timeline_use_real_recall_time_not_feedback(rig: Rig) -> None:
    source = MemorySource("fixture", "memory", "paragraphs", (1,))
    undated = MemoryHit(None, None, "", "无日期", source)
    timeline = MemoryHit(2, rig.clock.now(), "", "日记")
    assert timeline.recall_key == "timeline:2"
    await rig.index.reinforce_recall([source.encode(), "timeline:2"])
    recalled_at = rig.clock.now().timestamp()
    rig.clock.advance(timedelta(days=45))
    change = rig.index.recall_reinforcement_change(
        [source.encode()], feedback=True, rating="useful"
    )
    assert change is not None
    with closing(open_connection(rig.path)) as conn, conn:
        change(conn)
        rows = conn.execute(
            "SELECT item_key,reinforce_count,last_reinforced_at,useful_votes "
            "FROM memory_reinforcement ORDER BY item_key"
        ).fetchall()
    assert [tuple(row) for row in rows] == [
        (source.encode(), 1, recalled_at, 1),
        ("timeline:2", 1, recalled_at, 0),
    ]
    fresh = MemoryHit(3, rig.clock.now(), "", "刚写的日记")
    assert rig.index.rank_recalled([undated, timeline, fresh]) == [fresh, undated, timeline]
