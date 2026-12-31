"""人物档案的测试（路线图 1.8，05 号文档）：按账号认人，新账号就是新的人，用户只有一个。"""

import sqlite3
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from threading import Event

import pytest

from aureus.common import ManualClock
from aureus.common.sqlite import open_connection
from aureus.people import (
    HistoricalKind,
    HistoricalRecord,
    PeopleDirectory,
    PeopleError,
    PersonKind,
    profile_recall,
)

NOW = datetime(2026, 11, 18, 12, 0, tzinfo=UTC)
USER_ACCOUNTS = [("terminal", "local"), ("qq", "10000")]


@pytest.fixture
def directory(tmp_path: Path) -> Iterator[PeopleDirectory]:
    opened = PeopleDirectory(tmp_path / "aureus.db", ManualClock(NOW))
    opened.open()
    yield opened
    opened.close()


def test_the_user_is_registered_with_every_account(directory: PeopleDirectory) -> None:
    user = directory.ensure_user("阿明", USER_ACCOUNTS)

    assert user.kind is PersonKind.USER
    assert user.is_user
    assert user.name == "阿明"
    assert user.first_seen == NOW
    assert directory.accounts_of(user.id) == [("qq", "10000"), ("terminal", "local")]
    found = directory.find("qq", "10000")
    assert found is not None and found.id == user.id


def test_registering_the_user_again_does_not_duplicate(directory: PeopleDirectory) -> None:
    first = directory.ensure_user("阿明", USER_ACCOUNTS)
    second = directory.ensure_user("阿明", USER_ACCOUNTS)

    assert second.id == first.id
    assert directory.accounts_of(first.id) == [("qq", "10000"), ("terminal", "local")]


def test_a_changed_name_and_a_new_account_are_picked_up(directory: PeopleDirectory) -> None:
    first = directory.ensure_user("阿明", [("terminal", "local")])
    second = directory.ensure_user("小明", USER_ACCOUNTS)

    assert second.id == first.id
    assert second.name == "小明"
    assert len(directory.accounts_of(first.id)) == 2


def test_an_unknown_account_is_not_found(directory: PeopleDirectory) -> None:
    directory.ensure_user("阿明", USER_ACCOUNTS)

    assert directory.find("qq", "20000") is None


def test_concurrent_lookups_keep_their_own_platform(directory: PeopleDirectory) -> None:
    owner = directory.ensure_user("Owner", [("web", "same")])
    contact = directory.meet("qq", "same")
    binding, resume = Event(), Event()

    class DelayedAccount(str):
        def __conform__(self, protocol: object) -> str:
            # Pause between binding the platform and account on the first cursor.
            assert protocol is sqlite3.PrepareProtocol
            binding.set()
            assert resume.wait(timeout=5)
            return str(self)

    with ThreadPoolExecutor(max_workers=1) as pool:
        reading = pool.submit(directory.find, "qq", DelayedAccount("same"))
        try:
            assert binding.wait(timeout=5)
            assert directory.find("web", "same") == owner
        finally:
            resume.set()
        assert reading.result() == contact


def test_find_uses_the_callers_transaction_and_propagates_errors(
    directory: PeopleDirectory, tmp_path: Path
) -> None:
    with closing(open_connection(tmp_path / "aureus.db")) as conn:
        conn.execute("BEGIN")
        person_id = directory.meet_robot_account(conn, "qq", "pending")
        person = directory.find("qq", "pending", connection=conn)
        assert person is not None and person.id == person_id
        assert directory.find("qq", "pending") is None
        conn.rollback()
    with pytest.raises(sqlite3.ProgrammingError):
        directory.find("qq", "pending", connection=conn)


def test_robot_mark_reads_share_uncommitted_account_and_rollback(
    directory: PeopleDirectory, tmp_path: Path
) -> None:
    with closing(open_connection(tmp_path / "aureus.db")) as conn:
        conn.execute("BEGIN")
        person_id = directory.meet_robot_account(conn, "qq", "pending")
        assert directory.robots.change_robot(
            conn, person_id, robot=True, by="maintainer", verified=True, reason="synthetic"
        )
        assert directory.robots.is_robot(person_id, connection=conn)
        assert directory.robots.is_robot_account("qq", "pending", conn)
        assert directory.robots.robot_is_verified(conn, person_id)
        assert not directory.robots.is_robot_account("qq", "pending")
        conn.rollback()
    assert directory.find("qq", "pending") is None
    assert not directory.robots.is_robot(person_id)


def test_robot_marks_follow_verified_people_not_display_names(directory: PeopleDirectory) -> None:
    user = directory.ensure_user("同名", USER_ACCOUNTS)
    contact = directory.meet("qq", "bot", "同名")
    human = directory.meet("qq", "human", "同名")
    assert not directory.robots.mark_robot(user.id, by="maintainer", verified=True, reason="维护员")
    assert not directory.robots.mark_robot(contact.id, by="planner", verified=True, reason="越权")
    assert directory.robots.mark_robot(
        contact.id, by="planner", verified=False, reason="自称机器人"
    )
    assert directory.robots.is_robot_account("qq", "bot")
    assert not directory.robots.is_robot(human.id)
    assert not directory.robots.is_robot_account("other", "bot")
    assert directory.robots.unmark_robot(contact.id, by="planner")
    assert directory.robots.mark_robot(contact.id, by="maintainer", verified=True, reason="验证")
    directory.close()
    directory.open()
    mark = directory.robots.robot_marks()[contact.id]
    assert mark.verified and mark.marked_by == "maintainer" and mark.marked_at == NOW
    assert not directory.robots.unmark_robot(contact.id, by="planner")
    assert not directory.robots.mark_robot(contact.id, by="planner", verified=False, reason="覆盖")
    assert directory.robots.unmark_robot(contact.id, by="maintainer")
    assert directory.browse_people(limit=1) == [(user, directory.accounts_of(user.id))]
    assert not directory.has_profile_or_history(contact.id)


def test_meeting_a_new_account_creates_a_contact(directory: PeopleDirectory) -> None:
    directory.ensure_user("阿明", USER_ACCOUNTS)
    stranger = directory.meet("qq", "20000")

    assert stranger.kind is PersonKind.CONTACT
    assert not stranger.is_user
    assert stranger.name == "QQ 20000"
    assert directory.accounts_of(stranger.id) == [("qq", "20000")]


def test_a_new_contact_uses_the_incoming_display_name(directory: PeopleDirectory) -> None:
    stranger = directory.meet("qq", "20000", "小甲")

    assert stranger.name == "小甲"


def test_a_new_contact_without_a_display_name_uses_platform_and_account(
    directory: PeopleDirectory,
) -> None:
    stranger = directory.meet("qq", "20000", "  ")

    assert stranger.name == "QQ 20000"


def test_an_unknown_platform_uses_only_the_account(directory: PeopleDirectory) -> None:
    stranger = directory.meet("", "20000")

    assert stranger.name == "20000"


def test_a_later_display_name_replaces_the_temporary_name(
    directory: PeopleDirectory,
) -> None:
    first = directory.meet("qq", "20000")
    second = directory.meet("qq", "20000", "小甲")

    assert second.id == first.id
    assert second.name == "小甲"


def test_a_later_display_name_fills_an_empty_archive(tmp_path: Path) -> None:
    path = tmp_path / "aureus.db"
    directory = PeopleDirectory(path, ManualClock(NOW))
    directory.open()
    try:
        stranger = directory.meet("qq", "20000")
        with sqlite3.connect(path) as conn:
            conn.execute("UPDATE people SET name = '' WHERE id = ?", (stranger.id,))

        renamed = directory.meet("qq", "20000", "小甲")

        assert renamed.name == "小甲"
    finally:
        directory.close()


def test_a_later_display_name_does_not_overwrite_a_real_name(
    directory: PeopleDirectory,
) -> None:
    directory.meet("qq", "20000", "小甲")

    renamed = directory.meet("qq", "20000", "小乙")

    assert renamed.name == "小甲"


def test_meeting_the_same_account_returns_the_same_person(directory: PeopleDirectory) -> None:
    first = directory.meet("qq", "20000")
    second = directory.meet("qq", "20000")

    assert second.id == first.id


def test_the_same_id_on_another_platform_is_another_person(directory: PeopleDirectory) -> None:
    on_qq = directory.meet("qq", "20000")
    on_wechat = directory.meet("wechat", "20000")

    assert on_wechat.id != on_qq.id


def test_meeting_the_users_account_gives_the_user(directory: PeopleDirectory) -> None:
    user = directory.ensure_user("阿明", USER_ACCOUNTS)
    met = directory.meet("qq", "10000")

    assert met.id == user.id
    assert met.is_user


def test_an_account_owned_by_a_contact_cannot_become_the_users(
    directory: PeopleDirectory,
) -> None:
    directory.meet("qq", "10000")

    with pytest.raises(PeopleError, match="已经登记在别人名下"):
        directory.ensure_user("阿明", USER_ACCOUNTS)


def test_a_failed_registration_leaves_nothing_behind(directory: PeopleDirectory) -> None:
    directory.meet("qq", "10000")

    with pytest.raises(PeopleError):
        directory.ensure_user("阿明", USER_ACCOUNTS)

    assert directory.find("terminal", "local") is None


def test_the_profiles_survive_reopening(tmp_path: Path) -> None:
    path = tmp_path / "aureus.db"
    first = PeopleDirectory(path, ManualClock(NOW))
    first.open()
    stranger = first.meet("qq", "20000")
    first.close()

    second = PeopleDirectory(path, ManualClock(NOW))
    second.open()
    try:
        found = second.find("qq", "20000")
        assert found is not None and found.id == stranger.id
    finally:
        second.close()


def test_using_it_before_opening_is_an_error(tmp_path: Path) -> None:
    closed = PeopleDirectory(tmp_path / "aureus.db", ManualClock(NOW))

    with pytest.raises(RuntimeError, match="还没有打开"):
        closed.find("qq", "1")


def test_person_links_are_bidirectional_transitive_and_reversible(
    directory: PeopleDirectory,
) -> None:
    first = directory.meet("qq", "101", "同名")
    second = directory.meet("wechat", "102")
    third = directory.meet("forum", "103")
    unrelated = directory.meet("qq", "104", "同名")

    assert directory.linked_person_ids(first.id) == (first.id,)
    assert directory.link_person_account(first.id, "wechat", "102")
    assert directory.link_person_account(third.id, "wechat", "102")
    assert directory.link_person_account(second.id, "qq", "101")
    assert not directory.link_person_account(first.id, "wechat", "102")
    assert not directory.link_person_account(first.id, "qq", "101")

    directory.close()
    directory.open()
    for contact in (first, second, third):
        assert directory.linked_person_ids(contact.id) == (first.id, second.id, third.id)
    assert directory.window_memory_person_keys((first.id,)) == (f"aureus:{first.id}",)
    assert directory.linked_person_ids(unrelated.id) == (unrelated.id,)

    assert directory.unlink_person_account(third.id, "wechat", "102")
    assert not directory.unlink_person_account(third.id, "wechat", "102")
    assert directory.linked_person_ids(third.id) == (third.id,)
    assert directory.linked_person_ids(first.id) == (first.id, second.id)
    assert directory.find("wechat", "102") == second
    assert directory.find("forum", "103") == third
    assert directory.memory_person_keys(first.id) == (f"aureus:{first.id}", f"aureus:{second.id}")


def test_memory_person_keys_include_the_whole_linked_group(directory: PeopleDirectory) -> None:
    first = directory.meet("qq", "301")
    second = directory.meet("wechat", "302")
    assert directory.link_person_account(first.id, "wechat", "302")
    with closing(open_connection(directory._db_path)) as conn, conn:
        conn.executemany(
            "INSERT INTO historical_person_keys(instance, person_key, person_id) VALUES (?, ?, ?)",
            (("import-a", "alice", first.id), ("import-b", "bob", second.id)),
        )

    assert directory.memory_person_keys(first.id) == (
        f"aureus:{first.id}",
        f"aureus:{second.id}",
        "maibot:import-a:alice",
        "maibot:import-b:bob",
    )


def test_person_link_creates_contact_and_audits_only_changes(tmp_path: Path) -> None:
    path = tmp_path / "aureus.db"
    directory = PeopleDirectory(path, ManualClock(NOW))
    directory.open()
    with closing(directory):
        contact = directory.meet("qq", "101")
        assert directory.link_person_account(contact.id, " wechat ", " 102 ")
        owner = directory.find("wechat", "102")
        assert owner is not None and owner.kind is PersonKind.CONTACT
        assert owner.name == "WECHAT 102"
        assert directory.accounts_of(contact.id) == [("qq", "101")]
        assert directory.accounts_of(owner.id) == [("wechat", "102")]
        assert not directory.link_person_account(contact.id, "wechat", "102")
        with closing(sqlite3.connect(path)) as conn:
            assert conn.execute(
                "SELECT target_person_id, platform, account_id, linked_at, linked_by "
                "FROM person_account_links"
            ).fetchall() == [
                (contact.id, "wechat", "102", NOW.isoformat(timespec="microseconds"), "maintainer")
            ]
        assert directory.unlink_person_account(contact.id, "wechat", "102")
        assert not directory.unlink_person_account(contact.id, "wechat", "102")
        assert directory.find("wechat", "102") == owner

    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("SELECT count(*) FROM person_account_links").fetchone() == (0,)
        assert conn.execute(
            "SELECT happened, summary FROM people_account_merges ORDER BY id"
        ).fetchall() == [
            (NOW.timestamp(), f"维护员建立人物关联：#{contact.id} 与 #{owner.id}"),
            (NOW.timestamp(), f"维护员拆分人物关联：#{contact.id} 与 #{owner.id}"),
        ]


def test_person_link_rejects_user_and_invalid_target_without_creating_account(
    directory: PeopleDirectory,
) -> None:
    user = directory.ensure_user("维护员", USER_ACCOUNTS)
    contact = directory.meet("qq", "101")
    for operation in (directory.link_person_account, directory.unlink_person_account):
        with pytest.raises(PeopleError, match="维护员账号只能通过验证码绑定"):
            operation(user.id, "wechat", "102")
        with pytest.raises(PeopleError, match="维护员账号只能通过验证码绑定"):
            operation(contact.id, "qq", "10000")
        with pytest.raises(PeopleError, match="未找到目标人物"):
            operation(contact.id + 1, "wechat", "102")
        with pytest.raises(PeopleError, match="账号不能为空"):
            operation(contact.id, "wechat", " ")
        with pytest.raises(PeopleError, match="平台不能为空"):
            operation(contact.id, " ", "102")

    assert directory.find("wechat", "102") is None
    assert directory.linked_person_ids(user.id) == (user.id,)
    assert directory.linked_person_ids(contact.id) == (contact.id,)


def test_person_link_does_not_connect_an_account_rebound_to_user(tmp_path: Path) -> None:
    path = tmp_path / "aureus.db"
    directory = PeopleDirectory(path, ManualClock(NOW))
    directory.open()
    with closing(directory):
        user = directory.ensure_user("维护员", USER_ACCOUNTS)
        contact = directory.meet("qq", "101")
        original = directory.meet("wechat", "102")
        assert directory.link_person_account(contact.id, "wechat", "102")
        assert directory.linked_person_ids(contact.id) == (contact.id, original.id)
        with closing(sqlite3.connect(path)) as conn, conn:
            conn.execute(
                "INSERT INTO historical_person_keys (instance, person_key, person_id) "
                "VALUES (?, ?, ?)",
                ("fixture", "imported", original.id),
            )

        directory.bind_verified_account(user, "wechat", "102", original.id)

        assert directory.find("wechat", "102") == user
        assert directory.linked_person_ids(contact.id) == (contact.id,)
        assert directory.linked_person_ids(user.id) == (user.id,)


def test_ensure_user_rejects_linked_contact_account_without_changing_ownership(
    directory: PeopleDirectory,
) -> None:
    contact = directory.meet("qq", "10000")
    related = directory.meet("wechat", "102")
    assert directory.link_person_account(related.id, "qq", "10000")
    with pytest.raises(PeopleError, match="已经登记在别人名下"):
        directory.ensure_user("维护员", USER_ACCOUNTS)

    owner = directory.find("qq", "10000")
    assert owner == contact
    assert directory.linked_person_ids(contact.id) == (contact.id, related.id)
    assert directory.find("terminal", "local") is None


def test_unlink_rejects_account_rebound_to_user_without_deleting_link(tmp_path: Path) -> None:
    path = tmp_path / "aureus.db"
    directory = PeopleDirectory(path, ManualClock(NOW))
    directory.open()
    with closing(directory):
        user = directory.ensure_user("维护员", USER_ACCOUNTS)
        contact = directory.meet("qq", "101")
        original = directory.meet("wechat", "102")
        assert directory.link_person_account(contact.id, "wechat", "102")
        with closing(sqlite3.connect(path)) as conn, conn:
            conn.execute(
                "INSERT INTO historical_person_keys (instance, person_key, person_id) "
                "VALUES (?, ?, ?)",
                ("fixture", "imported", original.id),
            )
        directory.bind_verified_account(user, "wechat", "102", original.id)

        with pytest.raises(PeopleError, match="维护员账号只能通过验证码绑定"):
            directory.unlink_person_account(contact.id, "wechat", "102")
        assert directory.linked_person_ids(contact.id) == (contact.id,)
        with closing(sqlite3.connect(path)) as conn:
            assert conn.execute(
                "SELECT count(*) FROM person_account_links "
                "WHERE target_person_id = ? AND platform = ? AND account_id = ?",
                (contact.id, "wechat", "102"),
            ).fetchone() == (1,)


def test_one_of_multiple_incoming_links_can_be_unlinked_independently(
    directory: PeopleDirectory,
) -> None:
    first_target = directory.meet("qq", "101")
    second_target = directory.meet("forum", "103")
    owner = directory.meet("wechat", "102")
    assert directory.link_person_account(first_target.id, "wechat", "102")
    assert directory.link_person_account(second_target.id, "wechat", "102")
    assert directory.linked_person_ids(owner.id) == (first_target.id, second_target.id, owner.id)

    assert directory.unlink_person_account(first_target.id, "wechat", "102")
    assert directory.linked_person_ids(first_target.id) == (first_target.id,)
    assert directory.linked_person_ids(owner.id) == (second_target.id, owner.id)
    assert directory.find("wechat", "102") == owner


def test_person_link_and_split_roll_back_if_audit_cannot_be_written(tmp_path: Path) -> None:
    path = tmp_path / "aureus.db"
    directory = PeopleDirectory(path, ManualClock(NOW))
    directory.open()
    with closing(directory):
        contact = directory.meet("qq", "101")
        assert directory.link_person_account(contact.id, "wechat", "102")
        owner = directory.find("wechat", "102")
        assert owner is not None
        with closing(sqlite3.connect(path)) as conn, conn:
            conn.execute("""
                CREATE TRIGGER reject_link_audit BEFORE INSERT ON people_account_merges
                BEGIN SELECT RAISE(ABORT, 'synthetic audit failure'); END
                """)

        with pytest.raises(sqlite3.IntegrityError, match="synthetic audit failure"):
            directory.link_person_account(contact.id, "forum", "103")
        assert directory.find("forum", "103") is None
        with pytest.raises(sqlite3.IntegrityError, match="synthetic audit failure"):
            directory.unlink_person_account(contact.id, "wechat", "102")
        assert directory.linked_person_ids(contact.id) == (contact.id, owner.id)


def _profile_contacts(directory: PeopleDirectory) -> list[int]:
    records = []
    for number in range(3):
        records.extend(
            [
                HistoricalRecord(
                    instance="synthetic",
                    kind=HistoricalKind.PROFILE,
                    source_key=f"person-{number}",
                    subject_key=str(number),
                    account=("qq", str(number)),
                    name=f"人物{number}",
                ),
                HistoricalRecord(
                    instance="synthetic",
                    kind=HistoricalKind.PROFILE_SNAPSHOT,
                    source_key=f"[{number}]",
                    subject_key=str(number),
                    profile_version=1,
                    summary=f"画像{number}",
                    occurred_at=NOW.timestamp(),
                ),
            ]
        )
    directory.publish_history(records)
    return sorted(person.id for person, _ in directory.browse_people())


def test_recall_profile_summaries_uses_one_connection(
    directory: PeopleDirectory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    person_ids = _profile_contacts(directory)
    expected = [(pid, f"人物{i}", f"画像{i}") for i, pid in enumerate(person_ids)]
    opened = []
    original = profile_recall.open_connection

    def counted(path: Path, *, read_only: bool = False) -> sqlite3.Connection:
        connection = original(path, read_only=read_only)
        opened.append(connection)
        return connection

    monkeypatch.setattr(profile_recall, "open_connection", counted)
    assert directory.profile_recall.recall_profile_summaries() == expected
    assert len(opened) == 1
    assert directory.profile_recall.recall_profile_summaries() == expected
    assert len(opened) == 2


def test_recall_profile_summaries_filters_person_ids(
    directory: PeopleDirectory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    person_ids = _profile_contacts(directory)
    expected = [
        (pid, name, summary)
        for pid, name, summary in directory.profile_recall.recall_profile_summaries()
        if pid == person_ids[1]
    ]
    assert directory.profile_recall.recall_profile_summaries((person_ids[1],)) == expected
    assert directory.profile_recall.visible_profile_sections(person_ids[1]) == [expected[0][2]]

    def unexpected(path: Path, *, read_only: bool = False) -> sqlite3.Connection:
        pytest.fail("空人物序列不应打开数据库")

    monkeypatch.setattr(profile_recall, "open_connection", unexpected)
    assert directory.profile_recall.recall_profile_summaries(()) == []
