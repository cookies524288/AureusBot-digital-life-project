"""Compose the overview, caching only the approved core fields per application."""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Request

from aureus import __version__
from aureus.agenda.memos import MemoStore
from aureus.common import Clock
from aureus.core import CognitiveState
from aureus.heartbeat import EVENT_REPLY_REFERENCE
from aureus.heartbeat.heartbeat_observation import VitalSignsReading
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.timeline import TimelineDatabase, TimelineQuery

from .api_contracts import (
    LastImpulseSnapshot,
    MemoSummary,
    OverviewResponse,
    PlannerUiState,
    SubagentsSnapshot,
    ThoughtSummary,
    VitalSignsSnapshot,
)
from .core_bridge import Bridge
from .heartbeat_view import HeartbeatView, snapshot_conversation
from .request_timing import request_stage

CORE_OVERVIEW_CACHE_SECONDS = 5
OVERVIEW_THOUGHT_LIMIT = 5


@dataclass(frozen=True)
class _OverviewCoreSnapshot:
    """仅允许跨请求短暂缓存的非敏感总览运行状态。"""

    built_at: datetime
    values: dict[str, Any]


class _OverviewCoreSnapshotCache:
    """有界期缓存总览的批准字段，不保存会话或原件信息。"""

    def __init__(self) -> None:
        self._snapshot: _OverviewCoreSnapshot | None = None

    @staticmethod
    def _approved_values(values: dict[str, Any]) -> dict[str, Any]:
        return {
            key: values[key]
            for key in (
                "thinking",
                "energy_level",
                "energy_tier",
                "working_memory_capacity",
            )
        }

    def get(self, now: datetime) -> _OverviewCoreSnapshot | None:
        snapshot = self._snapshot
        age = now - snapshot.built_at if snapshot is not None else None
        if (
            snapshot is None
            or age is None
            or age < timedelta(0)
            or age >= timedelta(seconds=CORE_OVERVIEW_CACHE_SECONDS)
        ):
            return None
        return snapshot

    def publish(self, now: datetime, values: dict[str, Any]) -> _OverviewCoreSnapshot:
        snapshot = _OverviewCoreSnapshot(now, self._approved_values(values))
        self._snapshot = snapshot
        return snapshot


async def _read_overview_core(
    request: Request,
    describe_state: Callable[[], Awaitable[str]],
    read_planner_ui: Callable[[AbstractContextManager[None]], Awaitable[object]] | None,
    read_idle_choices: Callable[[], Awaitable[tuple[list[dict[str, object]], object]]] | None,
    read_live_fields: Callable[[], tuple[ConversationKey | None, bool, dict[str, Any]]],
) -> tuple[ConversationKey | None, bool, dict[str, Any]]:
    """在核心循环读取总览，缓存命中仍更新会话状态（D203、D261）。"""
    with request_stage(request.scope, "state"):
        state_text = await describe_state()
    with request_stage(request.scope, "planner"):
        planner_ui = (
            await read_planner_ui(request_stage(request.scope, "planner_unread"))
            if read_planner_ui is not None
            else None
        )
    with request_stage(request.scope, "live"):
        background_key, paused, fields = read_live_fields()
    fields["state_text"] = state_text
    if planner_ui is not None:
        fields["planner_ui_state"] = PlannerUiState.model_validate(planner_ui)
    with request_stage(request.scope, "idle"):
        thoughts, impulse = (
            await read_idle_choices() if read_idle_choices is not None else ([], None)
        )
    fields["thoughts"] = [
        ThoughtSummary.model_validate(item) for item in thoughts[:OVERVIEW_THOUGHT_LIMIT]
    ]
    fields["last_impulse"] = (
        LastImpulseSnapshot.model_validate(impulse, from_attributes=True)
        if impulse is not None
        else None
    )
    return background_key, paused, fields


def _overview_live_fields(
    state: CognitiveState | None,
    background: dict[str, Any] | None,
    paused: bool,
    signs: VitalSignsReading | None,
    subagents: object,
    cached_fields: dict[str, Any],
) -> tuple[ConversationKey | None, bool, dict[str, Any]]:
    fields = {
        **cached_fields,
        "current_task": state.current_task if state and not paused else "",
        "vital_signs": VitalSignsSnapshot.model_validate(signs).model_dump() if signs else None,
    }
    if paused:
        fields["thinking"] = False
    if "energy_level" not in cached_fields:
        fields.update(
            energy_level=state.energy_level if state else None,
            energy_tier=state.energy_state if state else "",
        )
    if subagents is not None:
        fields["subagents"] = SubagentsSnapshot.model_validate(subagents)
    return snapshot_conversation(background), paused, fields


def register_overview_route(
    app: FastAPI,
    *,
    timeline: TimelineDatabase,
    heartbeat: HeartbeatView,
    clock: Clock,
    require_ready: Callable[..., Awaitable[str]],
    bridge: Bridge,
    restart_required: Callable[[], bool],
    maintenance_paused: Callable[[], bool] | None,
    allows_conversation: Callable[[ConversationKey], bool] | None,
    overview_snapshot_cache_enabled: bool,
    memos_store: MemoStore | None,
) -> None:
    """Register the overview and isolate its cache from other app instances."""
    overview_cache = _OverviewCoreSnapshotCache()

    @app.get("/api/overview", response_model=OverviewResponse, response_model_exclude_unset=True)
    async def overview(
        request: Request, _token: Annotated[str, Depends(require_ready)]
    ) -> dict[str, Any]:
        with request_stage(request.scope, "timeline"):
            references = await timeline.async_query(
                TimelineQuery(event_type=EVENT_REPLY_REFERENCE, latest=True, limit=1)
            )
        reference = references[0] if references else None

        cached = overview_cache.get(clock.now()) if overview_snapshot_cache_enabled else None
        reused = cached is not None
        with request_stage(request.scope, "core"):
            background_key, paused, snapshot = await bridge.call(
                lambda: _read_overview_core(
                    request,
                    heartbeat.async_describe_state,
                    getattr(heartbeat, "planner_ui_snapshot", None),
                    getattr(heartbeat, "idle_choices_snapshot", None),
                    lambda: _overview_live_fields(
                        heartbeat.cognitive_state,
                        heartbeat.live_background_image_snapshot(None),
                        maintenance_paused() if maintenance_paused else False,
                        heartbeat.vital_signs(),
                        getattr(heartbeat, "subagents_snapshot", lambda: None)(),
                        cached.values
                        if cached is not None
                        else {
                            "thinking": heartbeat.is_thinking,
                            "working_memory_capacity": heartbeat.working_memory_capacity(),
                        },
                    ),
                ),
                name="overview.read_uncached_core" if reused else "overview.read_core",
            )
        if cached is None:
            built_at = clock.now()
            if overview_snapshot_cache_enabled:
                cached = overview_cache.publish(built_at, snapshot)
            else:
                cached = _OverviewCoreSnapshot(built_at, overview_cache._approved_values(snapshot))
        current_fields = {
            "maintenance_paused": paused,
            "restart_required": restart_required(),
        }
        background_running = (
            background_key is not None
            and allows_conversation is not None
            and allows_conversation(background_key)
        )
        if memos_store is not None:
            memo_rows = (
                await asyncio.to_thread(memos_store.list_memos) if memos_store.enabled else ()
            )
            memos = [
                MemoSummary(
                    id=row.id,
                    content=row.content,
                    created_at=row.created_at,
                    updated_at=row.updated_at,
                )
                for row in memo_rows
            ]
            memos_enabled = memos_store.enabled
        else:
            memos = []
            memos_enabled = False
        return {
            "version": __version__,
            **snapshot,
            "memos": memos,
            "memos_enabled": memos_enabled,
            **current_fields,
            "built_at": cached.built_at.isoformat(),
            "stale": reused,
            **({"background_images_running": True} if background_running else {}),
            "reply_reference": (
                {
                    "content": reference.content,
                    "time": reference.timestamp.isoformat(),
                    "visibility": reference.visibility.value,
                    "channel": reference.metadata.get("channel", ""),
                }
                if reference is not None
                else None
            ),
        }
