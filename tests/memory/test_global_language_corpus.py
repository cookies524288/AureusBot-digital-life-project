"""D170 的旧库迁移：全局复用不改变原件、审核或移除状态。"""

import json
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from sqlite3 import connect

import pytest

from aureus.common import ManualClock
from aureus.heartbeat import MessageRoute, Perception, TrustLevel
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.language_runner import language_sample, learning_evidence_current
from aureus.memory import language_matching
from aureus.memory.language import (
    LanguageContent,
    LanguageKind,
    LanguagePackageRow,
    LanguageProposal,
    LanguageStore,
)
from aureus.memory.language_matching import ExpressionReviewStatus, JargonStatus, LanguageEntry
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope
from aureus.web.learning_workbench_service import LearningWorkbench

GROUP_A = '["qq","bot","group","synthetic-a",""]'
GROUP_B = '["qq","bot","group","synthetic-b",""]'
SOURCE_LABEL = "合成来源标签"
NOW = datetime(2026, 11, 28, tzinfo=UTC)


@pytest.mark.parametrize("kind", list(LanguageKind))
def test_upgrade_only_migrates_legacy_packages_with_positive_reuse_evidence(
    tmp_path: Path, kind: LanguageKind, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "old.db"
    store = LanguageStore(path)
    store.open()

    def add(label: str, approved: bool = True) -> str:
        original = (
            {"style": label, "checked": approved}
            if kind == LanguageKind.EXPRESSION
            else {"content": label, "is_jargon": approved}
        )
        entry = LanguagePackageRow(
            LanguageContent(label, "测试跑步", "不应出现在提示词的合成例句"),
            2,
            SOURCE_LABEL,
            json.dumps(original),
        )
        assert store.save_package(kind, [entry]) == 1
        return f"package:{entry.digest}"

    pending = add("月兔-待分组")
    cleared = add("月兔-清空群范围")
    assigned = add("月兔-已分组")
    disabled = add("月兔-显式停用")
    deleted = add("月兔-明确移除")
    unchecked = add("月兔-没有审核", approved=False)
    rejected = add("月兔-最新拒绝")
    manually_approved = add("月兔-后续审核通过", approved=False)
    missing_meaning = None
    for key in (cleared, assigned, disabled, deleted, unchecked, rejected):
        assert store.package_scope(kind, key, [GROUP_A], confirm=True) == ()
    assert store.package_scope(kind, cleared, [], confirm=True) == (GROUP_A,)
    assert store.update_entry(kind, disabled, None, False)
    assert store.set_removed(kind, [deleted], True)
    if kind == LanguageKind.EXPRESSION:
        assert store.review_expressions([rejected], ExpressionReviewStatus.REJECTED, "拒绝", NOW)
        assert store.review_expressions(
            [manually_approved], ExpressionReviewStatus.APPROVED, "", NOW
        )
    else:
        assert store.classify_jargons([rejected], JargonStatus.NON_JARGON, NOW) == 1
        assert store.classify_jargons([manually_approved], JargonStatus.CONFIRMED, NOW) == 1
        missing_meaning = add("月兔-空释义")
        assert store.update_entry(kind, missing_meaning, LanguageContent("月兔-空释义", ""), None)

    originals = store.package_originals(kind)
    with closing(connect(path, autocommit=True)) as database:
        database.execute("DROP VIEW language_reusable_packages")

    expected = {pending, assigned, cleared, manually_approved}
    winners = sorted(expected)
    draws: list[str] = []

    def draw(pool: list[LanguageEntry]) -> LanguageEntry:
        # All four authorized styles share one situation in the upgraded library.
        assert sorted(entry.entry_key for entry in pool) == winners
        key = winners[len(draws)]
        draws.append(key)
        return next(entry for entry in pool if entry.entry_key == key)

    monkeypatch.setattr(language_matching, "choice", draw)
    for _ in range(2):
        store = LanguageStore(path)
        store.open()
        assert {entry.entry_key for entry in store.entries(kind)} == expected
        assert store.package_originals(kind) == originals
        assert store.package_scope(kind, assigned, [], confirm=False) == (GROUP_A,)
        rows = {entry.entry_key: entry for entry in store.entries(kind, include_disabled=True)}
        assert all(not rows[key].is_enabled for key in (disabled, deleted, rejected, unchecked))
        assert rows[deleted].is_removed
        if missing_meaning is not None:
            assert not rows[missing_meaning].is_enabled
        workbench = LearningWorkbench(store, None, ManualClock(NOW), lambda: {})
        if kind == LanguageKind.EXPRESSION:
            page, total = workbench.expression_page((), "", 0, 100, ascending=True, removed=False)
        else:
            page = workbench.language_payloads(kind)
            total = len(page)
        assert total == len(rows) - 1
        assert {row["entry_key"] for row in page if row["is_enabled"]} == expected

        for group in (GROUP_A, GROUP_B):
            draws.clear()
            if kind == LanguageKind.EXPRESSION:
                for winner in winners:
                    selected: list[str] = []
                    reference = store.expression_reference(
                        "测试跑步", "", (), "", conversation_key=group, selected_keys=selected
                    )
                    assert selected == [winner]
                    assert reference.count(rows[winner].text) == 1
                    assert all(
                        row.text not in reference for key, row in rows.items() if key != winner
                    )
                    assert SOURCE_LABEL not in reference and "合成例句" not in reference
                assert draws == winners
            else:
                selected = []
                reference = store.jargon_reference(
                    tuple(entry.text for entry in rows.values()),
                    conversation_key=group,
                    selected_keys=selected,
                )
                assert sorted(selected) == winners
                assert all(
                    (row.text in reference) == (key in expected) for key, row in rows.items()
                )
                assert SOURCE_LABEL not in reference and "合成例句" not in reference
                assert not draws

    assert store.set_removed(kind, [deleted], False)
    assert store.update_entry(kind, disabled, None, True)
    if kind == LanguageKind.EXPRESSION:
        assert store.review_expressions([unchecked], ExpressionReviewStatus.APPROVED, "", NOW)
    else:
        assert store.classify_jargons([unchecked], JargonStatus.CONFIRMED, NOW) == 1
    assert {entry.entry_key for entry in store.entries(kind)} == expected | {
        deleted,
        disabled,
        unchecked,
    }


def test_cross_group_derived_recall_uses_only_source_lifecycle_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "corpus.db"
    clock = ManualClock(NOW)
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    inbox = InboxStore(path, clock)
    store = LanguageStore(path)
    store.open()
    store.learning_evidence_current = learning_evidence_current
    perception = Perception(
        "qq",
        "合成人物",
        "不会被召回读取的原话",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "group", "synthetic-a", "message-1"),
    )
    message = inbox.add(perception)
    assert message is not None
    record = timeline.append(
        "message",
        perception.content,
        ActorType.PERSON,
        perception.sender_id,
        message.perception.visibility,
        {"inbox_message_id": message.id},
    )
    source = ConversationKey.from_perception(perception)
    scope = source.language_scope_key()
    kind = LanguageKind.EXPRESSION
    sample = language_sample(record, perception.source_message_id, scope)
    store.observe([sample], ())
    store.observe_extraction(
        kind,
        scope,
        [sample],
        {record.id: perception.content},
        [LanguageProposal(kind, "云灯集合", "合成提示", (record.id,))],
    )
    store.set_learning_source_filter(lambda _scope: False)

    def forbidden(*_args: object, **_kwargs: object) -> None:
        pytest.fail("全局语料召回不读取源消息正文或附件")

    monkeypatch.setattr(TimelineDatabase, "get", forbidden)
    monkeypatch.setattr(InboxStore, "get_learning_original", forbidden)
    reference = store.expression_reference("合成提示", "", (), "", conversation_key=GROUP_B)
    assert "云灯集合" in reference and "不会被召回读取的原话" not in reference
    assert scope not in reference and "合成人物" not in reference
    inbox.mark_recalled(source, "message-1")
    assert not store.expression_reference("合成提示", "", (), "", conversation_key=GROUP_B)
    timeline.close()
