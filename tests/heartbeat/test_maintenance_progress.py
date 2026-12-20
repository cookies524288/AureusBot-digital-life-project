"""R27 durable scheduling, bounded reviews and explicit maintenance authority."""

import asyncio
import json
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import pytest
from alembic import command

from aureus.common import LanguageConfig, ManualClock
from aureus.common.sqlite import open_connection
from aureus.core.migrations import _alembic_config
from aureus.heartbeat.language_curation import LanguageCuration
from aureus.heartbeat.language_maintenance import LanguageMaintenance
from aureus.memory import LanguageKind, LanguageProposal, LanguageSample, LanguageStore
from aureus.organs import OrganRequest, OrganResponse
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope
from tests.heartbeat.test_persona_growth_rules import NOW, identity

DAY = timedelta(days=1)
ROUTE = {"message_type": "group", "channel": "qq", "account_id": "bot", "recipient_id": "g"}


@pytest.mark.asyncio
async def test_maintenance_restart_and_interruption(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ManualClock(NOW)
    calls = 0
    pause = asyncio.Event()

    async def work() -> tuple[int, int]:
        nonlocal calls
        calls += 1
        if calls == 1:
            pause.set()
            await asyncio.Event().wait()
        return 0, 0

    def start() -> LanguageMaintenance:
        store = LanguageStore(tmp_path / "language.db", clock=clock)
        store.open()
        run = LanguageMaintenance(store, clock, True, DAY, 1)
        monkeypatch.setattr(run, "run_once", work)
        run.restore()
        return run

    run = start()
    clock.advance(timedelta(hours=8))
    run.maybe_start(clock.now())
    assert run._task is None
    clock.advance(timedelta(hours=16))
    run = start()
    run.maybe_start(clock.now())
    await asyncio.wait_for(pause.wait(), 3)
    run.maybe_start(clock.now(), available=False)
    await run.wait()
    assert calls == 1
    run.maybe_start(clock.now(), available=False)
    assert run._task is None
    run.maybe_start(clock.now())
    run.maybe_start(clock.now())
    await run.wait()
    assert calls == 2
    clock.advance(timedelta(hours=8))
    run = start()
    run.maybe_start(clock.now())
    assert run._task is None
    clock.advance(4 * DAY)
    run = start()
    run.maybe_start(clock.now())
    await run.wait()
    run.maybe_start(clock.now())
    assert run._task is None and calls == 3


@pytest.mark.asyncio
async def test_bounded_review_rotation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "rotation.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(path))
    command.upgrade(_alembic_config(), "0006_curation_memes")
    clock = ManualClock(NOW)
    store = LanguageStore(path, clock=clock)
    store.open()
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    reviewed: list[str] = []

    async def judge(request: OrganRequest) -> OrganResponse:
        [item] = json.loads(request.prompt.split("\n", 1)[1])["entries"]
        reviewed.append(item["style"])
        return OrganResponse("judge", '{"reject":[]}')

    try:
        for i in range(3):
            samples = []
            for sender in ("a", "b", "c", "d"):
                record = timeline.append(
                    "message",
                    f"expression{i} term{i}",
                    ActorType.PERSON,
                    sender,
                    VisibilityScope.GROUP,
                    ROUTE,
                )
                samples.append(LanguageSample(f"t:{record.id}", record.id, sender, record.content))
            ids = tuple(sample.record_id for sample in samples)
            store.observe(
                samples,
                [
                    LanguageProposal(LanguageKind.EXPRESSION, f"expression{i}", "context", ids),
                    LanguageProposal(LanguageKind.JARGON, f"term{i}", "meaning", ids),
                ],
            )
        before = store.expression_pool()
        assert len(before) == 3
        curator = None
        for _ in range(3):
            curator = LanguageCuration(
                LanguageStore(path, clock=clock),
                None,
                clock,
                LanguageConfig(curation_mode="report", cleanup_batch_limit=1),
                identity,
                judge,
                timeline=timeline,
            )
            curator.has_judge = True
            await curator.run()
            clock.advance(DAY)
        assert curator is not None
        assert set(reviewed) == {entry.text for entry in before}
        assert store.expression_pool() == before
        with closing(open_connection(path)) as conn:
            rows = conn.execute(
                "SELECT scanned, reverified, items FROM curation_runs WHERE kind='jargon'"
            ).fetchall()
            assert len({json.loads(row["items"])[0]["key"] for row in rows}) == 3
            assert all((row["scanned"], row["reverified"]) == (3, 1) for row in rows)
            assert not conn.execute("SELECT * FROM jargon_verification_state").fetchall()
        assert store.update_entry(LanguageKind.EXPRESSION, before[0].entry_key, None, False)
        await curator.run()
        assert reviewed[-1] == before[1].text
    finally:
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["exact", "report"])
async def test_exact_cleanup_only_merges_equal_usage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    path = tmp_path / "exact.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(path))
    command.upgrade(_alembic_config(), "0006_curation_memes")
    clock = ManualClock(NOW)
    store = LanguageStore(path, clock=clock)
    store.open()
    timeline = TimelineDatabase(path, clock)
    timeline.open()

    async def reject_all(request: OrganRequest) -> OrganResponse:
        entries = json.loads(request.prompt.split("\n", 1)[1])["entries"]
        return OrganResponse("judge", json.dumps({"reject": list(range(len(entries)))}))

    try:
        for i, (text, detail) in enumerate(
            (("okay", "agree"), ("okay", "agree"), ("indeed", "agree"), ("okay", "reluctant"))
        ):
            record = timeline.append(
                "message", text, ActorType.PERSON, "friend", VisibilityScope.GROUP, ROUTE
            )
            sample = LanguageSample(f"t:{record.id}", record.id, "friend", text)
            proposal = LanguageProposal(LanguageKind.EXPRESSION, text, detail, (record.id,))
            if i == 1:
                store.observe([sample], [])
                store.observe_extraction(
                    LanguageKind.EXPRESSION, "group", [sample], {record.id: text}, [proposal]
                )
            else:
                store.observe([sample], [proposal])
        before = store.expression_pool()
        assert len(before) == 4
        curator = LanguageCuration(
            store,
            None,
            clock,
            LanguageConfig() if mode == "exact" else LanguageConfig(curation_mode="report"),
            identity,
            reject_all,
            timeline=timeline,
        )
        curator.has_judge = True
        expected = int(mode == "exact")
        assert await curator.run() == (expected, expected)
        after = store.expression_pool()
        assert len(after) == 4 - expected
        assert {(e.text, e.detail) for e in after} == {(e.text, e.detail) for e in before}
        with closing(open_connection(path)) as conn:
            assert (
                conn.execute("SELECT count(*) FROM curation_runs WHERE mode='apply'").fetchone()[0]
                == expected
            )
            assert conn.execute(
                "SELECT disabled FROM curation_runs WHERE mode='report'"
            ).fetchone()[0] == len(after)
        if expected:
            [loser] = [entry for entry in before if entry not in after]
            assert store.update_entry(LanguageKind.EXPRESSION, loser.entry_key, None, True)
            curator.config = LanguageConfig(curation_enabled=False)
            assert await curator.run() == (0, 0)
            assert len(store.expression_pool()) == 4
    finally:
        timeline.close()


@pytest.mark.asyncio
async def test_exact_three_legacy_rows_keep_combined_evidence_and_case(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "legacy.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(path))
    command.upgrade(_alembic_config(), "0006_curation_memes")
    clock = ManualClock(NOW)
    store = LanguageStore(path, clock=clock)
    store.open()
    timeline = TimelineDatabase(path, clock)
    timeline.open()

    async def unused(request: OrganRequest) -> OrganResponse:
        raise AssertionError(request.organ_id)

    try:
        for i, text in enumerate(("OK", "OK", "OK", "ok")):
            record = timeline.append(
                "message", text, ActorType.PERSON, "friend", VisibilityScope.GROUP, ROUTE
            )
            with closing(open_connection(path)) as conn, conn:
                source_key = f"t:{record.id}"
                conn.execute(
                    "INSERT INTO language_observations VALUES (?,?,?)",
                    (source_key, record.id, "friend"),
                )
                entry = conn.execute(
                    "INSERT INTO language_entries(kind,text,detail,example,text_key,detail_key) "
                    "VALUES ('expression',?,'agree','',?,'agree')",
                    (text, str(i)),
                )
                conn.execute(
                    "INSERT INTO language_evidence VALUES (?,?)", (entry.lastrowid, source_key)
                )
        curator = LanguageCuration(
            store, None, clock, LanguageConfig(), identity, unused, timeline=timeline
        )
        assert await curator.run() == (2, 2)
        assert [(e.text, e.count) for e in store.expression_pool()] == [("OK", 3), ("ok", 1)]
    finally:
        timeline.close()
