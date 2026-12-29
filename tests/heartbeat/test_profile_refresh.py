"""D301 自动画像消费真实纠错记录并复核证据。"""

import json
from contextlib import closing
from datetime import UTC, timedelta
from pathlib import Path

import httpx
import pytest
from alembic import command
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from aureus.body import Body, EnergyReading, EnergyTier
from aureus.channels import WebChannel
from aureus.common import BodyConfig, BudgetCalendar, HeartbeatConfig, WebConfig
from aureus.common.sqlite import open_connection, write_transaction
from aureus.common.write_queue import DatabaseWriteQueue
from aureus.core.migrations import _alembic_config
from aureus.heartbeat import Heartbeat
from aureus.heartbeat.live import TOPIC_CONSOLE, LiveEvent
from aureus.heartbeat.memory_summary_source import WEB_PRIVATE_SCOPE
from aureus.heartbeat.profile_refresh import TASK, ProfileRefresh
from aureus.memory import SummaryScope, parse_delta
from aureus.organs import CallPurpose, ModelPreference, OrganRequest, OrganResponse
from aureus.people import HistoricalKind, HistoricalRecord, PeopleDirectory
from aureus.safety import EmergencyStop, Ledger, PermissionChecker
from aureus.timeline import ActorType, VisibilityScope
from aureus.web import LoginLimiter, PasswordStore, SessionStore, WebAuth
from aureus.web.app_context import WebServiceDeps, WebStoreDeps
from aureus.web.people_api import register_people_routes
from aureus.web.profile_sources import ProfileSources
from aureus.web.resource_api import ResourceStores, register_resource_routes
from tests.heartbeat.test_main_loop import ScriptedOrgans, make_identity
from tests.heartbeat.test_memory_summary import Rig, _answer
from tests.heartbeat.test_memory_summary import rig as rig
from tests.web.app_builder import build_web_app
from tests.web.test_server import FAST_HASHER, GOOD


def _activity(message: str, sender: str, value: str, *, shared: bool = False) -> dict[str, object]:
    return {
        "fact_id": message,
        "text": f"最近正在练习{value}。",
        "predicate": "近期练习",
        "value": value,
        "source": {"message_id": message, "sender_id": sender, "excerpt": f"我在练{value}"},
        "image_evidence": [],
        "shared": shared,
    }


def _activities(*facts: dict[str, object]) -> str:
    return json.dumps({"summary": "学习进展。", "entities": [], "relations": [], "facts": facts})


@pytest.mark.asyncio
@pytest.mark.parametrize("rig", [True], indirect=True)
@pytest.mark.parametrize("withdraw", ["a", "b", "both", "edit"])
@pytest.mark.parametrize("restart", [False, True])
async def test_withdrawn_evidence_renews_a_profile_from_surviving_facts(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, withdraw: str, restart: bool
) -> None:
    monkeypatch.setenv("AUREUS_DB_PATH", str(rig.path))
    command.upgrade(_alembic_config(), "0009_profile_refresh")
    people = PeopleDirectory(rig.path, rig.clock)
    people.open()
    try:
        person = people.ensure_user("阿青", [("qq", "200")])
        rig.index.summary_person_for_claim = lambda *_: person.id
        rig.index.summary_scope_allowed = rig.source.allows_scope
        rig.add("a", "我在练双拼")
        rig.add("b", "我在练速算")
        window = rig.window()
        delta = parse_delta(
            _activities(_activity("a", "200", "双拼"), _activity("b", "200", "速算")), window
        )
        assert rig.index.commit_summary(window, delta, rig.source.check_window)
        remaining = "速算" if withdraw == "a" else "双拼"
        organs = ScriptedOrgans(
            '{"summary":"在练双拼和速算。"}', json.dumps({"summary": remaining})
        )
        refresh = ProfileRefresh(rig.index, rig.clock)

        async def run() -> bool:
            return await refresh.run(organs.call, ModelPreference.CHEAPEST, lambda: True)

        assert await run()
        assert not await run()
        assert refresh.details(person.id, lambda _: True)
        if withdraw == "edit":
            allows = rig.source.allows_scope
            [hit] = rig.index.search(["速算"], (), 1, summary_scope=rig.scope, fact_only=True)
            assert hit.source is not None
            plan = rig.index.preview_lifecycle(
                hit.source, "correct", "练习心算。", allows, lambda: True
            )
            assert plan is not None
            assert rig.index.apply_lifecycle(str(plan["plan_id"]), allows, lambda: True, undo=False)
            if restart:
                refresh = ProfileRefresh(rig.index, rig.clock)
            assert refresh.details(person.id, allows) == {"pending": True}
            assert await run()
            assert "心算" in organs.requests[-1].prompt and "速算" not in organs.requests[-1].prompt
            assert not await run()
            return
        for message in ("a", "b") if withdraw == "both" else (withdraw,):
            rig.inbox.mark_recalled(rig.key, message)
        if restart:
            refresh = ProfileRefresh(rig.index, rig.clock)
        assert refresh.details(person.id, lambda _: True) is None
        if withdraw == "both":
            assert not await run() and len(organs.requests) == 1
        else:
            assert await run()
            assert json.loads(organs.requests[-1].prompt.split("\n", 1)[1]) == [
                f"最近正在练习{remaining}。"
            ]
            people.profile_refresh_visible = refresh.visible
            assert people.profile_recall.visible_profile_sections(person.id) == [remaining]
            assert len(organs.requests) == 2
        assert not await run()
        assert not await ProfileRefresh(rig.index, rig.clock).run(
            organs.call, ModelPreference.CHEAPEST, lambda: True
        )
        assert len(organs.requests) == (1 if withdraw == "both" else 2)
    finally:
        people.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("rig", [True], indirect=True)
async def test_failed_pending_profile_does_not_block_renewal(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AUREUS_DB_PATH", str(rig.path))
    command.upgrade(_alembic_config(), "0009_profile_refresh")
    people = PeopleDirectory(rig.path, rig.clock)
    people.open()
    try:
        person = people.meet("qq", "200", "阿青")
        other = people.meet("qq", "201", "阿蓝")
        rig.index.summary_person_for_claim = lambda _, _scope, sender: (
            person.id if sender == "200" else other.id
        )
        rig.index.summary_scope_allowed = rig.source.allows_scope
        rig.add("a", "我在练双拼")
        rig.add("b", "我在练速算")
        window = rig.window()
        delta = parse_delta(
            _activities(_activity("a", "200", "双拼"), _activity("b", "200", "速算")), window
        )
        assert rig.index.commit_summary(window, delta, rig.source.check_window)
        organs = ScriptedOrgans('{"summary":"在练双拼和速算。"}', "无效", '{"summary":"双拼。"}')
        refresh = ProfileRefresh(rig.index, rig.clock)

        async def run() -> bool:
            return await refresh.run(organs.call, ModelPreference.CHEAPEST, lambda: True)

        assert await run()
        rig.inbox.mark_recalled(rig.key, "b")
        rig.add("c", "我在练游泳", sender="201")
        rig.add("d", "合成上下文")
        window = rig.window()
        delta = parse_delta(_activities(_activity("c", "201", "游泳")), window)
        assert rig.index.commit_summary(window, delta, rig.source.check_window)
        assert not await run()
        assert len(organs.requests) == 2 and "游泳" in organs.requests[-1].prompt
        assert await run()
        assert len(organs.requests) == 3 and "双拼" in organs.requests[-1].prompt
        assert "速算" not in organs.requests[-1].prompt
        assert not await run()
        assert len(organs.requests) == 4 and "游泳" in organs.requests[-1].prompt
    finally:
        people.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("rig", [True], indirect=True)
@pytest.mark.parametrize("decision", ["pending", "ignore", "rollback"])
async def test_withdrawal_preserves_manual_review_and_explicit_decisions(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, decision: str
) -> None:
    monkeypatch.setenv("AUREUS_DB_PATH", str(rig.path))
    command.upgrade(_alembic_config(), "0009_profile_refresh")
    people = PeopleDirectory(rig.path, rig.clock)
    people.open()
    try:
        person = people.meet("qq", "200", "阿青")
        people.publish_history(
            [
                HistoricalRecord(
                    instance="test",
                    kind=HistoricalKind.PROFILE,
                    subject_key="200",
                    source_key="person",
                    account=("qq", "200"),
                ),
                HistoricalRecord(
                    instance="test",
                    kind=HistoricalKind.PROFILE_OVERRIDE,
                    subject_key="200",
                    source_key="manual",
                    summary="人工正文",
                ),
            ]
        )
        rig.index.summary_person_for_claim = lambda *_: person.id
        rig.index.summary_scope_allowed = rig.source.allows_scope
        rig.add("a", "我在练双拼")
        rig.add("b", "我在练速算")
        window = rig.window()
        delta = parse_delta(
            _activities(_activity("a", "200", "双拼"), _activity("b", "200", "速算")), window
        )
        assert rig.index.commit_summary(window, delta, rig.source.check_window)
        organs = ScriptedOrgans('{"summary":"草稿一"}', '{"summary":"草稿二"}')
        refresh = ProfileRefresh(rig.index, rig.clock)
        people.profile_refresh_visible = refresh.visible

        async def run() -> bool:
            return await refresh.run(organs.call, ModelPreference.CHEAPEST, lambda: True)

        assert await run()
        if decision == "rollback":
            assert await refresh.review(person.id, 1, "adopt", lambda _: True, lambda: True)
            assert await refresh.review(person.id, 1, "rollback", lambda _: True, lambda: True)
        elif decision == "ignore":
            assert await refresh.review(person.id, 1, "ignore", lambda _: True, lambda: True)
        rig.inbox.mark_recalled(rig.key, "a")
        rig.source.allows = lambda _: False
        assert not await run()
        rig.source.allows = lambda key: key == rig.key
        assert await run() == (decision == "pending")
        details = refresh.details(person.id, lambda _: True)
        if decision == "pending":
            assert details and set(details) == {"draft"}
            assert "双拼" not in organs.requests[-1].prompt
        else:
            assert details is None
        assert people.profile_recall.visible_profile_sections(person.id) == ["人工正文"]
        assert not await run()
        assert len(organs.requests) == (2 if decision == "pending" else 1)
    finally:
        people.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("rig", [True], indirect=True)
async def test_new_user_activities_refresh_across_group_and_verified_web(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AUREUS_DB_PATH", str(rig.path))
    command.upgrade(_alembic_config(), "0009_profile_refresh")
    people = PeopleDirectory(rig.path, rig.clock)
    people.open()
    user = people.ensure_user("阿青", [("qq", "200"), ("web", "local")])
    other = people.meet("qq", "201", "阿青")
    stop = EmergencyStop(rig.path.with_suffix(".halt"), rig.clock)
    organs = ScriptedOrgans(
        json.dumps(
            {
                "facts": [
                    {
                        "id": f"F{i}",
                        "subject": f"U{i}",
                        "predicate": "近期练习",
                        "value": value,
                        "text": f"U{i}最近正在练习{value}。",
                        "time": "current",
                        "evidence": [f"M{i}"],
                    }
                    for i, value in enumerate(("双拼", "毛笔字"), 1)
                ],
                "summary": [],
                "entities": [],
                "relations": [],
            }
        ),
        "无效输出",
        '{"summary":"最近在练毛笔字。"}',
        '{"summary":"最近在练双拼。"}',
        '{"summary":"近期练习速算和双拼。"}',
    )
    heart = Heartbeat(
        clock=rig.clock,
        timeline=rig.timeline,
        organs=organs,
        identity=make_identity(),
        config=HeartbeatConfig(nightly_reflection_enabled=False),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        memory=rig.index,
        memory_config=rig.runner.config,
        people=people,
        inbox_store=rig.inbox,
    )
    heart.set_inbox_route_filter(lambda key: key == rig.key)
    heart.attach_channel("web", WebChannel(heart).show)
    source = heart._platform_summary_source
    assert source is not None
    try:
        rig.add("m1", "这几天我在练双拼。")
        rig.add("m2", "我在练毛笔字。", sender="201")
        outcome = await rig.runner.run(organs.call, ModelPreference.CHEAPEST)
        assert outcome.completed and outcome.facts_written == 2
        assert "持续学习、练习" in organs.requests[0].prompt
        rig.clock.advance(timedelta(days=3))
        refresh = ProfileRefresh(rig.index, rig.clock)
        assert not await refresh.run(organs.call, ModelPreference.CHEAPEST, lambda: True)
        assert "双拼" in organs.requests[-1].prompt
        for person, value in ((other, "毛笔字"), (user, "双拼")):
            assert await refresh.run(organs.call, ModelPreference.CHEAPEST, lambda: True)
            assert json.loads(organs.requests[-1].prompt.split("\n", 1)[1]) == [
                f"阿青最近正在练习{value}。"
            ]
            assert people.profile_recall.visible_profile_sections(person.id) == [
                f"最近在练{value}。"
            ]
        assert not await refresh.run(organs.call, ModelPreference.CHEAPEST, lambda: True)

        record = rig.timeline.append(
            "message",
            "现在我在练速算。",
            ActorType.USER,
            actor_id="local",
            visibility=VisibilityScope.USER_ONLY,
            metadata={"channel": "web", "trust": "verified_user"},
        )
        web = source.next_window(1)
        assert web and web.scope == WEB_PRIVATE_SCOPE
        delta = parse_delta(_activities(_activity(f"web:{record.id}", "local", "速算")), web)
        assert await rig.index.async_commit_summary(web, delta, source.check_window)
        assert await refresh.run(organs.call, ModelPreference.CHEAPEST, lambda: True)
        assert json.loads(organs.requests[-1].prompt.split("\n", 1)[1]) == [
            "最近正在练习速算。",
            "阿青最近正在练习双拼。",
        ]
        assert people.profile_recall.visible_profile_sections(user.id) == ["近期练习速算和双拼。"]
        rig.add("m3", "我在练双拼。")
        rig.add("m4", "大家一起练球。")
        repeat = rig.window()
        repeated = parse_delta(
            _activities(_activity("m3", "200", "双拼") | {"text": "阿青最近正在练习双拼。"}), repeat
        )
        assert (
            await rig.index.async_commit_summary_count(repeat, repeated, source.check_window) == 0
        )
        with closing(open_connection(rig.path, read_only=True)) as conn:
            resolve = rig.index.summary_person_for_claim
            assert resolve and resolve(conn, WEB_PRIVATE_SCOPE, "200") is None
            assert resolve(conn, ("web:local", "group"), "local") is None
            assert conn.execute("SELECT count(*) FROM memory_correction_audits").fetchone()[0] == 0
            assert conn.execute("SELECT count(*) FROM memory_stale_marks").fetchone()[0] == 2
        assert not await ProfileRefresh(rig.index, rig.clock).run(
            organs.call, ModelPreference.CHEAPEST, lambda: True
        )
        assert len(organs.requests) == 5
    finally:
        await heart.shut_down()
        people.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("rig", [True], indirect=True)
async def test_legacy_profile_scan_is_paged_and_respects_rollback(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AUREUS_DB_PATH", str(rig.path))
    monkeypatch.setattr("aureus.heartbeat.profile_refresh._BACKFILL_PAGE_SIZE", 1)
    rig.add("m1", "这几天我在练双拼。")
    rig.add("m2", "大家说我在练游泳。")
    window = rig.window()
    delta = parse_delta(
        _activities(_activity("m1", "200", "双拼"), _activity("m2", "200", "游泳", shared=True)),
        window,
    )
    assert await rig.index.async_commit_summary(window, delta, rig.source.check_window)
    command.upgrade(_alembic_config(), "0009_profile_refresh")
    people = PeopleDirectory(rig.path, rig.clock)
    people.open()
    person = people.meet("qq", "200", "阿青")
    rig.index.summary_person_for_claim = lambda *_: person.id
    rig.index.summary_scope_allowed = rig.source.allows_scope
    organs = ScriptedOrgans("无效输出", '{"summary":"在练双拼。"}')
    refresh = ProfileRefresh(rig.index, rig.clock)
    try:

        async def run() -> bool:
            return await refresh.run(organs.call, ModelPreference.CHEAPEST, lambda: True)

        assert not await run() and not organs.requests
        assert not await run() and len(organs.requests) == 1
        assert await run()
        assert json.loads(organs.requests[-1].prompt.split("\n", 1)[1]) == ["最近正在练习双拼。"]
        assert await refresh.review(person.id, 1, "rollback", lambda _: True, lambda: True)
        refresh = ProfileRefresh(rig.index, rig.clock)
        for _ in range(3):
            assert not await run()
        assert len(organs.requests) == 2
        assert refresh.details(person.id, lambda _: True) is None
    finally:
        people.close()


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
        assert people.profile_recall.visible_profile_sections(person.id) == [original]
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
        people.profile_refresh_visible = refresh.visible
        rig.index._profile_summaries = people.profile_recall.recall_profile_summaries

        def profile_record(item: dict[str, object]) -> HistoricalRecord:
            record = item["record"]
            assert isinstance(record, HistoricalRecord)
            return record

        def assert_profile_readers(expected: str) -> None:
            assert people.profile_recall.visible_profile_sections(person.id) == [expected]
            assert people.overview()[0].profile_summary == expected
            assert people.profile_recall.recall_profile_summaries() == [
                (person.id, person.name, expected)
            ]
            group = people.profile_recall.recall_group_for_account("qq", "200")
            assert group is not None and [p.summary for p in group[1].platforms] == [expected]
            entries, total = people.profiles.browse_profile_resources("", 0, 10)
            assert 1 <= total <= 3 and any(
                item.get("record") and profile_record(item).summary == expected for item in entries
            )
            filtered, count = people.profiles.browse_profile_resources(expected, 0, 1)
            assert count == 1 and profile_record(filtered[0]).summary == expected
            assert people.profiles.browse_profile_resources(expected, 1, 1) == ([], count)

        called = 0
        invalid = True
        known_scope = rig.scope
        preview_place = "梧桐路"
        generated = "画像甲"
        revoke_on_response = False
        allow_original = rig.source.allows

        web_enabled = True

        def allowed(scope: SummaryScope) -> bool:
            return web_enabled and scope == known_scope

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
        assert_profile_readers(original if manual else generated)
        before_revocation = None
        if not manual:
            batch = rig.index.knowledge_missing("synthetic-profile-space")
            profile_items = [item for item in batch if item.kind == "profile"]
            assert len(profile_items) == 1 and profile_items[0].memory.text == generated
            await rig.index.publish_knowledge_vectors(
                "synthetic-profile-space", profile_items, ((1.0, 0.0),)
            )
            before_revocation = rig.index.search_knowledge_vectors(
                "synthetic-profile-space", (1.0, 0.0), 5, person_keys=(f"aureus:{person.id}",)
            )
            assert [hit.text for hit in before_revocation] == [generated]
        details = refresh.details(person.id, allowed)
        assert details is not None and set(details) == ({"draft"} if manual else {"current"})
        with closing(open_connection(rig.path, read_only=True)) as conn:
            published = conn.execute("SELECT id FROM people_profile_refresh_versions").fetchone()[0]
            operation = conn.execute(
                "SELECT operation_id FROM memory_stale_marks WHERE target_kind='profile' "
                "AND reason='superseded_fact'"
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
            assert refresh.details(person.id, allowed) == {"pending": True}
            invalid = True
            assert not await refresh.run(summarize, ModelPreference.CHEAPEST, lambda: True)
            refresh = ProfileRefresh(rig.index, rig.clock)
            assert refresh.details(person.id, allowed) == {"pending": True}
            assert_profile_readers(original)
            invalid = False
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
            assert_profile_readers("画像甲")
            assert await rig.index.rollback_memory_correction(second_operation)

        async def token(request: Request) -> str:
            if request.headers.get("authorization") != "maintainer":
                raise HTTPException(401)
            return "maintainer"

        app = FastAPI()
        profile_sources = ProfileSources(people=people, refresh=refresh, can_show_summary=allowed)
        register_resource_routes(
            app,
            token,
            ResourceStores(memory=rig.index),
            profiles=profile_sources,
        )
        register_people_routes(
            app,
            token,
            lambda request: request.headers.get("origin") == "http://testserver",
            lambda _token: True,
            profile_sources,
        )
        with TestClient(app) as client:
            path = f"/api/people/{person.id}"
            headers = {"authorization": "maintainer", "origin": "http://testserver"}
            assert client.get(path).status_code == 401
            assert client.get(path, headers=headers).json()["profile_refresh"] == details
            if not manual:
                endpoints = ("/api/people/overview", path, "/api/resources/profiles")
                for endpoint in endpoints:
                    response = client.get(endpoint, headers=headers)
                    assert response.status_code == 200 and "画像甲" in response.text
                web_enabled = False
                assert_profile_readers("画像甲")
                for endpoint in endpoints:
                    response = client.get(endpoint, headers=headers)
                    assert response.status_code == 200 and person.name in response.text
                    assert "画像甲" not in response.text and original in response.text
                web_enabled = True
            rig.source.allows = lambda _key: False
            assert_profile_readers(original)
            if not manual:
                assert not rig.index.search_knowledge_vectors(
                    "synthetic-profile-space",
                    (1.0, 0.0),
                    5,
                    person_keys=(f"aureus:{person.id}",),
                )
                assert before_revocation is not None
                assert not rig.index.recheck_profile_hits(before_revocation)
            entries, total = people.profiles.browse_profile_resources("", 0, 10)
            assert 1 <= total <= 3 and all(
                item.get("entry_type") != "profile" or profile_record(item).summary != "画像甲"
                for item in entries
            )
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
                assert_profile_readers(original)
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
            assert not await ProfileRefresh(rig.index, rig.clock).run(
                summarize, ModelPreference.CHEAPEST, lambda: True
            )
        assert_profile_readers(original if manual else generated)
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


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "blocked_energy",
    [
        EnergyReading(EnergyTier.OVERDRAFT),
        EnergyReading(EnergyTier.NORMAL, used_today=50, optional_ceiling=50),
    ],
    ids=["overdraft", "optional-ceiling"],
)
async def test_heartbeat_resumes_persisted_profile_refresh_after_budget_recovers(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, blocked_energy: EnergyReading
) -> None:
    monkeypatch.setenv("AUREUS_DB_PATH", str(rig.path))
    migration = _alembic_config()
    command.stamp(migration, "0003_expression_runtime_versions")
    command.upgrade(migration, "0009_profile_refresh")
    calendar = BudgetCalendar(UTC)
    ledger = Ledger(rig.path, rig.clock, calendar=calendar)
    ledger.open()
    body = Body(BodyConfig(), None, ledger, rig.clock, calendar, timeline=rig.timeline)
    energy = blocked_energy
    monkeypatch.setattr(body, "read_energy", lambda: energy)
    people = PeopleDirectory(rig.path, rig.clock)
    people.open()
    person = people.meet("qq", "200", "阿青")
    sessions = SessionStore(rig.path, rig.clock, WebConfig().session_days)
    sessions.open()
    queue = DatabaseWriteQueue(rig.path)
    rig.index._write_queue = queue
    requests: list[OrganRequest] = []
    events: list[LiveEvent] = []

    class ReplayOrgans:
        async def call(self, request: OrganRequest) -> OrganResponse:
            requests.append(request)
            assert request.organ_id == "summarizer" and request.purpose is CallPurpose.OPTIONAL
            assert request.context["task"] == "profile_refresh"
            assert json.loads(request.prompt.split("\n", 1)[1]) == ["阿青：居住地点是梧桐路。"]
            return OrganResponse("summarizer", '{"summary":"合成画像"}')

    stop = EmergencyStop(rig.path.with_suffix(".halt"), rig.clock)
    heart = Heartbeat(
        clock=rig.clock,
        timeline=rig.timeline,
        organs=ReplayOrgans(),
        identity=make_identity(),
        config=HeartbeatConfig(nightly_reflection_enabled=False),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        memory=rig.index,
        memory_config=rig.runner.config.model_copy(update={"consolidation_enabled": False}),
        people=people,
        inbox_store=rig.inbox,
        body=body,
        calendar=calendar,
    )
    heart.set_inbox_route_filter(lambda key: key == rig.key)
    heart.update_available_organs(frozenset({"summarizer"}))
    unsubscribe = heart.live_events.subscribe(events.append)
    try:
        for offset, place, excerpt, replaces in (
            (1, "晴桂巷", "我住在晴桂巷。", None),
            (3, "梧桐路", "我搬到梧桐路。", 1),
        ):
            message = f"m{offset}"
            rig.add(message, excerpt)
            rig.add(f"m{offset + 1}", "合成上下文")
            window = rig.window()
            delta = parse_delta(_answer(place, excerpt, message=message, replaces=replaces), window)
            assert await rig.index.async_commit_summary(window, delta, rig.source.check_window)

        def mark() -> tuple[str, str | None]:
            with closing(open_connection(rig.path, read_only=True)) as conn:
                [row] = conn.execute(
                    "SELECT operation_id,resolved_at FROM memory_stale_marks "
                    "WHERE target_kind='profile' AND target_key=? AND reason='superseded_fact'",
                    (str(person.id),),
                ).fetchall()
                return row["operation_id"], row["resolved_at"]

        original = mark()
        assert original[1] is None
        heart.wake_up()
        await heart.beat()
        assert heart._thought is None
        assert requests == [] and mark() == original

        energy = EnergyReading(EnergyTier.NORMAL, used_today=49, optional_ceiling=50)
        await heart.beat()
        assert heart._thought is not None and heart._thought.task.get_name() == TASK
        await heart.wait_for_thought()
        await heart.beat()
        assert len(requests) == 1
        resolved = mark()
        assert resolved[0] == original[0] and resolved[1] is not None
        assert LiveEvent(TOPIC_CONSOLE, {"section": "people"}) in events

        config = WebConfig()
        passwords = PasswordStore(rig.path.with_suffix(".password"), FAST_HASHER)
        passwords.set_password(GOOD)
        permit_details = True
        app = build_web_app(
            config=config,
            auth=WebAuth(passwords, sessions, LoginLimiter(config, rig.clock)),
            channel=WebChannel(heart),
            clock=rig.clock,
            stores=WebStoreDeps(
                session_store=sessions,
                timeline_db=rig.timeline,
                inbox_store=rig.inbox,
                resource_memory=rig.index,
                people_directory=people,
            ),
            services=WebServiceDeps(
                allows_inbox_conversation=lambda key: permit_details and key == rig.key,
            ),
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 50000)),
            base_url="http://testserver",
        ) as client:
            path = f"/api/people/{person.id}"
            assert (await client.get(path)).status_code == 401
            assert (await client.post("/api/login", json={"password": GOOD})).status_code == 200
            response = await client.get(path)
            assert response.status_code == 200
            assert response.json()["profile_refresh"]["current"]["summary"] == "合成画像"
            permit_details = False
            assert (await client.get(path)).json()["profile_refresh"] is None
    finally:
        unsubscribe()
        await heart.shut_down()
        queue.close()
        sessions.close()
        people.close()
        ledger.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("rig", [True], indirect=True)
async def test_profile_retention_keeps_latest_three_across_reopen(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aureus.heartbeat.profile_refresh import _Material
    from aureus.people import profile_refresh as profiles

    monkeypatch.setenv("AUREUS_DB_PATH", str(rig.path))
    migration = _alembic_config()
    command.upgrade(migration, "0019_profile_retention")
    people = PeopleDirectory(rig.path, rig.clock)
    people.open()
    first = people.meet("qq", "retention-a", "甲")
    second = people.meet("qq", "retention-b", "乙")
    refresh = ProfileRefresh(rig.index, rig.clock)
    facts = ((1, "合成事实"),)
    monkeypatch.setattr(rig.index, "profile_refresh_facts", lambda *_a, **_kw: facts)
    monkeypatch.setattr(profiles, "manual_version", lambda *_: "")
    try:

        def publish(person_id: int, summary: str) -> None:
            with write_transaction(rig.path, operation="test.retention_publish") as conn:
                assert refresh._publish(conn, _Material(person_id, (), facts), summary)

        publish(second.id, "乙画像")
        people.profile_refresh_visible = refresh.visible
        for number in range(5):
            publish(first.id, f"甲画像{number}")

        for root, linked in ((first, second), (second, first)):
            assert people.link_person_account(
                root.id, "qq", ("retention-b" if linked == second else "retention-a")
            )
            for member in (first, second):
                assert [v.summary for v in people.profile_recall.platform_profiles(member.id)] == [
                    "甲画像4"
                ]
                group = people.profile_recall.recall_group(member.id, limit=3)
                assert [v.summary for v in group.platforms] == ["甲画像4"]
            assert people.unlink_person_account(
                root.id, "qq", "retention-b" if linked == second else "retention-a"
            )

        def bodies(pid: int) -> list[str]:
            with closing(open_connection(rig.path)) as conn:
                return [
                    r[0]
                    for r in conn.execute(
                        "SELECT summary FROM people_profile_refresh_versions WHERE person_id=? "
                        "AND summary<>'' ORDER BY id",
                        (pid,),
                    )
                ]

        assert bodies(first.id) == ["甲画像2", "甲画像3", "甲画像4"]
        assert bodies(second.id) == ["乙画像"]
        with closing(open_connection(rig.path)) as conn:
            ids = [
                row[0]
                for row in conn.execute(
                    "SELECT version_id FROM people_profile_refresh_events WHERE person_id=? "
                    "ORDER BY id",
                    (first.id,),
                )
            ]
            assert len(ids) == 5 and profiles.version(conn, first.id, ids[0]) is None

        def allowed(_: SummaryScope) -> bool:
            return True

        assert await refresh.review(first.id, ids[-1], "rollback", allowed, lambda: True)
        assert not await refresh.review(first.id, ids[0], "rollback", allowed, lambda: True)

        # 模拟升级前已有五份完整正文，再执行正式的增量迁移。
        command.downgrade(migration, "0018_inbox_media_archive")
        with write_transaction(rig.path, operation="test.legacy_versions") as conn:
            conn.execute(
                "UPDATE people_profile_refresh_versions SET summary='旧版' WHERE summary=''"
            )
        command.upgrade(migration, "0019_profile_retention")
        people.close()
        people.open()
        assert bodies(first.id) == ["甲画像2", "甲画像3", "甲画像4"]
        monkeypatch.setattr(profiles, "manual_version", lambda *_: "manual")
        for number in range(4):
            publish(first.id, f"草稿{number}")
        assert bodies(first.id) == ["草稿1", "草稿2", "草稿3"]
        details = refresh.details(first.id, allowed)
        assert details and "current" not in details and "draft" in details
        with closing(open_connection(rig.path)) as conn:
            draft = conn.execute(
                "SELECT max(id) FROM people_profile_refresh_versions WHERE person_id=?", (first.id,)
            ).fetchone()[0]
            assert list(conn.execute("PRAGMA foreign_key_check")) == []
        assert not await refresh.review(first.id, draft - 3, "adopt", allowed, lambda: True)
        assert await refresh.review(first.id, draft, "adopt", allowed, lambda: True)
        assert not await refresh.review(first.id, draft, "rollback", allowed, lambda: True)
        assert bodies(second.id) == ["乙画像"]
    finally:
        people.close()
