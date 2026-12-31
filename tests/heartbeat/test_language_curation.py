"""D296 表达、黑话和表情策展行为。"""

import asyncio
import json
import sqlite3
import threading
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from typing import Literal

import pytest
from alembic import command

from aureus.common import LanguageConfig, ManualClock
from aureus.common.sqlite import open_connection
from aureus.core.migrations import _alembic_config
from aureus.core.runtime import Core
from aureus.heartbeat.language_curation import LanguageCuration
from aureus.identity import IdentityEditResult, IdentityLayer
from aureus.memory import (
    EmojiStore,
    EmojiTags,
    ExpressionVectorIndex,
    LanguageContent,
    LanguageKind,
    LanguageProposal,
    LanguageSample,
    LanguageStore,
)
from aureus.memory.language_matching import ExpressionReviewStatus, LanguageEntry
from aureus.organs import OrganRequest, OrganResponse
from aureus.people import PeopleDirectory
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope
from tests.heartbeat.test_learning_progress import SCOPE, add
from tests.heartbeat.test_learning_progress import rig as rig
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
        assert people.robots.mark_robot(
            robot.id, by="maintainer", verified=True, reason="合成机器人"
        )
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
            robot=people.robots.is_robot_account,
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
@pytest.mark.parametrize("scene", ["", "小猫在门口举起一只前爪。"])
async def test_curation_emoji_enrich_and_dedupe_preserves_files_and_d113(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    scene: str,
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
        result = {"emotion_tags": ["开心"], "content_tags": ["挥手"]}
        if scene:
            return OrganResponse(request.organ_id, json.dumps({"description": scene, **result}))
        return OrganResponse(request.organ_id, json.dumps(result))

    curation = LanguageCuration(
        store, None, clock, LanguageConfig(curation_mode="report"), identity, vision, emoji=emoji
    )
    curation.emoji_space = "fake"
    curation.has_vision = True
    before = emoji.iter_incomplete_recognition(2)
    await curation.run()
    assert emoji.iter_incomplete_recognition(2) == before and emoji.is_registered(duplicate)
    with closing(open_connection(path)) as conn:
        report = conn.execute("SELECT items FROM curation_runs WHERE kind='emoji'").fetchone()
        scenes = [
            item["description"] for item in json.loads(report[0]) if item["reason"] == "enriched"
        ]
        assert scenes == [scene, scene]
    curation.config = LanguageConfig(curation_mode="apply")
    await curation.run()
    assert emoji.is_registered(approved) and not emoji.is_registered(duplicate)
    [entry] = emoji.candidates()
    assert entry.review == "approved" and entry.description == scene
    assert emoji.read_media(approved) == first and emoji.read_media(duplicate) == second


@pytest.mark.asyncio
async def test_curation_counts_only_new_fields_and_accepts_partial_responses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "isolated.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(path))
    command.upgrade(_alembic_config(), "0006_curation_memes")
    clock = ManualClock(NOW)
    store = LanguageStore(path, clock=clock)
    store.open()
    emoji = EmojiStore(path, tmp_path, clock)
    emoji.open()
    digest = emoji.collect(_png("red")).digest
    assert digest and emoji.fill_missing_tags(digest, EmojiTags(emotion=("平静",)))
    responses = iter(
        (
            '{"emotion_tags":["覆盖"],"content_tags":[]}',
            '{"emotion_tags":[],"content_tags":["方块"]}',
            '{"emotion_tags":[],"content_tags":["方块"]}',
            '{"description":"红色方块。","emotion_tags":[],"content_tags":[]}',
        )
    )

    async def vision(request: OrganRequest) -> OrganResponse:
        return OrganResponse(request.organ_id, next(responses))

    curation = LanguageCuration(
        store, None, clock, LanguageConfig(curation_mode="report"), identity, vision, emoji=emoji
    )
    curation.has_vision = True
    before = emoji.iter_incomplete_recognition(1)
    await curation.run()
    await curation.run()
    assert emoji.iter_incomplete_recognition(1) == before
    curation.config = LanguageConfig(curation_mode="apply")
    await curation.run()
    [partial] = emoji.iter_incomplete_recognition(1)
    assert partial.description == "" and partial.grouped_tags == EmojiTags(("平静",), ("方块",))
    await curation.run()
    assert not emoji.iter_incomplete_recognition(1)
    assert emoji.read_incoming_catalog_match(digest, exact=True) == (
        "红色方块。",
        partial.grouped_tags,
    )
    with closing(open_connection(path)) as conn:
        reports = conn.execute(
            "SELECT mode, sum(enriched) FROM curation_runs WHERE kind='emoji' GROUP BY mode"
        )
        assert dict(reports) == {"report": 1, "apply": 2}


@pytest.mark.asyncio
async def test_curation_reports_actual_scenes_for_authored_and_legacy_stickers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "isolated.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(path))
    command.upgrade(_alembic_config(), "0006_curation_memes")
    clock = ManualClock(NOW)
    store = LanguageStore(path, clock=clock)
    store.open()
    emoji = EmojiStore(path, tmp_path, clock)
    emoji.open()
    authored = emoji.collect(_png("red"), description="手写画面。").digest
    legacy = emoji.collect(_png("blue")).digest
    assert authored and legacy and emoji.register_recognition(legacy, EmojiTags(("平静",)))
    assert emoji.needs_scene(legacy)

    async def vision(request: OrganRequest) -> OrganResponse:
        return OrganResponse(
            request.organ_id,
            '{"description":"方块占满画面。","emotion_tags":["开心"],"content_tags":["方块"]}',
        )

    curation = LanguageCuration(
        store, None, clock, LanguageConfig(curation_mode="report"), identity, vision, emoji=emoji
    )
    curation.has_vision = True
    await curation.run()
    assert emoji.needs_scene(legacy) and len(emoji.iter_incomplete_recognition(2)) == 2
    curation.config = LanguageConfig(curation_mode="apply")
    await curation.run()
    expected = {authored: "手写画面。", legacy: "方块占满画面。"}
    with closing(open_connection(path)) as conn:
        reports = conn.execute("SELECT mode, items FROM curation_runs WHERE kind='emoji'")
        assert {
            mode: {item["key"]: item["description"] for item in json.loads(items)}
            for mode, items in reports
        } == {"report": expected, "apply": expected}
    assert {item.digest: item.description for item in emoji.browse("", 0, 2)} == expected


def _seed_expression(core: Core) -> str:
    store = core.language
    assert store is not None
    sample = add(core, 1)
    store.observe([sample], [])
    store.observe_extraction(
        LanguageKind.EXPRESSION,
        SCOPE,
        [sample],
        {sample.record_id: sample.content},
        [LanguageProposal(LanguageKind.EXPRESSION, "GG", "friendly", (sample.record_id,))],
    )
    [entry] = store.expression_pool()
    return entry.entry_key


async def _synthetic_edit(core: Core, layer: IdentityLayer) -> None:
    heartbeat = core.heartbeat
    old = heartbeat.identity
    persona = old.persona.model_copy(update={layer.value: "synthetic revision"})
    changed = old.model_copy(update={"persona": persona})
    await heartbeat.apply_identity_edit(lambda: IdentityEditResult(changed, (layer,), 2), via="web")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change",
    [
        "immutable",
        "mutable",
        "behavior_style",
        "expression_style",
        "policy",
        "disabled",
        "report_to_apply",
        "apply_to_report",
        "restore",
        "judge_off",
        "edit",
        "protect",
        "current",
        "report",
        "exact",
    ],
)
async def test_stale_persona_cannot_apply(rig: tuple[Core, ManualClock], change: str) -> None:
    core, clock = rig
    curator, store = core.heartbeat._language_curation, core.language
    assert curator and store
    key = _seed_expression(core)
    before = store.expression_pool()
    started, resume = asyncio.Event(), asyncio.Event()
    calls = []

    async def judge(request: OrganRequest) -> OrganResponse:
        calls.append(request)
        started.set()
        await resume.wait()
        return OrganResponse(request.organ_id, '{"reject":[0]}')

    curator.config = LanguageConfig(
        curation_mode="report"
        if change in ("report", "report_to_apply")
        else "exact"
        if change == "exact"
        else "apply"
    )
    curator.call = judge
    task = asyncio.create_task(curator.run())
    await asyncio.wait_for(started.wait(), timeout=5)
    try:
        if change in ("immutable", "mutable", "behavior_style", "expression_style"):
            await asyncio.wait_for(_synthetic_edit(core, IdentityLayer(change)), timeout=5)
        elif change == "policy":
            curator.config = LanguageConfig(curation_mode="apply", curation_persona_mode="adapt")
        elif change == "disabled":
            curator.config = LanguageConfig(curation_mode="apply", curation_enabled=False)
        elif change == "report_to_apply":
            curator.config = LanguageConfig(curation_mode="apply")
        elif change == "apply_to_report":
            curator.config.__setstate__(LanguageConfig(curation_mode="report").__getstate__())
        elif change == "restore":
            assert store.update_entry(LanguageKind.EXPRESSION, key, None, False)
            assert store.update_entry(LanguageKind.EXPRESSION, key, None, True)
        elif change == "judge_off":
            core.heartbeat.update_available_organs(frozenset())
        elif change == "protect":
            assert (
                store.review_expressions(
                    [key], ExpressionReviewStatus.APPROVED, "protected", clock.now()
                )
                == 1
            )
        elif change == "edit":
            assert store.update_entry(
                LanguageKind.EXPRESSION, key, LanguageContent("hand edited", "friendly"), None
            )
    finally:
        resume.set()
    assert await task == (0, int(change == "current"))
    assert len(calls) == 1 and calls[0].organ_id == "judge"
    if change == "current":
        assert not store.expression_pool()
    elif change == "edit":
        [updated] = store.expression_pool()
        assert updated.text == "hand edited"
    elif change == "protect":
        assert store.expression_pool() and store.expression_reviews(key)[0].reason == "protected"
    else:
        assert store.expression_pool() == before
    with closing(open_connection(store.database_path, read_only=True)) as db:
        [report] = db.execute(
            "SELECT mode, disabled, items FROM curation_runs WHERE kind='expression'"
        ).fetchall()
    proposed = change in ("exact", "report")
    assert report["mode"] == ("report" if proposed or change == "report_to_apply" else "apply")
    assert report["disabled"] == int(proposed or change == "current")
    if not proposed and change != "current":
        assert json.loads(report["items"]) == [{"key": key, "reason": "stale_review"}]


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["edit", "revoke", "failure"])
async def test_persona_commit_boundary(
    rig: tuple[Core, ManualClock], monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    core, _ = rig
    heartbeat = core.heartbeat
    curator, store = heartbeat._language_curation, core.language
    assert curator and store
    _seed_expression(core)
    curator.config = LanguageConfig(curation_mode="apply")
    loop = asyncio.get_running_loop()
    in_writer = asyncio.Event()
    release = threading.Event()
    check = curator._current

    def pause(affected: list[LanguageEntry]) -> bool:
        valid = check(affected)
        loop.call_soon_threadsafe(in_writer.set)
        assert release.wait(5)
        if action == "failure":
            raise sqlite3.OperationalError("synthetic writer failure")
        return valid

    async def judge(request: OrganRequest) -> OrganResponse:
        return OrganResponse(request.organ_id, '{"reject":[0]}')

    curator.call = judge
    monkeypatch.setattr(curator, "_current", pause)
    task = asyncio.create_task(curator.run())
    await asyncio.wait_for(in_writer.wait(), timeout=5)
    edit = None
    try:
        assert not heartbeat._beat_lock.locked()
        assert heartbeat._persona_lock.locked()
        if action == "edit":
            old = heartbeat.identity
            edit = asyncio.create_task(_synthetic_edit(core, IdentityLayer.MUTABLE))
            await asyncio.sleep(0)
            assert heartbeat._beat_lock.locked() and heartbeat.identity is old
            assert not edit.done()
        elif action == "revoke":
            heartbeat.update_available_organs(frozenset())
    finally:
        release.set()
    if action == "failure":
        with pytest.raises(sqlite3.OperationalError, match="synthetic writer failure"):
            await task
    else:
        assert await task == (0, int(action == "edit"))
    if edit is not None:
        await edit
        assert heartbeat.identity.persona.mutable == "synthetic revision"
    assert bool(store.expression_pool()) == (action != "edit")
