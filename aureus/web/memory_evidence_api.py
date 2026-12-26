"""Follow an authorized summary support to its current, authored source text."""

import asyncio
import sqlite3
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from typing_extensions import TypedDict

from aureus.heartbeat.inbox_queries import authored_text
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.memory_summary_source import WEB_PRIVATE_SCOPE
from aureus.memory import MemoryIndex, MemorySource
from aureus.memory.fact_supports import ScopeCheck
from aureus.timeline import TimelineDatabase, VisibilityScope

_NO_STORE = {"Cache-Control": "no-store"}


class EvidenceSelection(BaseModel):
    """The original must still support this specific fact or derived narrative."""

    model_config = ConfigDict(extra="forbid", strict=True)
    source: str = Field(min_length=1, max_length=4096)
    original: str = Field(min_length=1, max_length=4096)


class EvidenceText(TypedDict):
    """No account IDs, attachment metadata, generated descriptions or quoted payloads."""

    observed_at: datetime
    text: str


def _original(
    memory: MemoryIndex,
    selection: EvidenceSelection,
    allows: ScopeCheck,
    inbox: InboxStore | None,
    timeline: TimelineDatabase | None,
) -> EvidenceText | None:
    try:
        source = MemorySource.decode(selection.source)
    except (ValueError, TypeError, RecursionError):
        return None
    if (
        source.role != "memory"
        or source.instance != "aureus"
        or source.table not in ("summary_facts", "summary_deltas")
        or len(source.key) != 1
        or type(source.key[0]) is not int
        or not 0 < source.key[0] < 2**63
    ):
        return None
    with memory.read_connection() as conn:
        conn.execute("BEGIN")
        detail = memory.summary_resource(source, allows, connection=conn)
        if not detail or detail.is_removed:
            return None
        original = next(
            (
                entry.source
                for entry in detail.evidence
                if entry.kind == "platform_message"
                and entry.source
                and entry.source.encode() == selection.original
            ),
            None,
        )
        if not original or original.role != "platform" or len(original.key) != 4:
            return None
        route, visibility, sequence, reference = original.key
        if not (
            isinstance(route, str)
            and isinstance(visibility, str)
            and isinstance(sequence, int)
            and isinstance(reference, str)
        ):
            return None
        scope = (route, visibility)
        if not allows(scope):
            return None
        if scope == WEB_PRIVATE_SCOPE and original.table == "timeline" and timeline:
            record = timeline.platform_history.web_private_evidence(conn, sequence)
            if not record or reference != f"web:{record.id}":
                return None
            observed, text = record.timestamp, record.content
        elif original.table == "inbox_messages" and inbox:
            message = inbox.summary_queries.summary_evidence(
                conn,
                ConversationKey.from_scope_key(route),
                VisibilityScope(visibility),
                sequence,
                reference,
            )
            if not message:
                return None
            observed, text = message.timestamp, authored_text(message.perception)
        else:
            return None
    if memory.summary_resource(source, allows) != detail or not allows(scope):
        return None
    return {"observed_at": observed, "text": text}


def register_evidence_route(
    app: FastAPI,
    require_inspection: Callable[..., Awaitable[str]],
    same_origin: Callable[[Request], bool],
    active_session: Callable[[str], bool],
    memory: MemoryIndex | None,
    allows: ScopeCheck,
    inbox: InboxStore | None,
    timeline: TimelineDatabase | None,
) -> None:
    """Require the same permissions at navigation time as the fact and its original."""

    @app.post("/api/resources/memory/facts/evidence")
    async def read_evidence(
        request: Request,
        response: Response,
        token: Annotated[str, Depends(require_inspection)],
        body: EvidenceSelection,
    ) -> EvidenceText:
        if not same_origin(request):
            raise HTTPException(403, "请在当前网页核对记忆来源。", headers=_NO_STORE)
        try:
            result = (
                await asyncio.to_thread(_original, memory, body, allows, inbox, timeline)
                if memory
                else None
            )
        except sqlite3.Error as error:
            raise HTTPException(503, "暂时无法读取原件。", headers=_NO_STORE) from error
        if not await asyncio.to_thread(active_session, token):
            raise HTTPException(401, "登录已失效，请重新登录。", headers=_NO_STORE)
        if result is None:
            raise HTTPException(404, "这条原件已不可用，请重新核对事实。", headers=_NO_STORE)
        response.headers.update(_NO_STORE)
        return result
