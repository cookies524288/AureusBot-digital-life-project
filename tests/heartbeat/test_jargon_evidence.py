"""Replay QQ withdrawals across staged jargon learning using a synthetic inbox."""

import json
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from sqlite3 import Connection

import pytest
from alembic import command

from aureus.common import ManualClock
from aureus.common.sqlite import open_connection, write_transaction
from aureus.core.migrations import _alembic_config
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.language_runner import (
    MIN_LEARNING_MESSAGES,
    learn_language,
    learning_evidence_available,
    learning_evidence_current,
    trimmed_learning_sample,
)
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel
from aureus.memory import (
    LanguageContent,
    LanguageKind,
    LanguageProposal,
    LanguageSample,
    LanguageStore,
)
from aureus.organs import OrganRequest, OrganResponse
from aureus.timeline import TimelineDatabase, VisibilityScope

GROUP = ConversationKey("qq", "42", "group", "10")
SCOPE = GROUP.language_scope_key()
CONTEXT = "jargon_inference_with_context"
STANDALONE = "jargon_inference_content_only"
COMPARISON = "jargon_compare_inference"


class LearningReplay:
    def __init__(self, path: Path) -> None:
        clock = ManualClock(datetime(2026, 12, 17, tzinfo=UTC))
        self.timeline = TimelineDatabase(path, clock)
        self.timeline.open()
        self.inbox = InboxStore(path, clock)
        self.store = LanguageStore(path, clock=clock)
        self.store.open()
        self.store.learning_evidence_available = partial(
            learning_evidence_available, self.timeline, self.inbox
        )
        self.store.learning_evidence_current = learning_evidence_current
        self.number = 0
        self.requests: list[OrganRequest] = []
        self.withdraw_during: str | None = None
        self.meaning = "first interpretation"

    def sample(self, term: bool) -> LanguageSample:
        self.number += 1
        identifier = str(self.number)
        message = self.inbox.add(
            Perception(
                "qq",
                "sender",
                f"GG sample {identifier}." if term else f"unrelated sample {identifier}.",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("42", "group", "10", identifier),
                source_message_id=f"42:{identifier}",
            )
        )
        assert message is not None
        queued = trimmed_learning_sample(inbox_message_to_record(message))
        assert queued is not None
        return queued.sample

    async def learn(self, count: int) -> None:
        batch = [self.sample(i < count) for i in range(max(count, MIN_LEARNING_MESSAGES))]
        await learn_language(
            self.store,
            "summarizer",
            self.call,
            batch,
            conversation_key=SCOPE,
            kinds=(LanguageKind.JARGON,),
            minimum=MIN_LEARNING_MESSAGES,
        )

    async def call(self, request: OrganRequest) -> OrganResponse:
        self.requests.append(request)
        task = request.context["task"]
        if self.withdraw_during == task:
            self.inbox.mark_recalled(GROUP, "1")
            self.withdraw_during = None
        result: object
        if task == "learn_jargon":
            samples = [json.loads(text) for _, text in request.preceding_messages]
            result = [
                {"id": item["id"], "content": "GG"}
                for item in samples
                if item["text"].startswith("GG")
            ]
        elif task == CONTEXT:
            result = {"meaning": self.meaning, "no_info": False}
        elif task == STANDALONE:
            result = {"meaning": "good game"}
        else:
            assert task == COMPARISON
            result = {"is_similar": False}
        return OrganResponse(request.organ_id, json.dumps(result))

    def contexts(self) -> list[OrganRequest]:
        return [request for request in self.requests if request.context["task"] == CONTEXT]

    def decisions(self) -> list[str]:
        with closing(open_connection(self.store.database_path, read_only=True)) as connection:
            return [
                row[0]
                for row in connection.execute(
                    "SELECT meaning FROM language_jargon_decisions ORDER BY evidence_count"
                )
            ]


@pytest.fixture
def replay(tmp_path: Path) -> Iterator[LearningReplay]:
    fixture = LearningReplay(tmp_path / "jargon.db")
    try:
        yield fixture
    finally:
        fixture.timeline.close()


@pytest.mark.asyncio
async def test_withdrawn_fragment_does_not_qualify_or_reach_context(replay: LearningReplay) -> None:
    await replay.learn(3)
    replay.inbox.mark_recalled(GROUP, "1")
    await replay.learn(1)
    assert not replay.contexts()

    await replay.learn(1)
    [context] = replay.contexts()
    assert [json.loads(text)["text"] for _, text in context.preceding_messages] == [
        f"GG sample {number}." for number in (2, 3, 11, 21)
    ]
    assert replay.meaning in replay.store.jargon_reference(["GG"])


@pytest.mark.asyncio
async def test_decision_requires_current_support_and_can_requalify(replay: LearningReplay) -> None:
    await replay.learn(4)
    original = replay.meaning
    assert original in replay.store.jargon_reference(["GG"])
    replay.inbox.mark_recalled(GROUP, "1")
    assert not replay.store.jargon_reference(["GG"])
    [row], total = replay.store.workbench_jargon_page(set(), "", 0, 10)
    assert total == 1 and row.count == 3 and row.detail == ""
    assert row.jargon_status == "candidate"
    assert replay.store.workbench_jargon_page(set(), "", 0, 10, is_complete=True) == ([], 0)
    replay.meaning = "replacement interpretation"
    await replay.learn(1)
    assert len(replay.contexts()) == 2
    fresh = replay.contexts()[-1]
    assert original not in fresh.prompt
    assert all("GG sample 1." not in text for _, text in fresh.preceding_messages)
    assert replay.decisions() == [original, replay.meaning]
    [entry] = replay.store.entries(LanguageKind.JARGON)
    assert entry.count == 4 and entry.evidence_ids == (2, 3, 4, 11)
    [row], total = replay.store.workbench_jargon_page(set(), "", 0, 10, is_complete=True)
    assert total == 1 and row.detail == replay.meaning and row.count == 4
    replay.store.set_learning_source_filter(lambda _scope: False)
    assert replay.meaning in replay.store.jargon_reference(["GG"])
    replay.inbox.mark_recalled(GROUP, "11")
    assert not replay.store.jargon_reference(["GG"])


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", [CONTEXT, STANDALONE, COMPARISON])
async def test_withdrawal_during_inference_stops_stale_decision(
    replay: LearningReplay, stage: str
) -> None:
    replay.withdraw_during = stage
    await replay.learn(4)
    assert replay.requests[-1].context["task"] == stage
    assert not replay.decisions()
    await replay.learn(1)
    assert replay.decisions() == [replay.meaning]
    assert replay.meaning in replay.store.jargon_reference(["GG"])


@pytest.mark.asyncio
async def test_new_withdrawal_outside_original_decision_preserves_support(
    replay: LearningReplay,
) -> None:
    await replay.learn(4)
    await replay.learn(1)
    replay.inbox.mark_recalled(GROUP, "11")
    assert replay.meaning in replay.store.jargon_reference(["GG"])
    await replay.learn(4)
    assert len(replay.contexts()) == 2
    assert replay.meaning in replay.contexts()[-1].prompt
    assert len(replay.contexts()[-1].preceding_messages) == 8


@pytest.mark.asyncio
async def test_manual_correction_survives_withdrawal_and_fresh_decision(
    replay: LearningReplay,
) -> None:
    await replay.learn(4)
    [entry] = replay.store.entries(LanguageKind.JARGON)
    assert replay.store.update_entry(
        LanguageKind.JARGON, entry.entry_key, LanguageContent("GG", "manual meaning"), None
    )
    replay.inbox.mark_recalled(GROUP, "1")
    await replay.learn(1)
    [row], _ = replay.store.workbench_jargon_page(set(), "", 0, 10)
    assert row.detail == "manual meaning"
    assert row.detail in replay.store.jargon_reference(["GG"])


@pytest.mark.asyncio
@pytest.mark.parametrize("replacement", [False, True])
async def test_new_matching_extraction_retries_a_failed_full_set(
    replay: LearningReplay, replacement: bool
) -> None:
    for _ in range(4 if replacement else 3):
        await replay.learn(25)
    if replacement:
        replay.inbox.mark_recalled(GROUP, "100")
    prior = replay.decisions()
    count = len(replay.contexts())
    samples = [
        replay.sample(not replacement or index == 0)
        for index in range(MIN_LEARNING_MESSAGES if replacement else 25)
    ]

    async def invalid_comparison(request: OrganRequest) -> OrganResponse:
        response = await replay.call(request)
        if request.context["task"] == COMPARISON:
            return OrganResponse(request.organ_id, '{"is_similar":"invalid"}')
        return response

    async def attempt() -> bool:
        return await learn_language(
            replay.store,
            "summarizer",
            invalid_comparison,
            samples,
            conversation_key=SCOPE,
            kinds=(LanguageKind.JARGON,),
            minimum=MIN_LEARNING_MESSAGES,
        )

    assert not await attempt()
    calls = len(replay.requests)
    await attempt()
    assert len(replay.requests) == calls
    await replay.learn(0)
    assert len(replay.contexts()) == count + 1
    assert replay.decisions() == prior
    if replacement:
        assert not replay.store.jargon_reference(["GG"])
    replay.meaning = "recovered"
    await replay.learn(10)
    assert replay.decisions() == [*prior, replay.meaning]
    assert replay.meaning in replay.store.jargon_reference(["GG"])
    [entry] = replay.store.entries(LanguageKind.JARGON)
    assert entry.count == 100
    assert entry.evidence_ids[-1] == (101 if replacement else 100)
    if replacement:
        assert 100 not in entry.evidence_ids
        assert "first interpretation" not in replay.contexts()[-1].prompt
        assert all(
            "sample 100." not in text for _, text in replay.contexts()[-1].preceding_messages
        )
    await replay.learn(10)
    assert len(replay.contexts()) == count + 2
    assert replay.decisions() == [*prior, replay.meaning]


@pytest.mark.asyncio
async def test_full_jargon_checks_its_capacity_once_per_term(replay: LearningReplay) -> None:
    for _ in range(4):
        await replay.learn(25)
    checked = []

    def current(scope: str, key: str, record_id: int, connection: Connection) -> bool:
        if record_id <= 100:
            checked.append(record_id)
        return learning_evidence_current(scope, key, record_id, connection)

    replay.store.learning_evidence_current = current
    for size in (10, 20, 40):
        checked.clear()
        await replay.learn(size)
        assert sorted(checked) == list(range(1, 101))
    assert len(replay.contexts()) == 2


@pytest.mark.asyncio
async def test_batch_crossing_the_cap_fills_withdrawn_slots_in_proposal_order(
    replay: LearningReplay,
) -> None:
    for size in (25, 25, 25, 23):
        await replay.learn(size)
    replay.inbox.mark_recalled(GROUP, "98")
    samples = [replay.sample(True) for _ in range(10)]

    async def answer(request: OrganRequest) -> OrganResponse:
        if request.context["task"] == "learn_jargon":
            proposals = [
                {"id": 5, "content": "GG"},
                {"id": 3, "content": "gg"},
                {"id": 4, "content": "gG"},
                {"id": 1, "content": "Gg"},
            ]
            return OrganResponse(request.organ_id, json.dumps(proposals))
        return await replay.call(request)

    assert await learn_language(
        replay.store,
        "summarizer",
        answer,
        samples,
        conversation_key=SCOPE,
        kinds=(LanguageKind.JARGON,),
        minimum=MIN_LEARNING_MESSAGES,
    )
    [entry] = replay.store.entries(LanguageKind.JARGON)
    assert entry.count == 100 and entry.evidence_ids[-3:] == (101, 102, 103)
    assert '"gG"' in replay.contexts()[-1].prompt
    assert 98 not in entry.evidence_ids


@pytest.mark.asyncio
async def test_grouped_jargon_preserves_source_order_and_spelling(replay: LearningReplay) -> None:
    samples = [replay.sample(True) for _ in range(10)]
    proposals = [
        {"id": 2, "content": "Gg"},
        {"id": 2, "content": "GG"},
        {"id": 4, "content": "gg"},
        {"id": 1, "content": "GG"},
        {"id": 3, "content": "gG"},
        {"id": 3, "content": "GG"},
    ]

    async def answer(request: OrganRequest) -> OrganResponse:
        if request.context["task"] == "learn_jargon":
            return OrganResponse(request.organ_id, json.dumps(proposals))
        return await replay.call(request)

    assert await learn_language(
        replay.store,
        "summarizer",
        answer,
        samples,
        conversation_key=SCOPE,
        kinds=(LanguageKind.JARGON,),
        minimum=MIN_LEARNING_MESSAGES,
    )
    [entry] = replay.store.entries(LanguageKind.JARGON)
    assert entry.text == "Gg" and entry.evidence_ids == (1, 2, 3, 4)
    [context] = replay.contexts()
    assert '"gG"' in context.prompt


@pytest.mark.asyncio
async def test_replacement_at_capacity_uses_only_current_sources(replay: LearningReplay) -> None:
    for _ in range(4):
        await replay.learn(25)
    assert [len(request.preceding_messages) for request in replay.contexts()] == [16, 16]
    replay.inbox.mark_recalled(GROUP, "100")
    replay.meaning = "fresh at capacity"
    await replay.learn(2)
    [entry] = replay.store.entries(LanguageKind.JARGON)
    assert entry.count == 100 and entry.detail == replay.meaning
    assert entry.evidence_ids[-2:] == (99, 101)
    fresh = replay.contexts()[-1]
    assert all("GG sample 100." not in text for _, text in fresh.preceding_messages)
    assert "first interpretation" not in fresh.prompt


@pytest.mark.asyncio
async def test_legacy_decision_without_source_keys_needs_intact_history(
    replay: LearningReplay,
) -> None:
    sources = [replay.sample(True) for _ in range(4)]
    presented = {sample.record_id: sample.content for sample in sources}
    replay.store.observe(sources, ())
    [attempt] = replay.store.observe_extraction(
        LanguageKind.JARGON,
        SCOPE,
        sources,
        presented,
        [LanguageProposal(LanguageKind.JARGON, "GG", "", tuple(presented))],
    )
    with write_transaction(replay.store.database_path, operation="test.legacy") as connection:
        connection.execute(
            "INSERT INTO language_jargon_decisions VALUES (?, 4, 'accepted', 'legacy meaning')",
            (attempt.term_id,),
        )
    assert "legacy meaning" in replay.store.jargon_reference(["GG"])
    replay.inbox.mark_recalled(GROUP, "1")
    assert not replay.store.jargon_reference(["GG"])
    await replay.learn(1)
    [context] = replay.contexts()
    assert "legacy meaning" not in context.prompt
    assert replay.decisions() == ["legacy meaning", replay.meaning]
    assert replay.meaning in replay.store.jargon_reference(["GG"])


def test_support_migration_preserves_decisions_and_refuses_loss(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "legacy.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(database))
    config = _alembic_config()
    previous = "0022_qzone_messages"
    revision = "0023_jargon_support"
    command.upgrade(config, previous)
    with write_transaction(database, operation="test.seed") as connection:
        connection.execute(
            "INSERT INTO language_online_terms VALUES (1, 'jargon', 'group', 'gg', '', 'GG')"
        )
        connection.execute(
            "INSERT INTO language_jargon_decisions VALUES (1, 4, 'accepted', 'legacy')"
        )
    command.upgrade(config, revision)
    command.downgrade(config, previous)
    command.upgrade(config, revision)
    with write_transaction(database, operation="test.support") as connection:
        assert connection.execute("SELECT count(*) FROM language_jargon_support").fetchone()[0] == 0
        connection.execute(
            """INSERT INTO language_jargon_support VALUES (1, 4, '["a","b","c","d"]')"""
        )
    with pytest.raises(ValueError, match="无法保留"):
        command.downgrade(config, previous)
    with closing(open_connection(database, read_only=True)) as connection:
        assert (
            connection.execute("SELECT version_num FROM alembic_version").fetchone()[0] == revision
        )
        assert (
            connection.execute("SELECT meaning FROM language_jargon_decisions").fetchone()[0]
            == "legacy"
        )
        assert connection.execute("SELECT count(*) FROM language_jargon_support").fetchone()[0] == 1
