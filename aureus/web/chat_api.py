"""Expose authenticated chat history and current typing status."""

from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import JSONResponse

from aureus.channels import WEB_CHANNEL_NAME, WebChannel
from aureus.heartbeat import EVENT_MESSAGE
from aureus.heartbeat.events import EVENT_REPLY_DELIVERED
from aureus.heartbeat.reply_records import INTERNAL_REPLY_RECORD
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineQuery,
    TimelineRecord,
    VisibilityScope,
)

from .chat_contracts import ChatHistoryMessage, TypingResponse
from .core_bridge import Bridge
from .heartbeat_view import HeartbeatView

DEFAULT_HISTORY_LIMIT = 50
MAX_HISTORY_LIMIT = 200
MAX_CHAT_RECOVERY_LIMIT = MAX_HISTORY_LIMIT + 1


def history_message_key(record: TimelineRecord) -> dict[str, str]:
    """Expose the same stable message or delivery identity for live events and history."""
    if (
        record.event_type == EVENT_REPLY_DELIVERED
        and "reply_id" in record.metadata
        and "segment" in record.metadata
    ):
        return {"delivery_key": f"{record.metadata['reply_id']}:{record.metadata['segment']}"}
    if (
        record.event_type == EVENT_MESSAGE
        and record.actor_type is ActorType.USER
        and record.metadata.get("channel") == WEB_CHANNEL_NAME
        and isinstance(source_key := record.metadata.get("source_message_id"), str)
    ):
        return {"message_key": source_key}
    return {}


def register_chat_routes(
    app: FastAPI,
    require_ready: Callable[..., Awaitable[str]],
    timeline: TimelineDatabase,
    channel: WebChannel,
    bridge: Bridge,
    heartbeat: HeartbeatView | None,
) -> None:
    """Keep HTTP recovery and live chat on the same message identifiers."""

    @app.get("/api/history", response_model=list[ChatHistoryMessage])
    async def history(
        _token: Annotated[str, Depends(require_ready)],
        limit: int = DEFAULT_HISTORY_LIMIT,
        replies_only: bool = False,
        since_id: int | None = None,
        before_id: int | None = None,
    ) -> list[dict[str, Any]]:
        """Read the latest private messages or recover after a known record (D84)."""
        if since_id is not None and before_id is not None:
            raise HTTPException(422, detail="不能同时指定向前和向后的翻页序号。")
        maximum = MAX_CHAT_RECOVERY_LIMIT if since_id is not None else MAX_HISTORY_LIMIT
        bounded = min(max(limit, 1), maximum)
        records = await timeline.async_query(
            TimelineQuery(
                event_types=(EVENT_REPLY_DELIVERED,)
                if replies_only
                else (EVENT_MESSAGE, EVENT_REPLY_DELIVERED),
                since_id=since_id if since_id is not None else 0,
                before_id=before_id,
                latest=since_id is None,
                limit=bounded,
                visibility=VisibilityScope.USER_ONLY,
                without_metadata=(INTERNAL_REPLY_RECORD,),
            )
        )
        return [
            {
                "id": record.id,
                "time": record.timestamp.isoformat(),
                "who": record.actor_type.value,
                "channel": str(record.metadata.get("channel", "")),
                "content": record.content,
                **history_message_key(record),
            }
            for record in records
        ]

    @app.get("/api/chat/typing", response_model=TypingResponse)
    async def chat_typing(_token: Annotated[str, Depends(require_ready)]) -> JSONResponse:
        typing = False
        if heartbeat is not None:
            heartbeat_view = heartbeat
            typing = await bridge.run(
                lambda: heartbeat_view.is_replying_to(web_visibility=channel.user_visibility),
                name="heartbeat.is_replying_to",
            )
        return JSONResponse(
            {"typing": typing},
            headers={"Cache-Control": "no-store"},
        )
