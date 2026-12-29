"""A separate destructive contract. Legacy reversible requests cannot match it."""

import asyncio
import sqlite3
from collections.abc import Awaitable, Callable
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from aureus.memory import MemoryIndex, SummaryScope
from aureus.web import memory_maintenance_contracts as contracts

MAX_BATCH = 100


class ConfirmedMemory(BaseModel):
    """Identity and version from the visible text catalog."""

    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["live", "history", "summary", "summary_delta"]
    entry_id: int = Field(gt=0, lt=2**63)
    removal_version: str = Field(pattern="^[a-f0-9]{64}$")


class PermanentRemoval(BaseModel):
    """Explicit intent, selected count and original versions must all be present."""

    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["permanently_remove"]
    confirmed_count: int = Field(gt=0, le=MAX_BATCH)
    targets: list[ConfirmedMemory] = Field(min_length=1, max_length=MAX_BATCH)


def register_permanent_removal(
    app: FastAPI,
    require_ready: Callable[..., Awaitable[str]],
    memory: MemoryIndex | None,
    same_origin: Callable[[Request], bool] | None,
    can_show_summary: Callable[[SummaryScope], bool] | None,
    on_change: Callable[[str], None] | None,
) -> None:
    """Require the logged-in console and recheck the complete selection at commit."""

    @app.post("/api/resources/memory/permanent-removal", response_model=contracts.MemoryChangeCount)
    async def permanently_remove_memory(
        request: Request, body: PermanentRemoval, _token: Annotated[str, Depends(require_ready)]
    ) -> dict[str, int]:
        if same_origin is None or not same_origin(request):
            raise HTTPException(403, "请在当前网页上确认永久移除。")
        if memory is None:
            raise HTTPException(409, "长期记忆功能当前关闭。")
        if body.confirmed_count != len(body.targets):
            raise HTTPException(422, "确认数量与所选记忆数不一致。")
        try:
            changed = await asyncio.to_thread(
                memory.permanently_remove,
                [(item.kind, item.entry_id, item.removal_version) for item in body.targets],
                can_show_summary,
            )
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        except (sqlite3.Error, TimeoutError) as error:
            raise HTTPException(503, "永久移除失败，没有修改。") from error
        if not changed:
            raise HTTPException(409, "所选记忆已变化、受保护或不可见，请刷新后重新核对。")
        if on_change is not None:
            on_change("memory")
        return {"changed": body.confirmed_count}
