"""Exercise the Web embedding entry points against a separate core thread (D203)."""

import asyncio
import threading
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from aureus.channels import WebChannel
from aureus.core.embedding_progress import EmbeddingProgress
from aureus.core.model_runtime import EmbeddingSpaces
from aureus.heartbeat.emoji_selection import EmojiSelector
from aureus.memory import EmojiRecord, EmojiStore
from aureus.web.app_context import WebServiceDeps, WebStoreDeps
from aureus.web.core_bridge import CoreBridge
from aureus.web.expression_cluster_grants import ExpressionClusterDisplay
from aureus.web.server import (
    CORE_BUSY_DETAIL,
    CORE_NOT_RUNNING_DETAIL,
    CORE_TIMEOUT_DETAIL,
    SESSION_COOKIE,
)
from tests.web.app_builder import build_web_app
from tests.web.test_core_bridge import CoreLoop
from tests.web.test_expression_vector_api import (
    ACTIVE,
    CLUSTERS,
    ORIGIN,
    PREVIOUS,
    SPACES,
    VectorRig,
    _finished,
)
from tests.web.test_expression_workbench_alias_api import CLUSTERS as WORKBENCH
from tests.web.test_expression_workbench_alias_api import PROGRESS
from tests.web.test_server import FakeHeartbeat

INDEX = "/api/organs/text_embedding/index-progress"
EMOJI = "/api/webui/emoji/stats/vector-coverage"
MEDIA = "/api/resources/media"
GRANTS = CLUSTERS + "/grants"
type Web = tuple[VectorRig, TestClient, CoreLoop]


class CheckedProgress(EmbeddingProgress):
    """Allow the store handle at assembly. Check every later access, including method binding."""

    core: CoreLoop | None = None

    async def expression_scopes(self) -> frozenset[str]:
        assert self.core is not None and asyncio.get_running_loop() is self.core.loop
        return await super().expression_scopes()

    def __getattribute__(self, name: str) -> object:
        if name in {"expression_index", "models", "read", "expression_scopes", "emoji_coverage"}:
            core = self.core
            if core is not None:
                assert threading.current_thread() is core.thread, name
                assert asyncio.get_running_loop() is core.loop
        return super().__getattribute__(name)


@pytest.fixture
def web(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> Iterator[Web]:
    rig = VectorRig(tmp_path)
    core = CoreLoop().start()
    try:
        rig.add(1)
        database = tmp_path / "aureus.db"
        emojis = EmojiStore(database, tmp_path / "media", rig.web.clock)
        emojis.open()
        selector = Mock(spec=EmojiSelector)

        def sample_count(count: int) -> int:
            assert threading.current_thread() is core.thread
            return count

        selector.sample_count.side_effect = sample_count
        progress = CheckedProgress(
            rig.models,
            True,
            rig.language,
            None if getattr(request, "param", None) == "missing" else rig.index,
            emoji_selector=selector,
            emoji_store=emojis,
            inbox=rig.inbox,
            allows_conversation=rig.allowed.__contains__,
        )
        app = build_web_app(
            config=rig.web.config,
            auth=rig.web.auth,
            channel=WebChannel(FakeHeartbeat()),
            bridge=CoreBridge(core.loop, default_timeout=0.5),
            stores=WebStoreDeps(
                session_store=rig.web.sessions,
                timeline_db=rig.web.timeline,
                resource_language=rig.language,
                resource_emojis=emojis,
            ),
            services=WebServiceDeps(
                expression_cluster_display=ExpressionClusterDisplay(database, rig.language),
                embedding_progress=progress,
                expression_recall=rig.recall,
            ),
        )
        progress.core = core
        with TestClient(app) as client:
            assert client.portal is not None
            web_thread = client.portal.call(threading.current_thread)
            assert web_thread is not core.thread
            candidates = emojis.candidates

            def checked_candidates() -> list[EmojiRecord]:
                assert threading.current_thread() not in (web_thread, core.thread)
                return candidates()

            monkeypatch.setattr(emojis, "candidates", checked_candidates)
            client.cookies.set(SESSION_COOKIE, rig.web.sessions.create())
            yield rig, client, core
    finally:
        core.close()
        rig.web.close()


@pytest.mark.parametrize("path", [INDEX, WORKBENCH, CLUSTERS, GRANTS, SPACES, EMOJI, MEDIA])
def test_core_reads_and_worker_storage(web: Web, path: str) -> None:
    rig, client, _ = web
    params = {"entry_key": rig.add(2)} if path == GRANTS else {}
    result = client.get(path, params=params).raise_for_status().json()
    if path == INDEX:
        assert result["items"][0]["state"] == "missing"
    elif path in (EMOJI, MEDIA):
        data = result["data"] if path == EMOJI else result["capacity"]
        assert data["vector_coverage"]["sample_count"] == 0
    elif path == WORKBENCH:
        assert result["sample_count"] == 1
    elif path == GRANTS:
        assert result["enabled"]
    elif path == CLUSTERS:
        assert result["items"] == []
    else:
        assert result["items"][0]["space"] == ACTIVE
    assert not rig.requests


@pytest.mark.parametrize("web", ["missing"], indirect=True)
def test_missing_index_preserves_workbench_and_progress(web: Web) -> None:
    _, client, _ = web
    assert client.get(WORKBENCH).json()["sample_count"] == 1
    assert client.get(INDEX).json()["items"][0]["state"] == "unavailable"


def test_index_rechecks_binding_after_session_check(
    web: Web, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig, client, core = web
    active = rig.web.sessions.is_active
    checks = 0

    def change_binding(token: str) -> bool:
        nonlocal checks
        checks += 1
        if checks == 2:
            core.loop.call_soon_threadsafe(
                setattr, rig.models, "embedding_spaces", EmbeddingSpaces(expression=PREVIOUS)
            )
        return active(token)

    monkeypatch.setattr(rig.web.sessions, "is_active", change_binding)
    assert client.get(INDEX).status_code == 409
    assert checks == 2


def test_grant_scope_rechecked_after_projection(web: Web, monkeypatch: pytest.MonkeyPatch) -> None:
    rig, client, _ = web
    rig.scoped_package()
    selection = ExpressionClusterDisplay.selection

    def revoke(
        display: ExpressionClusterDisplay, key: str, scopes: frozenset[str]
    ) -> tuple[str | None, bool]:
        result = selection(display, key, scopes)
        rig.allowed.clear()
        return result

    monkeypatch.setattr(ExpressionClusterDisplay, "selection", revoke)
    response = client.get(GRANTS, params={"entry_key": rig.add(2)})
    assert response.status_code == 409


def test_live_backfill_reports_progress_and_rechecks_scopes(web: Web) -> None:
    rig, client, _ = web
    rig.wait = True
    try:
        started = client.post(SPACES + "/backfill", headers=ORIGIN, json={"space": ACTIVE})
        assert started.status_code == 202 and rig.started.wait(5)
        assert client.get(PROGRESS).json()["status"] == "running"
        assert client.get(INDEX).json()["items"][0]["state"] == "missing"
    finally:
        rig.release.set()
    assert _finished(client, "written")["written"] == 1
    assert client.get(INDEX).json()["items"][0]["state"] == "complete"


def test_progress_access_and_read_error(web: Web, monkeypatch: pytest.MonkeyPatch) -> None:
    rig, client, _ = web

    def fail() -> None:
        raise OSError("synthetic storage failure")

    assert client.get("/api/organs/unknown/index-progress").status_code == 404
    monkeypatch.setattr(rig.inbox, "visible_conversation_keys", fail)
    response = client.get(INDEX)
    assert response.status_code == 503 and "synthetic" not in response.text
    client.cookies.clear()
    assert client.get(INDEX).status_code == 401


@pytest.mark.parametrize("condition", ["busy", "closed", "timeout"])
def test_progress_bridge_failures(
    web: Web, monkeypatch: pytest.MonkeyPatch, condition: str
) -> None:
    _, client, core = web
    release = threading.Event()
    if condition == "closed":
        core.close()
        status, message = 503, CORE_NOT_RUNNING_DETAIL
    elif condition == "busy":
        core.loop.call_soon_threadsafe(release.wait, 5)
        status, message = 503, CORE_BUSY_DETAIL
    else:

        async def stalled(self: CheckedProgress, organ: str) -> None:
            await asyncio.Event().wait()

        monkeypatch.setattr(CheckedProgress, "read", stalled)
        status, message = 504, CORE_TIMEOUT_DETAIL
    try:
        result = client.get(INDEX)
        assert result.status_code == status and result.json()["detail"] == message
    finally:
        release.set()
