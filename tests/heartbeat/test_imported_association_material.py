"""D376 通过迁入发布入口验证联想取材及写入前复核。"""

from datetime import UTC, datetime
from pathlib import Path
from random import Random
from unittest.mock import Mock

from aureus.common import ManualClock
from aureus.heartbeat import association_material as material
from aureus.memory import HistoricalMemory, LanguageKind, LanguageStore, MemoryIndex, MemorySource
from aureus.memory.language_import import JARGON_TABLE, ImportedLanguageRow
from aureus.people import HistoricalKind, HistoricalRecord, PeopleDirectory
from aureus.timeline import TimelineDatabase


def test_imported_material_uses_effective_text_and_mapped_person(tmp_path: Path) -> None:
    clock = ManualClock(datetime(2026, 12, 12, tzinfo=UTC))
    path = tmp_path / "test.db"
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    index = MemoryIndex(path, timeline, clock)
    index.open()
    people = PeopleDirectory(path, clock)
    people.open()
    language = LanguageStore(path, clock=clock)
    try:
        source = MemorySource("sample", "memory", "fact_claims", (71,))
        index.publish(
            [
                HistoricalMemory(source, "会画猫", person_key="maibot:sample:someone"),
                HistoricalMemory(MemorySource("sample", "memory", "episodes", (4,)), "记得风筝"),
                HistoricalMemory(MemorySource("sample", "memory", "paragraphs", (3,)), "擅长编绳"),
                HistoricalMemory(
                    MemorySource("sample", "memory", "paragraphs", (9,)),
                    "过期",
                    valid_to=clock.now(),
                ),
                HistoricalMemory(MemorySource("sample", "main", "mai_messages", (2,)), "聊天原文"),
            ]
        )
        people.publish_history(
            [
                HistoricalRecord(
                    instance="sample",
                    kind=HistoricalKind.PROFILE,
                    source_key="1",
                    subject_key="someone",
                    account=("qq", "42"),
                    name="合成人物",
                )
            ]
        )
        person = people.find("qq", "42")
        assert person
        [fact] = index.browse_history("会画猫", "", 0, 1)
        assert fact.entry_id and index.update_resource("history", fact.entry_id, "会画狗", True)
        language.publish(
            "sample",
            "fixture",
            {JARGON_TABLE: 1},
            [
                ImportedLanguageRow(
                    JARGON_TABLE,
                    "one",
                    {"content": "吃云", "meaning": "合成词义"},
                    "received",
                    text="吃云",
                    detail="合成词义",
                )
            ],
        )
        host = Mock()
        host._memory.index = index
        host._people = people
        host._language = language
        host._clock = clock
        pool = {entry.text: entry for entry in material.materials(host, Random(0))}
        assert set(pool) == {"会画狗", "记得风筝", "擅长编绳", "吃云：合成词义"}
        assert all(entry.internal_only and entry.scope is None for entry in pool.values())
        assert pool["会画狗"].person_id == person.id
        jargon = pool["吃云：合成词义"]
        pair = (pool["会画狗"], jargon)
        assert material.pair_current(host, pair)
        assert language.update_entry(LanguageKind.JARGON, jargon.key, None, False)
        assert not material.pair_current(host, pair)
        assert index.update_resource("history", fact.entry_id, None, False)
        assert not material.pair_current(host, (pair[0], pool["擅长编绳"]))
        remaining = material.materials(host, Random(0))
        assert {entry.text for entry in remaining} == {"记得风筝", "擅长编绳"}
    finally:
        people.close()
        index.close()
        timeline.close()
