"""更正、回滚与派生记忆排序专项。"""

from contextlib import closing
from datetime import timedelta

import pytest
from alembic import command

from aureus.common.sqlite import open_connection
from aureus.core.migrations import _alembic_config
from aureus.memory import MemoryHit, MemorySource, parse_delta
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
