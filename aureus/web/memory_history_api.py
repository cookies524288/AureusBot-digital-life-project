"""Preview and control historical memory processing without revealing account keys."""

import asyncio
import hmac
import json
import sqlite3
from collections.abc import Awaitable, Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Annotated, Self

from fastapi import Depends, FastAPI, HTTPException, Path, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from typing_extensions import TypedDict

from aureus.common import Clock, ConfigError
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.memory_consolidation import ORGAN as SUMMARY_ORGAN
from aureus.heartbeat.memory_query import (
    CivilDate,
    MemoryQueryRejectedError,
    PersonReference,
    check_range,
    civil_date,
    local_bounds,
    resolve_person,
)
from aureus.heartbeat.memory_summary_source import WEB_PRIVATE_SCOPE
from aureus.memory import MemoryIndex, SummaryScope
from aureus.memory.fact_supports import ScopeCheck
from aureus.memory.history_jobs import (
    HistoryAction,
    HistoryBound,
    HistoryJob,
    HistoryMode,
    HistoryPreview,
    HistoryRequest,
)
from aureus.memory.summary_store import SummaryVisibilityChangedError
from aureus.memory.summary_work import StaleWorkError
from aureus.organs.llm_usage import TokenUsage, compute_cost
from aureus.people import PeopleDirectory

from .config_files import ConfigService

_HISTORY = "/api/resources/memory/backfill"
_REFERENCE = r"^[0-9a-f]{32}$"
_PAGE_SIZE = 20


class Selection(BaseModel):
    """Selection values are resolved against the live account map before preview."""

    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    mode: HistoryMode
    person: PersonReference | None = None
    conversation: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    from_date: CivilDate | None = None
    before_date: CivilDate | None = None

    @model_validator(mode="after")
    def check_selection(self) -> Self:
        """Prevent hidden filters and unintentionally unbounded selected work."""
        check_range(self.from_date, self.before_date)
        filters = (self.person, self.conversation, self.from_date, self.before_date)
        if (self.mode == "selected") != any(filters):
            raise ValueError("只有指定范围模式接受筛选条件，并须至少选择一项。")
        return self


class PageSelection(BaseModel):
    """Paging uses an existing immutable plan. It never repeats the selection."""

    model_config = ConfigDict(extra="forbid", strict=True)
    reference: str = Field(pattern=_REFERENCE)
    offset: int = Field(ge=0, le=2**63 - 1)


class StartHistory(BaseModel):
    """The exact count is a separate operator confirmation of the preview."""

    model_config = ConfigDict(extra="forbid", strict=True)
    reference: str = Field(pattern=_REFERENCE)
    confirmed_count: int = Field(gt=0, le=2**63 - 1)


class ControlHistory(BaseModel):
    """Mutations apply to the version reviewed by this operator."""

    model_config = ConfigDict(extra="forbid", strict=True)
    revision: int = Field(gt=0, le=2**63 - 1)


class ConversationChoice(TypedDict):
    """A session-local presentation key and a visible label."""

    key: str
    label: str


class HistoryStatus(TypedDict):
    """The visible job ledger and controls available right now."""

    jobs: list[HistoryJob]
    conversations: list[ConversationChoice]
    can_start: bool
    can_preview: bool


class VisibleBound(TypedDict):
    """One authorized partition in a fixed historical selection."""

    conversation: str
    start: int
    end: int
    eligible: int


class BoundsPage(TypedDict):
    """Additional pages cannot expand the previewed selection."""

    reference: str
    offset: int
    bounds: list[VisibleBound]


class HistoryPlan(BoundsPage):
    """Aggregate the full selection, even when only its first bounds page is shown."""

    mode: HistoryMode
    eligible: int
    excluded: int
    windows: int
    total: int
    input_chars: int
    estimated_cost: float | None
    output_limit: int | None


def _choice_key(scope: SummaryScope, token: str) -> str:
    """An identifier is useful only inside this authenticated session."""
    return hmac.digest(token.encode(), json.dumps(scope).encode(), "sha256").hex()


def conversation_label(scope: SummaryScope, names: dict[str, str]) -> str:
    """Match the work list and never expose the raw conversation route."""
    if scope == WEB_PRIVATE_SCOPE:
        return "网页私聊"
    route = scope[0]
    label = "QQ 群聊" if ConversationKey.from_scope_key(route).kind == "group" else "QQ 私聊"
    return f"{label} · {names[route]}" if names.get(route) else label


@dataclass(frozen=True)
class HistoryAccess:
    """Use current management grants for every preview, page and state change."""

    people: PeopleDirectory | None
    inbox: InboxStore | None
    config: ConfigService | None
    allows: ScopeCheck
    clock: Clock
    choice_key = staticmethod(_choice_key)

    def _scopes(self, index: MemoryIndex) -> tuple[SummaryScope, ...]:
        if index.history_scopes is None:
            return ()
        with index.read_connection() as conn:
            conn.execute("BEGIN")
            return index.history_scopes(conn, self.allows)

    def _names(self, scopes: Sequence[SummaryScope]) -> dict[str, str]:
        keys = {ConversationKey.from_scope_key(s[0]) for s in scopes if s != WEB_PRIVATE_SCOPE}
        return self.inbox.visible_conversation_names(keys) if self.inbox and keys else {}

    def _label(self, scope: SummaryScope, names: dict[str, str], token: str) -> str:
        if not self.allows(scope):
            raise SummaryVisibilityChangedError()
        label = conversation_label(scope, names)
        if scope != WEB_PRIVATE_SCOPE:
            label += " · " + _choice_key(scope, token)[:6]
        return label

    def status(self, index: MemoryIndex, token: str, enabled: bool) -> HistoryStatus:
        """No selectors or scans are requested while the history disclosure is closed."""
        scopes = self._scopes(index)
        jobs = list(index.history_jobs(self.allows))
        return {
            "jobs": jobs,
            "conversations": self.choices(scopes, token),
            "can_start": enabled and index.history_selector is not None,
            "can_preview": index.history_selector is not None,
        }

    def choices(self, scopes: Sequence[SummaryScope], token: str) -> list[ConversationChoice]:
        """Reuse the same authorized session handles for text and image selections."""
        names = self._names(scopes)
        return [
            {"key": _choice_key(scope, token), "label": self._label(scope, names, token)}
            for scope in scopes
        ]

    def _resolve(self, index: MemoryIndex, token: str, selected: Selection) -> HistoryRequest:
        scope = None
        if selected.conversation:
            scopes = {_choice_key(s, token): s for s in self._scopes(index)}
            scope = scopes[selected.conversation]
        return self.request(
            selected.mode, selected.person, scope, selected.from_date, selected.before_date
        )

    def request(
        self,
        mode: HistoryMode,
        reference: str | None,
        scope: SummaryScope | None,
        from_date: str | None,
        before_date: str | None,
    ) -> HistoryRequest:
        """Resolve the common person and local calendar filters under the current settings."""
        person = resolve_person(self.people, reference) if reference else None
        if (from_date or before_date) and not self.config:
            raise HTTPException(409, "未连接运行时区设置，暂时无法按日期筛选。")
        zone = self.config.runtime.time.build_calendar().timezone if self.config else None
        since, before = local_bounds(civil_date(from_date), civil_date(before_date), zone)
        return HistoryRequest(mode, person.identifier if person else None, scope, since, before)

    def _estimate(self, plan: HistoryPreview) -> tuple[float | None, int | None]:
        """Estimate only the first configured extraction route, with no cache discount."""
        if not self.config or not plan.input_chars or not plan.windows:
            return None, None
        _, models = self.config.read_models()
        if SUMMARY_ORGAN not in models.organs:
            return None, None
        for route in models.routes_for(SUMMARY_ORGAN):
            if route.model.kind != "llm":
                continue
            if not route.max_tokens:
                return None, None
            usage = TokenUsage(plan.input_chars, route.max_tokens * plan.windows)
            return compute_cost(route.model, usage, self.clock.now()), route.max_tokens
        return None, None

    def _bounds(self, bounds: Sequence[HistoryBound], token: str) -> list[VisibleBound]:
        names = self._names([b.scope for b in bounds])
        return [
            {
                "conversation": self._label(bound.scope, names, token),
                "start": bound.start,
                "end": bound.end,
                "eligible": bound.eligible,
            }
            for bound in bounds
        ]

    def preview(
        self, index: MemoryIndex, token: str, body: Selection | PageSelection
    ) -> HistoryPlan | BoundsPage:
        """Resolve a new selection or read another page from the same preview."""
        if isinstance(body, PageSelection):
            bounds = index.history_bounds(body.reference, self.allows, body.offset, _PAGE_SIZE)
            return {
                "reference": body.reference,
                "offset": body.offset,
                "bounds": self._bounds(bounds, token),
            }
        if index.history_selector is None:
            raise HTTPException(409, "未连接历史消息来源，暂时无法预览。")
        request = self._resolve(index, token, body)
        plan = index.preview_history(request, self.allows)
        cost, output_limit = self._estimate(plan)
        if body.person and request != self._resolve(index, token, body):
            raise SummaryVisibilityChangedError()
        return {
            "reference": plan.reference,
            "offset": 0,
            "bounds": self._bounds(plan.bounds, token),
            "mode": plan.mode,
            "total": plan.total,
            "eligible": plan.eligible,
            "excluded": plan.excluded,
            "windows": plan.windows,
            "input_chars": plan.input_chars,
            "estimated_cost": cost,
            "output_limit": output_limit,
        }


@contextmanager
def _history_errors() -> Iterator[None]:
    try:
        yield
    except KeyError as error:
        raise HTTPException(404, "未找到当前可查看的历史范围或任务。") from error
    except (StaleWorkError, SummaryVisibilityChangedError) as error:
        raise HTTPException(409, "范围或任务已变化，请重新读取进度并预览。") from error
    except MemoryQueryRejectedError as error:
        raise HTTPException(422, "请核对人物的完整称呼和日期，重名人物无法唯一确认。") from error
    except (ConfigError, sqlite3.Error) as error:
        raise HTTPException(503, "暂时无法确认历史整理状态，请重新读取进度。") from error
    except ValueError as error:
        raise HTTPException(422, "所选范围或确认数量无效，请重新预览。") from error


def register_history_routes(
    app: FastAPI,
    require_inspection: Callable[..., Awaitable[str]],
    require_ready: Callable[..., Awaitable[str]],
    same_origin: Callable[[Request], bool],
    active_session: Callable[[str], bool],
    memory: MemoryIndex | None,
    access: HistoryAccess,
    work_status: Callable[[str], Awaitable[tuple[str, bool]]],
    on_change: Callable[[str], None],
) -> None:
    """Preview cannot enqueue. Only an authenticated, versioned mutation reaches the writer."""

    def index(request: Request, response: Response) -> MemoryIndex:
        if not same_origin(request):
            raise HTTPException(403, "请在当前网页操作历史整理。")
        if not memory:
            raise HTTPException(409, "长期记忆功能当前关闭。")
        response.headers["Cache-Control"] = "no-store"
        return memory

    def check_session(token: str) -> None:
        if not active_session(token):
            raise HTTPException(401, "登录已失效，请重新登录。")

    def authorize(token: str) -> ScopeCheck:
        def allows(scope: SummaryScope) -> bool:
            check_session(token)
            return access.allows(scope)

        return allows

    async def admitting() -> None:
        status, enabled = await work_status("summary")
        if not enabled:
            raise HTTPException(409, status)

    @app.post(_HISTORY + "/preview")
    async def preview_history(
        request: Request,
        response: Response,
        token: Annotated[str, Depends(require_inspection)],
        body: Selection | PageSelection,
    ) -> HistoryPlan | BoundsPage:
        with _history_errors():
            result = await asyncio.to_thread(access.preview, index(request, response), token, body)
            await asyncio.to_thread(check_session, token)
            return result

    @app.post(_HISTORY + "/start")
    async def start_history(
        request: Request,
        response: Response,
        token: Annotated[str, Depends(require_ready)],
        body: StartHistory,
    ) -> HistoryJob:
        store = index(request, response)
        await admitting()
        with _history_errors():
            job = await store.start_history(body.reference, body.confirmed_count, authorize(token))
        on_change("memory")
        return job

    @app.post(_HISTORY + "/{id}/{action}")
    async def control_history(
        request: Request,
        response: Response,
        token: Annotated[str, Depends(require_ready)],
        key: Annotated[str, Path(alias="id", pattern=_REFERENCE)],
        action: HistoryAction,
        body: ControlHistory,
    ) -> HistoryJob:
        store = index(request, response)
        if action == "resume":
            await admitting()
        with _history_errors():
            job = await store.control_history(key, body.revision, action, authorize(token))
        on_change("memory")
        return job
