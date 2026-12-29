"""Inspect the authenticated Planner viewport, working memory and submitted images."""

import re
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Response

from aureus.attention.experience import FocusChangedError
from aureus.common import Clock
from aureus.heartbeat.pseudo_cli import PseudoCliSnapshot
from aureus.heartbeat.pseudo_cli_context import idle_snapshot
from aureus.organs import VisionImage

from .api_contracts import PseudoCliSnapshotResponse
from .core_bridge import Bridge
from .heartbeat_view import HeartbeatView


async def _authorized_snapshot(
    read_snapshot: Callable[[], PseudoCliSnapshot | None],
) -> PseudoCliSnapshot | None:
    snapshot = read_snapshot()
    if snapshot is None:
        return None
    origin = snapshot.request
    if origin and origin.verify and not await origin.verify(origin):
        return replace(snapshot, model_context_text="", request=None)
    return snapshot


async def _read_pseudo_cli(
    read_snapshot: Callable[[], PseudoCliSnapshot | None],
    read_memory: Callable[[], Awaitable[dict[str, object]]] | None,
) -> tuple[PseudoCliSnapshot | None, dict[str, object]]:
    if read_memory is None:
        return await _authorized_snapshot(read_snapshot), {
            "summary": "",
            "items": [],
            "activities": [],
            "monologues": [],
        }
    memory = await read_memory()
    return await _authorized_snapshot(read_snapshot), memory


async def _read_pseudo_cli_image(
    read_snapshot: Callable[[], PseudoCliSnapshot | None],
    read_image: Callable[[], VisionImage | None],
) -> VisionImage | None:
    snapshot = await _authorized_snapshot(read_snapshot)
    if snapshot is None or snapshot.request is None:
        return None
    return read_image()


def register_pseudo_cli_routes(
    app: FastAPI,
    *,
    heartbeat: HeartbeatView,
    clock: Clock,
    require_ready: Callable[..., Awaitable[str]],
    bridge: Bridge,
) -> None:
    """Register the Planner snapshot and image reads behind the same access check."""

    @app.get(
        "/api/monitor/pseudo-cli",
        response_model=PseudoCliSnapshotResponse,
        response_model_exclude_unset=True,
    )
    async def pseudo_cli(
        _token: Annotated[str, Depends(require_ready)],
        response: Response,
        include_memory: bool = True,
        memory_before: str | None = None,
    ) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        if memory_before is not None and (
            not include_memory or not re.fullmatch("[0-9a-f]{32}", memory_before)
        ):
            raise HTTPException(422, detail="记忆翻页参数无效。")
        try:
            snapshot, memory = await bridge.call(
                lambda: _read_pseudo_cli(
                    heartbeat.pseudo_cli_snapshot,
                    (lambda: heartbeat.pseudo_cli_memory_snapshot(memory_before))
                    if include_memory
                    else None,
                ),
                name="heartbeat.pseudo_cli_snapshot",
            )
        except FocusChangedError as error:
            raise HTTPException(409, detail="记忆已更新，请从最新一页重新查看。") from error
        snapshot = snapshot or idle_snapshot(clock.now())
        tools = {
            "发声与互动": "communicate",
            "窗口与翻页": "navigation",
            "记忆与助手": "memory",
            "大厅行动": "lobby",
        }
        rendered_tools = {
            label: [
                {"name": item["name"], "brief": item.get("description", item.get("brief", ""))}
                for item in snapshot.tools_by_category.get(key, [])
            ]
            for label, key in tools.items()
        }
        layers = list(snapshot.layers)
        if not layers:
            layers = ["待机"] if snapshot.mode == "idle" else ["大厅"]
            if snapshot.mode == "in_conversation" and snapshot.active_scope:
                layers.append(snapshot.active_scope)
        return {
            "mode": snapshot.mode,
            "page_kind": snapshot.page_kind
            or ("conversation" if snapshot.mode == "in_conversation" else snapshot.mode),
            "updated_at": snapshot.updated_at.isoformat(),
            "active_scope": snapshot.active_scope,
            "page_index": snapshot.page_index,
            "has_older": snapshot.has_older,
            "has_newer": snapshot.has_newer,
            "pending_newer_count": snapshot.pending_newer_count,
            "title_bar": snapshot.title_bar,
            "body_text": snapshot.body_text,
            "status_bar": snapshot.status_bar,
            "full_screen_text": snapshot.full_screen_text,
            "model_context_text": snapshot.model_context_text,
            "request_source": snapshot.request.source if snapshot.request else "",
            "request_started_at": snapshot.request.started_at if snapshot.request else None,
            "request_status": snapshot.request.status if snapshot.request else None,
            "request_dispatched": bool(snapshot.request and snapshot.request.dispatched),
            "request_images": snapshot.request.images if snapshot.request else [],
            "recall_dispatches": tuple(snapshot.request.dispatches)
            if snapshot.request and snapshot.model_context_text
            else (),
            "tools_by_category": rendered_tools if snapshot.mode != "idle" else {},
            "layers": layers,
            "working_memory": memory,
        }

    @app.get(
        "/api/monitor/pseudo-cli/images/{image_ref}",
        response_class=Response,
        responses={200: {"content": {"image/*": {}}}},
    )
    async def pseudo_cli_image(
        _token: Annotated[str, Depends(require_ready)], image_ref: str
    ) -> Response:
        headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}

        image = await bridge.call(
            lambda: _read_pseudo_cli_image(
                heartbeat.pseudo_cli_snapshot, lambda: heartbeat.pseudo_cli_image(image_ref)
            ),
            name="heartbeat.pseudo_cli_image",
        )
        if image is None:
            raise HTTPException(404, detail="该请求的图片已失效。", headers=headers)
        return Response(image.data, media_type=image.mime, headers=headers)
