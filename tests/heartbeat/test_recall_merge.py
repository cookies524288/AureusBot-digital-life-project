"""D172：多轮记忆召回保持顺序、来源并按完整条目预算合并。"""

from datetime import UTC, datetime

from aureus.common import MemoryConfig
from aureus.heartbeat.recall import format_recall_hits, merge_recall_results
from aureus.memory import MemoryHit, MemorySource


def _hit(record_id: int, text: str, *, source: MemorySource | None = None) -> MemoryHit:
    return MemoryHit(record_id, datetime(2026, 11, 28, tzinfo=UTC), "日记", text, source=source)


def test_multi_round_recall_deduplicates_in_query_order_and_preserves_source() -> None:
    first_source = MemorySource("aureus", "memory", "paragraphs", (7,))
    second_source = MemorySource("aureus", "memory", "paragraphs", (8,))
    recalls = (
        (("木卫二",), (_hit(10, "第一条记忆", source=first_source), _hit(11, "第二条记忆"))),
        (
            ("木卫二", "土卫六"),
            (
                _hit(10, "重复命中不覆盖首次顺序", source=first_source),
                _hit(11, "重复命中也按时间线编号去重"),
                _hit(12, "第三条记忆", source=second_source),
            ),
        ),
    )

    keywords, hits = merge_recall_results(recalls)
    block, visible = format_recall_hits(keywords, hits, max_chars=4000)

    assert keywords == ("木卫二", "土卫六")
    assert [hit.record_id for hit in visible] == [10, 11, 12]
    assert visible[0].source == first_source
    assert visible[-1].source == second_source
    assert "第一条记忆" in block and "第二条记忆" in block and "第三条记忆" in block
    assert block.count("来源 paragraphs/") == 2


def test_distinct_imported_sources_do_not_merge_by_text_or_local_key() -> None:
    first_source = MemorySource("one", "memory", "paragraphs", (7,))
    second_source = MemorySource("two", "memory", "paragraphs", (7,))
    first = MemoryHit(None, None, "合成", "相同正文", source=first_source)
    second = MemoryHit(None, None, "合成", "相同正文", source=second_source)
    _, hits = merge_recall_results(((("木卫二",), (first, second, first)),))

    assert [hit.source for hit in hits] == [first_source, second_source]


def test_multi_round_recall_budget_keeps_only_complete_entries() -> None:
    hits = tuple(_hit(record_id, f"记录{record_id}：" + "甲" * 100) for record_id in range(1, 4))
    keywords, retained = merge_recall_results(((("木卫二",), hits),))
    block, visible = format_recall_hits(keywords, retained, max_chars=220)

    assert [hit.record_id for hit in visible] == [1]
    assert "甲" * 100 in block
    assert "记录2" not in block and "记录3" not in block
    assert len(block) <= 220


def test_memory_recall_budget_defaults_to_four_thousand_and_is_configurable() -> None:
    assert MemoryConfig().max_recall_chars == 4000
    assert MemoryConfig(max_recall_chars=2400).max_recall_chars == 2400
