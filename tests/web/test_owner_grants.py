"""R42 and J01. Exercise real settings, ownership, QQ intake and cold registration."""

import asyncio
import sqlite3
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
from threading import Event

import pytest
from fastapi.testclient import TestClient

from aureus.channels.qq import QQChannel
from aureus.common import AureusPaths, ConfigError, ManualClock, QQConfig
from aureus.common.sqlite import write_transaction
from aureus.core import migrations
from aureus.core.runtime import Core, open_core
from aureus.heartbeat import Perception, TrustLevel
from aureus.heartbeat.inbox_attention import InboxAttention
from aureus.heartbeat.inbox_contact import InitiativeContacts
from aureus.heartbeat.inbox_store import InboxStore
from aureus.identity import IdentityHistory
from aureus.people import LINK_COMMAND, AccountLink, PeopleDirectory, PeopleError
from tests.channels.test_qq_runtime import ACCOUNT, GROUP, REPLAY_START, event
from tests.web.test_web_acceptance_flow import GOOD, IDENTITY, Rig

SETTINGS = "/api/settings"
WEB = ("web", "local")
INTERNAL = {WEB, ("terminal", "local")}
A = {"platform": "qq", "id": "2100"}
B = {"platform": "qq", "id": "2200"}
C = {"platform": "qq", "id": "2300"}


def edit(*accounts: dict[str, str]) -> dict[str, object]:
    return {"password": GOOD, "user": {"name": "测试用户", "accounts": list(accounts)}}


@pytest.fixture
def paths(tmp_path: Path) -> AureusPaths:
    paths = AureusPaths(tmp_path / "home")
    paths.ensure_directories()
    paths.identity_file.write_text(IDENTITY, encoding="utf-8")
    return paths


@contextmanager
def opened(paths: AureusPaths, clock: ManualClock) -> Iterator[Rig]:
    with open_core(paths, fake_organs=True, clock=clock, to_console=False) as core:
        rig = Rig(core, clock)
        try:
            rig.log_in()
            yield rig
        finally:
            rig.sessions.close()
            rig.client.close()


def snapshot(core: Core) -> tuple[object, ...]:
    return (
        core.paths.identity_file.read_bytes(),
        core.identity_history.versions(None, limit=100),
        core.people.user_accounts(),
        core.people.owner_grants(),
        core.heartbeat.identity,
        core.people.find(*WEB),
    )


class Intake:
    def __init__(self) -> None:
        self.received: list[Perception] = []

    def submit(self, perception: Perception) -> bool:
        self.received.append(perception)
        return True


def qq_message(people: PeopleDirectory, clock: ManualClock, *, group: bool = False) -> Perception:
    intake = Intake()

    def owner(account: str) -> bool:
        person = people.find("qq", account)
        return person is not None and person.is_user

    channel = QQChannel(QQConfig(account_id=str(ACCOUNT)), None, intake, owner, clock=clock)
    asyncio.run(channel._receive(event(11, 2200, "synthetic", group=GROUP if group else None)))
    return intake.received[0]


def verify(link: AccountLink, account_id: str) -> None:
    code = link.issue("fixture", account_id)
    assert link.receive(account_id, f"{LINK_COMMAND} {code}", is_direct=True)
    assert asyncio.run(link.confirm("fixture")) == account_id


def assert_routes(core: Core, clock: ManualClock, verified: bool) -> None:
    people = core.people
    assert set(people.user_accounts()) == INTERNAL | {("qq", "2100")} | (
        {("qq", "2200")} if verified else set()
    )
    assert (qq_message(people, clock).trust == TrustLevel.VERIFIED_USER) is verified
    assert qq_message(people, clock, group=True).trust != TrustLevel.VERIFIED_USER
    inbox = InboxStore(core.paths.database_file, clock)
    attention = InboxAttention(
        inbox,
        core.timeline,
        people,
        [("qq", "2200")],
        enabled=True,
        read_limit=2,
        clock=clock,
        residence_seconds=1,
        mention_pull_enabled=True,
    )
    assert attention.preempts(qq_message(people, clock)) is verified
    contacts = InitiativeContacts(people, inbox, lambda _: True)
    selected = contacts.inbox_contact(clock.now(), latest=True)
    assert (selected is not None) is verified
    assert inbox.private_routes("qq", "2200")


@pytest.mark.parametrize("verified", [False, True])
def test_j01_profile_removal_lock_second_tab_conflict_and_reopen(
    paths: AureusPaths, verified: bool
) -> None:
    clock = ManualClock(REPLAY_START)
    with opened(paths, clock) as rig, TestClient(rig.client.app) as second:
        assert second.post("/api/login", json={"password": GOOD}).is_success
        assert rig.client.put(SETTINGS, json=edit(A, B)).is_success
        people = rig.core.people
        if verified:
            verify(AccountLink(people, clock, WEB, "qq", str(ACCOUNT)), "2200")
        original = qq_message(people, clock)
        assert original.trust == TrustLevel.VERIFIED_USER
        assert InboxStore(paths.database_file, clock).add(original)
        stale = second.get(SETTINGS).json()
        assert stale["layers"]["facts"]["user"]["accounts"] == [A, B]
        assert rig.client.put(SETTINGS, json=edit(A)).is_success
        locks = {**stale["locks"], "mutable": True}
        assert second.put(SETTINGS, json={"locks": locks}).is_success
        assert_routes(rig.core, clock, verified)
        contact = people.meet("qq", "2300")
        before = snapshot(rig.core)
        assert second.put(SETTINGS, json=edit(C)).status_code == 409
        assert (
            second.put(SETTINGS, json={**edit(A, B), "expected_accounts": [A, B]}).status_code
            == 422
        )
        assert snapshot(rig.core) == before
        assert people.find("qq", "2300") == contact
        view = rig.client.get(SETTINGS).json()
        assert view == second.get(SETTINGS).json()
        assert view["locks"] == locks
        assert view["layers"]["facts"]["user"]["accounts"] == [A]
        assert ({**B, "source": "verified"} in view["owner_grants"]) is verified
        assert {**B, "source": "profile"} not in view["owner_grants"]
    with opened(paths, clock) as reopened:
        assert snapshot(reopened.core) == before
        assert_routes(reopened.core, clock, verified)
        if verified:
            revoke = {**edit(A), "revoke_accounts": [B]}
            assert (
                reopened.client.put(SETTINGS, json={**revoke, "password": "bad"}).status_code == 403
            )
            assert reopened.client.put(SETTINGS, json=revoke).is_success
            assert_routes(reopened.core, clock, False)
        internal = {"platform": "web", "id": "local"}
        assert (
            reopened.client.put(
                SETTINGS, json={**edit(A), "revoke_accounts": [internal]}
            ).status_code
            == 409
        )
        assert set(reopened.core.people.user_accounts()) == INTERNAL | {("qq", "2100")}


def test_competing_contact_claim_precedes_identity_commit(
    paths: AureusPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ManualClock(REPLAY_START)
    with opened(paths, clock) as rig:
        before = snapshot(rig.core)
        entered, resume = Event(), Event()
        transaction = IdentityHistory.edit_transaction

        @contextmanager
        def pause(history: IdentityHistory) -> Iterator[sqlite3.Connection]:
            entered.set()
            assert resume.wait(5)
            with transaction(history) as conn:
                yield conn

        with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=1) as worker:
            patch.setattr(IdentityHistory, "edit_transaction", pause)
            request = worker.submit(rig.client.put, SETTINGS, json=edit(A, C))
            try:
                assert entered.wait(5)
                contact = rig.core.people.meet("qq", "2300")
            finally:
                resume.set()
            assert request.result().status_code == 409
        assert snapshot(rig.core) == before
        assert rig.core.people.find("qq", "2300") == contact
        assert rig.client.put(SETTINGS, json=edit(A)).is_success
        after = snapshot(rig.core)
        assert len(rig.core.identity_history.versions(None, limit=100)) == 6
    with opened(paths, clock) as reopened:
        assert snapshot(reopened.core) == after
        assert reopened.core.people.find("qq", "2300") == contact


@pytest.mark.parametrize("failure", ["file", "commit"])
def test_failed_publication_rolls_back_directory_versions_and_file(
    paths: AureusPaths, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    clock = ManualClock(REPLAY_START)
    with opened(paths, clock) as rig:
        before = snapshot(rig.core)
        if failure == "file":

            def refuse(*args: object) -> None:
                raise OSError("synthetic failure")

            monkeypatch.setattr("aureus.common.toml_edit.replace_bytes", refuse)
        else:
            transaction = IdentityHistory.edit_transaction

            @contextmanager
            def fail(history: IdentityHistory) -> Iterator[sqlite3.Connection]:
                with transaction(history) as conn:
                    yield conn
                    assert paths.identity_file.read_bytes() != before[0]
                    raise sqlite3.OperationalError("synthetic commit failure")

            monkeypatch.setattr(IdentityHistory, "edit_transaction", fail)
        response = rig.client.put(SETTINGS, json=edit(A))
        assert response.status_code == (422 if failure == "file" else 500)
        assert snapshot(rig.core) == before


@pytest.mark.parametrize("standalone", [False, True])
def test_legacy_review_after_intake_and_no_replay_of_revoked_evidence(
    paths: AureusPaths, standalone: bool
) -> None:
    clock = ManualClock(REPLAY_START)
    migrations._upgrade_database(paths.database_file, "0027_language_maintenance")
    with write_transaction(paths.database_file, operation="fixture") as conn:
        conn.execute("INSERT INTO people VALUES(1,'user','owner',?)", (clock.now().isoformat(),))
        conn.executemany("INSERT INTO accounts VALUES('qq',?,1)", [("2100",), ("2200",), ("2300",)])
        conn.execute(
            "INSERT INTO timeline(timestamp,actor_type,event_type,visibility,metadata) "
            "VALUES(?,'user','account_linked','user_only',?)",
            (clock.now().isoformat(), '{"platform":"qq","account_id":"2100"}'),
        )
    if standalone:
        with closing(PeopleDirectory(paths.database_file, clock)) as directory:
            directory.open()
    migrations.prepare_database(paths, clock)
    with closing(PeopleDirectory(paths.database_file, clock)) as directory:
        directory.open()
        user = directory.ensure_user("owner", [], internal=sorted(INTERNAL))
        assert directory.find("qq", "2100") == user
        assert directory.find("qq", "2200") is None
        assert directory.verification_sources("qq", "2200") == ("legacy",)
        contact = directory.meet("qq", "2200")
        assert not contact.is_user
        with pytest.raises(PeopleError):
            directory.ensure_user("owner", [("qq", "2200")])
        link = AccountLink(directory, clock, WEB, "qq", str(ACCOUNT))
        verify(link, "2200")
        assert directory.get(contact.id) == contact
        pending = link.issue("fixture", "2300")
        assert link.receive("2300", f"{LINK_COMMAND} {pending}", is_direct=True)
        with write_transaction(paths.database_file, operation="fixture.revoke") as conn:
            directory.sync_user(conn, "owner", [], revoke=[("qq", "2100"), ("qq", "2300")])
        with pytest.raises(PeopleError):
            asyncio.run(link.confirm("fixture"))
    with closing(PeopleDirectory(paths.database_file, clock)) as directory:
        directory.open()
        directory.ensure_user("owner", [], internal=sorted(INTERNAL))
        assert set(directory.user_accounts()) == INTERNAL | {("qq", "2200")}
        assert directory.verification_sources("qq", "2300") == ()
        assert directory.verification_sources("qq", "2100") == ()


def test_cold_file_removal_and_conflict_do_not_publish_partial_versions(paths: AureusPaths) -> None:
    clock = ManualClock(REPLAY_START)
    with opened(paths, clock) as rig:
        assert rig.client.put(SETTINGS, json=edit(A, B)).is_success
        contact = rig.core.people.meet("qq", "2300")
        original = paths.identity_file.read_text(encoding="utf-8")
        before = snapshot(rig.core)
    paths.identity_file.write_text(original.replace("2200", "2300"), encoding="utf-8")
    with pytest.raises(ConfigError, match="已经登记在别人名下"), opened(paths, clock):
        pytest.fail("a contact conflict must prevent startup")
    paths.identity_file.write_text(original, encoding="utf-8")
    with opened(paths, clock) as rig:
        assert snapshot(rig.core) == before and rig.core.people.find("qq", "2300") == contact
    paths.identity_file.write_text(IDENTITY, encoding="utf-8")
    with opened(paths, clock) as rig:
        assert set(rig.core.people.user_accounts()) == INTERNAL
        assert rig.core.people.find("qq", "2300") == contact
        assert qq_message(rig.core.people, clock).trust != TrustLevel.VERIFIED_USER
