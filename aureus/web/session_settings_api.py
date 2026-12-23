"""D298 会话规则和注意事项维护接口。"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from aureus.common.qq_moderation import Moderation
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.session_notes import (
    MANUAL_PROMPT_LIMIT,
    NoteAction,
    NoteChange,
    NoteRejectedError,
    SessionConflictError,
    SessionSettings,
    SessionSettingsStore,
)
from aureus.web.core_bridge import Bridge
from aureus.web.session_settings_contracts import SessionNoteReceipt, SessionSettingsResponse


class SettingsBody(BaseModel):
    """维护者的完整会话设置。"""

    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool
    manual_prompt: str = Field(max_length=MANUAL_PROMPT_LIMIT)
    notes_locked: bool
    learning_enabled: bool = False


class SettingsUpdate(SettingsBody):
    """The console includes its original snapshot with each autosave."""

    expected: SettingsBody | None = None


class SessionLearningBody(BaseModel):
    """Session opt-in for future expression and jargon learning."""

    model_config = ConfigDict(extra="forbid", strict=True)
    learning_enabled: bool


class SessionLearningUpdate(SessionLearningBody):
    """An optional precondition for independent opt-in changes and undo."""

    expected: bool | None = None


class ModerationBody(BaseModel):
    """Explicit, snapshot-bound authorization for a single QQ group."""

    model_config = ConfigDict(extra="forbid", strict=True)
    level: Moderation
    expected: Moderation


class NoteBody(BaseModel):
    """维护者写入的注意事项。"""

    model_config = ConfigDict(extra="forbid", strict=True)
    content: str
    expected_content: str | None = None
    reason: str = Field(default="维护者调整会话注意事项", max_length=300)


class RollbackBody(BaseModel):
    """按审计编号回退一次操作。"""

    audit_id: int = Field(gt=0)


def register_session_settings_routes(
    app: FastAPI,
    ready: Callable[..., Awaitable[str]],
    same_origin: Callable[[Request], bool],
    active: Callable[[str], bool],
    store: SessionSettingsStore | None,
    on_change: Callable[[ConversationKey], None],
    *,
    bridge: Bridge,
) -> None:
    """使用现有维护者认证和会话标识。"""
    if store is None:
        return
    service = store

    def get_key(scope: str) -> ConversationKey:
        try:
            key = ConversationKey.from_scope_key(scope)
            if (
                not all(isinstance(part, str) for part in key.parameters())
                or scope != key.language_scope_key()
            ):
                raise ValueError
            if (
                key.kind not in ("private", "group", "local")
                or not key.platform
                or not key.recipient_id
            ):
                raise ValueError
            return key
        except (ValueError, TypeError) as error:
            raise HTTPException(422, "会话键无效。") from error

    def authorize(request: Request, token: str) -> None:
        if not same_origin(request):
            raise HTTPException(403, "需要同源请求。")
        if not active(token):
            raise HTTPException(401, "请先登录。")

    async def modify(
        scope: str, action: NoteAction, note_id: int | None, body: NoteBody | None
    ) -> dict[str, int]:
        key = get_key(scope)
        content, reason = (body.content, body.reason) if body else ("", "维护者调整会话注意事项")
        try:

            async def apply_note() -> int:
                changed = await service.change(
                    scope,
                    NoteChange(action, content, note_id, reason),
                    expected_content=body.expected_content if body else None,
                )
                on_change(key)
                return changed

            changed = await bridge.call(apply_note, name="session_settings.change_note")
        except SessionConflictError as error:
            raise HTTPException(409, str(error)) from error
        except NoteRejectedError as error:
            raise HTTPException(422, str(error)) from error
        return {"id": changed}

    @app.get("/api/sessions/{scope_key}/settings", response_model=SessionSettingsResponse)
    async def read(scope_key: str, token: Annotated[str, Depends(ready)]) -> dict:
        get_key(scope_key)
        settings, notes, audit = await asyncio.to_thread(service.snapshot, scope_key)
        if not active(token):
            raise HTTPException(401, "请先登录。")
        return {
            **asdict(settings),
            "notes": notes,
            "audit": audit,
            "moderation": service.moderation(scope_key),
        }

    @app.put("/api/sessions/{scope_key}/moderation", response_model=SessionSettingsResponse)
    async def grant_moderation(
        scope_key: str,
        body: ModerationBody,
        request: Request,
        token: Annotated[str, Depends(ready)],
    ) -> dict:
        authorize(request, token)
        key = get_key(scope_key)
        if (
            key.platform != "qq"
            or key.kind != "group"
            or key.temporary_group_id
            or not key.account_id
        ):
            raise HTTPException(422, "群管理仅可用于 QQ 群聊。")

        async def apply_grant() -> None:
            await service.set_moderation(scope_key, body.level, body.expected)
            on_change(key)

        try:
            await bridge.call(apply_grant, name="session_settings.moderation")
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        return await read(scope_key, token)

    @app.put("/api/sessions/{scope_key}/settings", response_model=SessionSettingsResponse)
    async def save(
        scope_key: str,
        body: SettingsUpdate,
        request: Request,
        token: Annotated[str, Depends(ready)],
    ) -> dict:
        authorize(request, token)
        key = get_key(scope_key)

        async def apply_settings() -> None:
            await service.set_settings(
                scope_key,
                SessionSettings(**body.model_dump(exclude={"expected"})),
                expected=SessionSettings(**body.expected.model_dump()) if body.expected else None,
            )
            on_change(key)

        try:
            await bridge.call(apply_settings, name="session_settings.save")
        except SessionConflictError as error:
            raise HTTPException(409, str(error)) from error
        return await read(scope_key, token)

    @app.patch("/api/sessions/{scope_key}/settings")
    async def update_learning(
        scope_key: str,
        body: SessionLearningUpdate,
        request: Request,
        token: Annotated[str, Depends(ready)],
    ) -> SessionLearningBody:
        authorize(request, token)
        key = get_key(scope_key)

        async def apply_learning() -> None:
            await service.set_learning_enabled(
                scope_key, body.learning_enabled, expected=body.expected
            )
            on_change(key)

        try:
            await bridge.call(apply_learning, name="session_settings.update_learning")
        except SessionConflictError as error:
            raise HTTPException(409, str(error)) from error
        return SessionLearningBody(learning_enabled=body.learning_enabled)

    @app.post("/api/sessions/{scope_key}/notes", response_model=SessionNoteReceipt)
    async def add(
        scope_key: str, body: NoteBody, request: Request, token: Annotated[str, Depends(ready)]
    ) -> dict:
        authorize(request, token)
        return await modify(scope_key, "add", None, body)

    @app.post("/api/sessions/{scope_key}/notes/rollback", response_model=SessionNoteReceipt)
    async def rollback(
        scope_key: str, body: RollbackBody, request: Request, token: Annotated[str, Depends(ready)]
    ) -> dict:
        authorize(request, token)
        return await modify(scope_key, "rollback", body.audit_id, None)

    @app.put("/api/sessions/{scope_key}/notes/{note_id}", response_model=SessionNoteReceipt)
    async def update(
        scope_key: str,
        note_id: int,
        body: NoteBody,
        request: Request,
        token: Annotated[str, Depends(ready)],
    ) -> dict:
        authorize(request, token)
        return await modify(scope_key, "update", note_id, body)

    @app.delete("/api/sessions/{scope_key}/notes/{note_id}", response_model=SessionNoteReceipt)
    async def remove(
        scope_key: str, note_id: int, request: Request, token: Annotated[str, Depends(ready)]
    ) -> dict:
        authorize(request, token)
        return await modify(scope_key, "remove", note_id, None)
