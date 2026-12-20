"""Verify learning and maintenance against current synthetic inbox originals."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import closing
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from aureus.common import LanguageConfig, ManualClock
from aureus.common.sqlite import open_connection
from aureus.core.runtime import Core, open_core
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.language_runner import (
    LEARNING_COOLDOWN,
    MIN_LEARNING_MESSAGES,
    learn_language,
    trimmed_learning_sample,
)
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel
from aureus.heartbeat.session_notes import SessionSettings, normalize_session_scope
from aureus.memory import LanguageKind, LanguageProposal, LanguageSample
from aureus.organs import OrganRequest, OrganResponse
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_judging_flow import NOW
from tests.test_exploration_runtime import _paths
from tests.test_language_runtime import enable_learning, learning_samples
from tests.web.test_timeline_api import GOOD
from tests.web.test_timeline_api import Rig as Console

pytestmark = pytest.mark.asyncio
GROUP = ConversationKey("qq", "42", "group", "10")
OTHER = ConversationKey("qq", "42", "group", "11")
PRIVATE = ConversationKey("qq", "42", "private", "friend")
SCOPE = GROUP.language_scope_key()


@pytest_asyncio.fixture
async def rig(tmp_path: Path) -> AsyncIterator[tuple[Core, ManualClock]]:
    paths = _paths(tmp_path)
    paths.runtime_config_file.write_text(
        '[qq]\nenabled=true\naccount_id="42"\nendpoint="ws://127.0.0.1:1"\n',
        encoding="utf-8",
    )
    clock = ManualClock(NOW)
    with open_core(paths, clock=clock, fake_organs=True, to_console=False) as core:
        heart = core.heartbeat
        heart.set_inbox_route_filter(lambda _key: True)
        heart.update_available_organs(frozenset({"summarizer", "judge"}))
        await enable_learning(heart, SCOPE, PRIVATE.language_scope_key())
        heart.wake_up()
        try:
            yield core, clock
        finally:
            await heart.shut_down()


def add(
    core: Core,
    number: int,
    *,
    route: ConversationKey = GROUP,
    sender: str = "friend",
    prefix: str = "GG",
) -> LanguageSample:
    assert core.inbox_store is not None
    message = core.inbox_store.add(
        Perception(
            "qq",
            sender,
            f"{prefix} sample {number}",
            VisibilityScope.GROUP if route.kind == "group" else VisibilityScope.PRIVATE,
            TrustLevel.VERIFIED_CONTACT,
            source_message_id=f"42:{number}",
            route=MessageRoute(
                route.account_id,
                route.kind,
                route.recipient_id,
                str(number),
                route.temporary_group_id,
            ),
        )
    )
    assert message is not None
    record = inbox_message_to_record(message)
    core.heartbeat._collect_trimmed_learning([record])
    sample = trimmed_learning_sample(record)
    assert sample is not None
    return sample.sample


@pytest.mark.parametrize("outcome", ["success", "failed", "cancelled"])
async def test_expression_limit_applies_after_withdrawals(
    rig: tuple[Core, ManualClock], monkeypatch: pytest.MonkeyPatch, outcome: str
) -> None:
    core, clock = rig
    heart = core.heartbeat
    assert core.inbox_store is not None
    samples = [add(core, number) for number in range(1, 41)]
    for number in range(1, 12):
        core.inbox_store.mark_recalled(GROUP, str(number))
    learner = heart._language_learners[SCOPE, LanguageKind.EXPRESSION]
    seen = []

    async def call(request: OrganRequest) -> OrganResponse:
        seen.extend(item["text"] for item in learning_samples(request))
        if outcome == "cancelled":
            raise asyncio.CancelledError
        return OrganResponse(request.organ_id, "[]" if outcome == "success" else "{")

    monkeypatch.setattr(heart, "_call_organ", call)
    heart._maybe_learn_language()
    await heart.wait_for_thought()
    assert seen == [sample.content for sample in samples[11:31]]
    assert learner.pending.snapshot() == samples[31 if outcome == "success" else 11 :]
    assert learner.next_at == clock.now() + LEARNING_COOLDOWN
    status = str(heart.language_learning_status()["status"])
    assert "表达" in status and "黑话" in status
    assert {"success": "处理 20", "failed": "未完成", "cancelled": "已取消"}[outcome] in status
    if outcome != "success":
        assert "保留" in status
    assert "冷却" in status
    assert "GG sample" not in status and SCOPE not in status


async def test_below_threshold_keeps_only_eligible_samples(
    rig: tuple[Core, ManualClock], monkeypatch: pytest.MonkeyPatch
) -> None:
    core, _ = rig
    assert core.inbox_store is not None
    samples = [add(core, index) for index in range(1, 11)]
    core.inbox_store.mark_recalled(GROUP, "1")
    add(core, 11, prefix="[图片]")
    calls = []

    async def call(request: OrganRequest) -> OrganResponse:
        calls.append(request)
        return OrganResponse(request.organ_id, "[]")

    heart = core.heartbeat
    monkeypatch.setattr(heart, "_call_organ", call)
    heart._maybe_learn_language()
    await heart.wait_for_thought()
    assert not calls
    assert (
        heart._language_learners[SCOPE, LanguageKind.EXPRESSION].pending.snapshot() == samples[1:]
    )
    assert "有效样本不足" in str(heart.language_learning_status()["status"])


async def test_settings_cancel_only_the_running_scope(
    rig: tuple[Core, ManualClock], monkeypatch: pytest.MonkeyPatch
) -> None:
    core, _ = rig
    heart = core.heartbeat
    assert heart.session_settings is not None
    for index in range(1, 11):
        add(core, index)
    started = asyncio.Event()

    async def blocked(request: OrganRequest) -> OrganResponse:
        started.set()
        await asyncio.Event().wait()
        raise AssertionError(request.organ_id)

    monkeypatch.setattr(heart, "_call_organ", blocked)
    heart._maybe_learn_language()
    await asyncio.wait_for(started.wait(), timeout=3)
    assert heart._thought is not None
    task = heart._thought.task
    try:
        await heart.session_settings.set_settings(
            OTHER.language_scope_key(), SessionSettings(manual_prompt="Updated note")
        )
        assert not task.cancelling()
    finally:
        await heart.session_settings.set_settings(SCOPE, SessionSettings())
        await heart.wait_for_thought()
    assert task.cancelled()
    assert (SCOPE, LanguageKind.EXPRESSION) not in heart._language_learners
    assert "已清空" in str(heart.language_learning_status()["status"])
    assert "保留" not in str(heart.language_learning_status()["status"])


async def test_learning_diagnostics_on_overview(
    rig: tuple[Core, ManualClock], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, _ = rig
    heart = core.heartbeat
    assert heart.session_settings is not None
    for index in range(1, 13):
        add(core, index, route=GROUP if index <= 6 else PRIVATE, prefix="private_example")
    status = str(heart.language_learning_status()["status"])
    assert "表达 12" in status and "黑话 12" in status
    assert "每个会话" in status and "10 条" in status and "不足" in status
    assert "24 条" not in status and "private_example" not in status
    assert SCOPE not in status and "friend" not in status
    heart.update_available_organs(frozenset())
    path = tmp_path / "console"
    path.mkdir()
    console = Console(path)
    monkeypatch.setattr(console.heartbeat, "async_describe_state", heart.async_describe_state)
    try:
        transport = ASGITransport(app=console.client.app)
        async with AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
            assert (await client.post("/api/login", json={"password": GOOD})).status_code == 200
            response = await client.get("/api/overview")
            assert response.status_code == 200
            state = response.json()["state_text"]
            assert "记忆整理" in state and "语言学习" in state and "缺少学习模型" in state
            assert "private_example" not in state and "friend" not in state
    finally:
        console.close()
    for scope in (SCOPE, PRIVATE.language_scope_key()):
        await heart.session_settings.set_settings(scope, SessionSettings())
    assert "未开启会话学习" in str(heart.language_learning_status()["status"])
    await enable_learning(heart, SCOPE)
    heart.update_available_organs(frozenset({"summarizer", "judge"}))
    assert "等待新样本" in str(heart.language_learning_status()["status"])


async def test_learning_failure_survives_other_queue_and_idle_check(
    rig: tuple[Core, ManualClock], monkeypatch: pytest.MonkeyPatch
) -> None:
    core, clock = rig
    heart = core.heartbeat
    for index in range(1, 11):
        add(core, index)

    async def call(request: OrganRequest) -> OrganResponse:
        if request.context["task"] == "learn_style":
            raise RuntimeError("private_error")
        return OrganResponse(request.organ_id, "[]")

    monkeypatch.setattr(heart, "_call_organ", call)
    for _ in range(3):
        heart._maybe_learn_language()
        await heart.wait_for_thought()
        await heart._collect_finished_thought()
    status = str(heart.language_learning_status()["status"])
    assert "失败" in status and "保留" in status and "冷却" in status
    assert "处理 10" in status and "private_error" not in status
    clock.advance(LEARNING_COOLDOWN)
    status = str(heart.language_learning_status()["status"])
    assert "冷却" not in status and "失败" in status


async def test_state_reads_only_live_diagnostics(
    rig: tuple[Core, ManualClock], monkeypatch: pytest.MonkeyPatch
) -> None:
    core, _ = rig
    heart = core.heartbeat
    assert core.language is not None and heart._platform_summary_source is not None
    for index in range(1, 11):
        add(core, index, prefix="private_phrase")

    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("A status read must not inspect storage, revalidate samples or call a model")

    monkeypatch.setattr(heart._permissions, "check", forbidden)
    monkeypatch.setattr(heart, "_call_organ", forbidden)
    monkeypatch.setattr(core.language, "partition_learning_samples", forbidden)
    monkeypatch.setattr(heart._platform_summary_source, "scan_windows", forbidden)
    monkeypatch.setattr(heart, "session_settings", None)
    state = heart._describe_state((), "", None)
    assert "已达门槛" in state and "未开启会话学习" not in state
    assert "private_phrase" not in state and SCOPE not in state
    heart.set_inbox_route_filter(lambda _key: False)
    assert "未获授权" in heart._describe_state((), "", None)


async def test_withdrawal_after_extraction_skips_quality_and_frequency(
    rig: tuple[Core, ManualClock], monkeypatch: pytest.MonkeyPatch
) -> None:
    core, _ = rig
    heart = core.heartbeat
    assert core.language is not None
    for index in range(1, 11):
        add(core, index, prefix="withdrawn withdrawn withdrawn" if index == 1 else "stable")
    tasks = []

    async def withdraw(request: OrganRequest) -> OrganResponse:
        tasks.append(request.context["task"])
        assert core.inbox_store is not None
        core.inbox_store.mark_recalled(GROUP, "1")
        proposal = [{"id": 1, "style": "withdrawn", "situation": "test"}]
        return OrganResponse(request.organ_id, json.dumps(proposal))

    monkeypatch.setattr(heart, "_call_organ", withdraw)
    heart._maybe_learn_language()
    await heart.wait_for_thought()
    assert tasks == ["learn_style"]
    assert not core.language.expression_pool()
    assert "withdrawn" not in {term for term, *_ in core.language.frequency_terms(SCOPE)}


@pytest.mark.parametrize("when", ["queued", "extracting", "quality"])
async def test_robot_mark_rechecked_before_model_and_at_commit(
    rig: tuple[Core, ManualClock], monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    core, _ = rig
    heart = core.heartbeat
    assert core.language is not None
    sender = core.people.meet("qq", "newbot")
    add(core, 1, sender="newbot", prefix="robotphrase robotphrase robotphrase")
    for index in range(2, 11):
        add(core, index, sender="friend")
    tasks = []

    def mark() -> None:
        assert core.people.mark_robot(sender.id, by="planner", verified=False, reason="test")

    async def extract(request: OrganRequest) -> OrganResponse:
        task = request.context["task"]
        tasks.append(task)
        if task == "learn_style":
            if when == "extracting":
                mark()
            result = [{"id": 1, "style": "robotphrase", "situation": "test"}]
        else:
            if when == "quality":
                mark()
            result = {"suitable": True, "reason": "matched"}
        return OrganResponse(request.organ_id, json.dumps(result))

    if when == "queued":
        mark()
    monkeypatch.setattr(heart, "_call_organ", extract)
    heart._maybe_learn_language()
    await heart.wait_for_thought()
    assert len(tasks) == {"queued": 0, "extracting": 1, "quality": 2}[when]
    assert not core.language.expression_pool()
    assert "robotphrase" not in {term for term, *_ in core.language.frequency_terms(SCOPE)}
    jargon = heart._language_learners[SCOPE, LanguageKind.JARGON]
    assert len(await jargon.batch(core.language)) == len(jargon.pending) == 9


@pytest.mark.parametrize("curated", [True, False])
async def test_compaction_cannot_readmit_cleared_or_unconsented_samples(
    tmp_path: Path, curated: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _paths(tmp_path)
    paths.runtime_config_file.write_text(
        f"[heartbeat]\nfocus_working_memory_enabled={str(curated).lower()}\n"
        f"working_memory_capacity={4 if curated else 5}\nworking_memory_retain=1\n",
        encoding="utf-8",
    )
    with open_core(paths, clock=ManualClock(NOW), fake_organs=True, to_console=False) as core:
        heart = core.heartbeat
        heart.attach_channel("web", lambda _message: None)
        heart.wake_up()
        scope = '["web","local"]'
        settings = heart.session_settings
        assert settings is not None
        try:
            for text, enabled in (
                ("never", False),
                ("cleared", True),
                ("live", True),
                ("keep", True),
            ):
                if text == "live":
                    await settings.set_learning_enabled(normalize_session_scope(scope), False)
                await settings.set_learning_enabled(normalize_session_scope(scope), enabled)
                assert heart.submit(
                    Perception(
                        "web", "local", text, VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER
                    )
                )
                await heart._take_in_perceptions()
            messages = [item.record for item in heart._unanswered.drain()]
            assert len(messages) == 4
            if curated:
                await heart._focus_memory.record_rule_items(
                    messages, reason="test", scope_label="local", now=NOW
                )
            else:
                assert heart._language_pending() == 0

            async def summarize(request: OrganRequest) -> OrganResponse:
                return OrganResponse(request.organ_id, "summary")

            monkeypatch.setattr(heart, "_call_organ", summarize)
            heart.update_available_organs(frozenset({"utils"}))
            if curated:
                await heart._summarize_focus_memory()
                assert heart._focus_compaction_task is not None
                await heart._focus_compaction_task
            else:
                await heart._maybe_summarize_working_memory()
                await heart.wait_for_thought()
                await heart._collect_finished_thought()
            for kind in LanguageKind:
                samples = heart._language_learners[scope, kind].pending.snapshot()
                assert [sample.content for sample in samples] == (
                    ["live", "keep"] if curated else ["live"]
                )
        finally:
            await heart.shut_down()


@pytest.mark.parametrize("kind", list(LanguageKind))
@pytest.mark.parametrize("size", [10, 11])
async def test_withdrawal_after_bookkeeping_rechecks_extraction_threshold(
    rig: tuple[Core, ManualClock], monkeypatch: pytest.MonkeyPatch, kind: LanguageKind, size: int
) -> None:
    core, _ = rig
    assert core.language is not None
    store = core.language
    samples = [add(core, index) for index in range(1, size + 1)]
    original = store.pending_extraction

    def withdraw(kind: LanguageKind, batch: list[LanguageSample]) -> list[LanguageSample]:
        fresh = original(kind, batch)
        assert core.inbox_store is not None
        core.inbox_store.mark_recalled(GROUP, "1")
        return fresh

    monkeypatch.setattr(store, "pending_extraction", withdraw)
    requests = []

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse(request.organ_id, "[]")

    success = await learn_language(
        store,
        "summarizer",
        call,
        samples,
        conversation_key=SCOPE,
        minimum=MIN_LEARNING_MESSAGES,
        kinds=(kind,),
    )
    if size == 10:
        assert not success and not requests
        assert original(kind, samples[1:]) == samples[1:]
    else:
        assert success
        [request] = requests
        assert [item["text"] for item in learning_samples(request)] == [
            sample.content for sample in samples[1:]
        ]


async def test_curation_uses_inbox_scope_despite_colliding_timeline_ids(
    rig: tuple[Core, ManualClock],
) -> None:
    core, _ = rig
    assert core.language is not None and core.inbox_store is not None
    curation = core.heartbeat._language_curation
    assert curation is not None
    curation.config = LanguageConfig(curation_mode="apply")
    curation.robot = lambda _platform, sender: sender == "robot"
    group = [add(core, number) for number in range(1, 5)]
    private = add(core, 5, route=PRIVATE)
    while core.timeline.get_latest_id() < private.record_id:
        core.timeline.append(
            "message",
            "unrelated",
            ActorType.PERSON,
            "other",
            VisibilityScope.GROUP,
            {"message_type": "group", "account_id": "99", "recipient_id": "8"},
        )
    core.language.observe([*group, private], ())
    for scope, sample, text in [
        (SCOPE, group[0], "group"),
        (PRIVATE.language_scope_key(), private, "private"),
    ]:
        core.language.observe_extraction(
            LanguageKind.EXPRESSION,
            scope,
            [sample],
            {sample.record_id: sample.content},
            [LanguageProposal(LanguageKind.EXPRESSION, text, "testing", (sample.record_id,))],
        )
    assert [entry.text for entry in curation._entries()] == ["group"]
    [attempt] = core.language.observe_extraction(
        LanguageKind.JARGON,
        SCOPE,
        group,
        {sample.record_id: sample.content for sample in group},
        [
            LanguageProposal(
                LanguageKind.JARGON, "GG", "", tuple(sample.record_id for sample in group)
            )
        ],
    )
    core.language.record_jargon_inference(attempt, "accepted", "team finish")
    add(core, 6, sender="second")
    add(core, 7, sender="withdrawn")
    core.inbox_store.mark_recalled(GROUP, "7")
    add(core, 8, sender="robot")
    add(core, 9, sender="other", route=OTHER)
    add(core, 10, sender="temporary", route=ConversationKey("qq", "42", "private", "10", "10"))
    add(core, 11, sender="other-account", route=ConversationKey("qq", "77", "group", "10"))
    curation._jargon_rechecks()
    with closing(open_connection(core.language.database_path, read_only=True)) as connection:
        row = connection.execute(
            "SELECT evidence_count, passed FROM jargon_verification_state WHERE entry_key=?",
            (f"online:{attempt.term_id}",),
        ).fetchone()
        assert row is not None and tuple(row) == (2, 1)


async def test_unverified_meanings_stay_independent_during_maintenance(
    rig: tuple[Core, ManualClock],
) -> None:
    core, clock = rig
    store = core.language
    assert store is not None and core.inbox_store is not None
    for route, start in [(GROUP, 1), (PRIVATE, 10)]:
        samples = [add(core, n, route=route) for n in range(start, start + 4)]
        presented = {sample.record_id: sample.content for sample in samples}
        store.observe(samples, ())
        [attempt] = store.observe_extraction(
            LanguageKind.JARGON,
            route.language_scope_key(),
            samples,
            presented,
            [LanguageProposal(LanguageKind.JARGON, "GG", "", tuple(presented))],
        )
        store.record_jargon_inference(attempt, "accepted", f"meaning {start}")
        core.inbox_store.mark_recalled(route, str(start))
    assert not store.jargon_reference(["GG"])
    assert store.deduplicate(LanguageKind.JARGON) == 0
    assert store.disable_unused(LanguageKind.JARGON, 10, clock.now()) == 0
    entries = store.entries(LanguageKind.JARGON, include_disabled=True)
    assert len(entries) == 2 and all(entry.is_enabled for entry in entries)


async def test_legacy_pointer_must_match_original_group_and_sender(
    rig: tuple[Core, ManualClock],
) -> None:
    core, _ = rig
    assert core.language is not None and core.inbox_store is not None
    curation = core.heartbeat._language_curation
    assert curation is not None
    original = add(core, 1, prefix="valid crossed group crossed sender")
    samples, proposals = [], []
    for route, sender, text in [
        (GROUP, "friend", "valid"),
        (OTHER, "friend", "crossed group"),
        (GROUP, "other", "crossed sender"),
    ]:
        record = core.timeline.append(
            "message",
            original.content,
            ActorType.PERSON,
            sender,
            VisibilityScope.GROUP,
            {
                "channel": "qq",
                "message_type": "group",
                "account_id": route.account_id,
                "recipient_id": route.recipient_id,
                "inbox_message_id": original.record_id,
                "message_id": "1",
            },
        )
        samples.append(LanguageSample(f"t:{record.id}", record.id, sender, original.content))
        proposals.append(LanguageProposal(LanguageKind.EXPRESSION, text, "testing", (record.id,)))
    core.language.observe(samples, proposals)
    assert [entry.text for entry in curation._entries()] == ["valid"]
    assert [entry.text for entry in core.language.expression_pool()] == ["valid"]
    core.inbox_store.mark_recalled(GROUP, "1")
    assert not curation._entries()
    assert not core.language.expression_pool()


@pytest.mark.parametrize("mode", ["report", "apply"])
async def test_authored_jargon_only(rig: tuple[Core, ManualClock], mode: str) -> None:
    from aureus.heartbeat.perception import MessageComponent

    core, _ = rig
    curator = core.heartbeat._language_curation
    store, inbox = core.language, core.inbox_store
    assert curator and store and inbox
    curator.config = LanguageConfig(curation_mode="report" if mode == "report" else "apply")
    samples = [add(core, i) for i in range(1, 5)]
    store.observe(
        samples,
        [LanguageProposal(LanguageKind.JARGON, "GG", "okay", tuple(s.record_id for s in samples))],
    )

    def inject(i: int, authored: str) -> None:
        assert inbox.add(
            Perception(
                "qq",
                f"sender-{i}",
                f"{authored} GG embedded",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                source_message_id=f"42:{i}",
                route=MessageRoute("42", "group", "10", str(i)),
                components=(
                    MessageComponent("text", 0, text=authored),
                    MessageComponent("card", 1, text="GG"),
                ),
            )
        )

    inject(5, "look")
    inject(6, "")
    curator._jargon_rechecks()
    with closing(open_connection(store.database_path)) as conn:
        report = conn.execute("SELECT items FROM curation_runs WHERE kind='jargon'").fetchone()
        [result] = json.loads(report[0])
        assert (result["evidence_count"], result["passed"]) == ("1", "False")
        state = conn.execute("SELECT passed FROM jargon_verification_state").fetchall()
        assert [r[0] for r in state] == ([0] if mode == "apply" else [])
    inject(7, "GG")
    curator.config = LanguageConfig(curation_mode="report")
    if mode == "report":
        curator._jargon_rechecks()
        with closing(open_connection(store.database_path)) as conn:
            [result] = json.loads(
                conn.execute(
                    "SELECT items FROM curation_runs WHERE kind='jargon' ORDER BY rowid DESC"
                ).fetchone()[0]
            )
            assert (result["evidence_count"], result["passed"]) == ("2", "True")


@pytest.mark.parametrize("change", ["optout", "robot", "withdraw", "current"])
async def test_curation_commit_eligibility(rig: tuple[Core, ManualClock], change: str) -> None:
    core, _ = rig
    store, inbox = core.language, core.inbox_store
    curator = core.heartbeat._language_curation
    assert store and inbox and curator
    person = core.people.meet("qq", "friend")
    sample = add(core, 1)
    store.observe([sample], [])
    store.observe_extraction(
        LanguageKind.EXPRESSION,
        SCOPE,
        [sample],
        {sample.record_id: sample.content},
        [LanguageProposal(LanguageKind.EXPRESSION, "GG", "friendly", (sample.record_id,))],
    )

    async def judge(request: OrganRequest) -> OrganResponse:
        if change == "optout":
            store.set_learning_source_filter(lambda _: False)
        if change == "robot":
            assert core.people.mark_robot(
                person.id, by="maintainer", verified=True, reason="synthetic"
            )
        if change == "withdraw":
            inbox.mark_recalled(GROUP, "1")
        return OrganResponse(request.organ_id, '{"reject":[0]}')

    curator.config = LanguageConfig(curation_mode="apply")
    curator.call = judge
    curator.has_judge = True
    assert await curator.run() == (0, int(change == "current"))
    assert bool(store.expression_pool()) == (change in ("optout", "robot"))


async def test_curation_rechecks_merge_survivor(rig: tuple[Core, ManualClock]) -> None:
    core, _ = rig
    store, curator = core.language, core.heartbeat._language_curation
    assert store and curator
    person = core.people.meet("qq", "second")
    samples = [add(core, 1), add(core, 2, sender="second")]
    store.observe(
        samples,
        [
            LanguageProposal(LanguageKind.EXPRESSION, "GG", f"usage {i}", (s.record_id,))
            for i, s in enumerate(samples)
        ],
    )
    source, keep = sorted(curator._entries(), key=lambda entry: entry.detail)
    assert curator._current([source, keep])
    assert core.people.mark_robot(person.id, by="maintainer", verified=True, reason="synthetic")
    assert curator._current([source])
    assert not store.curate_expression(source, keep, current=curator._current)
    assert sorted(store.expression_pool(), key=lambda entry: entry.detail) == [source, keep]


async def test_legacy_observed_sources(rig: tuple[Core, ManualClock]) -> None:
    core, _ = rig
    store, inbox = core.language, core.inbox_store
    assert store and inbox
    samples = [add(core, i) for i in range(1, 6)]
    ids = tuple(s.record_id for s in samples)
    store.observe(
        samples,
        [
            LanguageProposal(LanguageKind.EXPRESSION, "GG", "greet", ids[:2]),
            LanguageProposal(LanguageKind.JARGON, "GG", "good game", ids),
        ],
    )
    while core.timeline.get_latest_id() < ids[-1]:
        core.timeline.append(
            "message", "GG", ActorType.PERSON, "unrelated", VisibilityScope.GROUP, {}
        )
    expressions = store.expression_pool()
    terms = []
    assert store.jargon_reference(["GG"], selected_entries=terms)
    assert len(expressions) == 1
    inbox.mark_recalled(GROUP, "1")
    assert store.current_expressions(expressions) == expressions and store.jargon_current(terms)
    inbox.mark_recalled(GROUP, "2")
    assert not store.current_expressions(expressions) and not store.jargon_current(terms)
    assert not store.expression_reference("greet", "", (), "")
    assert not store.jargon_reference(["GG"])
    assert store.entries(LanguageKind.JARGON, include_disabled=True)


async def test_partial_learning_status(
    rig: tuple[Core, ManualClock], monkeypatch: pytest.MonkeyPatch
) -> None:
    core, clock = rig
    heart = core.heartbeat
    assert core.language
    for i in range(1, 11):
        add(core, i)
    tasks: list[str] = []

    async def call(request: OrganRequest) -> OrganResponse:
        task = request.context["task"]
        tasks.append(task)
        if task == "learn_jargon":
            return OrganResponse(
                request.organ_id,
                json.dumps(
                    [{"id": item["id"], "content": "GG"} for item in learning_samples(request)]
                ),
            )
        return OrganResponse(request.organ_id, "{")

    monkeypatch.setattr(heart, "_call_organ", call)
    heart._language_learners.pop((SCOPE, LanguageKind.EXPRESSION))
    learner = heart._language_learners[SCOPE, LanguageKind.JARGON]
    heart._maybe_learn_language()
    await heart.wait_for_thought()
    assert "jargon_inference_with_context" in tasks
    assert not len(learner.pending)
    await heart._collect_finished_thought()
    status = str(heart.language_learning_status()["status"])
    assert "候选已提取" in status and "等待新证据" in status and "样本保留" not in status
    clock.advance(LEARNING_COOLDOWN)
    heart._maybe_learn_language()
    assert tasks.count("learn_jargon") == 1
    for i in range(11, 21):
        add(core, i)
    heart._language_learners.pop((SCOPE, LanguageKind.EXPRESSION))
    heart._maybe_learn_language()
    await heart.wait_for_thought()
    assert tasks.count("learn_jargon") == 2
    assert tasks.count("jargon_inference_with_context") == 2
