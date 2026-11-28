"""D170 的旧库迁移：全局复用不改变原件、审核或移除状态。"""

import json
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from sqlite3 import connect

import pytest

from aureus.memory.language import LanguageContent, LanguageKind, LanguagePackageRow, LanguageStore
from aureus.memory.language_matching import ExpressionReviewStatus, JargonStatus

GROUP_A = '["qq","bot","group","synthetic-a",""]'
GROUP_B = '["qq","bot","group","synthetic-b",""]'
SOURCE_LABEL = "合成来源标签"
NOW = datetime(2026, 11, 28, tzinfo=UTC)


@pytest.mark.parametrize("kind", list(LanguageKind))
def test_upgrade_only_migrates_legacy_packages_with_positive_reuse_evidence(
    tmp_path: Path, kind: LanguageKind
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
    for key in (cleared, assigned):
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
        database.execute("DROP TABLE language_package_corpus")

    expected = {pending, assigned, cleared, manually_approved}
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

        for group in (GROUP_A, GROUP_B):
            if kind == LanguageKind.EXPRESSION:
                reference = store.expression_reference(
                    "测试跑步", "", (), "", conversation_key=group
                )
            else:
                reference = store.jargon_reference(
                    tuple(entry.text for entry in rows.values()), conversation_key=group
                )
            assert "月兔-待分组" in reference or "月兔-已分组" in reference
            assert all(
                rows[key].text not in reference for key in (disabled, deleted, rejected, unchecked)
            )
            assert SOURCE_LABEL not in reference and "合成例句" not in reference
