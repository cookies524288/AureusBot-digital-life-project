"""D451 usage grouping, actual reply exposure and selection accounting."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from aureus.common import LanguageConfig
from aureus.heartbeat.expression_recall import ExpressionRecall
from aureus.memory import (
    ExpressionVectorIndex,
    LanguageContent,
    LanguageKind,
    LanguageProposal,
    LanguageSample,
    LanguageStore,
    language_matching,
)
from aureus.memory.expression_ranking import display_version
from aureus.memory.language_matching import LanguageEntry
from tests.heartbeat.test_expression_recall import SPACE, FakeCall
from tests.heartbeat.test_main_loop import Factory, said
from tests.prompt_assertions import dialogue_text

KIND = LanguageKind.EXPRESSION


@pytest.mark.asyncio
@pytest.mark.parametrize("vector", ["none", "small", "full"])
@pytest.mark.parametrize("winner", ["再试一次", "慢慢来"])
async def test_reply_selects_one_usage_variant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, winner: str, vector: str
) -> None:
    store = LanguageStore(tmp_path / "language.sqlite")
    store.open()
    aliases = ["再试一次", "慢慢来"]
    usages = ["安慰受挫的朋友", "朋友失败时安慰对方" if vector != "none" else "当安慰受挫的朋友时"]
    keys = [
        store.add_entry(KIND, LanguageContent(style, detail))
        for style, detail in zip(aliases, usages, strict=True)
    ]
    for i in range(0 if vector == "small" else 10):
        store.add_entry(KIND, LanguageContent(f"other{i}", f"context{i}"))
    index = ExpressionVectorIndex(store.database_path)
    entries = store.expression_pool()
    index.publish(
        SPACE, entries, [(1.0, 0.0) if e.text in aliases else (0.0, 1.0) for e in entries]
    )
    fake = FakeCall([1])
    recall = ExpressionRecall(store, index, LanguageConfig(), fake)
    if vector != "none":
        recall.space = SPACE

    def draw(group: list[LanguageEntry]) -> LanguageEntry:
        assert {entry.text for entry in group} == set(aliases)
        return next(entry for entry in group if entry.text == winner)

    monkeypatch.setattr(language_matching, "choice", draw)
    recorded: list[str] = []

    def track(kind: LanguageKind, selected: list[str], now: object) -> None:
        if kind == KIND:
            recorded.extend(selected)

    monkeypatch.setattr(store, "record_usage", track)
    factory = Factory(tmp_path / "timeline.sqlite")
    try:
        harness = factory.make()
        flow = harness.heartbeat._conversation
        flow._capabilities._language = store
        flow.expression_recall = recall
        harness.heartbeat.wake_up()
        await harness.exchange("如何安慰受挫的朋友")
        [reply] = [r for r in harness.organs.requests if r.context.get("task") == "reply"]
        assert [phrase for phrase in aliases if phrase in dialogue_text(reply)] == [winner]
        assert recorded == [keys[aliases.index(winner)]]
        assert bool(fake.selection_requests) == (vector == "full")
        if vector != "none":
            [cluster] = index.browse(store, allowed_entry_keys=keys)
            assert {member.text for member in cluster.members} == set(aliases)
    finally:
        await recall.close()
        factory.close()


def test_cluster_controls_limits_and_current_display_grants(tmp_path: Path) -> None:
    store = LanguageStore(tmp_path / "items.db")
    store.open()
    keys = [
        store.add_entry(KIND, LanguageContent(f"variant{i}", "encourage racing")) for i in range(5)
    ]
    store.add_entry(KIND, LanguageContent("variant0", "encourage painting"))
    store.add_entry(KIND, LanguageContent("good", "encourage singing"))
    entries: list[LanguageEntry] = []
    store.expression_reference("encourage", "", ("variant1",), "", selected_entries=entries)
    assert {e.detail for e in entries} == {
        "encourage painting",
        "encourage racing",
        "encourage singing",
    }
    assert not any(e.text == "variant1" for e in entries)
    index = ExpressionVectorIndex(store.database_path)
    visible = {
        e.entry_key: display_version(e) for e in store.expression_pool() if e.entry_key in keys[:2]
    }
    [cluster] = index.browse(store, allowed_entry_keys=visible, authorized_versions=visible)
    assert len(cluster.members) == 2
    store.update_entry(KIND, keys[0], LanguageContent("changed", "encourage painting"), None)
    [cluster] = index.browse(store, allowed_entry_keys=visible, authorized_versions=visible)
    assert [item.text for item in cluster.members] == ["variant1"]
    ordinary: list[LanguageEntry] = []
    store.expression_reference("racing", "", (), "", clustered=False, selected_entries=ordinary)
    assert len(ordinary) == 3
    assert store.expression_pool()


@pytest.mark.asyncio
@pytest.mark.parametrize("sender", ["local", "other"])
async def test_ordinary_reply_prefers_current_speaker(tmp_path: Path, sender: str) -> None:
    store = LanguageStore(tmp_path / "speaker.db")
    store.open()
    for i, name in enumerate(("local", "other"), 1):
        text = f"voice-{name}"
        store.observe(
            [LanguageSample(f"sample-{name}", i, json.dumps(("terminal", name)), text)],
            [LanguageProposal(KIND, text, f"greeting {i}", (i,))],
        )
    factory = Factory(tmp_path / "timeline.sqlite")
    try:
        harness = factory.make()
        heart = harness.heartbeat
        heart._conversation._capabilities._language = store
        heart.wake_up()
        assert heart.submit(replace(said("greeting"), sender_id=sender))
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        [reply] = [r for r in harness.organs.requests if r.context.get("task") == "reply"]
        text = dialogue_text(reply)
        assert (text.index("voice-local") < text.index("voice-other")) == (sender == "local")
    finally:
        factory.close()
