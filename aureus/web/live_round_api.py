"""Project the current foreground and background round for an authorized conversation."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Response

from aureus.heartbeat.inbox_store import ConversationKey

from .core_bridge import Bridge
from .heartbeat_view import HeartbeatView, conversation_filter, snapshot_conversation
from .live_round_contracts import LiveRoundResponse, public_image_recall


def register_live_round_route(
    app: FastAPI,
    *,
    heartbeat: HeartbeatView,
    require_ready: Callable[..., Awaitable[str]],
    is_active: Callable[[str], bool],
    allows_conversation: Callable[[ConversationKey], bool] | None,
    bridge: Bridge,
) -> None:
    """Register the access-checked live round projection."""

    @app.get("/api/live-round", response_model=LiveRoundResponse)
    async def live_round(
        token: Annotated[str, Depends(require_ready)],
        response: Response,
        conversation: str | None = None,
    ) -> dict[str, Any]:
        no_store = {"Cache-Control": "no-store"}
        response.headers.update(no_store)
        key = conversation_filter(conversation) if conversation is not None else None

        def check_scope() -> None:
            if key is not None and (allows_conversation is None or not allows_conversation(key)):
                raise HTTPException(404, detail="会话不可用。", headers=no_store)

        check_scope()
        # Capture both projections on the same core turn, before navigation can interleave.
        snapshot, background = await bridge.run(
            lambda: (
                heartbeat.live_round_snapshot(key),
                heartbeat.live_background_image_snapshot(key),
            ),
            name="heartbeat.live_round",
        )
        if not await asyncio.to_thread(is_active, token):
            raise HTTPException(401, detail="请先登录。", headers=no_store)
        check_scope()
        background_key = snapshot_conversation(background)
        if (
            background is None
            or background.get("status") != "running"
            or background_key is None
            or (key is not None and key != background_key)
            or allows_conversation is None
            or not allows_conversation(background_key)
        ):
            background = None
        if snapshot is None and background is not None:
            snapshot = {
                "id": background["round_id"],
                "started_at": None,
                "conversation": background["conversation"],
                "calls": [],
                "tools": [],
                "suggestion": None,
                "stage_timings": {},
                "total_first_token_ms": None,
                "background_only": True,
            }
            if "submission_sequence" in background:
                snapshot["image_submission_sequence"] = background["submission_sequence"]
        if snapshot is not None:
            snapshot_key = snapshot_conversation(snapshot)
            if (key is not None and key != snapshot_key) or (
                snapshot.get("conversation") is not None
                and (
                    snapshot_key is None
                    or allows_conversation is None
                    or not allows_conversation(snapshot_key)
                )
            ):
                return {"active": False, "round": None}
            if "image_recall" in snapshot:
                snapshot = dict(snapshot)
                if recall := public_image_recall(snapshot.pop("image_recall")):
                    snapshot["image_recall"] = recall
            if (
                background is not None
                and snapshot_key == background_key
                and snapshot.get("id") == background.get("round_id")
                and snapshot.get("image_submission_sequence")
                == background.get("submission_sequence")
            ):
                snapshot = {**snapshot, "background_images": background}
        return {"active": snapshot is not None, "round": snapshot}
