"""Revalidate displayed jargon before reusing a plan or a reply."""

import asyncio
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio

from aureus.common import HeartbeatConfig, LanguageConfig
from aureus.heartbeat import Heartbeat
from aureus.heartbeat.conversation_round import _ReplyJob
from aureus.memory import (
    LanguageContent,
    LanguageKind,
    LanguageProposal,
    LanguageSample,
    LanguageStore,
)
from aureus.memory.language import LanguagePackageRow
from aureus.memory.language_import import JARGON_TABLE, ImportedLanguageRow
from aureus.memory.language_matching import LanguageEntry
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_jargon_evidence import GROUP, LearningReplay
from tests.heartbeat.test_recall_continuation import _ENTER, _LEAVE, _STOP
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.heartbeat.test_recall_integrity import _enable_vectors
from tests.memory.test_jargon_lookup import Evidence
from tests.memory.test_jargon_lookup import catalog as catalog
from tests.prompt_assertions import dialogue_text

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def learned(env: MemoryEnv) -> AsyncIterator[LearningReplay]:
    replay = LearningReplay(env.database)
    try:
        await replay.learn(4)
        assert replay.meaning in replay.store.jargon_reference(["GG"])
        yield replay
    finally:
        replay.timeline.close()


def _enable(heart: Heartbeat, learned: LearningReplay) -> None:
    recall = heart._conversation.recall
    recall._language_config = LanguageConfig(recall_enabled=True)
    recall._capabilities._language = learned.store


@pytest.mark.parametrize(
    ("stage", "calls"),
    [
        ("before_plan", []),
        ("first_plan", ["plan"]),
        ("after_query", ["plan"]),
        ("continued_plan", ["plan", "plan"]),
        ("before_reply", ["plan", "plan"]),
        ("reply", ["plan", "plan", "reply"]),
    ],
)
async def test_withdrawal_cancels_reuse_and_delivery(
    env: MemoryEnv,
    learned: LearningReplay,
    monkeypatch: pytest.MonkeyPatch,
    stage: str,
    calls: list[str],
) -> None:
    heart = env.build()
    _enable(heart, learned)
    recall = heart._conversation.recall
    call = env.organs.call
    vision = recall._context._with_vision

    def withdraw(at: str) -> None:
        if at == stage:
            learned.inbox.mark_recalled(GROUP, "1")

    async def before(job: _ReplyJob, request: OrganRequest) -> OrganRequest:
        if request.context.get("task") == "reply":
            withdraw("before_reply")
        else:
            withdraw("after_query" if request.tool_history else "before_plan")
        return await vision(job, request)

    async def respond(request: OrganRequest) -> OrganResponse:
        response = await call(request)
        if request.context.get("task") == "reply":
            withdraw("reply")
        else:
            withdraw("continued_plan" if request.tool_history else "first_plan")
        return response

    monkeypatch.setattr(recall._context, "_with_vision", before)
    monkeypatch.setattr(env.organs, "call", respond)
    await env.exchange(heart, content="GG")
    assert not learned.store.jargon_reference(["GG"])
    assert [request.context["task"] for request in env.organs.requests] == calls
    assert all(learned.meaning in dialogue_text(request) for request in env.organs.requests)
    assert not env.sent
    if stage == "first_plan":
        assert not env.index.searches


@pytest.mark.parametrize("change", ["manual", "unrelated", "disabled", "replacement"])
async def test_only_the_selected_current_meaning_can_be_reused(
    env: MemoryEnv, learned: LearningReplay, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    heart = env.build()
    _enable(heart, learned)
    store = learned.store
    [entry] = store.entries(LanguageKind.JARGON)
    manual = LanguageContent("GG", "manual meaning")
    if change == "manual":
        assert store.update_entry(LanguageKind.JARGON, entry.entry_key, manual, None)
    call = env.organs.call

    async def respond(request: OrganRequest) -> OrganResponse:
        response = await call(request)
        if request.context.get("task") == "plan" and not request.tool_history:
            if change == "disabled":
                assert store.update_entry(LanguageKind.JARGON, entry.entry_key, None, False)
            elif change == "replacement":
                assert store.update_entry(LanguageKind.JARGON, entry.entry_key, manual, None)
            else:
                learned.inbox.mark_recalled(GROUP, "1" if change == "manual" else "5")
        return response

    monkeypatch.setattr(env.organs, "call", respond)
    await env.exchange(heart, content="GG")
    valid = change in {"manual", "unrelated"}
    assert [request.context["task"] for request in env.organs.requests] == (
        ["plan", "plan", "reply"] if valid else ["plan"]
    )
    meaning = "manual meaning" if change == "manual" else learned.meaning
    assert all(meaning in dialogue_text(request) for request in env.organs.requests)
    assert bool(env.sent) is valid


@pytest.mark.parametrize("background", [False, True])
@pytest.mark.parametrize("withdraw", [False, True])
async def test_delegated_task_cannot_reuse_stale_jargon(
    env: MemoryEnv,
    learned: LearningReplay,
    monkeypatch: pytest.MonkeyPatch,
    background: bool,
    withdraw: bool,
) -> None:
    heart = env.build(
        heartbeat=HeartbeatConfig(planner_subagent_async_enabled=background), subagent=True
    )
    _enable(heart, learned)
    children: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        if request.context.get("task") == "subagent":
            children.append(request)
            if len(children) > 1:
                return OrganResponse(request.organ_id, "synthetic conclusion")
            if withdraw:
                learned.inbox.mark_recalled(GROUP, "1")
            action = ToolCall("query_memory", "query", {"keywords": ["GG"]})
        elif not request.tool_history:
            assert learned.meaning in dialogue_text(request)
            action = ToolCall("subagent", "delegate", {"task": learned.meaning})
        else:
            action = ToolCall("stop", "finish", {})
        return OrganResponse(request.organ_id, "", tool_calls=(action,))

    monkeypatch.setattr(env.organs, "call", call)
    await env.exchange(heart, content="GG")
    manager = heart._subagent_manager
    assert (manager is not None) is background
    if manager is not None:
        async with asyncio.timeout(3):
            while manager.snapshot()["active_count"]:
                await asyncio.sleep(0)
    assert len(children) == (1 if withdraw else 2)
    assert all(learned.meaning in dialogue_text(child) for child in children)


async def test_selected_manual_term_keeps_its_exact_meaning(learned: LearningReplay) -> None:
    store = learned.store
    key = store.add_entry(LanguageKind.JARGON, LanguageContent("manual", "original"))
    selected: list[LanguageEntry] = []
    assert "original" in store.jargon_reference(["manual"], selected_entries=selected)
    assert store.jargon_current(selected)
    assert store.update_entry(LanguageKind.JARGON, key, LanguageContent("manual", "new"), None)
    assert not store.jargon_current(selected)
    selected.clear()
    assert "new" in store.jargon_reference(["manual"], selected_entries=selected)
    assert store.jargon_current(selected)
    assert store.update_entry(LanguageKind.JARGON, key, None, False)
    assert not store.jargon_current(selected)


async def test_only_selected_keys_get_evidence_checks(
    catalog: tuple[LanguageStore, Evidence],
) -> None:
    store, evidence = catalog
    selected: list[LanguageEntry] = []
    assert store.jargon_reference(["Token 012"], selected_entries=selected)
    assert [entry.entry_key for entry in selected] == ["online:12"]
    evidence.checked.clear()
    assert store.jargon_current([*selected, *selected])
    assert sorted(evidence.checked) == ["inbox:49", "inbox:50", "inbox:51", "inbox:52"]


async def test_imported_packaged_and_observed_keys_are_checked_in_place(
    learned: LearningReplay,
) -> None:
    store = learned.store
    kind = LanguageKind.JARGON
    for number in range(101, 105):
        store.observe(
            [LanguageSample(f"timeline:{number}", number, "person:1", "observed term")],
            [LanguageProposal(kind, "observed", "recorded", (number,))],
        )
    imported = ImportedLanguageRow(
        JARGON_TABLE, "key:壹", {}, "received", text="imported", detail="snapshot"
    )
    store.publish("test:弐", "manifest", {JARGON_TABLE: 1}, [imported])
    package = LanguagePackageRow(
        LanguageContent("packaged", "authorized"), 2, "sample", '{"is_jargon":true}'
    )
    assert store.save_package(kind, [package]) == 1
    store.package_scope(kind, f"package:{package.digest}", ["origin"], confirm=True)
    selected: list[LanguageEntry] = []
    store.jargon_reference(["observed imported packaged"], selected_entries=selected)
    assert {entry.text for entry in selected} == {"observed", "imported", "packaged"}
    assert store.jargon_current(selected)
    for entry in selected:
        assert store.set_removed(kind, [entry.entry_key], True)
        assert not store.jargon_current([entry])
        assert store.set_removed(kind, [entry.entry_key], False)
    assert store.jargon_current(selected)


@pytest.mark.parametrize("withdraw", [False, True])
async def test_navigation_rechecks_jargon_in_retained_tool_arguments(
    env: MemoryEnv, learned: LearningReplay, monkeypatch: pytest.MonkeyPatch, withdraw: bool
) -> None:
    _enable_vectors(env, monkeypatch)
    env.timeline.append(
        "message",
        "GG",
        ActorType.USER,
        visibility=VisibilityScope.USER_ONLY,
        metadata={"channel": "web"},
    )
    heart = env.build(heartbeat=HeartbeatConfig(planner_max_rounds=8))
    heart.attach_channel("web", env.sent.append)
    _enable(heart, learned)
    actions = iter(
        [
            ToolCall("enter_conversation", "enter", _ENTER),
            ToolCall("query_memory", "lookup", {"keywords": [learned.meaning]}),
            _LEAVE,
            _STOP,
        ]
    )

    async def call(request: OrganRequest) -> OrganResponse:
        env.organs.requests.append(request)
        return OrganResponse(request.organ_id, "", tool_calls=(next(actions),))

    monkeypatch.setattr(env.organs, "call", call)
    heart._navigation.open_lobby("Synthetic navigation")
    for step in range(3):
        if step == 2 and withdraw:
            learned.inbox.mark_recalled(GROUP, "1")
        await heart.beat()
        await heart.wait_for_thought()
    requests = env.organs.requests
    assert learned.meaning in dialogue_text(requests[1])
    assert len(requests) == (3 if withdraw else 4)
    if not withdraw:
        assert requests[-1].context["task"] == "lobby"
        assert any(
            action.arguments.get("keywords") == [learned.meaning]
            for exchange in requests[-1].tool_history
            for action in exchange.calls
        )
