"""Recheck the expressions actually used for a reply (D415)."""

import json
from pathlib import Path
from sqlite3 import Connection

import pytest

from aureus.common import ManualClock
from aureus.heartbeat.conversation_round import _ReplyJob
from aureus.heartbeat.language_runner import (
    ExpressionQuality,
    learn_language,
    learning_evidence_current,
)
from aureus.memory import LanguageContent, LanguageKind, LanguageProposal, LanguageSample
from aureus.memory.language import LanguagePackageRow
from aureus.memory.language_import import EXPRESSION_TABLE, ImportedLanguageRow
from aureus.organs import LOCAL_EXPRESSION_EMBEDDING, OrganRequest, OrganResponse
from tests.heartbeat.test_expression_recall import PLAN, build_recall
from tests.heartbeat.test_jargon_evidence import GROUP, SCOPE, LearningReplay
from tests.heartbeat.test_jargon_evidence import replay as replay
from tests.heartbeat.test_judging_flow import NOW
from tests.heartbeat.test_main_loop import Factory
from tests.heartbeat.test_main_loop import factory as factory
from tests.prompt_assertions import dialogue_text

pytestmark = pytest.mark.asyncio
KIND = LanguageKind.EXPRESSION


def _extract(replay: LearningReplay, count: int) -> None:
    samples = [replay.sample(True) for _ in range(count)]
    presented = {sample.record_id: sample.content for sample in samples}
    replay.store.observe(samples, ())
    replay.store.observe_extraction(
        KIND,
        SCOPE,
        samples,
        presented,
        [LanguageProposal(KIND, "GG", "congratulations", tuple(presented))],
    )


async def test_full_expression_keeps_new_support_after_withdrawal(replay: LearningReplay) -> None:
    _extract(replay, 100)
    replay.inbox.mark_recalled(GROUP, "1")
    checked = []

    def check(scope: str, source: str, number: int, connection: Connection) -> bool:
        if number <= 100:
            checked.append(number)
        return learning_evidence_current(scope, source, number, connection)

    replay.store.learning_evidence_current = check
    _extract(replay, 3)
    assert sorted(checked) == list(range(1, 101))
    [entry] = replay.store.expression_pool()
    assert entry.evidence_ids == tuple(range(2, 102))
    assert entry.example == "GG sample 2."


async def test_only_current_expressions_pass_across_all_sources(replay: LearningReplay) -> None:
    store = replay.store
    _extract(replay, 1)
    store.observe(
        [LanguageSample("timeline:101", 101, "person:1", "observed expression")],
        [LanguageProposal(KIND, "observed", "first", (101,))],
    )
    store.add_entry(KIND, LanguageContent("manual", "second"))
    imported = ImportedLanguageRow(
        EXPRESSION_TABLE, "key:壹", {}, "received", text="imported", detail="third"
    )
    store.publish("test:弐", "manifest", {EXPRESSION_TABLE: 1}, [imported])
    package = LanguagePackageRow(
        LanguageContent("packaged", "fourth"), 2, "test", '{"checked":true}'
    )
    assert store.save_package(KIND, [package]) == 1
    store.package_scope(KIND, f"package:{package.digest}", ["origin"], confirm=True)
    selected = store.expression_pool()
    assert {entry.text for entry in selected} == {
        "manual",
        "observed",
        "imported",
        "packaged",
        "GG",
    }
    assert store.current_expressions(selected) == selected
    for entry in selected:
        assert store.set_removed(KIND, [entry.entry_key], True)
        assert not store.current_expressions([entry])
        assert store.set_removed(KIND, [entry.entry_key], False)
    replay.inbox.mark_recalled(GROUP, "1")
    assert store.current_expressions(selected) == [
        entry for entry in selected if entry.text != "GG"
    ]


async def test_reply_drops_withdrawn_original(
    replay: LearningReplay, factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    _extract(replay, 1)
    harness = factory.make()
    heart = harness.heartbeat
    heart._conversation._capabilities._language = replay.store
    call = harness.organs.call

    async def respond(request: OrganRequest) -> OrganResponse:
        response = await call(request)
        if request.context.get("task") == "reply":
            replay.inbox.mark_recalled(GROUP, "1")
        return response

    monkeypatch.setattr(harness.organs, "call", respond)
    heart.wake_up()
    try:
        await harness.exchange("congratulations")
        [reply] = [r for r in harness.organs.requests if r.context.get("task") == "reply"]
        assert "GG" in dialogue_text(reply)
        assert not harness.sent
    finally:
        await heart.shut_down()


@pytest.mark.parametrize("quality", [True, False])
async def test_independently_learned_replacement_restores_expression(
    replay: LearningReplay, quality: bool
) -> None:
    store = replay.store

    async def learn(approved: bool) -> None:
        async def call(request: OrganRequest) -> OrganResponse:
            if request.context["task"] == "learn_style":
                result = [{"id": 1, "style": "GG", "situation": "congratulations"}]
            else:
                result = {"suitable": approved, "reason": "matched" if approved else "mismatch"}
            return OrganResponse(request.organ_id, json.dumps(result))

        assert await learn_language(
            store,
            "summarizer",
            call,
            [replay.sample(True)],
            conversation_key=SCOPE,
            kinds=(KIND,),
            expression_quality=ExpressionQuality("judge", ManualClock(NOW)) if quality else None,
        )

    await learn(True)
    [original] = store.expression_pool()
    replay.inbox.mark_recalled(GROUP, "1")
    assert not store.expression_pool()
    if quality:
        await learn(False)
        assert not store.expression_pool()
    await learn(True)
    store.set_learning_source_filter(lambda _: False)
    [replacement] = store.expression_pool()
    assert replacement.entry_key == original.entry_key
    assert replacement.evidence_ids == (replay.number,)
    assert replacement.count == 1
    assert replacement.example == ("" if quality else f"GG sample {replay.number}.")
    assert "GG" in store.expression_reference("congratulations", "", (), "")
    replay.inbox.mark_recalled(GROUP, str(replay.number))
    assert not store.expression_pool()
    [historic] = store.entries(KIND, include_disabled=True)
    assert historic.example == "" and not historic.evidence_ids


@pytest.mark.parametrize("vector", [False, True])
@pytest.mark.parametrize("change", ["before", "edited", "removed", "unrelated"])
async def test_delivery_rechecks_only_displayed_expressions(
    tmp_path: Path, factory: Factory, monkeypatch: pytest.MonkeyPatch, vector: bool, change: str
) -> None:
    harness = factory.make()
    heart = harness.heartbeat
    flow = heart._conversation
    recall, selector = build_recall(tmp_path, selected=[1])
    store = recall._language
    flow._capabilities._language = store
    if vector:
        flow.expression_recall = recall
    vision = flow.recall._context._with_vision
    call = harness.organs.call
    displayed = []

    async def before(job: _ReplyJob, request: OrganRequest) -> OrganRequest:
        if request.context.get("task") == "reply":
            displayed.extend(
                entry for entry in store.expression_pool() if entry.text in dialogue_text(request)
            )
            if change == "before":
                assert store.update_entry(KIND, displayed[0].entry_key, None, False)
        return await vision(job, request)

    async def respond(request: OrganRequest) -> OrganResponse:
        response = await call(request)
        if request.context.get("task") == "reply":
            key = displayed[0].entry_key
            if change == "edited":
                assert store.update_entry(KIND, key, LanguageContent("替换", "合成场景"), None)
            elif change == "removed":
                assert store.set_removed(KIND, [key], True)
            elif change == "unrelated":
                store.add_entry(KIND, LanguageContent("其他", "合成场景"))
        return response

    monkeypatch.setattr(flow.recall._context, "_with_vision", before)
    monkeypatch.setattr(harness.organs, "call", respond)
    heart.wake_up()
    try:
        await harness.exchange("场景19")
        assert displayed and bool(selector.selection_requests) is vector
        replies = [r for r in harness.organs.requests if r.context.get("task") == "reply"]
        assert len(replies) == int(change != "before")
        assert bool(harness.sent) is (change == "unrelated")
    finally:
        await heart.shut_down()
        await recall.close()


async def test_withdrawal_during_embedding_excludes_stale_selector_input(tmp_path: Path) -> None:
    recall, selector = build_recall(tmp_path, 25, selected=[1])
    stale = recall._language.expression_pool()[0]

    async def call(request: OrganRequest) -> OrganResponse:
        if request.organ_id == LOCAL_EXPRESSION_EMBEDDING:
            assert recall._language.update_entry(KIND, stale.entry_key, None, False)
        return await selector(request)

    recall._call = call
    try:
        await recall.reference(PLAN, None)
        [request] = selector.selection_requests
        assert stale.text not in request.prompt
    finally:
        await recall.close()
