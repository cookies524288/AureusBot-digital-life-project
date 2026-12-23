"""以同库 ASGI 请求核对原学习页簇与向量响应。"""

from contextlib import closing
from pathlib import Path
from random import Random
from sqlite3 import connect

import pytest
from fastapi.testclient import TestClient

from aureus.channels import WebChannel
from aureus.core.embedding_progress import EmbeddingProgress
from aureus.core.model_runtime import EmbeddingSpaces
from aureus.heartbeat import MessageRoute, Perception, TrustLevel
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.memory import LanguageContent, language_matching
from aureus.memory.expression_ranking import rank_expressions, usage_groups, usage_labels
from aureus.timeline import VisibilityScope
from aureus.web.app_context import WebServiceDeps, WebStoreDeps
from aureus.web.expression_cluster_grants import ExpressionClusterDisplay
from aureus.web.server import SESSION_COOKIE
from tests.web.app_builder import build_web_app
from tests.web.test_expression_vector_api import (
    ACTIVE,
    EXPRESSION,
    ORIGIN,
    PREVIOUS,
    SPACES,
    VectorRig,
    _finished,
)
from tests.web.test_server import FakeHeartbeat

WORKBENCH = "/api/webui/expression"
CLUSTERS = WORKBENCH + "/clusters"
LEGACY_CLUSTERS = "/api/resources/learning/clusters"
VECTORS = WORKBENCH + "/runtime/vectors/spaces"
PROGRESS = WORKBENCH + "/vector-build-progress"


@pytest.fixture
def workbench(tmp_path: Path):
    rig = VectorRig(tmp_path)
    try:
        display = ExpressionClusterDisplay(tmp_path / "aureus.db", rig.language)
        progress = EmbeddingProgress(
            rig.models,
            True,
            rig.language,
            rig.index,
            inbox=rig.inbox,
            allows_conversation=rig.allowed.__contains__,
        )
        app = build_web_app(
            config=rig.web.config,
            auth=rig.web.auth,
            channel=WebChannel(FakeHeartbeat()),
            stores=WebStoreDeps(
                session_store=rig.web.sessions,
                timeline_db=rig.web.timeline,
                resource_language=rig.language,
                inbox_store=rig.inbox,
            ),
            services=WebServiceDeps(
                expression_cluster_display=display,
                allows_inbox_conversation=rig.allowed.__contains__,
                embedding_progress=progress,
                expression_recall=rig.recall,
            ),
        )
        with TestClient(app) as client:
            yield rig, display, client
    finally:
        rig.web.close()


def _add_source(rig: VectorRig, target: str) -> ConversationKey:
    heard = Perception(
        "qq",
        "synthetic-speaker",
        "合成来源",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        MessageRoute("bot", "group", target, "1"),
    )
    rig.inbox.add(heard, conversation_name=f"合成群 {target}")
    route = ConversationKey.from_perception(heard)
    rig.allowed.add(route)
    return route


def test_workbench_groups_all_usable_originals_independently_of_resource_grants(
    workbench, tmp_path: Path
) -> None:
    rig, display, client = workbench
    alpha, beta = (_add_source(rig, name) for name in ("alpha", "beta"))
    scopes = frozenset(route.language_scope_key() for route in (alpha, beta))
    wanted = rig.language.add_entry(
        EXPRESSION,
        LanguageContent("同一写法", "同一情景"),
        origin_scope=alpha.language_scope_key(),
        recorded_at=rig.web.clock.now(),
    )
    with closing(connect(tmp_path / "aureus.db")) as connection, connection:
        [private] = connection.execute(
            "INSERT INTO language_manual(kind, text, detail, example) VALUES (?, ?, ?, '') "
            "RETURNING json_array('manual', id)",
            (EXPRESSION, "同一写法", "同一情景"),
        ).fetchone()
        connection.execute(
            "INSERT INTO learning_workbench_metadata(kind, entry_key, origin_scope, created_at) "
            "VALUES (?, ?, ?, ?)",
            (EXPRESSION, private, beta.language_scope_key(), rig.web.clock.now().timestamp()),
        )
    entries = rig.language.entries(EXPRESSION)
    rig.index.publish(ACTIVE, entries, ((1.0, 2.0),) * len(entries))
    rig.language.assign_workbench_ids(EXPRESSION, [private])
    assert client.get(CLUSTERS).status_code == 401
    client.cookies.set(SESSION_COOKIE, rig.web.sessions.create())
    assert client.get(CLUSTERS, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert display.access(scopes) == {}
    assert client.get(LEGACY_CLUSTERS).json()["items"] == []
    result = client.get(CLUSTERS).raise_for_status()
    assert result.headers["cache-control"] == "no-store"
    [cluster] = result.json()["clusters"]
    assert cluster["size"] == result.json()["sample_count"] == 2
    assert cluster["situation"] == "同一情景"
    assert result.json()["total_clusters"] == 1
    assert result.json()["offset"] == 0 and result.json()["limit"] == 50
    assert result.json()["next_offset"] is None
    assert cluster["members"] == []
    path = f"{CLUSTERS}/{cluster['cluster_id']}/members"
    params = {"profile_marker": cluster["embedding_profile_marker"]}
    response = client.get(path, params=params).raise_for_status()
    member, other = response.json()["data"]
    assert response.json()["cluster"]["members"] == [member, other]
    assert response.json()["total_members"] == 2 and response.json()["limit"] == 100
    assert response.json()["offset"] == 0 and response.json()["next_offset"] is None
    assert client.get(CLUSTERS, params={"limit": 51}).status_code == 422
    assert client.get(path, params={**params, "limit": 101}).status_code == 422
    assert member == {
        "id": member["id"],
        "situation": "同一情景",
        "style": "同一写法",
        "count": 0,
        "chat_id": alpha.language_scope_key(),
        "chat_name": "合成群 alpha",
        "checked": False,
        "modified_by": None,
    }
    assert member["id"] > 0
    assert client.get(f"{WORKBENCH}/{member['id']}").json()["data"]["entry_key"] == wanted
    assert client.get(f"{WORKBENCH}/{other['id']}").json()["data"]["entry_key"] == private
    assert private not in response.text and wanted not in response.text
    assert display.access(scopes) == {}
    assert not rig.requests
    version, _ = display.selection(wanted, scopes)
    assert version is not None and display.set_grant(wanted, version, scopes, lambda: True)
    location = client.get(LEGACY_CLUSTERS).json()["items"][0]["location"]
    legacy = client.get(LEGACY_CLUSTERS + "/detail", params={"location": location}).json()
    assert legacy["members"] == [{"text": "同一写法", "detail": "同一情景"}]
    rig.allowed.remove(alpha)
    assert client.get(LEGACY_CLUSTERS).json()["items"] == []
    redacted = client.get(path, params=params).raise_for_status().json()["data"]
    assert redacted[0] == {**member, "chat_id": None, "chat_name": None}
    assert redacted[1] == other
    assert client.get(CLUSTERS).json()["clusters"] == [cluster]


@pytest.mark.parametrize("change", ["scope", "session", "edit", "space"])
def test_workbench_cluster_rejects_in_flight_visibility_change(
    workbench,
    monkeypatch,
    change,
) -> None:
    rig, _display, client = workbench
    route = _add_source(rig, "alpha")
    key = rig.add(1)
    rig.index.publish(ACTIVE, rig.language.entries(EXPRESSION), ((1.0, 2.0),))
    token = rig.web.sessions.create()
    client.cookies.set(SESSION_COOKIE, token)
    [cluster] = client.get(CLUSTERS).json()["clusters"]
    identify = rig.language.workbench_ids

    def identify_then_revoke(kind, keys):
        result = identify(kind, keys)
        if change == "scope":
            rig.allowed.remove(route)
        elif change == "space":
            rig.models.embedding_spaces = EmbeddingSpaces(expression=PREVIOUS)
        elif change == "edit":
            assert rig.language.update_entry(
                EXPRESSION, key, LanguageContent("改过了", "另一个情景"), None
            )
        else:
            rig.web.sessions.revoke(token)
        return result

    monkeypatch.setattr(rig.language, "workbench_ids", identify_then_revoke)
    request = client.get(
        f"{CLUSTERS}/{cluster['cluster_id']}/members",
        params={
            "profile_marker": cluster["embedding_profile_marker"],
        },
    )
    assert request.status_code == (401 if change == "session" else 404)
    assert "合成表达" not in request.text


@pytest.mark.parametrize("disable", [True, False])
def test_workbench_list_discards_changed_situation_before_return(
    workbench, monkeypatch: pytest.MonkeyPatch, disable: bool
) -> None:
    rig, _display, client = workbench
    key = rig.add(1)
    client.cookies.set(SESSION_COOKIE, rig.web.sessions.create())
    identify = rig.language.workbench_ids

    def identify_then_change(kind, keys):
        found = identify(kind, keys)
        assert rig.language.update_entry(
            EXPRESSION, key, None if disable else LanguageContent("新表达", "新情景"), not disable
        )
        return found

    monkeypatch.setattr(rig.language, "workbench_ids", identify_then_change)
    response = client.get(CLUSTERS)
    assert response.status_code == 409
    assert "合成情景" not in response.text


def test_workbench_without_index_filters_before_paging_and_rechecks_members(tmp_path: Path) -> None:
    rig = VectorRig(tmp_path)
    try:
        app = build_web_app(
            config=rig.web.config,
            auth=rig.web.auth,
            channel=WebChannel(FakeHeartbeat()),
            stores=WebStoreDeps(
                session_store=rig.web.sessions,
                timeline_db=rig.web.timeline,
                resource_language=rig.language,
            ),
        )
        with TestClient(app) as client:
            client.cookies.set(SESSION_COOKIE, rig.web.sessions.create())
            assert not client.get(CLUSTERS).json()["index_exists"]
            assert client.get(VECTORS).json() == {"success": True, "state": "empty", "items": []}
            assert client.get(PROGRESS).json() == {
                "status": "disabled",
                "completed": 0,
                "total": 0,
                "percent": 0,
            }
            keys = [
                rig.language.add_entry(EXPRESSION, LanguageContent(style, situation))
                for style, situation in (
                    ("一路顺风", "出发"),
                    ("来了", "当朋友到达时"),
                    ("欢迎", "朋友到达的时候"),
                    ("Hello", "朋友到达"),
                    ("好梦", "睡前"),
                    ("晚安", "睡前"),
                )
            ]
            first = client.get(CLUSTERS, params={"limit": 1}).raise_for_status().json()
            assert first["total_clusters"] == 3 and first["sample_count"] == 6
            assert first["next_offset"] == 1
            [group] = first["clusters"]
            assert group["size"] == 3
            assert group["situation"] == "当朋友到达时"
            assert not group["members"]
            page = client.get(CLUSTERS, params={"multi_only": True, "offset": 1, "limit": 1}).json()
            assert page["total_clusters"] == 2 and page["sample_count"] == 5
            assert page["next_offset"] is None and page["clusters"][0]["situation"] == "睡前"
            for search in (" HELLO ", "朋友到达", group["embedding_profile_marker"][:12]):
                result = client.get(CLUSTERS, params={"search": search, "multi_only": True}).json()
                assert result["clusters"] == [group] and result["sample_count"] == 3
            number = client.get(CLUSTERS, params={"search": str(group["cluster_id"])}).json()
            assert group in number["clusters"]
            empty = client.get(CLUSTERS, params={"search": "一路", "multi_only": True}).json()
            assert empty["index_exists"] and not empty["clusters"] and not empty["sample_count"]
            path = f"{CLUSTERS}/{group['cluster_id']}/members"
            params = {"profile_marker": group["embedding_profile_marker"], "limit": 1}
            members = client.get(path, params=params).raise_for_status().json()
            assert members["total_members"] == 3 and members["next_offset"] == 1
            assert len(members["data"]) == 1
            assert (
                client.get(
                    path, params=params, headers={"Sec-Fetch-Site": "cross-site"}
                ).status_code
                == 403
            )
            assert rig.language.update_entry(EXPRESSION, keys[2], None, False)
            assert rig.language.set_removed(EXPRESSION, [keys[3]], True)
            assert client.get(path, params=params).status_code == 404
            assert client.get(CLUSTERS).json()["sample_count"] == 4
            assert client.get(LEGACY_CLUSTERS).json()["items"] == []
    finally:
        rig.web.close()


def test_usage_groups_keep_workbench_and_recall_permissions_distinct(
    workbench, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig, display, client = workbench
    client.cookies.set(SESSION_COOKIE, rig.web.sessions.create())
    keys = [
        rig.language.add_entry(EXPRESSION, LanguageContent(style, situation))
        for style, situation in (
            ("Welcome", "greet arriving friends"),
            ("Hello", "greet arriving visitors"),
            ("Bye", "farewell"),
            ("Old", "greet arriving family"),
            ("Disabled", "farewell"),
        )
    ]
    entries = sorted(rig.language.expression_pool(), key=lambda entry: entry.entry_key)
    near, far = (1.0, 0.0), (0.0, 1.0)
    rig.index.publish(PREVIOUS, entries, (near, far, far, near, far))
    rig.index.publish(ACTIVE, entries, (near, near, far, near, far))
    assert rig.language.update_entry(
        EXPRESSION, keys[3], LanguageContent("Changed", "greet arriving family"), None
    )
    assert rig.language.update_entry(EXPRESSION, keys[4], None, False)
    rig.language.add_entry(EXPRESSION, LanguageContent("Unindexed", "farewell"))
    pool = rig.language.expression_candidates(None)
    indexed = rig.index.indexed(ACTIVE, pool)
    assert [item.entry.text for item in indexed] == ["Welcome", "Hello", "Bye"]
    labels = usage_labels(indexed)
    assert labels["greet arriving friends"] == labels["greet arriving visitors"]
    assert len(usage_groups(pool, labels)) == 3
    assert len(usage_groups(pool, usage_labels(rig.index.indexed(PREVIOUS, pool)))) == 4

    monkeypatch.setattr(language_matching, "choice", Random(7).choice)
    draws = {}
    for rerank in (True, False):
        ordered = rank_expressions(indexed, near, 5, usage_draws=draws, rerank_pool=rerank)
        assert [entry.text for entry in ordered] == ["Hello", "Bye"]

    assert display.access(frozenset()) == {}
    assert client.get(LEGACY_CLUSTERS).json()["items"] == []
    page = client.get(CLUSTERS).raise_for_status().json()
    assert page["sample_count"] == 5
    assert [group["size"] for group in page["clusters"]] == [2, 2, 1]
    version, _ = display.selection(keys[0], frozenset())
    assert version and display.set_grant(keys[0], version, frozenset(), lambda: True)
    [allowed] = client.get(LEGACY_CLUSTERS).raise_for_status().json()["items"]
    assert (allowed["title"], allowed["count"]) == ("Welcome", 1)
    assert client.get(CLUSTERS).json() == page
    assert not rig.requests


def test_workbench_reuses_current_vectors_and_rejects_stale_markers(
    workbench, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig, _display, client = workbench
    client.cookies.set(SESSION_COOKIE, rig.web.sessions.create())
    rig.language.add_entry(EXPRESSION, LanguageContent("来啦", "开心欢迎朋友"))
    key = rig.language.add_entry(EXPRESSION, LanguageContent("好久不见", "高兴欢迎朋友"))
    entries = rig.language.expression_pool()
    rig.index.publish(PREVIOUS, entries, ((1.0, 0.0), (1.0, 0.0)))
    assert client.get(CLUSTERS).json()["total_clusters"] == 2
    rig.index.publish(ACTIVE, entries, ((1.0, 0.0), (1.0, 0.0)))
    snapshots = 0
    read = rig.index._read_snapshot_from_connection

    def counted(*args):
        nonlocal snapshots
        snapshots += 1
        return read(*args)

    monkeypatch.setattr(rig.index, "_read_snapshot_from_connection", counted)
    [cluster] = client.get(CLUSTERS).json()["clusters"]
    assert cluster["size"] == 2
    path = f"{CLUSTERS}/{cluster['cluster_id']}/members"
    params = {"profile_marker": cluster["embedding_profile_marker"]}
    assert client.get(path, params=params).json()["total_members"] == 2
    assert snapshots == 1
    assert rig.language.update_entry(
        EXPRESSION, key, LanguageContent("很久不见", "高兴欢迎朋友"), None
    )
    assert client.get(path, params=params).status_code == 404
    assert client.get(CLUSTERS).json()["total_clusters"] == 2
    assert not rig.requests


def test_workbench_vector_progress_reads_live_coverage_and_actual_build(workbench) -> None:
    rig, _display, client = workbench
    rig.add(1)
    (first,) = rig.language.entries(EXPRESSION)
    rig.index.publish(PREVIOUS, [first], ((1.0, 0.0),))
    rig.add(2)
    client.cookies.set(SESSION_COOKIE, rig.web.sessions.create())
    spaces = client.get(VECTORS).raise_for_status().json()
    assert spaces["success"] and spaces["target_space_id"] == ACTIVE
    current, previous = spaces["items"]
    assert current["vector_count"] == current["size_bytes"] == 0
    assert current["embedding_fingerprint"] == {"hash": ACTIVE}
    assert previous == {
        "space_id": PREVIOUS,
        "state": "saved",
        "can_delete": False,
        "embedding_fingerprint": {"hash": PREVIOUS, "dimension": 2},
        "vector_count": 1,
        "size_bytes": len(b"[1.0, 0.0]"),
        "last_used_at": None,
    }
    assert client.get(PROGRESS).json() == {
        "status": "pending",
        "completed": 0,
        "total": 2,
        "percent": 0,
    }
    rig.wait = True
    try:
        backfill = client.post(SPACES + "/backfill", headers=ORIGIN, json={"space": ACTIVE})
        assert backfill.status_code == 202
        assert rig.started.wait(2)
        assert client.get(PROGRESS).json()["status"] == "running"
        assert client.get(VECTORS).json()["items"][0]["state"] == "syncing"
    finally:
        rig.release.set()
    assert _finished(client, "written")["written"] == 2
    assert client.get(PROGRESS).json() == {
        "status": "completed",
        "completed": 2,
        "total": 2,
        "percent": 100,
    }
    assert client.get(VECTORS).json()["items"][0]["vector_count"] == 2
