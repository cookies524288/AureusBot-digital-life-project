"""原工作台契约通过同一资料库进入真实语言与表情读侧。"""

import json
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from sqlite3 import Connection, connect

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from PIL import Image

import aureus.common.sqlite as sqlite_module
import aureus.memory.language as language_module
from aureus.common import ManualClock
from aureus.core.embedding_progress import EmbeddingProgress
from aureus.core.model_runtime import ModelRuntime
from aureus.memory import (
    EmojiStore,
    EmojiTags,
    LanguageContent,
    LanguageKind,
    LanguageProposal,
    LanguageStore,
)
from aureus.memory.language import LanguagePackageRow, LanguageSample
from aureus.memory.language_import import EXPRESSION_TABLE, ImportedLanguageRow
from aureus.memory.language_matching import ExpressionReviewStatus
from aureus.organs import KeyResolver, OrganBus, OrganRequest, OrganResponse
from aureus.timeline import TimelineDatabase
from aureus.web.learning_workbench_api import register_learning_workbench_routes
from aureus.web.learning_workbench_service import LearningWorkbench
from aureus.web.text_learning import register_text_learning_routes


def _client(
    tmp_path: Path, *, session_is_active: Callable[[], bool] = lambda: True
) -> tuple[TestClient, LearningWorkbench, dict[str, str]]:
    clock = ManualClock(datetime(2026, 11, 24, tzinfo=UTC))
    database = tmp_path / "shared.db"
    language = LanguageStore(database)
    language.open()
    emojis = EmojiStore(database, tmp_path / "media", clock)
    emojis.open()
    scopes = {"source-a": "合成来源甲", "source-b": "合成来源乙"}
    service = LearningWorkbench(language, emojis, clock, lambda: dict(scopes))

    async def ready(request: Request) -> str:
        if request.cookies.get("session") != "fixture":
            raise HTTPException(401)
        return "fixture"

    async def extract(request: OrganRequest) -> OrganResponse:
        assert request.organ_id == "summarizer"
        assert request.context["task"] == "text_learning_expression"
        return OrganResponse(
            request.organ_id,
            json.dumps(
                {
                    "candidates": [
                        {"title": "庆祝", "description": "月兔冲线", "source_id": 1},
                        {"title": "庆祝", "description": "月兔冲线", "source_id": 1},
                    ]
                }
            ),
        )

    def origin(request: Request) -> bool:
        return request.headers.get("origin") == "http://testserver"

    def active(token: str) -> bool:
        return token == "fixture" and session_is_active()

    app = FastAPI()
    register_learning_workbench_routes(app, service, ready, origin, active)
    register_text_learning_routes(app, ready, origin, active, extract)
    client = TestClient(app)
    client.cookies.set("session", "fixture")
    client.headers["Origin"] = "http://testserver"
    return client, service, scopes


def _trace_language_sql(monkeypatch: pytest.MonkeyPatch, trace: Callable[[str], None]) -> None:
    open_connection = sqlite_module.open_connection

    def traced_connection(
        db_path: Path,
        *,
        read_only: bool = False,
        busy_timeout: float | None = None,
        create: bool = True,
    ) -> Connection:
        connection = open_connection(
            db_path, read_only=read_only, busy_timeout=busy_timeout, create=create
        )
        connection.set_trace_callback(trace)
        return connection

    monkeypatch.setattr(language_module, "open_connection", traced_connection)
    monkeypatch.setattr(sqlite_module, "open_connection", traced_connection)


def test_expression_crud_ids_paging_restart_and_source_filter_only(tmp_path: Path) -> None:
    client, service, scopes = _client(tmp_path)
    prefix = "/api/webui/expression"
    with client:
        created = client.post(
            prefix + "/",
            json={
                "situation": "庆祝",
                "style": "月兔冲线",
                "chat_id": "source-a",
            },
        )
        assert created.status_code == 200, created.text
        entry = created.json()["data"]
        identifier = entry["id"]
        assert entry["create_date"] == service.clock.now().timestamp()
        assert entry["checked"] is False
        assert service.language is not None
        assert "月兔冲线" in service.language.expression_reference(
            "庆祝", "庆祝", (), "fixture", conversation_key="source-b"
        )
        client.post(prefix + "/", json={"situation": "庆祝", "style": "第二条"})
        page = client.get(prefix + "/list", params={"page_size": 1}).json()
        assert page["total"] == 2 and len(page["data"]) == 1
        filtered = client.get(prefix + "/list", params={"chat_id": "source-a"}).json()
        assert filtered["total"] == 1 and filtered["data"][0]["id"] == identifier
        assert client.patch(prefix + f"/{identifier}", json={"style": "月兔起飞"}).is_success
        assert client.get(prefix + f"/{identifier}").json()["data"]["style"] == "月兔起飞"
        restarted = LanguageStore(tmp_path / "shared.db")
        restarted.open()
        assert restarted.resolve_workbench_ids(LanguageKind.EXPRESSION, [identifier]) == {
            identifier: entry["entry_key"]
        }
        del scopes["source-a"]
        assert client.get(prefix + f"/{identifier}").status_code == 200
        assert (
            client.patch(prefix + f"/{identifier}", json={"style": "跨群维护"}).status_code == 200
        )
        assert client.get(prefix + "/list", params={"chat_id": "source-a"}).json()["total"] == 1
        scopes["source-a"] = "重新授权"
        assert client.delete(prefix + f"/{identifier}").is_success
        assert client.get(prefix + f"/{identifier}").status_code == 404
        removed = client.get(prefix + "/list", params={"removed": True}).json()
        assert removed["data"][0]["id"] == identifier
        assert service.language.set_removed(LanguageKind.EXPRESSION, [entry["entry_key"]], False)
        assert client.get(prefix + f"/{identifier}").is_success


def test_manual_language_duplicate_returns_422_with_chinese_message(tmp_path: Path) -> None:
    client, _service, _scopes = _client(tmp_path)
    with client:
        expression = client.post(
            "/api/webui/expression/",
            json={"situation": "庆祝 跑步", "style": "月兔冲线", "chat_id": "source-a"},
        )
        assert expression.status_code == 200, expression.text
        duplicate_expression = client.post(
            "/api/webui/expression/",
            json={"situation": " 庆祝   跑步 ", "style": " 月兔冲线 ", "chat_id": "source-a"},
        )
        assert duplicate_expression.status_code == 422
        assert duplicate_expression.json() == {"detail": "这条表达/黑话已经存在。"}

        jargon = client.post("/api/webui/jargon/", json={"content": "月兔 GO", "meaning": "出发"})
        assert jargon.status_code == 200, jargon.text
        duplicate_jargon = client.post(
            "/api/webui/jargon/", json={"content": " 月兔   go ", "meaning": "出发"}
        )
        assert duplicate_jargon.status_code == 422
        assert duplicate_jargon.json() == {"detail": "这条表达/黑话已经存在。"}


def test_disabled_language_statistics_count_global_entries(tmp_path: Path) -> None:
    client, _service, scopes = _client(tmp_path)
    expression = client.post(
        "/api/webui/expression/",
        json={"situation": "庆祝", "style": "月兔冲线", "chat_id": "source-a"},
    )
    jargon = client.post(
        "/api/webui/jargon/",
        json={"content": "月兔 GO", "meaning": "出发", "session_id": "source-a"},
    )
    assert expression.status_code == jargon.status_code == 200
    expression_id = expression.json()["data"]["id"]
    jargon_id = jargon.json()["data"]["id"]
    assert client.patch(
        f"/api/webui/expression/{expression_id}", json={"is_enabled": False}
    ).is_success
    assert client.patch(f"/api/webui/jargon/{jargon_id}", json={"is_enabled": False}).is_success

    expression_stats = client.get("/api/webui/expression/stats/summary").json()["data"]
    jargon_stats = client.get("/api/webui/jargon/stats/summary").json()["data"]
    assert expression_stats["disabled_count"] == 1
    assert jargon_stats["disabled_count"] == 1

    del scopes["source-a"]
    expression_stats = client.get("/api/webui/expression/stats/summary").json()["data"]
    jargon_stats = client.get("/api/webui/jargon/stats/summary").json()["data"]
    assert expression_stats["disabled_count"] == 1
    assert jargon_stats["disabled_count"] == 1


def test_restore_expression_with_empty_legacy_situation(tmp_path: Path) -> None:
    client, service, _ = _client(tmp_path)
    store = service.language
    assert store is not None
    kind = LanguageKind.EXPRESSION
    store.observe(
        [LanguageSample("fixture:1", 1, "person:test", "早安")],
        [LanguageProposal(kind, "早安", "打招呼", (1,))],
    )
    with closing(connect(tmp_path / "shared.db")) as connection, connection:
        connection.execute("UPDATE language_entries SET detail = '', detail_key = ''")
    assert store.disable_unused(kind, 1, service.clock.now()) == 1
    prefix = "/api/webui/expression"
    with client:
        [row] = client.get(prefix + "/list").json()["data"]
        restored = client.patch(prefix + f"/{row['id']}", json={"is_enabled": True})
        assert restored.status_code == 200, restored.text
        assert restored.json()["data"]["is_enabled"]
        assert restored.json()["data"]["situation"] == ""
        assert store.disable_unused(kind, 1, service.clock.now()) == 0


def test_expression_list_filters_and_pages_all_authoritative_sources_in_sql(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, service, scopes = _client(tmp_path)
    store = service.language
    assert store is not None
    kind = LanguageKind.EXPRESSION
    timeline = TimelineDatabase(tmp_path / "shared.db", service.clock)
    timeline.open()
    timeline.close()
    sample = LanguageSample("synthetic:1", 1, "person:test", "Straße 观察说法")
    store.observe([sample], [LanguageProposal(kind, "Straße 观察说法", "庆祝", (1,))])
    store.observe_extraction(
        kind,
        "source-b",
        [sample],
        {1: sample.content},
        [LanguageProposal(kind, "观察说法", "Straße 在线场景", (1,))],
    )
    store.publish(
        "合成实例",
        "fixture",
        {EXPRESSION_TABLE: 2},
        [
            ImportedLanguageRow(
                EXPRESSION_TABLE, "旧行", {}, "received", text="Straße 历史说法", detail="旧场景"
            ),
            ImportedLanguageRow(EXPRESSION_TABLE, "待处理", {}, "pending", text="Straße 不可见"),
        ],
    )
    mapped = LanguagePackageRow(
        LanguageContent("Straße 包记录", "包场景"), 1, "测试", '{"checked":true}'
    )
    pending = LanguagePackageRow(LanguageContent("Straße 待映射", "待映射场景"), 1, "测试", "[]")
    assert store.save_package(kind, [mapped, pending]) == 2
    assert (
        store.package_scope(
            kind, f"package:{mapped.digest}", ["source-b", "source-a"], confirm=True
        )
        == ()
    )
    manual = store.add_entry(
        kind,
        LanguageContent("旧原文", "手写场景"),
        origin_scope="source-a",
        recorded_at=service.clock.now(),
    )
    assert store.update_entry(kind, manual, LanguageContent("Straße 100%", "新场景"), False)
    assert (
        store.review_expressions([manual], ExpressionReviewStatus.APPROVED, "", service.clock.now())
        == 1
    )
    removed_key = store.add_entry(kind, LanguageContent("Straße 已移除", "旧场景"))
    assert store.set_removed(kind, [removed_key], True)
    old_id = store.workbench_ids(kind, [manual])[manual]

    def forbidden(*_args: object, **_kwargs: object) -> None:
        pytest.fail("表达列表不能装载全部权威条目或全部工作台 payload")

    statements: list[str] = []
    monkeypatch.setattr(service, "language_payloads", forbidden)
    monkeypatch.setattr(store, "entries", forbidden)
    monkeypatch.setattr(store, "_catalog_entries", forbidden)
    _trace_language_sql(monkeypatch, statements.append)
    endpoint = "/api/webui/expression/list"
    with client:
        pages = []
        for page_number, expected_writes in enumerate((1, 0, 0), start=1):
            statements.clear()
            pages.append(
                client.get(
                    endpoint, params={"page": page_number, "page_size": 2, "search": "STRASSE"}
                )
                .raise_for_status()
                .json()
            )
            assert any("SELECT count(*) FROM matched" in query for query in statements)
            assert any(f"LIMIT 2 OFFSET {2 * (page_number - 1)}" in query for query in statements)
            assert statements.count("BEGIN IMMEDIATE") == expected_writes
            assert sum("INSERT INTO learning_workbench_ids" in query for query in statements) == (
                expected_writes
            )
        assert [page["total"] for page in pages] == [6, 6, 6]
        assert [len(page["data"]) for page in pages] == [2, 2, 2]
        rows = [row for page in pages for row in page["data"]]
        assert [row["id"] for row in rows] == sorted({row["id"] for row in rows}, reverse=True)
        assert {row["style"] for row in rows} == {
            "Straße 观察说法",
            "观察说法",
            "Straße 历史说法",
            "Straße 包记录",
            "Straße 待映射",
            "Straße 100%",
        }
        by_style = {row["style"]: row for row in rows}
        assert by_style["Straße 历史说法"]["entry_key"] == json.dumps(
            [EXPRESSION_TABLE, "合成实例", "旧行"], separators=(",", ":")
        )
        assert not by_style["Straße 待映射"]["is_enabled"]
        assert by_style["Straße 待映射"]["chat_name"] == "共享资料"
        assert by_style["Straße 包记录"]["chat_id"] == "source-a"
        assert by_style["Straße 包记录"]["is_enabled"] and by_style["Straße 包记录"]["checked"]
        edited = by_style["Straße 100%"]
        assert edited["id"] == old_id and not edited["is_enabled"] and edited["checked"]
        assert edited["situation"] == "新场景"
        assert edited["create_date"] == service.clock.now().timestamp()

        filtered = client.get(endpoint, params={"chat_id": "source-a", "search": "%"}).json()
        assert filtered["total"] == 1 and filtered["data"] == [edited]
        removed = client.get(endpoint, params={"removed": True}).json()
        assert removed["total"] == 1 and removed["data"][0]["style"] == "Straße 已移除"
        assert not removed["data"][0]["is_enabled"]
        del scopes["source-a"]
        filtered = client.get(
            endpoint, params={"chat_id": "source-b", "sort_by": "time_asc"}
        ).json()
        assert [row["style"] for row in filtered["data"]] == ["观察说法", "Straße 包记录"]
        assert filtered["data"][1]["id"] == by_style["Straße 包记录"]["id"]
        empty = client.get(endpoint, params={"page": 10**20, "search": "STRASSE"}).json()
        assert empty["total"] == 6 and empty["data"] == []
        del scopes["source-b"]
        shared = client.get(endpoint).raise_for_status().json()
        assert {row["id"] for row in shared["data"]} == {row["id"] for row in rows}


def test_global_expression_page_uses_current_source_labels_after_sql_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, service, scopes = _client(tmp_path)
    store = service.language
    assert store is not None
    store.add_entry(
        LanguageKind.EXPRESSION,
        LanguageContent("私有合成条目", "合成场景"),
        origin_scope="source-a",
        recorded_at=service.clock.now(),
    )

    def revoke_during_query(statement: str) -> None:
        if "LIMIT 20 OFFSET 0" in statement:
            del scopes["source-a"]

    _trace_language_sql(monkeypatch, revoke_during_query)
    with client:
        result = client.get("/api/webui/expression/list")
    assert result.status_code == 200
    [row] = result.json()["data"]
    assert row["style"] == "私有合成条目" and row["chat_name"] == ""


def test_jargon_classification_is_atomic_and_used_by_runtime(tmp_path: Path) -> None:
    client, service, _scopes = _client(tmp_path)
    with client:
        result = client.post("/api/webui/jargon/", json={"content": "月兔", "meaning": "合成队伍"})
        assert result.is_success, result.text
        identifier = result.json()["data"]["id"]
        assert service.language is not None
        assert "月兔" in service.language.jargon_reference(["月兔"])
        response = client.post(
            "/api/webui/jargon/batch/set-jargon",
            json={"ids": [identifier, identifier + 999], "is_jargon": False},
        )
        assert response.status_code == 404
        assert "月兔" in service.language.jargon_reference(["月兔"])
        assert client.post(
            "/api/webui/jargon/batch/set-jargon",
            json={"ids": [identifier], "is_jargon": False},
        ).is_success
        assert "月兔：合成队伍" in service.language.jargon_reference(["月兔"])
        assert client.post(
            "/api/webui/jargon/batch/set-jargon",
            json={"ids": [identifier], "is_jargon": True},
        ).is_success
        assert "月兔" in service.language.jargon_reference(["月兔"])


def test_workbench_import_export_skip_conflicts_and_preserve_selected_scope(tmp_path: Path) -> None:
    client, _service, scopes = _client(tmp_path)
    prefix = "/api/webui/expression"
    with client:
        request = {
            "chat_id": "source-a",
            "expressions": [
                {
                    "situation": "庆祝",
                    "style": "月兔冲线",
                    "content_list": '["合成证据"]',
                    "count": 3,
                    "checked": False,
                    "modified_by": None,
                }
            ],
        }
        imported = client.post(prefix + "/import", json=request)
        assert imported.status_code == 200, imported.text
        assert imported.json()["imported_count"] == 1
        repeated = client.post(prefix + "/import", json=request)
        assert repeated.status_code == 200 and repeated.json()["imported_count"] == 0
        page = client.get(prefix + "/list", params={"chat_id": "source-a"}).json()
        assert page["total"] == 1 and page["data"][0]["style"] == "月兔冲线"
        exported = client.post(prefix + "/export", json={"chat_id": "source-a"})
        assert exported.status_code == 200
        package = json.loads(exported.content)
        assert package["count"] == 1 and package["expressions"][0]["style"] == "月兔冲线"
        assert exported.headers["content-disposition"].endswith('filename="aureus-expression.json"')
        empty_export = client.post(prefix + "/export", json={"chat_id": "not-known"})
        assert empty_export.is_success and json.loads(empty_export.content)["count"] == 0
        scopes.pop("source-a")
        assert client.post(prefix + "/export", json={"chat_id": "source-a"}).status_code == 200
        assert client.post(prefix + "/import", json=request).status_code == 422


def test_batch_removal_is_atomic_and_rechecks_global_entries(tmp_path: Path) -> None:
    client, _service, scopes = _client(tmp_path)
    prefix = "/api/webui/expression"
    with client:
        identifiers = []
        for style in ("第一说法", "第二说法"):
            response = client.post(
                prefix + "/",
                json={
                    "situation": "庆祝",
                    "style": style,
                    "chat_id": "source-a",
                },
            )
            identifiers.append(response.json()["data"]["id"])
        scopes.pop("source-a")
        removed = client.post(prefix + "/batch/delete", json={"ids": identifiers})
        assert removed.is_success
        assert client.get(prefix + "/list").json()["total"] == 0
        assert client.get(prefix + "/list", params={"removed": True}).json()["total"] == 2


def test_expression_import_reaches_reference_and_export_survives_reopen(tmp_path: Path) -> None:
    client, service, _scopes = _client(tmp_path)
    assert service.language is not None
    prefix = "/api/webui/expression"
    with client:
        imported = client.post(
            prefix + "/import",
            json={
                "chat_id": "source-a",
                "expressions": [
                    {
                        "situation": "庆祝比赛",
                        "style": "我们赢啦",
                        "content_list": '["合成证据"]',
                        "count": 3,
                        "last_active_time": None,
                        "create_time": None,
                        "checked": True,
                        "modified_by": None,
                    }
                ],
            },
        )
        assert imported.status_code == 200, imported.text
        row = client.get(prefix + "/list", params={"chat_id": "source-a"}).json()["data"][0]
        assert "我们赢啦" in service.language.expression_reference(
            "比赛庆祝", "庆祝", (), "speaker", conversation_key="source-a"
        )
        exported = client.post(prefix + "/export", json={"chat_id": "source-a"})
        assert exported.status_code == 200
        assert json.loads(exported.content)["expressions"][0]["style"] == "我们赢啦"
        reopened = LanguageStore(tmp_path / "shared.db")
        reopened.open()
        assert reopened.resolve_workbench_ids(LanguageKind.EXPRESSION, [row["id"]]) == {
            row["id"]: row["entry_key"]
        }
        assert "我们赢啦" in reopened.expression_reference(
            "比赛庆祝", "庆祝", (), "speaker", conversation_key="source-a"
        )


def test_jargon_import_reaches_reference_and_export_survives_reopen(tmp_path: Path) -> None:
    client, _service, _scopes = _client(tmp_path)
    prefix = "/api/webui/jargon"
    with client:
        imported = client.post(
            prefix + "/import",
            json={
                "target_session_ids": ["source-b"],
                "conflict_strategy": "skip",
                "jargons": [
                    {
                        "content": "合成梗",
                        "meaning": "测试中表示完成",
                        "count": 8,
                        "is_jargon": True,
                        "is_complete": True,
                        "is_global": False,
                        "created_by": "MANUAL",
                    }
                ],
            },
        )
        assert imported.status_code == 200, imported.text
        [row] = client.get(prefix + "/list", params={"session_id": "source-b"}).json()["data"]
        assert "合成梗" in LanguageStore(tmp_path / "shared.db").jargon_reference(
            ["合成梗"], conversation_key="source-b"
        )
        exported = client.post(prefix + "/export", json={"ids": [row["id"]]})
        assert exported.status_code == 200
        assert json.loads(exported.content)["jargons"][0]["meaning"] == "测试中表示完成"
        reopened = LanguageStore(tmp_path / "shared.db")
        reopened.open()
        assert reopened.resolve_workbench_ids(LanguageKind.JARGON, [row["id"]]) == {
            row["id"]: row["entry_key"]
        }
        assert "合成梗" in reopened.jargon_reference(["合成梗"], conversation_key="source-b")


def test_revoked_source_does_not_gate_global_maintenance_or_clear_metadata(
    tmp_path: Path,
) -> None:
    client, service, scopes = _client(tmp_path)
    assert service.language is not None
    prefix = "/api/webui/expression"
    with client:
        created = client.post(
            prefix + "/",
            json={
                "situation": "庆祝",
                "style": "保留说法",
                "chat_id": "source-a",
            },
        )
        row = created.json()["data"]
        before = service.language.entries(LanguageKind.EXPRESSION, include_disabled=True)
        del scopes["source-a"]
        assert (
            client.post(
                prefix + "/import",
                json={
                    "chat_id": "source-a",
                    "expressions": [{"situation": "庆祝", "style": "不应导入"}],
                },
            ).status_code
            == 422
        )
        assert client.post(prefix + "/export", json={"chat_id": "source-a"}).status_code == 200
        assert client.post(prefix + "/clear", json={"chat_id": "source-a"}).status_code == 409
        assert service.language.entries(LanguageKind.EXPRESSION, include_disabled=True) == before
        assert client.get(prefix + "/list").json()["total"] == 1
        metadata_before_clear = service.language.entries(
            LanguageKind.EXPRESSION, include_disabled=True
        )
        assert all(entry.is_removed is False for entry in metadata_before_clear)
        assert client.delete(prefix + f"/{row['id']}").is_success
        [removed] = service.language.entries(LanguageKind.EXPRESSION, include_disabled=True)
        assert removed.is_removed
        assert (
            client.get(prefix + "/list", params={"removed": True}).json()["data"][0]["style"]
            == "保留说法"
        )
        scopes["source-a"] = "重新授权"
        assert client.post(prefix + "/export", json={"ids": []}).status_code == 422
        result = (
            client.post(
                prefix + "/import",
                json={
                    "chat_id": "source-a",
                    "conflict_strategy": "overwrite",
                    "expressions": [
                        {"situation": "庆祝", "style": "保留说法", "content_list": '["新例句"]'}
                    ],
                },
            )
            .raise_for_status()
            .json()
        )
        assert result["imported_count"] == 0
        updated = next(
            entry
            for entry in service.language.entries(LanguageKind.EXPRESSION, include_disabled=True)
            if entry.entry_key == row["entry_key"]
        )
        assert updated.example == "" and updated.is_removed


def test_emoji_review_is_independent_and_persistent(tmp_path: Path) -> None:
    client, service, _scopes = _client(tmp_path)
    assert service.emojis is not None
    with Image.new("RGB", (8, 8), "red") as image, BytesIO() as buffer:
        image.save(buffer, format="PNG")
        data = buffer.getvalue()
    digest, _ = service.emojis.upload(data, registration_description="合成庆祝")
    with client:
        row = client.get("/api/webui/emoji/list").json()["data"][0]
        identifier = row["id"]
        assert row["full_path"].startswith("/api/webui/emoji/")
        assert client.patch(
            f"/api/webui/emoji/{identifier}/review",
            json={
                "verdict": "rejected",
            },
        ).is_success
        assert service.emojis.is_registered(digest)
        assert service.emojis.read_sendable(digest) is None
        reopened = EmojiStore(tmp_path / "shared.db", tmp_path / "media", service.clock)
        reopened.open()
        assert reopened.read_sendable(digest) is None
        assert client.patch(
            f"/api/webui/emoji/{identifier}/review",
            json={
                "verdict": "approved",
            },
        ).is_success
        assert reopened.read_sendable(digest) == data
        thumbnail = f"/api/webui/emoji/{identifier}/thumbnail"
        with Image.open(BytesIO(client.get(thumbnail).raise_for_status().content)) as preview:
            assert preview.format == "WEBP" and preview.size == (8, 8)
        assert client.get(thumbnail, params={"original": True}).content == data


def test_emoji_review_capacity_status_and_candidate_vector_coverage(tmp_path: Path) -> None:
    client, service, _scopes = _client(tmp_path)
    store = service.emojis
    assert store is not None
    clock = ManualClock(datetime(2026, 11, 24, tzinfo=UTC))
    service.clock = clock
    store._clock = clock
    store.registration_limit = 1
    with Image.new("RGB", (2, 2), "red") as image, BytesIO() as buffer:
        image.save(buffer, format="PNG")
        first_data = buffer.getvalue()
    first, _ = store.upload(first_data, registration_description="同一描述")
    assert store.update_catalog(first, tags=("celebration",))
    with Image.new("RGB", (2, 2), "blue") as image, BytesIO() as buffer:
        image.save(buffer, format="PNG")
        second_data = buffer.getvalue()
    second, _ = store.upload(second_data, registration_description="同一描述", is_registered=False)
    first_entry = store.catalog_entry(f"asset:{first}")
    second_entry = store.catalog_entry(f"asset:{second}")
    assert first_entry is not None and second_entry is not None
    second_id = store.workbench_ids((second_entry.entry_key,))[second_entry.entry_key]
    assert store.fill_missing_tags(first, EmojiTags(emotion=("joy",), content=("celebration",)))

    runtime = ModelRuntime(
        OrganBus(), KeyResolver(tmp_path / "unused.env", environ={}), fake_organs=True
    )
    runtime.embedding_spaces = type(runtime.embedding_spaces)(
        text=((1, "text-space"),), image=((2, "image-space"),)
    )
    progress = EmbeddingProgress(runtime, emoji_store=store)
    service.emoji_coverage = progress.emoji_coverage
    with client:
        review = client.patch(f"/api/webui/emoji/{second_id}/review", json={"verdict": "approved"})
        assert review.status_code == 200
        assert review.json()["reason"] == "capacity_full"
        assert review.json()["is_registered"] is False
        assert review.json()["data"]["waiting_registration"] is True
        assert store.read_sendable(second) is None
        assert store.read_sendable(first) == first_data

        assert store.write_vector(
            first, "tag", "emotion", "text-space", (1.0, 0.0), expected_text="joy"
        )
        assert not store.write_vector(
            first,
            "tag",
            "content",
            "text-space",
            (0.0, 1.0),
            expected_text="old content",
        )
        assert store.write_vector(
            first,
            "tag",
            "content",
            "text-space",
            (0.0, 1.0),
            expected_text="celebration",
        )
        assert store.write_vector(first, "image", "", "image-space", (1.0, 0.0))
        stats = client.get("/api/webui/emoji/stats/summary")
        assert stats.status_code == 200
        data = stats.json()["data"]
        assert data["candidate_count"] == 1
        assert data["vector_coverage"] == {
            "candidate_count": 1,
            "text_vectors": {
                "emotion": {"established": 1, "eligible": 1},
                "content": {"established": 1, "eligible": 1},
            },
            "image_vectors": {"established": 1, "eligible": 1},
        }


def test_emoji_upload_register_ban_remove_stats_and_cache_contract(tmp_path: Path) -> None:
    client, service, _scopes = _client(tmp_path)
    with Image.new("RGB", (8, 8), "blue") as image, BytesIO() as buffer:
        image.save(buffer, format="PNG")
        data = buffer.getvalue()
    with client:
        uploaded = client.post(
            "/api/webui/emoji/upload",
            files={"file": ("fixture.png", data, "image/png")},
            data={"description": "庆祝,蓝色"},
        )
        assert uploaded.status_code == 200, uploaded.text
        digest = uploaded.json()["digest"]
        rows = client.get("/api/webui/emoji/list").json()["data"]
        [row] = [item for item in rows if item["emoji_hash"] == digest]
        identifier = row["id"]
        assert row["is_registered"] is False
        assert service.emojis is not None and service.emojis.read_sendable(digest) is None
        registered = client.post(f"/api/webui/emoji/{identifier}/register")
        assert registered.is_success, registered.text
        assert client.get(f"/api/webui/emoji/{identifier}").json()["data"]["is_registered"] is True
        assert client.patch(
            f"/api/webui/emoji/{identifier}/review",
            json={
                "verdict": "rejected",
            },
        ).is_success
        assert client.post(f"/api/webui/emoji/{identifier}/ban").is_success
        assert service.emojis is not None and service.emojis.read_sendable(digest) is None
        assert client.post(f"/api/webui/emoji/{identifier}/register").status_code == 422
        assert client.get(f"/api/webui/emoji/{identifier}/thumbnail").is_success
        assert client.post(
            "/api/webui/emoji/batch/delete", json={"emoji_ids": [identifier]}
        ).is_success
        assert client.get(f"/api/webui/emoji/{identifier}").status_code == 404
        removed = client.get("/api/webui/emoji/list", params={"removed": True}).json()
        assert any(item["id"] == identifier for item in removed["data"])
        stats = client.get("/api/webui/emoji/stats/summary")
        assert stats.status_code == 200 and stats.json()["data"]["discarded"] == 1
        cache = "/api/webui/emoji/thumbnail-cache"
        assert client.get(cache + "/stats").raise_for_status().json()["total_count"] == 1
        assert client.post(cache + "/cleanup").raise_for_status().json()["cleaned_count"] == 1
        assert client.get(cache + "/stats").raise_for_status().json()["total_count"] == 0
        assert service.emojis.read_media(digest) == data
        assert client.post("/api/webui/emoji/batch/upload", content=b"unused").status_code == 422


def test_emoji_upload_accepts_exact_dashboard_form_data_contract(tmp_path: Path) -> None:
    client, service, _scopes = _client(tmp_path)
    with Image.new("RGB", (8, 8), "green") as image, BytesIO() as buffer:
        image.save(buffer, format="PNG")
        data = buffer.getvalue()
    with client:
        uploaded = client.post(
            "/api/webui/emoji/upload",
            files={"file": ("fixture.png", data, "image/png")},
            data={"description": "轻松,庆祝"},
        )
        assert uploaded.status_code == 200, uploaded.text
        body = uploaded.json()
        assert body["created"] is True and body["registered"] is False
        duplicate = client.post(
            "/api/webui/emoji/upload",
            files={"file": ("copy.png", data, "image/png")},
            data={"description": "重复上传不改标签"},
        )
        assert duplicate.is_success, duplicate.text
        assert duplicate.json() == {**body, "created": False}
        assert service.emojis is not None
        [entry] = [
            entry
            for entry in service.emojis.browse_page("", 0, 10)[0]
            if entry.digest == body["digest"]
        ]
        assert entry.description == "轻松,庆祝"
        assert entry.tags == ("轻松", "庆祝")
        assert service.emojis.read_catalog_media(body["digest"]) == data


def test_emoji_review_filter_is_independent_from_sendable_status(tmp_path: Path) -> None:
    client, _service, _scopes = _client(tmp_path)
    with Image.new("RGB", (8, 8), "purple") as image, BytesIO() as buffer:
        image.save(buffer, format="PNG")
        data = buffer.getvalue()
    with client:
        uploaded = client.post(
            "/api/webui/emoji/upload",
            files={"file": ("review.png", data, "image/png")},
            data={"description": "审批筛选"},
        )
        assert uploaded.is_success, uploaded.text
        identifier = client.get("/api/webui/emoji/list").json()["data"][0]["id"]
        unreviewed = client.get("/api/webui/emoji/list", params={"review": "unreviewed"})
        assert [row["id"] for row in unreviewed.json()["data"]] == [identifier]
        assert client.patch(
            f"/api/webui/emoji/{identifier}/review", json={"verdict": "approved"}
        ).is_success
        approved = client.get("/api/webui/emoji/list", params={"review": "approved"})
        assert [row["id"] for row in approved.json()["data"]] == [identifier]
        rejected = client.get("/api/webui/emoji/list", params={"review": "rejected"})
        assert rejected.json()["data"] == []


def test_emoji_list_sorts_by_each_supported_catalog_field_and_counts_formats(
    tmp_path: Path,
) -> None:
    client, service, _scopes = _client(tmp_path)
    store = service.emojis
    assert store is not None
    clock = ManualClock(datetime(2026, 11, 24, tzinfo=UTC))
    service.clock = clock
    store._clock = clock

    def collect(image_format: str, color: str, description: str) -> str:
        with Image.new("RGB", (8, 8), color) as image, BytesIO() as buffer:
            image.save(buffer, format=image_format)
            entry = store.collect(buffer.getvalue(), description=description)
        assert entry.digest is not None
        assert store.update_catalog(entry.digest, is_registered=True)
        return entry.digest

    png = collect("PNG", "red", "合成 PNG")
    clock.advance(timedelta(seconds=1))
    gif = collect("GIF", "green", "合成 GIF")
    clock.advance(timedelta(seconds=1))
    jpeg = collect("JPEG", "blue", "合成 JPEG")
    store.collect(store.read_media(gif) or b"", description="合成 GIF")
    store.collect(store.read_media(gif) or b"", description="合成 GIF")
    assert store.update_catalog(gif, is_registered=True)
    store.record_use(png)
    store.record_use(png)
    clock.advance(timedelta(seconds=1))
    store.record_use(jpeg)
    store.record_use(jpeg)
    store.record_use(jpeg)
    clock.advance(timedelta(seconds=1))
    store.record_use(gif)

    with client:
        endpoint = "/api/webui/emoji/list"

        def ordered(sort_by: str, sort_order: str = "desc") -> list[str]:
            response = client.get(endpoint, params={"sort_by": sort_by, "sort_order": sort_order})
            assert response.status_code == 200, response.text
            return [row["emoji_hash"] for row in response.json()["data"]]

        assert ordered("recent") == [jpeg, gif, png]
        assert ordered("recent", "asc") == [png, gif, jpeg]
        assert ordered("most_used") == [jpeg, png, gif]
        assert ordered("most_used", "asc") == [gif, png, jpeg]
        assert ordered("most_collected")[0] == gif
        assert ordered("most_collected", "asc")[0] != gif
        assert ordered("last_used") == [gif, jpeg, png]
        assert ordered("last_used", "asc") == [png, jpeg, gif]
        assert client.get(endpoint, params={"sort_by": "register_time"}).status_code == 422
        assert client.get(endpoint, params={"sort_order": "up"}).status_code == 422

        stats = client.get("/api/webui/emoji/stats/summary")
        assert stats.status_code == 200, stats.text
        assert stats.json()["data"]["formats"] == {"gif": 1, "jpeg": 1, "png": 1}


def test_auth_cross_origin_and_text_extraction_have_no_implicit_write(tmp_path: Path) -> None:
    client, service, _scopes = _client(tmp_path)
    with client:
        client.cookies.clear()
        assert client.get("/api/webui/expression/list").status_code == 401
        client.cookies.set("session", "fixture")
        client.headers["Origin"] = "https://outside.invalid"
        assert (
            client.post(
                "/api/webui/expression/",
                json={
                    "situation": "庆祝",
                    "style": "月兔",
                },
            ).status_code
            == 403
        )
        client.headers["Origin"] = "http://testserver"
        source = "合成正文\n" * 1000
        response = client.post("/api/webui/learning/text/prepare", json={"text": source})
        assert response.is_success, response.text
        chunks = response.json()["chunks"]
        assert "".join(chunks) == source and all(len(part) <= 4500 for part in chunks)
        result = client.post(
            "/api/webui/learning/text/extract",
            json={
                "kind": "expression",
                "text": "合成原文",
            },
        )
        assert result.json() == {
            "candidates": [
                {"title": "庆祝", "description": "月兔冲线", "evidence": "合成原文"},
            ]
        }
        assert service.language is not None
        assert service.language.entries(LanguageKind.EXPRESSION, include_disabled=True) == []
