"""验证网页依赖分组的装配、功能开关和旧入口兼容（D312）。"""

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from aureus.web import create_app as public_create_app
from aureus.web.app_compat import create_app as compat_create_app
from aureus.web.app_context import WebAppContext
from aureus.web.server import create_app, create_app_from_context
from tests.web.test_timeline_api import GOOD, Rig


def test_grouped_context_registers_live_web_routes(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    try:
        assert rig.client.get("/api/status").status_code == 401
        rig.log_in()
        assert rig.client.get("/api/status").json()["incremental_updates"] is True
        assert rig.client.get("/api/timeline").is_success
        assert (
            rig.client.get("/api/theme-packs/active").json()["pack"]["id"] == "builtin-warm-paper"
        )
        assert rig.client.get("/auth").is_success

        context = replace(rig.context, flags=replace(rig.context.flags, serve_static=False))
        with TestClient(create_app_from_context(context)) as worker:
            assert worker.get("/auth").status_code == 404
            assert worker.get("/api/theme-packs/active").is_success
    finally:
        rig.close()


def test_required_groups_are_explicit() -> None:
    options: dict[str, Any] = {}
    with pytest.raises(TypeError, match=r"core.*stores.*services.*flags"):
        WebAppContext(**options)


def test_legacy_create_app_imports_share_the_typed_adapter() -> None:
    assert public_create_app is create_app is compat_create_app


def test_legacy_create_app_keeps_omitted_clock_behavior(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    try:
        context = rig.context
        app = create_app(
            config=context.core.config,
            auth=context.core.auth,
            channel=context.core.channel,
            heartbeat=context.core.heartbeat,
            sessions=context.stores.session_store,
            timeline=context.stores.timeline_db,
        )
        with TestClient(app) as legacy:
            assert legacy.post("/api/login", json={"password": GOOD}).is_success
            assert legacy.get("/api/status").is_success
            assert legacy.get("/api/timeline").status_code == 404
    finally:
        rig.close()
