"""3.105 分平台画像视图；只使用合成人物资料。"""

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest

from aureus.common import ManualClock
from aureus.people import HistoricalKind, HistoricalRecord, PeopleDirectory
from aureus.people.profile_maintenance import ProfileChangedError, ProfileEdit, ProfileSource
from tests.heartbeat.test_people_flow import NOW


@pytest.fixture
def directory(tmp_path: Path) -> Iterator[PeopleDirectory]:
    people = PeopleDirectory(tmp_path / "aureus.db", ManualClock(NOW))
    people.open()
    with closing(people):
        yield people


def _info(subject: str, platform: str) -> HistoricalRecord:
    return HistoricalRecord(
        instance="synthetic",
        kind=HistoricalKind.PROFILE,
        source_key=subject,
        subject_key=subject,
        account=(platform, subject),
    )


def _snapshot(
    subject: str,
    source: str,
    *,
    version: int | None = None,
    age: int = 0,
    expires_in: int = 3600,
) -> HistoricalRecord:
    return HistoricalRecord(
        instance="synthetic",
        kind=HistoricalKind.PROFILE_SNAPSHOT,
        source_key=source,
        subject_key=subject,
        summary=source,
        aliases=[source + " alias"],
        profile_version=version,
        occurred_at=NOW.timestamp() - age,
        expires_at=NOW.timestamp() + expires_in,
    )


def test_group_keeps_persisted_versions_past_expiration_and_does_not_modify_originals(
    directory: PeopleDirectory,
) -> None:
    snapshots = [
        _snapshot("first", "earlier id", version=10, age=10),
        _snapshot("first", "winner", version=10, age=10),
        _snapshot("first", "earlier time", version=10, age=20),
        _snapshot("second", "lower version", version=9),
        _snapshot("second", "expired", version=11, expires_in=-1),
        _snapshot("third", "wechat profile"),
    ]
    directory.publish_history(
        [_info("first", "qq"), _info("second", "qq"), _info("third", "wechat"), *snapshots]
    )
    first = directory.find("qq", "first")
    second = directory.find("qq", "second")
    assert first is not None and second is not None
    assert directory.link_person_account(first.id, "qq", "second")
    assert directory.link_person_account(second.id, "wechat", "third")

    for person in (first, second):
        profiles = directory.profile_recall.platform_profiles(person.id)
        assert {item.platform: item.summary for item in profiles} == {
            "qq": "expired",
            "wechat": "wechat profile",
        }
    for snapshot in snapshots:
        stored = directory.historical_record(snapshot.instance, snapshot.kind, snapshot.source_key)
        assert stored is not None and stored.record == snapshot

    assert directory.unlink_person_account(first.id, "qq", "second")
    assert [item.summary for item in directory.profile_recall.platform_profiles(second.id)] == [
        "expired",
        "wechat profile",
    ]


def test_group_preserves_source_and_local_overrides_including_empty_aliases(
    directory: PeopleDirectory,
) -> None:
    manual = HistoricalRecord(
        instance="synthetic",
        kind=HistoricalKind.PROFILE_OVERRIDE,
        source_key="manual body",
        subject_key="first",
        summary="manual summary",
    )
    directory.publish_history(
        [
            _info("first", "qq"),
            _info("second", "qq"),
            manual,
            _snapshot("first", "old body", version=1),
            _snapshot("second", "new body", version=10),
        ]
    )
    first = directory.find("qq", "first")
    assert first is not None
    assert directory.link_person_account(first.id, "qq", "second")
    [profile] = directory.profile_recall.platform_profiles(first.id)
    assert profile.summary == "manual summary"
    assert profile.aliases == ("new body alias",)

    source = ProfileSource(manual.instance, manual.kind, manual.source_key)
    planned = directory.profiles.preview_profile(
        source, ProfileEdit(summary="local summary", aliases=["清空前别名"]), lambda: True
    )
    assert planned is not None and isinstance(plan := planned["plan_id"], str)
    assert directory.profiles.change_profile(plan, lambda: True, undo=False)
    [profile] = directory.profile_recall.platform_profiles(first.id)
    assert (profile.summary, profile.aliases) == ("local summary", ("清空前别名",))
    [profile] = directory.profile_recall.platform_profiles(
        first.id, use_local_aliases=False, use_local_content=False
    )
    assert (profile.summary, profile.aliases) == ("manual summary", ("new body alias",))


def test_platform_inference_uses_account_then_original_then_unique_owner_and_keeps_unknowns(
    directory: PeopleDirectory, tmp_path: Path
) -> None:
    directory.publish_history(
        [
            _info("first", "qq"),
            _info("second", "wechat"),
            _snapshot("first", "account platform", version=3).model_copy(
                update={
                    "account": ("forum", "first"),
                    "original": {"platform": "ignored"},
                }
            ),
            _snapshot("second", "migration platform").model_copy(
                update={
                    "original": {"platform": "migration"},
                }
            ),
            _snapshot("first", "unknown one"),
            _snapshot("first-alt", "unknown two"),
            _snapshot("second-alt", "unique platform"),
            _info("first-alt", "qq").model_copy(update={"account": ("qq", "first")}),
            _info("second-alt", "wechat").model_copy(update={"account": ("wechat", "second")}),
        ]
    )
    first = directory.find("qq", "first")
    assert first is not None
    with closing(sqlite3.connect(tmp_path / "aureus.db")) as conn, conn:
        conn.execute("INSERT INTO accounts VALUES (?, ?, ?)", ("other", "first", first.id))
    assert directory.link_person_account(first.id, "wechat", "second")
    profiles = directory.profile_recall.platform_profiles(first.id)
    assert {item.summary: item.platform for item in profiles} == {
        "account platform": "forum",
        "migration platform": "migration",
        "unique platform": "wechat",
        "unknown two": None,
    }


@pytest.mark.parametrize("undo", [False, True])
def test_profile_preview_cannot_apply_after_binding_change(
    directory: PeopleDirectory, undo: bool
) -> None:
    snapshot = _snapshot("first", "original").model_copy(update={"evidence": ["a", "b"]})
    directory.publish_history([_info("first", "qq"), snapshot])
    original = directory.find("qq", "first")
    assert original is not None
    source = ProfileSource(snapshot.instance, snapshot.kind, snapshot.source_key)
    edit = ProfileEdit(summary="manual", aliases=["local"], evidence=[1])
    preview = directory.profiles.preview_profile(source, edit, lambda: True)
    assert preview is not None
    plan = preview["plan_id"]
    assert isinstance(plan, str)
    if undo:
        assert directory.profiles.change_profile(plan, lambda: True, undo=False)

    # Revoke permission after the tentative writes and verify that the plan stays intact.
    before = directory.profiles.profile_details(source, lambda: True)
    assert before is not None
    assert before["effective"] == preview["after" if undo else "before"]
    permissions = iter([True, False])
    with pytest.raises(ProfileChangedError, match="权限已变化"):
        directory.profiles.change_profile(plan, lambda: next(permissions), undo=undo)
    assert directory.profiles.profile_details(source, lambda: True) == before

    owner = directory.ensure_user("owner", [("terminal", "local")])
    directory.bind_verified_account(owner, "qq", "first", original.id)
    history = directory.history_for(owner.id)
    rebound = directory.profiles.profile_details(source, lambda: True)
    assert rebound is not None and rebound["effective"] == before["effective"]
    with pytest.raises(ProfileChangedError, match="版本已变化"):
        directory.profiles.change_profile(plan, lambda: True, undo=undo)
    assert directory.profiles.profile_details(source, lambda: True) == rebound
    assert directory.history_for(owner.id) == history
    assert directory.profile_recall.visible_profile_sections(owner.id) == [
        "manual" if undo else "original"
    ]
    assert directory.profile_recall.platform_profiles(original.id) == ()


def test_group_respects_source_binding_disabled_bundle_and_owner_rebinding(
    directory: PeopleDirectory, tmp_path: Path
) -> None:
    directory.publish_history(
        [
            _info("first", "qq"),
            _info("second", "wechat"),
            _snapshot("first", "still authorized"),
            _snapshot("second", "rebound profile"),
            _snapshot("first", "disabled profile", version=10),
            _info("revoked", "qq").model_copy(update={"account": ("qq", "first")}),
            _snapshot("revoked", "revoked source", version=11),
            _snapshot("unmapped", "pending source", version=12),
        ]
    )
    first = directory.find("qq", "first")
    second = directory.find("wechat", "second")
    assert first is not None and second is not None
    assert directory.link_person_account(first.id, "wechat", "second")
    assert {item.summary for item in directory.profile_recall.platform_profiles(first.id)} == {
        "revoked source",
        "rebound profile",
    }
    with closing(sqlite3.connect(tmp_path / "aureus.db")) as conn, conn:
        conn.execute(
            "UPDATE people_history SET bundle_disabled = 1 WHERE source_key = ?",
            ("disabled profile",),
        )
        conn.execute("DELETE FROM historical_person_keys WHERE person_key = ?", ("revoked",))
    user = directory.ensure_user("维护员", [("terminal", "local")])
    directory.bind_verified_account(user, "wechat", "second", second.id)

    assert [item.summary for item in directory.profile_recall.platform_profiles(first.id)] == [
        "still authorized"
    ]
    assert [item.summary for item in directory.profile_recall.platform_profiles(user.id)] == [
        "rebound profile"
    ]
