"""D296 表达、黑话和表情策展行为。"""

import json
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from typing import Literal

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
from aureus.people import PeopleDirectory
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope
from tests.heartbeat.test_persona_growth_rules import NOW, identity
from tests.memory.test_emoji import _png


@pytest.mark.asyncio
@pytest.mark.parametrize("online", [False, True])
async def test_curation_report_mode_performs_zero_writes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    online: bool,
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
        store.observe(samples, proposals[:1] if online else proposals)
        if online:
            sample = samples[1]
            store.observe_extraction(
                LanguageKind.EXPRESSION,
                "synthetic-group",
                [sample],
                {sample.record_id: sample.content},
                proposals[1:],
            )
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
        assert len(survivor.evidence_ids) == (1 if online else 2)
        loser = next(item for item in before if item.entry_key != survivor.entry_key)
        assert store.update_entry(LanguageKind.EXPRESSION, loser.entry_key, None, True)
        assert len(store.expression_pool()) == 2
    finally:
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(("mode", "reject_group_style"), [("conservative", True), ("adapt", False)])
async def test_curation_persona_filter_conservative_vs_adapt_and_skips_robots(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode: Literal["conservative", "adapt"],
    reject_group_style: bool,
) -> None:
    path = tmp_path / "isolated.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(path))
    command.upgrade(_alembic_config(), "0006_curation_memes")
    clock = ManualClock(NOW)
    store = LanguageStore(path, clock=clock)
    store.open()
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    people = PeopleDirectory(path, clock)
    people.open()
    try:
        group_style = "开场点亮星灯"
        rejected_style = "嘲笑第一次来的人"
        robot_style = "自动播报已完成"
        robot = people.meet("qq", "robot", "合成群友")
        people.meet("qq", "friend", "合成群友")
        assert people.mark_robot(robot.id, by="maintainer", verified=True, reason="合成机器人")
        route = {"message_type": "group", "channel": "qq", "account_id": "bot", "recipient_id": "g"}
        samples, proposals = [], []
        for sender, style in (
            ("friend", group_style),
            ("friend", rejected_style),
            ("robot", robot_style),
        ):
            record = timeline.append(
                "message", style, ActorType.PERSON, sender, VisibilityScope.GROUP, route
            )
            samples.append(LanguageSample(f"t:{record.id}", record.id, sender, record.content))
            proposals.append(
                LanguageProposal(LanguageKind.EXPRESSION, style, "合成场景", (record.id,))
            )
        store.observe(samples, proposals)
        entry_keys = {item.text: item.entry_key for item in store.expression_pool()}
        assert set(entry_keys) == {group_style, rejected_style, robot_style}

        modes: list[str] = []

        async def judge(request: OrganRequest) -> OrganResponse:
            assert request.organ_id == "judge"
            assert request.context == {"task": "expression_curation"}
            instructions, payload = request.prompt.split("\n", 1)
            assert "conservative 严守人设" in instructions
            assert "adapt 允许健康且与不变人格相容的群风" in instructions
            data = json.loads(payload)
            modes.append(data["mode"])
            assert data["persona"]["immutable"] == identity().persona.immutable
            assert {item["style"] for item in data["entries"]} == {group_style, rejected_style}
            assert all(item["context"] == "合成场景" for item in data["entries"])
            rejected = [
                item["id"]
                for item in data["entries"]
                if data["mode"] == "conservative" or item["style"] == rejected_style
            ]
            return OrganResponse("judge", json.dumps({"reject": rejected}))

        curation = LanguageCuration(
            store,
            None,
            clock,
            LanguageConfig(curation_mode="apply", curation_persona_mode=mode),
            identity,
            judge,
            timeline=timeline,
            robot=people.is_robot_account,
        )
        curation.has_judge = True
        disabled = {rejected_style}
        if reject_group_style:
            disabled.add(group_style)
        assert await curation.run() == (0, len(disabled))
        assert modes == [mode]
        assert {item.text for item in store.expression_pool()} == set(entry_keys) - disabled
        with closing(open_connection(path)) as conn:
            [report] = conn.execute(
                "SELECT scanned, disabled, items FROM curation_runs WHERE kind='expression'"
            ).fetchall()
        assert (report["scanned"], report["disabled"]) == (2, len(disabled))
        assert {item["key"]: item["reason"] for item in json.loads(report["items"])} == {
            entry_keys[style]: "persona" for style in disabled
        }
        for style in disabled:
            assert store.update_entry(LanguageKind.EXPRESSION, entry_keys[style], None, True)
        assert {item.text: item.entry_key for item in store.expression_pool()} == entry_keys
    finally:
        people.close()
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
