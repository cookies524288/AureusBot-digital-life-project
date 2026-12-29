"""学习工作台全部读接口只开只读连接，不进入写门闩（D208 第二条）。"""

from collections.abc import Collection
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import cast

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from PIL import Image

import aureus.common.sqlite as sqlite_module
import aureus.memory.emoji as emoji_module
import aureus.memory.language as language_module
from aureus.common import ManualClock
from aureus.memory import (
    EmojiStore,
    ExpressionClusterStore,
    LanguageContent,
    LanguageKind,
    LanguageStore,
    VisibleExpressionCluster,
)
from aureus.memory.expression_clusters import ExpressionClusterMember
from aureus.web.expression_cluster_api import register_expression_cluster_routes
from aureus.web.learning_workbench_api import register_learning_workbench_routes
from aureus.web.learning_workbench_service import LearningWorkbench

NOW = datetime(2026, 11, 29, tzinfo=UTC)


class _ClusterStore:
    """返回当前语言库里获准显示的一条合成表达簇。"""

    def browse(
        self, language: LanguageStore, *, allowed_entry_keys: Collection[str]
    ) -> tuple[VisibleExpressionCluster, ...]:
        members = tuple(
            ExpressionClusterMember(entry.text, entry.detail, entry.entry_key)
            for entry in language.entries(LanguageKind.EXPRESSION, include_disabled=True)
            if entry.entry_key in allowed_entry_keys
        )
        if not members:
            return ()
        return (VisibleExpressionCluster("a" * 64, members, "synthetic", 0),)


def _png() -> bytes:
    with Image.new("RGB", (4, 4), "teal") as image, BytesIO() as buffer:
        image.save(buffer, format="PNG")
        return buffer.getvalue()


def _client(tmp_path: Path) -> tuple[TestClient, dict[str, int]]:
    clock = ManualClock(NOW)
    database = tmp_path / "shared.db"
    language = LanguageStore(database, clock=clock)
    language.open()
    emojis = EmojiStore(database, tmp_path / "media", clock)
    emojis.open()
    expression_key = language.add_entry(
        LanguageKind.EXPRESSION,
        LanguageContent("表达", "情景"),
        origin_scope="source-a",
        recorded_at=clock.now(),
    )
    jargon_key = language.add_entry(
        LanguageKind.JARGON,
        LanguageContent("黑话", "意思"),
        origin_scope="source-a",
        recorded_at=clock.now(),
    )
    digest, _created = emojis.upload(_png(), registration_description="表情")
    service = LearningWorkbench(language, emojis, clock, lambda: {"source-a": "合成来源甲"})
    expression_id = language.workbench_ids(LanguageKind.EXPRESSION, [expression_key])[
        expression_key
    ]
    jargon_id = language.workbench_ids(LanguageKind.JARGON, [jargon_key])[jargon_key]
    emoji_id = emojis.workbench_ids((f"asset:{digest}",))[f"asset:{digest}"]

    async def ready(request: Request) -> str:
        if request.cookies.get("session") != "fixture":
            raise HTTPException(401)
        return "fixture"

    def origin(request: Request) -> bool:
        return request.headers.get("origin") == "http://testserver"

    def active(token: str) -> bool:
        return token == "fixture"

    app = FastAPI()
    register_expression_cluster_routes(
        app,
        ready,
        language,
        cast(ExpressionClusterStore, _ClusterStore()),
        lambda _token: (expression_key,),
        active,
        workbench=service,
    )
    register_learning_workbench_routes(app, service, ready, origin, active)
    client = TestClient(app)
    client.cookies.set("session", "fixture")
    client.headers["Origin"] = "http://testserver"
    return client, {
        "expression": expression_id,
        "jargon": jargon_id,
        "emoji": emoji_id,
    }


def _forbid_writes(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*_args: object, **_kwargs: object) -> None:
        pytest.fail("学习工作台读路径进入了写门闩")

    for module in (sqlite_module, language_module, emoji_module):
        monkeypatch.setattr(module, "write_transaction", forbidden)
    monkeypatch.setattr(sqlite_module, "write_connection", forbidden)


def test_workbench_reads_never_take_write_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, identifiers = _client(tmp_path)
    _forbid_writes(monkeypatch)
    requests = [
        "/api/webui/expression/list",
        "/api/webui/jargon/list",
        f"/api/webui/expression/{identifiers['expression']}",
        f"/api/webui/jargon/{identifiers['jargon']}",
        f"/api/webui/emoji/{identifiers['emoji']}",
        "/api/webui/emoji/list",
        "/api/webui/expression/stats/summary",
        "/api/webui/jargon/stats/summary",
        "/api/webui/emoji/stats/summary",
        "/api/webui/emoji/stats/vector-coverage",
        f"/api/webui/emoji/{identifiers['emoji']}/thumbnail",
        "/api/resources/learning/clusters",
        "/api/webui/expression/clusters",
    ]
    with client:
        for path in requests:
            response = client.get(path)
            expected = 202 if path.endswith("/thumbnail") else 200
            assert response.status_code == expected, (path, response.text)
        clusters = client.get("/api/webui/expression/clusters").json()
        assert clusters["total_clusters"] == 1
        [member] = client.get(
            f"/api/webui/expression/clusters/{clusters['clusters'][0]['cluster_id']}/members",
            params={
                "profile_marker": clusters["clusters"][0]["embedding_profile_marker"],
            },
        ).json()["data"]
        assert member["id"] == identifiers["expression"]
