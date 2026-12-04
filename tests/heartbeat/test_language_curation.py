"""D296 表达策展在报告模式只留下运行报告。"""

from contextlib import closing
from datetime import timedelta
from pathlib import Path

import pytest
from alembic import command

from aureus.common import LanguageConfig, ManualClock
from aureus.common.sqlite import open_connection
from aureus.core.migrations import _alembic_config
from aureus.heartbeat.language_curation import LanguageCuration
from aureus.memory import (
    EmojiStore,
    ExpressionVectorIndex,
    LanguageKind,
    LanguageProposal,
    LanguageSample,
    LanguageStore,
)
from aureus.organs import OrganRequest, OrganResponse
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope
from tests.heartbeat.test_persona_growth_rules import NOW, identity
from tests.memory.test_emoji import _png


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


@pytest.mark.asyncio
async def test_curation_jargon_14d_in_group_verify_and_30d_recheck(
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
    try:
        route = {"message_type": "group", "channel": "qq", "account_id": "bot", "recipient_id": "g"}
        samples = []
        for sender in ("friend-a", "friend-b", "friend-c", "friend-d", "robot"):
            record = timeline.append(
                "message", "集合打星灯", ActorType.PERSON, sender, VisibilityScope.GROUP, route
            )
            samples.append(LanguageSample(f"t:{record.id}", record.id, sender, record.content))
        store.observe(
            samples,
            [
                LanguageProposal(
                    LanguageKind.JARGON,
                    "星灯",
                    "合成群内活动",
                    tuple(sample.record_id for sample in samples),
                )
            ],
        )

        async def uncalled(request: OrganRequest) -> OrganResponse:
            raise AssertionError(request.organ_id)

        curation = LanguageCuration(
            store,
            None,
            clock,
            LanguageConfig(curation_mode="apply"),
            identity,
            uncalled,
            timeline=timeline,
            robot=lambda _platform, sender: sender == "robot",
        )
        await curation.run()
        with closing(open_connection(path)) as conn:
            row = conn.execute(
                "SELECT evidence_count, passed FROM jargon_verification_state"
            ).fetchone()
            assert tuple(row) == (4, 1)
        clock.advance(timedelta(days=15))
        await curation.run()
        with closing(open_connection(path)) as conn:
            row = conn.execute("SELECT count(*) FROM curation_runs WHERE kind='jargon'").fetchone()
            assert row[0] == 1
        clock.advance(timedelta(days=15))
        await curation.run()
        with closing(open_connection(path)) as conn:
            row = conn.execute(
                "SELECT evidence_count, passed FROM jargon_verification_state"
            ).fetchone()
            assert tuple(row) == (0, 0)
    finally:
        timeline.close()


@pytest.mark.asyncio
async def test_curation_emoji_enrich_and_dedupe_preserves_files_and_d113(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "isolated.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(path))
    command.upgrade(_alembic_config(), "0006_curation_memes")
    clock = ManualClock(NOW)
    store = LanguageStore(path, clock=clock)
    store.open()
    emoji = EmojiStore(path, tmp_path, clock)
    emoji.open()
    first, second = _png("red"), _png("blue")
    approved = emoji.collect(first).digest
    duplicate = emoji.collect(second).digest
    assert approved is not None and duplicate is not None
    assert emoji.review_catalog(approved, "approved")
    emoji.set_status(approved, is_registered=True, is_banned=False)
    emoji.set_status(duplicate, is_registered=True, is_banned=False)
    for digest in (approved, duplicate):
        assert emoji.write_vector(digest, "image", "", "fake", (1.0, 0.0))

    async def vision(request: OrganRequest) -> OrganResponse:
        return OrganResponse(request.organ_id, '{"emotion_tags":["开心"],"content_tags":["挥手"]}')

    curation = LanguageCuration(
        store, None, clock, LanguageConfig(curation_mode="apply"), identity, vision, emoji=emoji
    )
    curation.emoji_space = "fake"
    curation.has_vision = True
    await curation.run()
    assert emoji.is_registered(approved) and not emoji.is_registered(duplicate)
    [entry] = emoji.candidates()
    assert entry.review == "approved" and "适用场景" in entry.description
    assert emoji.read_media(approved) == first and emoji.read_media(duplicate) == second
