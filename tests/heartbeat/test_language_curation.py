"""D296 表达策展在报告模式只留下运行报告。"""

from contextlib import closing
from pathlib import Path

import pytest
from alembic import command

from aureus.common import LanguageConfig, ManualClock
from aureus.common.sqlite import open_connection
from aureus.core.migrations import _alembic_config
from aureus.heartbeat.language_curation import LanguageCuration
from aureus.memory import (
    ExpressionVectorIndex,
    LanguageKind,
    LanguageProposal,
    LanguageSample,
    LanguageStore,
)
from aureus.organs import OrganRequest, OrganResponse
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope
from tests.heartbeat.test_persona_growth_rules import NOW, identity


@pytest.mark.asyncio
async def test_curation_report_mode_performs_zero_writes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "isolated.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(path))
    command.upgrade(_alembic_config(), "0006_curation_memes")
    clock = ManualClock(NOW)
    store = LanguageStore(path, clock=clock)
    store.open()
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    index = ExpressionVectorIndex(path)
    try:
        samples, proposals = [], []
        for number, phrase in enumerate(("滑步前进", "走步向前"), 1):
            record = timeline.append(
                "message",
                phrase,
                ActorType.PERSON,
                f"friend-{number}",
                VisibilityScope.GROUP,
                {"message_type": "group"},
            )
            samples.append(LanguageSample(f"t:{record.id}", record.id, f"person:{number}", phrase))
            proposals.append(
                LanguageProposal(LanguageKind.EXPRESSION, phrase, "练习舞步", (record.id,))
            )
        store.observe(samples, proposals)
        before = store.expression_pool()
        assert len(before) == 2
        index.publish("fake", before, ((1.0, 0.0), (1.0, 0.0)))

        async def uncalled(request: OrganRequest) -> OrganResponse:
            raise AssertionError(request.organ_id)

        curation = LanguageCuration(
            store, index, clock, LanguageConfig(), identity, uncalled, timeline=timeline
        )
        curation.space = "fake"
        assert await curation.run() == (0, 0)
        assert store.expression_pool() == before
        with closing(open_connection(path)) as conn:
            report = conn.execute("SELECT mode, scanned, merged FROM curation_runs").fetchone()
            assert tuple(report) == ("report", 2, 1)
            assert conn.execute("SELECT count(*) FROM language_edits").fetchone()[0] == 0
        curation.config = LanguageConfig(curation_mode="apply")
        assert await curation.run() == (1, 1)
        [survivor] = store.expression_pool()
        assert len(survivor.evidence_ids) == 2
        loser = next(item for item in before if item.entry_key != survivor.entry_key)
        assert store.update_entry(LanguageKind.EXPRESSION, loser.entry_key, None, True)
        assert len(store.expression_pool()) == 2
    finally:
        timeline.close()
