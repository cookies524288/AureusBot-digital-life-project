"""Build test applications with explicit store and service dependencies."""

from fastapi import FastAPI

from aureus.channels import WebChannel
from aureus.common import Clock, WebConfig
from aureus.heartbeat.live import LiveEventHub
from aureus.web import SameLoopBridge, WebAuth
from aureus.web.app_context import (
    WebAppContext,
    WebCoreDeps,
    WebFeatureFlags,
    WebServiceDeps,
    WebStoreDeps,
)
from aureus.web.core_bridge import Bridge
from aureus.web.heartbeat_view import HeartbeatView
from aureus.web.server import create_app_from_context


def build_web_app(
    *,
    config: WebConfig,
    auth: WebAuth,
    channel: WebChannel,
    stores: WebStoreDeps,
    services: WebServiceDeps | None = None,
    clock: Clock | None = None,
    heartbeat: HeartbeatView | None = None,
    bridge: Bridge | None = None,
    live_hub: LiveEventHub | None = None,
    serve_static: bool = True,
) -> FastAPI:
    """Supply fresh per-test bridge and event hub defaults for the grouped factory."""
    return create_app_from_context(
        WebAppContext(
            core=WebCoreDeps(
                config=config,
                auth=auth,
                channel=channel,
                clock=clock,
                heartbeat=heartbeat,
                bridge=bridge if bridge is not None else SameLoopBridge(),
                live_hub=live_hub if live_hub is not None else LiveEventHub(),
            ),
            stores=stores,
            services=services if services is not None else WebServiceDeps(),
            flags=WebFeatureFlags.from_config(config, serve_static=serve_static),
        )
    )
