"""D301 自动画像消费真实纠错记录并复核证据。"""

import json
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import pytest
from alembic import command
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from aureus.common.sqlite import open_connection, write_transaction
from aureus.common.write_queue import DatabaseWriteQueue
from aureus.core.migrations import _alembic_config
from aureus.heartbeat.profile_refresh import ProfileRefresh
from aureus.memory import SummaryScope, parse_delta
from aureus.organs import CallPurpose, ModelPreference, OrganRequest, OrganResponse
from aureus.people import HistoricalKind, HistoricalRecord, PeopleDirectory
from aureus.web.people_api import register_people_routes
from tests.heartbeat.test_memory_summary import Rig, _answer
from tests.heartbeat.test_memory_summary import rig as rig


@pytest.mark.asyncio
@pytest.mark.parametrize("manual", [False, True])
async def test_profile_refresh_publishes_preserves_marks_and_rechecks_sources(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, manual: bool
) -> None:
    monkeypatch.setenv("AUREUS_DB_PATH", str(rig.path))
    migration = _alembic_config()
    command.stamp(migration, "0003_expression_runtime_versions")
    command.upgrade(migration, "0009_profile_refresh")
    people = PeopleDirectory(rig.path, rig.clock)
    people.open()
    queue = DatabaseWriteQueue(rig.path)
    rig.index._write_queue = queue
    try:
        person = people.meet("qq", "200", "阿青")
        rig.index.summary_person_for_claim = lambda conn, _scope, sender: (
            owner.id if (owner := people.find("qq", sender, connection=conn)) else None
        )
        people.publish_history(
            [
                HistoricalRecord(
                    instance="synthetic",
                    kind=HistoricalKind.PROFILE,
                    subject_key="200",
                    source_key="person",
                    account=("qq", "200"),
                ),
                HistoricalRecord(
                    instance="synthetic",
                    kind=HistoricalKind.PROFILE_SNAPSHOT,
                    subject_key="200",
                    source_key="old",
                    summary="既有画像",
                    occurred_at=rig.clock.now().timestamp(),
                    expires_at=(rig.clock.now() + timedelta(days=1)).timestamp(),
                ),
            ]
            + (
                [
                    HistoricalRecord(
                        instance="synthetic",
                        kind=HistoricalKind.PROFILE_OVERRIDE,
                        subject_key="200",
                        source_key="manual",
                        summary="维护者正文",
                    )
                ]
                if manual
                else []
            )
        )
        original = "维护者正文" if manual else "既有画像"
        assert people.visible_profile_sections(person.id) == [original]
        rig.index.summary_scope_allowed = rig.source.allows_scope
        for offset, place, replaces in ((1, "晴桂巷", None), (3, "梧桐路", 1)):
            message = f"m{offset}"
            excerpt = f"我搬到{place}。" if replaces else f"我住在{place}。"
            rig.add(message, excerpt)
            rig.add(f"m{offset + 1}", "合成上下文")
            window = rig.window()
            delta = parse_delta(_answer(place, excerpt, message=message, replaces=replaces), window)
            assert await rig.index.async_commit_summary(window, delta, rig.source.check_window)

        refresh = ProfileRefresh(rig.index, rig.clock)
        called = 0
        invalid = True
        known_scope = rig.scope
        preview_place = "梧桐路"
        generated = "画像甲"
        revoke_on_response = False
        allow_original = rig.source.allows

        def allowed(scope: SummaryScope) -> bool:
            return scope == known_scope

        async def summarize(request: OrganRequest) -> OrganResponse:
            nonlocal called
            called += 1
            if revoke_on_response:
                rig.source.allows = lambda _key: False
            assert request.organ_id == "summarizer" and request.purpose == CallPurpose.OPTIONAL
            assert json.loads(request.prompt.split("\n", 1)[1]) == [
                f"阿青：居住地点是{preview_place}。"
            ]
            return OrganResponse(
                "summarizer", "无效正文" if invalid else json.dumps({"summary": generated})
            )

        assert not await refresh.run(summarize, ModelPreference.CHEAPEST, lambda: False)
        assert called == 0
        assert not await refresh.run(summarize, ModelPreference.CHEAPEST, lambda: True)
        assert refresh.details(person.id, allowed) is None
        invalid = False
        revoke_on_response = True
        assert not await refresh.run(summarize, ModelPreference.CHEAPEST, lambda: True)
        assert refresh.details(person.id, allowed) is None
        rig.source.allows = allow_original
        revoke_on_response = False
        assert await refresh.run(summarize, ModelPreference.CHEAPEST, lambda: True)
        assert people.visible_profile_sections(person.id) == [original]
        details = refresh.details(person.id, allowed)
        assert details is not None and set(details) == ({"draft"} if manual else {"current"})
        with closing(open_connection(rig.path, read_only=True)) as conn:
            published = conn.execute("SELECT id FROM people_profile_refresh_versions").fetchone()[0]
            operation = conn.execute(
                "SELECT operation_id FROM memory_stale_marks WHERE target_kind='profile'"
            ).fetchone()[0]
            assert conn.execute(
                "SELECT resolved_at FROM memory_stale_marks WHERE target_kind='profile'"
            ).fetchone()[0]

        if not manual:
            preview_place, generated = "银杏路", "画像乙"
            excerpt = "我搬到银杏路。"
            rig.add("m5", excerpt)
            rig.add("m6", "合成上下文")
            window = rig.window()
            delta = parse_delta(_answer(preview_place, excerpt, message="m5", replaces=2), window)
            assert await rig.index.async_commit_summary(window, delta, rig.source.check_window)
            assert await refresh.run(summarize, ModelPreference.CHEAPEST, lambda: True)
            with closing(open_connection(rig.path, read_only=True)) as conn:
                second = conn.execute(
                    "SELECT max(id) FROM people_profile_refresh_versions"
                ).fetchone()[0]
                second_operation = conn.execute(
                    "SELECT operation_id FROM memory_correction_audits ORDER BY id DESC LIMIT 1"
                ).fetchone()[0]
            assert not await refresh.review(
                person.id, second, "rollback", lambda _scope: False, lambda: True
            )
            with write_transaction(rig.path, operation="test.remove_profile_source") as conn:
                conn.execute(
                    "INSERT INTO memory_edits(kind,entry_id,is_removed) VALUES ('summary',2,1)"
                )
            assert not await refresh.review(person.id, second, "rollback", allowed, lambda: True)
            with write_transaction(rig.path, operation="test.restore_profile_source") as conn:
                conn.execute("DELETE FROM memory_edits WHERE kind='summary' AND entry_id=2")
            assert await refresh.review(person.id, second, "rollback", allowed, lambda: True)
            assert refresh.details(person.id, allowed) == details
            assert await rig.index.rollback_memory_correction(second_operation)

        async def token(request: Request) -> str:
            if request.headers.get("authorization") != "maintainer":
                raise HTTPException(401)
            return "maintainer"

        app = FastAPI()
        register_people_routes(
            app,
            token,
            lambda request: request.headers.get("origin") == "http://testserver",
            lambda _token: True,
            people,
            None,
            None,
            refresh=refresh,
            allows_profile_source=allowed,
        )
        with TestClient(app) as client:
            path = f"/api/people/{person.id}"
            headers = {"authorization": "maintainer", "origin": "http://testserver"}
            assert client.get(path).status_code == 401
            assert client.get(path, headers=headers).json()["profile_refresh"] == details
            rig.source.allows = lambda _key: False
            assert client.get(path, headers=headers).json()["profile_refresh"] is None
            rig.source.allows = allow_original
            endpoint = f"{path}/profile-refresh/{published}"
            assert (
                client.post(
                    f"{endpoint}/rollback", headers={"authorization": "maintainer"}
                ).status_code
                == 403
            )
            if manual:
                assert client.post(f"{endpoint}/adopt", headers=headers).json() == {"changed": True}
                assert "current" in client.get(path, headers=headers).json()["profile_refresh"]
                assert client.post(f"{endpoint}/ignore", headers=headers).status_code == 409
            assert client.post(f"{endpoint}/rollback", headers=headers).json() == {"changed": True}
            restored = client.get(path, headers=headers).json()
            assert restored["profile_refresh"] is None and restored["profile_sections"] == [
                original
            ]
        assert refresh.details(person.id, lambda _scope: False) is None
        assert await rig.index.rollback_memory_correction(operation)
        preview_place = "晴桂巷"
        assert await refresh.run(summarize, ModelPreference.CHEAPEST, lambda: True)
        if manual:
            with closing(open_connection(rig.path, read_only=True)) as conn:
                latest = conn.execute(
                    "SELECT max(id) FROM people_profile_refresh_versions"
                ).fetchone()[0]
            assert await refresh.review(person.id, latest, "ignore", allowed, lambda: True)
            assert refresh.details(person.id, allowed) is None
        assert people.visible_profile_sections(person.id) == [original]
    finally:
        queue.close()
        people.close()


def test_profile_refresh_migration_keeps_people_on_downgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "isolated.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(path))
    migration = _alembic_config()
    command.upgrade(migration, "0009_profile_refresh")
    command.downgrade(migration, "0008_qzone_and_qq_like")
    with closing(open_connection(path, read_only=True)) as conn:
        names = {row[0] for row in conn.execute("SELECT name FROM sqlite_schema")}
    assert {"people", "people_history", "memory_stale_marks"} <= names
    assert not {"people_profile_refresh_versions", "people_profile_refresh_events"} & names
    command.upgrade(migration, "0009_profile_refresh")
    with closing(open_connection(path, read_only=True)) as conn:
        assert (
            conn.execute("SELECT count(*) FROM people_profile_refresh_versions").fetchone()[0] == 0
        )
