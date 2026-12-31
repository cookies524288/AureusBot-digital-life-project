"""3.131 人物概览批量查询；只使用合成人物、画像和好感。"""

import json
import time
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import aureus.people.directory as directory_module
from aureus.channels import WebChannel
from aureus.common import BudgetCalendar, ManualClock, PeopleConfig
from aureus.common.sqlite import open_connection, write_transaction
from aureus.heartbeat.inbox_attention import InboxAttention
from aureus.heartbeat.inbox_store import InboxStore
from aureus.people import (
    AffinityBook,
    AffinityEvent,
    AffinityReason,
    HistoricalKind,
    HistoricalRecord,
    PeopleDirectory,
    describe_affinity,
)
from aureus.people.history import latest_profile_summaries
from aureus.people.profile_maintenance import ProfileEdit, ProfileSource
from aureus.web.app_context import WebServiceDeps, WebStoreDeps
from aureus.web.people_api import register_people_routes
from aureus.web.profile_sources import ProfileSources
from tests.web.app_builder import build_web_app
from tests.web.test_server import GOOD, FakeHeartbeat, Rig, login, set_password

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
ORIGIN = {"Origin": "http://testserver"}


@pytest.fixture
def directory(tmp_path: Path) -> Iterator[PeopleDirectory]:
    people = PeopleDirectory(tmp_path / "aureus.db", ManualClock(NOW))
    people.open()
    try:
        yield people
    finally:
        people.close()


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
        profile_version=version,
        occurred_at=NOW.timestamp() - age,
        expires_at=NOW.timestamp() + expires_in,
    )


def test_overview_limits_regular_contacts_before_robots_and_extras(
    directory: PeopleDirectory,
) -> None:
    extra = directory.meet("qq", "extra")
    robot = directory.meet("qq", "robot")
    omitted = directory.meet("qq", "omitted")
    newest = directory.meet("qq", "newest")
    directory.robots.mark_robot(robot.id, by="maintainer", verified=True, reason="合成机器人")

    rows = directory.overview(limit=1, extra_ids=iter([extra.id, robot.id, newest.id, extra.id]))
    assert [row.person for row in rows] == [newest, robot, extra]
    assert rows[1].robot is not None and rows[1].robot.verified
    assert [row.person for row in directory.overview(limit=None)] == [newest, omitted, robot, extra]


def test_overview_profile_summary_batch(directory: PeopleDirectory, tmp_path: Path) -> None:
    directory.publish_history(
        [
            _info("first", "qq"),
            _info("second", "wechat"),
            _snapshot("first", "旧摘要", version=1, age=30),
            _snapshot("first", "过期摘要", version=9, expires_in=-1),
            _snapshot("first", "禁用摘要", version=8),
            _snapshot("second", "新摘要", version=2, age=10),
            _snapshot("unmapped", "待定摘要", version=7),
        ]
    )
    first = directory.find("qq", "first")
    second = directory.find("wechat", "second")
    assert first is not None and second is not None
    assert directory.link_person_account(first.id, "wechat", "second")
    with write_transaction(tmp_path / "aureus.db", operation="test.disable") as conn:
        conn.execute("UPDATE people_history SET bundle_disabled = 1 WHERE source_key = '禁用摘要'")

    with closing(open_connection(tmp_path / "aureus.db", read_only=True)) as conn:
        per_person = latest_profile_summaries(conn, [first.id, second.id], NOW.timestamp())
        assert per_person == {first.id: "过期摘要", second.id: "新摘要"}
        grouped = latest_profile_summaries(
            conn,
            [],
            NOW.timestamp(),
            groups={first.id: (first.id, second.id)},
        )
        assert grouped == {first.id: "过期摘要"}

    with write_transaction(tmp_path / "aureus.db", operation="test.unmap") as conn:
        conn.execute("DELETE FROM historical_person_keys WHERE person_key = 'first'")
    with closing(open_connection(tmp_path / "aureus.db", read_only=True)) as conn:
        assert latest_profile_summaries(conn, [first.id], NOW.timestamp()) == {}
        grouped = latest_profile_summaries(
            conn,
            [],
            NOW.timestamp(),
            groups={first.id: (first.id, second.id)},
        )
        assert grouped == {first.id: "新摘要"}


def test_latest_profile_summaries_keeps_newest_valid_snapshot(
    directory: PeopleDirectory, tmp_path: Path
) -> None:
    directory.publish_history(
        [
            _info("first", "qq"),
            _snapshot("first", "旧摘要", version=3, age=20),
            _snapshot("first", "新摘要", version=4, age=10),
            _snapshot("first", "没有版本", age=1),
        ]
    )
    first = directory.find("qq", "first")
    assert first is not None
    with closing(open_connection(tmp_path / "aureus.db", read_only=True)) as conn:
        assert latest_profile_summaries(conn, [first.id], NOW.timestamp()) == {first.id: "新摘要"}


def test_overview_profile_summary_applies_local_override(
    directory: PeopleDirectory, tmp_path: Path
) -> None:
    directory.publish_history([_info("first", "qq"), _snapshot("first", "source", version=1)])
    first = directory.find("qq", "first")
    assert first is not None
    source = ProfileSource("synthetic", HistoricalKind.PROFILE_SNAPSHOT.value, "source")
    planned = directory.profiles.preview_profile(
        source, ProfileEdit(summary="本机摘要"), lambda: True
    )
    assert planned is not None
    plan_id = planned["plan_id"]
    assert isinstance(plan_id, str)
    assert directory.profiles.change_profile(plan_id, lambda: True, undo=False)
    with closing(open_connection(tmp_path / "aureus.db", read_only=True)) as conn:
        assert latest_profile_summaries(conn, [first.id], NOW.timestamp()) == {first.id: "本机摘要"}
    # 详情页走完整分平台合并，概览与它对同一条记录取同一个本机摘要。
    assert directory.profile_recall.platform_profiles(first.id)[0].summary == "本机摘要"


def test_overview_profile_summary_ignores_mismatched_anchor(
    directory: PeopleDirectory, tmp_path: Path
) -> None:
    directory.publish_history([_info("first", "qq"), _snapshot("first", "source", version=1)])
    first = directory.find("qq", "first")
    assert first is not None
    with write_transaction(tmp_path / "aureus.db", operation="test.local_anchor") as conn:
        conn.execute(
            "INSERT INTO local_profile_content"
            "(instance, person_key, summary, anchor) "
            "VALUES ('synthetic', 'first', '错配摘要', -1)"
        )
    with closing(open_connection(tmp_path / "aureus.db", read_only=True)) as conn:
        assert latest_profile_summaries(conn, [first.id], NOW.timestamp()) == {first.id: "source"}


def test_latest_profile_summaries_uses_one_query_for_many_people(
    tmp_path: Path,
) -> None:
    people, book = _seed_many(tmp_path, 500)
    try:
        with write_transaction(tmp_path / "aureus.db", operation="test.local_500") as conn:
            conn.execute(
                "INSERT INTO local_profile_content"
                "(instance, person_key, summary, anchor) "
                "SELECT 'synthetic', 'subject2', '本机五百人', id "
                "FROM people_history WHERE source_key = 'profile-2'"
            )
        statements: list[str] = []
        with closing(open_connection(tmp_path / "aureus.db", read_only=True)) as conn:
            conn.set_trace_callback(statements.append)
            result = latest_profile_summaries(conn, list(range(2, 502)), NOW.timestamp())
        assert len(result) == 500
        assert result[2] == "本机五百人"
        selected = [
            sql for sql in statements if sql.lstrip().upper().startswith(("SELECT", "WITH"))
        ]
        assert len(selected) == 1
    finally:
        book.close()
        people.close()


class OverviewEnv:
    """真实网页装配的人物概览环境；只连临时合成库。"""

    def __init__(self, tmp_path: Path, *, affinity: bool = True) -> None:
        self.rig = Rig(tmp_path)
        self.database = tmp_path / "aureus.db"
        self.people = PeopleDirectory(self.database, self.rig.clock)
        self.people.open()
        self.book = (
            AffinityBook(
                self.database,
                self.rig.clock,
                PeopleConfig(),
                BudgetCalendar(UTC),
                min_confidence=0.3,
            )
            if affinity
            else None
        )
        if self.book is not None:
            self.book.open()
        self.attention = InboxAttention(
            InboxStore(self.database, self.rig.clock),
            self.rig.timeline,
            self.people,
            [],
            enabled=True,
            read_limit=20,
            clock=self.rig.clock,
            residence_seconds=0,
            mention_pull_enabled=True,
        )
        self.rig.app = build_web_app(
            config=self.rig.config,
            auth=self.rig.auth,
            channel=WebChannel(FakeHeartbeat()),
            stores=WebStoreDeps(
                session_store=self.rig.sessions,
                timeline_db=self.rig.timeline,
                people_directory=self.people,
                people_affinity=self.book,
            ),
            services=WebServiceDeps(
                people_attention=self.attention,
            ),
        )
        set_password(self.rig)

    def close(self) -> None:
        if self.book is not None:
            self.book.close()
        self.people.close()
        self.rig.close()


@pytest.fixture
def overview_env(tmp_path: Path) -> Iterator[OverviewEnv]:
    environment = OverviewEnv(tmp_path)
    try:
        yield environment
    finally:
        environment.close()


def _legacy_overview(environment: OverviewEnv, special: frozenset[int]) -> dict:
    """按改动前的逐人实现重算概览，用来做字段对比。"""
    people, book = environment.people, environment.book
    robots = people.robots.robot_marks()
    groups: dict[str, list[dict]] = {"special": [], "robots": [], "others": []}
    candidates = {person.id: (person, accounts) for person, accounts in people.browse_people()}
    for person_id in (special | robots.keys()) - candidates.keys():
        if (person := people.get(person_id)) is not None:
            candidates[person_id] = (person, people.accounts_of(person_id))
    for person, accounts in candidates.values():
        if person.is_user or person.id in special:
            group = "special"
        elif person.id in robots:
            group = "robots"
        else:
            group = "others"
        value = book.current(person.id) if book is not None else None
        mark = robots.get(person.id)
        profiles = people.profile_recall.platform_profiles(person.id)
        sections = [profile.summary for profile in profiles if profile.summary]
        item = {
            "person_id": person.id,
            "name": person.name,
            "accounts": [list(pair) for pair in accounts],
            "is_user": person.is_user,
            "first_seen": person.first_seen.isoformat(),
            "special": group == "special",
            "is_robot": bool(mark),
            "robot_verified": bool(mark and mark.verified),
            "robot_source": mark.marked_by if mark else None,
            "affinity": value,
            "affinity_text": describe_affinity(value, is_user=person.is_user)
            if value is not None
            else "好感记录未启用",
            "profile_summary": next(iter(sections), ""),
        }
        group_accounts = set(accounts)
        for related_id in people.linked_person_ids(person.id):
            if related_id != person.id:
                group_accounts.update(people.accounts_of(related_id))
        item["account_count"] = len(group_accounts)
        item["platform_count"] = len({platform for platform, _ in group_accounts})
        groups[group].append(item)
    groups["others"].sort(
        key=lambda item: (item["affinity"] or 0, item["first_seen"]), reverse=True
    )
    return {
        "enabled": True,
        "can_change_special": environment.attention is not None,
        **groups,
    }


def test_people_overview_matches_previous_cards(overview_env: OverviewEnv) -> None:
    people, book = overview_env.people, overview_env.book
    assert book is not None
    people.ensure_user("维护员", [("qq", "owner")])
    robot = people.meet("qq", "bot")
    people.robots.mark_robot(robot.id, by="maintainer", verified=True, reason="合成机器人")
    special = people.meet("qq", "special")
    profiled = people.meet("qq", "profiled")
    people.meet("wechat", "linked")
    affinity_only = people.meet("qq", "affinity")
    people.meet("qq", "history")
    people.meet("qq", "nothing")
    now = overview_env.rig.clock.now().timestamp()

    def at_now(subject: str, source: str, *, version: int) -> HistoricalRecord:
        return _snapshot(subject, source, version=version).model_copy(
            update={"occurred_at": now, "expires_at": now + 3600}
        )

    people.publish_history(
        [
            _info("profiled", "qq"),
            _info("linked", "wechat"),
            _info("history", "qq"),
            at_now("profiled", "档案摘要", version=1),
            at_now("linked", "关联摘要", version=2),
            at_now("history", "只有历史", version=1),
        ]
    )
    assert people.link_person_account(profiled.id, "wechat", "linked")
    book.record_judgment(affinity_only.id, [AffinityEvent(AffinityReason.PRAISE, 1.0, 1.0)], None)

    with overview_env.rig.client() as client:
        login(client, GOOD)
        response = client.post(
            f"/api/people/{special.id}/special", json={"special": True}, headers=ORIGIN
        )
        assert response.json()["changed"]
        current = client.get("/api/people/overview").json()
    previous = _legacy_overview(overview_env, overview_env.attention.special_ids())
    assert current == previous


def test_overview_linked_groups_match_recursive_query(
    directory: PeopleDirectory, tmp_path: Path
) -> None:
    user = directory.ensure_user("维护员", [("terminal", "local")])
    first = directory.meet("qq", "first")
    second = directory.meet("qq", "second")
    third = directory.meet("qq", "third")
    robot = directory.meet("qq", "robot")
    directory.robots.mark_robot(robot.id, by="maintainer", verified=True, reason="合成机器人")
    with write_transaction(tmp_path / "aureus.db", operation="test.second_account") as conn:
        conn.execute("INSERT INTO accounts VALUES ('wechat', 'second-extra', ?)", (second.id,))
    assert directory.link_person_account(first.id, "qq", "second")
    assert directory.link_person_account(second.id, "qq", "third")
    assert directory.link_person_account(third.id, "qq", "first")
    assert directory.link_person_account(first.id, "wechat", "second-extra")
    assert directory.link_person_account(robot.id, "qq", "third")
    with write_transaction(tmp_path / "aureus.db", operation="test.user_edges") as conn:
        # 用户参与的边必须被过滤；旧 CTE 只连双方都是联系人的边。
        conn.execute(
            "INSERT INTO person_account_links VALUES (?, 'terminal', 'local', ?, 'maintainer', '')",
            (first.id, NOW.isoformat(timespec="microseconds")),
        )
        conn.execute(
            "INSERT INTO person_account_links VALUES (?, 'qq', 'third', ?, 'maintainer', '')",
            (user.id, NOW.isoformat(timespec="microseconds")),
        )

    overview = {item.person.id: item for item in directory.overview()}
    for person in (user, first, second, third, robot):
        expected: set[tuple[str, str]] = set()
        for member in directory.linked_person_ids(person.id):
            expected.update(directory.accounts_of(member))
        assert set(overview[person.id].linked_accounts) == expected


def test_overview_history_counts_person_and_other_person(
    directory: PeopleDirectory, tmp_path: Path
) -> None:
    subject = directory.meet("qq", "subject")
    other = directory.meet("qq", "other")
    pending = directory.meet("qq", "pending")
    disabled = directory.meet("qq", "disabled")
    with write_transaction(tmp_path / "aureus.db", operation="test.history") as conn:
        rows = [
            ("event", subject.id, other.id, None, 0),
            ("pending", pending.id, None, "等待对应人物", 0),
            ("disabled", disabled.id, None, None, 1),
        ]
        conn.executemany(
            "INSERT INTO people_history"
            "(instance, kind, source_key, record, person_id, other_person_id, "
            "pending_reason, bundle_disabled) "
            "VALUES ('synthetic', 'events', ?, '{}', ?, ?, ?, ?)",
            rows,
        )
    overview = {item.person.id: item for item in directory.overview()}
    assert overview[subject.id].has_history
    assert overview[other.id].has_history
    assert not overview[pending.id].has_history
    assert not overview[disabled.id].has_history


def test_overview_affinity_matches_current(overview_env: OverviewEnv) -> None:
    people, book = overview_env.people, overview_env.book
    assert book is not None
    user = people.ensure_user("维护员", [("terminal", "local")])
    changed = people.meet("qq", "changed")
    quiet = people.meet("qq", "quiet")
    for _ in range(3):
        book.record_judgment(changed.id, [AffinityEvent(AffinityReason.PRAISE, 1.0, 1.0)], None)

    with closing(open_connection(overview_env.database, read_only=True)) as conn:
        values = book.current_many(conn, [user.id, changed.id, quiet.id])
    assert values[user.id] == book.current(user.id)
    assert values[changed.id] == book.current(changed.id)
    assert quiet.id not in values

    overview = {item.person.id: item for item in people.overview(affinity=book)}
    assert overview[user.id].affinity == book.current(user.id)
    assert overview[changed.id].affinity == book.current(changed.id)
    assert overview[changed.id].affinity_recorded
    assert overview[quiet.id].affinity == book.config.stranger_affinity
    assert not overview[quiet.id].affinity_recorded


def test_people_overview_rejects_before_heavy_queries(
    directory: PeopleDirectory, monkeypatch: pytest.MonkeyPatch
) -> None:
    called: list[int] = []

    def fail(*_args: object, **_kwargs: object) -> None:
        called.append(1)
        raise AssertionError("未登录时不应读取概览")

    monkeypatch.setattr(directory, "overview", fail)
    app = FastAPI()

    async def ready() -> str:
        return "token"

    register_people_routes(
        app, ready, lambda _request: True, lambda _token: False, ProfileSources(people=directory)
    )
    with TestClient(app) as client:
        response = client.get("/api/people/overview")
    assert response.status_code == 401
    assert called == []


def test_people_overview_drops_result_when_login_revoked_during_load(
    overview_env: OverviewEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    def revoke_then_load(*_args: object, **_kwargs: object) -> list[object]:
        overview_env.rig.sessions.revoke_all()
        return []

    monkeypatch.setattr(overview_env.people, "overview", revoke_then_load)
    with overview_env.rig.client() as client:
        login(client, GOOD)
        response = client.get("/api/people/overview")
    assert response.status_code == 401


def _seed_many(
    tmp_path: Path, count: int, *, links_per_person: int = 4
) -> tuple[PeopleDirectory, AffinityBook]:
    clock = ManualClock(NOW)
    database = tmp_path / "aureus.db"
    people = PeopleDirectory(database, clock)
    people.open()
    people.ensure_user("维护员", [("terminal", "local")])
    book = AffinityBook(database, clock, PeopleConfig(), BudgetCalendar(UTC), min_confidence=0.3)
    book.open()
    stamp = NOW.isoformat(timespec="microseconds")
    expires = NOW.timestamp() + 3600
    with write_transaction(database, operation="test.seed_overview") as conn:
        conn.executemany(
            "INSERT INTO people(id, kind, name, first_seen) VALUES (?, 'contact', ?, ?)",
            [(2 + index, f"联系人{index}", stamp) for index in range(count)],
        )
        conn.executemany(
            "INSERT INTO accounts(platform, account_id, person_id) VALUES ('qq', ?, ?)",
            [(f"person{2 + index}", 2 + index) for index in range(count)],
        )
        for index in range(count):
            person_id = 2 + index
            subject = f"subject{person_id}"
            conn.execute(
                "INSERT INTO historical_person_keys(instance, person_key, person_id) "
                "VALUES ('synthetic', ?, ?)",
                (subject, person_id),
            )
            record = json.dumps(
                {
                    "instance": "synthetic",
                    "kind": "person_profile_snapshots",
                    "source_key": f"profile-{person_id}",
                    "subject_key": subject,
                    "summary": f"摘要{person_id}",
                    "profile_version": 1,
                    "occurred_at": NOW.timestamp(),
                    "expires_at": expires,
                },
                ensure_ascii=False,
            )
            conn.execute(
                "INSERT INTO people_history(instance, kind, source_key, record, person_id) "
                "VALUES ('synthetic', 'person_profile_snapshots', ?, ?, ?)",
                (f"profile-{person_id}", record, person_id),
            )
        links = [
            (2 + index, "qq", f"person{2 + ((index + offset) % count)}", stamp)
            for index in range(count)
            for offset in range(1, links_per_person + 1)
        ]
        conn.executemany(
            "INSERT INTO person_account_links"
            "(target_person_id, platform, account_id, linked_at, linked_by) "
            "VALUES (?, ?, ?, ?, 'maintainer')",
            links,
        )
        conn.executemany(
            "INSERT INTO affinity_changes"
            "(timestamp, person_id, delta, value, reason) VALUES (?, ?, 1.0, 45.0, 'praise')",
            [(stamp, person_id) for person_id in range(2, count + 2, 3)],
        )
    return people, book


def _measure_overview(people: PeopleDirectory, book: AffinityBook):
    statements: list[str] = []
    opened: list[bool] = []
    original = directory_module.open_connection

    def traced(db_path, *, read_only=False, busy_timeout=None, create=True):
        opened.append(read_only)
        connection = original(
            db_path, read_only=read_only, busy_timeout=busy_timeout, create=create
        )
        connection.set_trace_callback(statements.append)
        return connection

    with patch.object(directory_module, "open_connection", traced):
        result = people.overview(affinity=book)
    selects = [
        statement
        for statement in statements
        if statement.lstrip().upper().startswith(("SELECT", "WITH"))
    ]
    return result, opened, selects


def test_people_overview_uses_constant_queries(tmp_path: Path) -> None:
    measurements = []
    for count in (5, 500):
        people, book = _seed_many(tmp_path / str(count), count)
        try:
            result, opened, selects = _measure_overview(people, book)
            measurements.append((len(result), opened, selects))
        finally:
            book.close()
            people.close()
    (small_rows, small_opened, small_sql), (large_rows, large_opened, large_sql) = measurements
    assert small_rows == 6 and large_rows == 500
    assert small_opened == large_opened == [True]
    assert len(small_sql) == len(large_sql) <= 6
    assert len(large_sql) == 6


def test_people_overview_500_fast(tmp_path: Path) -> None:
    environment = OverviewEnv(tmp_path)
    try:
        environment.people.ensure_user("维护员", [("terminal", "local")])
        _seed_large_into(environment)
        with environment.rig.client() as client:
            login(client, GOOD)
            response = client.get("/api/people/overview")
            assert response.status_code == 200
            durations = []
            for _ in range(20):
                started = time.perf_counter()
                response = client.get("/api/people/overview")
                durations.append(time.perf_counter() - started)
                assert response.status_code == 200
            data = response.json()
        total = sum(len(data[group]) for group in ("special", "robots", "others"))
        assert total == 501
        durations.sort()
        p95 = durations[int(len(durations) * 0.95) - 1]
        assert p95 <= 1.0, f"p50={durations[9]:.3f}s p95={p95:.3f}s max={durations[-1]:.3f}s"
    finally:
        environment.close()


def _seed_large_into(environment: OverviewEnv) -> int:
    """把 500 人、500 账号、2000 条关联边和每人一条画像写进已装配的库。"""
    database = environment.database
    stamp = environment.rig.clock.now().isoformat(timespec="microseconds")
    expires = environment.rig.clock.now().timestamp() + 3600
    count = 500
    with write_transaction(database, operation="test.seed_fast_overview") as conn:
        conn.executemany(
            "INSERT INTO people(id, kind, name, first_seen) VALUES (?, 'contact', ?, ?)",
            [(2 + index, f"联系人{index}", stamp) for index in range(count)],
        )
        conn.executemany(
            "INSERT INTO accounts(platform, account_id, person_id) VALUES ('qq', ?, ?)",
            [(f"person{2 + index}", 2 + index) for index in range(count)],
        )
        for index in range(count):
            person_id = 2 + index
            subject = f"subject{person_id}"
            conn.execute(
                "INSERT INTO historical_person_keys(instance, person_key, person_id) "
                "VALUES ('synthetic', ?, ?)",
                (subject, person_id),
            )
            record = json.dumps(
                {
                    "instance": "synthetic",
                    "kind": "person_profile_snapshots",
                    "source_key": f"profile-{person_id}",
                    "subject_key": subject,
                    "summary": f"摘要{person_id}",
                    "profile_version": 1,
                    "occurred_at": environment.rig.clock.now().timestamp(),
                    "expires_at": expires,
                },
                ensure_ascii=False,
            )
            conn.execute(
                "INSERT INTO people_history(instance, kind, source_key, record, person_id) "
                "VALUES ('synthetic', 'person_profile_snapshots', ?, ?, ?)",
                (f"profile-{person_id}", record, person_id),
            )
        links = [
            (2 + index, "qq", f"person{2 + ((index + offset) % count)}", stamp)
            for index in range(count)
            for offset in range(1, 5)
        ]
        conn.executemany(
            "INSERT INTO person_account_links"
            "(target_person_id, platform, account_id, linked_at, linked_by) "
            "VALUES (?, ?, ?, ?, 'maintainer')",
            links,
        )
    return count
