"""验证网页依赖分组的装配、功能开关和旧入口兼容（D312）。"""

from dataclasses import fields, replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient

from aureus.common import WebConfig
from aureus.heartbeat.live import LiveEventHub
from aureus.web import SameLoopBridge, server
from aureus.web import create_app as public_create_app
from aureus.web.app_compat import _LegacyOptions
from aureus.web.app_compat import create_app as compat_create_app
from aureus.web.app_context import (
    WebAppContext,
    WebCoreDeps,
    WebFeatureFlags,
    WebServiceDeps,
    WebStoreDeps,
)
from aureus.web.schema_app import build_schema_app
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


_REQUIRED = ("config", "auth", "sessions", "channel", "timeline")


def test_legacy_keywords_are_strict() -> None:
    inputs: dict[str, Any] = dict.fromkeys(_REQUIRED)
    for key in _REQUIRED:
        missing = inputs.copy()
        del missing[key]
        with pytest.raises(TypeError, match=key):
            create_app(**missing)
    invalid = inputs.copy()
    invalid["timline"] = None
    with pytest.raises(TypeError, match="unexpected keyword argument 'timline'"):
        create_app(**invalid)
    inputs["clock"] = None
    with pytest.raises(TypeError, match=r"multiple values.*clock"):
        create_app(clock=None, **inputs)


def test_legacy_fields_reach_their_group(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[WebAppContext] = []
    monkeypatch.setattr(server, "create_app_from_context", captured.append)
    names = {
        "timeline_db": "timeline",
        "session_store": "sessions",
        "live_hub": "live_events",
        "people_directory": "resource_people",
        "settings_service": "settings",
        "config_service": "config_files",
    }
    config = WebConfig(
        qq_avatars_enabled=False,
        incremental_updates_enabled=False,
        overview_snapshot_cache_enabled=True,
    )
    inputs: dict[str, Any] = {
        names.get(field.name, field.name): object()
        for group in (WebCoreDeps, WebStoreDeps, WebServiceDeps)
        for field in fields(group)
    }
    inputs.update(
        config=config,
        recall_feedback_enabled=True,
        overview_snapshot_cache_enabled=False,
        serve_static=False,
    )
    assert set(inputs) == {*_REQUIRED, *_LegacyOptions.__optional_keys__}
    create_app(**inputs)
    [context] = captured
    for group in (context.core, context.stores, context.services):
        for field in fields(group):
            assert getattr(group, field.name) is inputs[names.get(field.name, field.name)]
    assert context.flags == WebFeatureFlags(
        recall_feedback_enabled=True,
        overview_snapshot_cache_enabled=False,
        serve_static=False,
        qq_avatars_enabled=False,
        incremental_updates_enabled=False,
    )
    required = {key: inputs[key] for key in _REQUIRED}
    create_app(**required)
    create_app(
        **required,
        bridge=None,
        live_events=None,
        snowluma=None,
        overview_snapshot_cache_enabled=None,
    )
    _, omitted, explicit = captured
    for app in (omitted, explicit):
        assert app.core.clock is None
        assert app.services.snowluma is None
        assert isinstance(app.core.live_hub, LiveEventHub)
        assert isinstance(app.core.bridge, SameLoopBridge)
        assert app.flags == WebFeatureFlags(
            overview_snapshot_cache_enabled=True,
            qq_avatars_enabled=False,
            incremental_updates_enabled=False,
        )
    assert omitted.core.live_hub is not explicit.core.live_hub


def test_legacy_route_and_schema_parity(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    try:
        context = rig.context
        grouped = create_app_from_context(context)
        legacy = create_app(
            config=context.core.config,
            auth=context.core.auth,
            sessions=context.stores.session_store,
            channel=context.core.channel,
            timeline=context.stores.timeline_db,
            clock=context.core.clock,
            heartbeat=context.core.heartbeat,
            maintenance_paused=context.services.maintenance_paused,
            set_maintenance_paused=context.services.set_maintenance_paused,
            allows_inbox_conversation=context.services.allows_inbox_conversation,
        )
        assert [(r.path, r.methods, r.name) for r in iter_route_contexts(legacy.routes)] == [
            (r.path, r.methods, r.name) for r in iter_route_contexts(grouped.routes)
        ]
        assert legacy.openapi() == grouped.openapi()
        expected = {
            "/api/timeline": "view_timeline",
            "/api/overview": "overview",
            "/api/monitor/pseudo-cli": "pseudo_cli",
            "/api/monitor/pseudo-cli/images/{image_ref}": "pseudo_cli_image",
            "/api/live-round": "live_round",
        }
        for app in (grouped, legacy, build_schema_app()):
            assert [
                (route.path, route.methods, route.name)
                for route in iter_route_contexts(app.routes)
                if route.path in expected
            ] == [(path, {"GET"}, name) for path, name in expected.items()]
            for path in expected:
                assert app.openapi()["paths"][path] == grouped.openapi()["paths"][path]
    finally:
        rig.close()
