"""学习页原请求形状与实际持久状态。"""

from contextlib import closing
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from sqlite3 import connect

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from aureus.channels import WebChannel
from aureus.common import LanguageConfig, ManualClock
from aureus.heartbeat import MessageRoute, Perception, TrustLevel
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.memory import LanguageContent, LanguageKind
from aureus.memory.language_matching import JargonStatus
from aureus.timeline import VisibilityScope
from aureus.web.app_context import WebServiceDeps, WebStoreDeps
from aureus.web.server import SESSION_COOKIE
from tests.web.app_builder import build_web_app
from tests.web.test_expression_vector_api import VectorRig
from tests.web.test_expression_workbench_alias_api import _add_source
from tests.web.test_learning_workbench_api import _client
from tests.web.test_server import FakeHeartbeat


def test_legacy_expression_preview_and_selected_import(tmp_path: Path) -> None:
    client, _, scopes = _client(tmp_path)
    source = tmp_path / "legacy.db"
    with closing(connect(source)) as database, database:
        database.execute("CREATE TABLE expression (chat_id TEXT, situation TEXT, style TEXT)")
        database.executemany(
            "INSERT INTO expression VALUES (?, ?, ?)",
            [
                ("source-a", "庆祝", "到终点啦"),
                ("other", "出发", "冲呀"),
            ],
        )
    path = "/api/webui/expression/legacy-import"
    with client:
        assert client.post(path + "/preview").status_code == 422
        preview = (
            client.post(path + "/preview-file", files={"file": (source.name, source.read_bytes())})
            .raise_for_status()
            .json()
        )
        assert (preview["total_count"], preview["matched_count"], preview["unmatched_count"]) == (
            2,
            1,
            1,
        )
        matched, other = preview["groups"]
        assert matched["matched_sessions"] == [
            {"session_id": "source-a", "chat_name": scopes["source-a"]}
        ]
        assert other == {
            "old_chat_id": "other",
            "expression_count": 1,
            "platform": None,
            "target_id": None,
            "chat_type": None,
            "matched_session_id": None,
            "matched_chat_name": None,
            "matched": False,
            "matched_sessions": [],
        }
        body = {
            "db_path": preview["db_path"],
            "mappings": [{"old_chat_id": "source-a", "target_chat_id": "source-a"}],
        }
        receipt = client.post(path + "/import", json=body).raise_for_status().json()
        assert receipt == {
            "success": True,
            "message": "旧版表达已导入。",
            "imported_count": 1,
            "skipped_count": 0,
            "failed_count": 0,
            "ignored_group_count": 1,
        }
        assert client.post(path + "/import", json=body).status_code == 409


@pytest.mark.parametrize("kind", list(LanguageKind))
def test_language_workbench_read_and_download_contract(tmp_path: Path, kind: LanguageKind) -> None:
    client, service, _ = _client(tmp_path)
    assert service.language is not None
    service.language.add_entry(kind, LanguageContent("合成资料", "合成义项"))
    path = f"/api/webui/{kind}"
    with client:
        assert client.get(path + "/groups").json() == {"success": True, "data": [], "groups": []}
        assert client.post(path + "/clear", json={}).status_code == 409
        assert client.get(path + "/chats").json()["data"] == service.language_chats(kind)
        [expected] = service.language_payloads(kind)
        assert client.get(path + "/list").json()["data"] == [expected]
        assert client.get(f"{path}/{expected['id']}").json() == {"success": True, "data": expected}
        exported = client.post(path + "/export", json={"ids": [expected["id"]]})
        assert exported.headers["cache-control"] == "no-store"
        field = "expressions" if kind == LanguageKind.EXPRESSION else "jargons"
        assert exported.json()[field] == service.export_language(kind, [expected["id"]])


def test_summary_fields_follow_clock_and_current_records(tmp_path: Path) -> None:
    client, service, scopes = _client(tmp_path)
    clock = service.clock
    assert isinstance(clock, ManualClock)
    with client:
        summary = "/api/webui/expression/stats/summary"
        assert client.get(summary).raise_for_status().json()["data"]["recent_7days"] == 0
        client.post(
            "/api/webui/expression/",
            json={
                "style": "旧说法",
                "situation": "庆祝",
                "chat_id": "source-a",
            },
        ).raise_for_status()
        clock.advance(timedelta(days=7))
        assert client.get(summary).raise_for_status().json()["data"]["recent_7days"] == 1
        clock.advance(timedelta(seconds=1))
        client.post(
            "/api/webui/expression/",
            json={
                "style": "新说法",
                "situation": "庆祝",
                "chat_id": "source-b",
            },
        ).raise_for_status()
        stats = client.get("/api/webui/expression/stats/summary").json()["data"]
        assert stats["total"] == 2 and stats["recent_7days"] == 1
        assert stats["chat_count"] == 2
        assert stats["top_chats"] == {"source-a": 1, "source-b": 1}
        del scopes["source-a"]
        stats = client.get("/api/webui/expression/stats/summary").json()["data"]
        assert stats["total"] == 2 and stats["recent_7days"] == 1
        assert stats["top_chats"] == {"source-a": 1, "source-b": 1}
        client.post(
            "/api/webui/jargon/",
            json={
                "content": "合成词",
                "meaning": "表示完成",
                "session_id": "source-b",
            },
        ).raise_for_status()
        stats = client.get("/api/webui/jargon/stats/summary").json()["data"]
        assert stats["confirmed_jargon"] == stats["manual_jargon"] == 1
        assert stats["confirmed_not_jargon"] == stats["pending"] == 0
        assert stats["complete_count"] == stats["chat_count"] == 1
        assert stats["global_count"] == 1


@pytest.mark.parametrize("change", ["none", "source", "session"])
def test_json_classification_uses_global_corpus_and_rechecks_session(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    session_active = True
    client, service, scopes = _client(tmp_path, session_is_active=lambda: session_active)
    assert service.language is not None
    classify = service.language.classify_jargons

    def classify_after_access_change(*args, **kwargs):
        nonlocal session_active
        if change == "source":
            del scopes["source-b"]
        elif change == "session":
            session_active = False
        return classify(*args, **kwargs)

    monkeypatch.setattr(service.language, "classify_jargons", classify_after_access_change)
    with client:
        jargon = (
            client.post(
                "/api/webui/jargon/",
                json={
                    "content": "合成词",
                    "meaning": "表示完成",
                    "session_id": "source-b",
                },
            )
            .raise_for_status()
            .json()["data"]
        )
        path = "/api/webui/jargon/batch/set-jargon"
        payload = {"ids": [jargon["id"]], "is_jargon": False}
        assert client.post(path, params=payload).status_code == 422
        [unchanged] = service.language.entries(LanguageKind.JARGON)
        assert unchanged.jargon_status == JargonStatus.CONFIRMED
        result = client.post(path, json=payload)
        if change == "session":
            assert result.status_code == 404, result.text
        else:
            assert result.status_code == 200, result.text
            assert result.json()["changed"] == 1
            stats = client.get("/api/webui/jargon/stats/summary").json()["data"]
            assert stats["confirmed_not_jargon"] == 1
        rows = service.language.entries(LanguageKind.JARGON, include_disabled=True)
        assert rows[0].jargon_status == (
            JargonStatus.CONFIRMED if change == "session" else JargonStatus.NON_JARGON
        )
        if change != "session":
            [candidate] = service.language.entries(LanguageKind.JARGON)
            assert candidate.jargon_status == JargonStatus.NON_JARGON
            assert candidate.detail == "表示完成" and candidate.can_reference_jargon()


@pytest.mark.parametrize("registered", [False, True], ids=["unregistered", "registered"])
def test_single_emoji_delete_is_same_store_reversible_removal(
    tmp_path: Path, registered: bool
) -> None:
    client, service, _scopes = _client(tmp_path)
    assert service.emojis is not None
    with Image.new("RGB", (8, 8), "orange") as image, BytesIO() as buffer:
        image.save(buffer, "PNG")
        original = buffer.getvalue()
    with client:
        uploaded = client.post(
            "/api/webui/emoji/upload",
            files={
                "file": ("not-a-trusted-path.png", original, "image/png"),
            },
            data={"description": "庆祝"},
        )
        uploaded.raise_for_status()
        digest = uploaded.json()["digest"]
        assert uploaded.json()["registered"] is False
        listing = "/api/webui/emoji/list"
        [row] = client.get(listing).raise_for_status().json()["data"]
        detail = f"/api/webui/emoji/{row['id']}"
        assert row["emoji_hash"] == digest and row["is_registered"] is False
        if registered:
            client.post(f"{detail}/register").raise_for_status()
        expected_sendable = original if registered else None
        assert service.emojis.read_sendable(digest) == expected_sendable

        assert client.delete(detail).status_code == 200
        assert service.emojis.read_sendable(digest) is None
        assert service.emojis.read_media(digest) == original

        assert service.emojis.set_removed([row["entry_key"]], False)
        assert service.emojis.read_media(digest) == original
        assert service.emojis.read_sendable(digest) == expected_sendable
        if not registered:
            client.post(f"{detail}/register").raise_for_status()
            assert service.emojis.read_sendable(digest) == original


@pytest.mark.parametrize(
    ("legacy_learning_enabled", "recall_enabled"),
    [
        (None, True),
        (False, True),
        (True, True),
        (False, False),
    ],
)
def test_chat_targets_use_runtime_language_settings_and_current_scope(
    tmp_path: Path,
    legacy_learning_enabled: bool | None,
    recall_enabled: bool,
) -> None:
    rig = VectorRig(tmp_path)
    try:
        allowed = _add_source(rig, "allowed")
        hidden = _add_source(rig, "hidden")
        rig.allowed.remove(hidden)
        key = allowed.language_scope_key()
        for kind in (LanguageKind.EXPRESSION, LanguageKind.JARGON):
            rig.language.add_entry(
                kind,
                LanguageContent("合成资料", "合成义项"),
                origin_scope=key,
                recorded_at=rig.web.clock.now(),
            )
        configuration = {"recall_enabled": recall_enabled}
        if legacy_learning_enabled is not None:
            configuration["learning_enabled"] = legacy_learning_enabled
        app = build_web_app(
            config=rig.web.config,
            auth=rig.web.auth,
            channel=WebChannel(FakeHeartbeat()),
            clock=rig.web.clock,
            stores=WebStoreDeps(
                session_store=rig.web.sessions,
                timeline_db=rig.web.timeline,
                resource_language=rig.language,
                inbox_store=rig.inbox,
            ),
            services=WebServiceDeps(
                allows_inbox_conversation=rig.allowed.__contains__,
                learning_language_config=LanguageConfig.model_validate(configuration),
            ),
        )
        with TestClient(app) as client:
            client.cookies.set(SESSION_COOKIE, rig.web.sessions.create())
            summary = client.get("/api/webui/expression/stats/summary").raise_for_status().json()
            assert summary["data"]["recent_7days"] == 1
            chats = client.get("/api/webui/expression/chats").raise_for_status().json()["data"]
            assert chats == client.get("/api/webui/expression/chat-targets").json()["data"]
            assert {row["platform"] for row in chats} == {"web", "terminal", "qq"}
            assert all(row["enable_learning"] is True for row in chats)
            assert all(row["use_expression"] == recall_enabled for row in chats)
            (group,) = [row for row in chats if row["platform"] == "qq"]
            assert group == {
                "chat_id": key,
                "session_id": key,
                "chat_name": "合成群 allowed",
                "platform": "qq",
                "account_id": "bot",
                "target_id": "allowed",
                "is_group": True,
                "enable_learning": True,
                "use_expression": recall_enabled,
                "expression_count": 1,
                "jargon_count": 0,
            }
            jargon = client.get("/api/webui/jargon/chats").json()["data"]
            assert next(row for row in jargon if row["session_id"] == key)["jargon_count"] == 1
            rig.allowed.clear()
            assert all(
                row["platform"] != "qq"
                for row in client.get("/api/webui/expression/chat-targets").json()["data"]
            )
    finally:
        rig.web.close()


def test_jargon_page_resolves_only_current_visible_source_names(tmp_path: Path) -> None:
    rig = VectorRig(tmp_path)
    try:
        allowed = _add_source(rig, "allowed")
        private = Perception(
            "qq",
            "synthetic-speaker",
            "合成私有感知",
            VisibilityScope.PRIVATE,
            TrustLevel.VERIFIED_CONTACT,
            MessageRoute("bot", "group", "private", "1"),
        )
        rig.inbox.add(private, conversation_name="不应显示的名称")
        hidden = ConversationKey.from_perception(private)
        rig.allowed.add(hidden)
        visible_scope = allowed.language_scope_key()
        not_canonical = visible_scope.replace(",", ", ")
        for word, scope in (
            ("可见", visible_scope),
            ("不可见", hidden.language_scope_key()),
            ("非规范", not_canonical),
            ("本机", '["web","local"]'),
        ):
            rig.language.add_entry(
                LanguageKind.JARGON,
                LanguageContent(word, "合成义项"),
                origin_scope=scope,
                recorded_at=rig.web.clock.now(),
            )
        checked = []

        def permits(key: ConversationKey) -> bool:
            checked.append(key)
            return key in rig.allowed

        app = build_web_app(
            config=rig.web.config,
            auth=rig.web.auth,
            channel=WebChannel(FakeHeartbeat()),
            clock=rig.web.clock,
            stores=WebStoreDeps(
                session_store=rig.web.sessions,
                timeline_db=rig.web.timeline,
                resource_language=rig.language,
                inbox_store=rig.inbox,
            ),
            services=WebServiceDeps(
                allows_inbox_conversation=permits,
            ),
        )
        with TestClient(app) as client:
            client.cookies.set(SESSION_COOKIE, rig.web.sessions.create())
            path = "/api/webui/jargon/list"
            params = {"page_size": 1, "sort_by": "time_asc"}
            page = client.get(path, params=params).raise_for_status().json()
            assert (page["total"], page["page"], page["page_size"]) == (4, 1, 1)
            [first] = page["data"]
            assert first["chat_name"] == "合成群 allowed" and checked == [allowed]
            rig.allowed.remove(allowed)
            [revoked] = client.get(path, params=params).raise_for_status().json()["data"]
            assert revoked == {**first, "chat_name": "", "chat_names": []}
            params = {"page_size": 20, "sort_by": "time_asc"}
            response = client.get(path, params=params).raise_for_status().json()
            assert [row["chat_name"] for row in response["data"]] == ["", "", "", "网页私聊"]
    finally:
        rig.web.close()


@pytest.mark.parametrize("kind", list(LanguageKind))
def test_list_merges_singular_and_repeated_source_aliases(
    tmp_path: Path, kind: LanguageKind
) -> None:
    client, service, _ = _client(tmp_path)
    assert service.language is not None
    sources = ("a", "b", "c", "d", "e", "f")
    for source in (*sources, "other"):
        service.language.add_entry(
            kind,
            LanguageContent(source, "meaning"),
            origin_scope=source,
            recorded_at=service.clock.now(),
        )
    with client:
        response = (
            client.get(
                f"/api/webui/{kind}/list",
                params={
                    "chat_id": "a",
                    "session_id": "b",
                    "chat_ids": ["c", "d", ""],
                    "session_ids": ["e", "f", "a"],
                },
            )
            .raise_for_status()
            .json()
        )
    field = "chat_id" if kind == LanguageKind.EXPRESSION else "session_id"
    assert response["total"] == len(sources)
    assert {row[field] for row in response["data"]} == set(sources)


@pytest.mark.parametrize("kind", list(LanguageKind))
def test_list_query_errors_follow_declared_field_order(tmp_path: Path, kind: LanguageKind) -> None:
    client, _, _ = _client(tmp_path)
    invalid = {
        "page": "0",
        "page_size": "101",
        "search": "a" * 201,
        "sort_by": "unknown",
        "is_jargon": "",
        "is_global": "invalid",
        "is_complete": "2",
        "removed": "null",
    }
    with client:
        response = client.get(f"/api/webui/{kind}/list", params=dict(reversed(invalid.items())))
    assert response.status_code == 422
    assert [error["loc"] for error in response.json()["detail"]] == [
        ["query", field] for field in invalid
    ]
