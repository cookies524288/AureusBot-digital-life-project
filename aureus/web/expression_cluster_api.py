"""Read the shared expression workbench and the separately granted resource projection."""

import asyncio
import hashlib
import json
import math
import re
import sqlite3
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError
from typing_extensions import TypedDict

from aureus.memory import (
    ExpressionClusterStore,
    ExpressionVectorIndex,
    LanguageKind,
    LanguageStore,
    VisibleExpressionCluster,
)
from aureus.memory.expression_ranking import usage_groups, usage_labels
from aureus.memory.language_matching import LanguageEntry
from aureus.memory.learning_workbench_ids import report_missing

from .auth import MAX_PASSWORD_LENGTH, LoginLockedError, LoginRejectedError, WebAuth
from .expression_cluster_grants import ExpressionClusterDisplay
from .learning_workbench_service import LearningWorkbench
from .resource_api import DEFAULT_SIZE, MAX_SIZE

type ExpressionClusterGrants = Callable[[str], Collection[str]]

_PATH = "/api/resources/learning/clusters"
_WORKBENCH = "/api/webui/expression/clusters"
_LOCATION = re.compile(r"[0-9a-f]{64}")
_NO_STORE = {"Cache-Control": "no-store"}
_MISSING = "找不到这个表达簇。"
WORKBENCH_CLUSTER_PAGE_SIZE = 50
WORKBENCH_MEMBER_PAGE_SIZE = 100
type DisplayScopes = Callable[[], Awaitable[frozenset[str]]]


class ExpressionClusterSummary(TypedDict):
    """One visible resource cluster with its opaque locator."""

    location: str
    number: int
    count: int
    title: str


class ExpressionClusters(TypedDict):
    """Counts and results after applying resource grants."""

    items: list[ExpressionClusterSummary]
    total: int
    next_offset: int | None


class ExpressionClusterMember(TypedDict):
    """The two text fields granted for resource display."""

    text: str
    detail: str


class ExpressionClusterDetail(TypedDict):
    """A visible slice of the selected resource cluster."""

    members: list[ExpressionClusterMember]
    total: int
    offset: int
    limit: int
    next_offset: int | None


class ClusterGrantDisabled(TypedDict):
    """Display grants are unavailable in this configuration."""

    enabled: Literal[False]


class ClusterGrantSelection(TypedDict):
    """A saved grant may outlive the selected version."""

    enabled: Literal[True]
    version: str | None
    granted: bool


class ClusterGrantAcknowledgement(BaseModel):
    """An empty JSON object acknowledges the update."""

    model_config = ConfigDict(extra="forbid")


class WorkbenchMember(TypedDict):
    """原工作台簇成员的响应字段。"""

    id: int
    situation: str
    style: str
    count: int
    chat_id: str | None
    chat_name: str | None
    checked: bool
    modified_by: Literal["ai", "user"] | None


class WorkbenchCluster(TypedDict):
    """原工作台簇及其成员的响应字段。"""

    embedding_profile_marker: str
    cluster_id: int
    situation: str
    size: int
    members: list[WorkbenchMember]


class WorkbenchClusterList(TypedDict):
    """Shared expression groups with the legacy index placeholders."""

    success: Literal[True]
    index_exists: bool
    index_path: str
    generated_at: None
    updated_at: None
    embedding_model: None
    embedding_dimension: None
    sample_count: int
    total_clusters: int
    offset: int
    limit: int
    next_offset: int | None
    clusters: list[WorkbenchCluster]


class WorkbenchClusterMembers(TypedDict):
    """The same page appears in the nested cluster and the legacy data field."""

    success: Literal[True]
    cluster: WorkbenchCluster
    data: list[WorkbenchMember]
    total_members: int
    offset: int
    limit: int
    next_offset: int | None


@dataclass(frozen=True)
class _ClusterPage:
    has_groups: bool
    total_clusters: int
    sample_count: int
    clusters: list[WorkbenchCluster]


def _marker(group: list[LanguageEntry]) -> str:
    versions = [(entry.entry_key, entry.detail, entry.text) for entry in group]
    return hashlib.sha256(json.dumps(versions).encode()).hexdigest()


def _matches(number: int, group: list[LanguageEntry], query: str) -> bool:
    return (
        not query
        or query in str(number)
        or any(
            query in entry.detail.casefold() or query in entry.text.casefold() for entry in group
        )
        or query in _marker(group)[:12]
    )


def _member(entry: LanguageEntry, identifier: int, labels: dict[str, str]) -> WorkbenchMember:
    scope = (
        entry.learning_source
        or entry.restricted_scope
        or next((key for key in entry.scope_keys if key in labels), None)
    )
    if scope not in labels:
        scope = None
    return {
        "id": identifier,
        "situation": entry.detail,
        "style": entry.text,
        "count": entry.count,
        "chat_id": scope,
        "chat_name": labels.get(scope) if scope else None,
        "checked": entry.review_status == "approved",
        "modified_by": None,
    }


class ClusterGrant(BaseModel):
    """一条明确选中的表达及其预览版本；空版本表示撤权。"""

    model_config = ConfigDict(extra="forbid")

    entry_key: str = Field(min_length=1, max_length=4096)
    version: str | None = Field(pattern=r"^[a-f0-9]{64}$")
    password: SecretStr = Field(max_length=MAX_PASSWORD_LENGTH)


def register_expression_cluster_routes(
    app: FastAPI,
    require_ready: Callable[..., Awaitable[str]],
    language: LanguageStore | None,
    store: ExpressionClusterStore | ExpressionVectorIndex | None,
    grants: ExpressionClusterGrants | None,
    session_is_active: Callable[[str], bool],
    *,
    display: ExpressionClusterDisplay | None = None,
    scopes: DisplayScopes | None = None,
    workbench: LearningWorkbench | None = None,
    active_space: Callable[[], Awaitable[str | None]] | None = None,
) -> None:
    """Keep resource grants independent of the signed-in learning workbench (D493)."""

    async def allowed_entries(token: str) -> dict[str, str]:
        if display is not None and scopes is not None:
            return await asyncio.to_thread(display.access, await scopes())
        return dict.fromkeys(grants(token), "") if grants is not None else {}

    async def browse(token: str, *, detail: bool = False) -> tuple[VisibleExpressionCluster, ...]:
        if not await asyncio.to_thread(session_is_active, token):
            raise HTTPException(401, "请先登录。", headers=_NO_STORE)
        if language is None or store is None:
            return ()
        try:
            allowed = await allowed_entries(token)
            if not allowed:
                clusters = ()
            elif isinstance(store, ExpressionVectorIndex) and display is not None:
                clusters = await asyncio.to_thread(
                    store.browse, language, allowed_entry_keys=allowed, authorized_versions=allowed
                )
            else:
                clusters = await asyncio.to_thread(
                    store.browse, language, allowed_entry_keys=allowed
                )
            current = await allowed_entries(token)
        except sqlite3.Error:
            raise HTTPException(503, "暂时无法读取表达簇。", headers=_NO_STORE) from None
        if not await asyncio.to_thread(session_is_active, token):
            raise HTTPException(401, "请先登录。", headers=_NO_STORE)
        if allowed != current:
            if detail:
                return ()
            raise HTTPException(409, "表达簇可见范围已变更，请刷新。", headers=_NO_STORE)
        return clusters

    @app.get(_PATH, response_model=ExpressionClusters)
    async def read_clusters(
        token: Annotated[str, Depends(require_ready)],
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=MAX_SIZE)] = DEFAULT_SIZE,
    ) -> JSONResponse:
        clusters = await browse(token)
        return JSONResponse(
            {
                "items": [
                    {
                        "location": cluster.location,
                        "number": number,
                        "count": len(cluster.members),
                        "title": cluster.members[0].text,
                    }
                    for number, cluster in enumerate(clusters[offset : offset + limit], offset + 1)
                ],
                "total": len(clusters),
                "next_offset": offset + limit if offset + limit < len(clusters) else None,
            },
            headers=_NO_STORE,
        )

    @app.get(_PATH + "/detail", response_model=ExpressionClusterDetail)
    async def read_detail(
        token: Annotated[str, Depends(require_ready)],
        location: str = "",
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=MAX_SIZE)] = DEFAULT_SIZE,
    ) -> JSONResponse:
        if _LOCATION.fullmatch(location):
            for cluster in await browse(token, detail=True):
                if cluster.location == location:
                    total = len(cluster.members)
                    return JSONResponse(
                        {
                            "members": [
                                {"text": member.text, "detail": member.detail}
                                for member in cluster.members[offset : offset + limit]
                            ],
                            "total": total,
                            "offset": offset,
                            "limit": limit,
                            "next_offset": offset + limit if offset + limit < total else None,
                        },
                        headers=_NO_STORE,
                    )
        raise HTTPException(404, _MISSING, headers=_NO_STORE)

    def projection(
        space: str | None,
        labels: dict[str, str] | None,
        offset: int,
        limit: int,
        search: str,
        multi_only: bool,
    ) -> _ClusterPage | None:
        assert language is not None
        pool = language.expression_pool()
        identifiers = language.workbench_ids(
            LanguageKind.EXPRESSION, (entry.entry_key for entry in pool)
        )
        entries = [entry for entry in pool if entry.entry_key in identifiers]
        report_missing(LanguageKind.EXPRESSION.value, len(pool) - len(entries))
        # Use the runtime's decoded snapshot, never blend historical embedding spaces.
        indexed = (
            store.indexed(space, entries)
            if entries and isinstance(store, ExpressionVectorIndex) and space is not None
            else []
        )
        groups = usage_groups(entries, usage_labels(indexed))
        groups.sort(key=len, reverse=True)
        # Assign numbers before filtering so details can locate the same group directly.
        query = search.strip().casefold()
        filtered = [
            (number, group)
            for number, group in enumerate(groups, start=1)
            if not multi_only or len(group) > 1
            if _matches(number, group, query)
        ]
        page = filtered[offset : offset + limit]
        selected = [entry for _, group in page for entry in group]
        if len(language.current_expressions(selected)) != len(selected):
            return None
        result: list[WorkbenchCluster] = []
        for number, group in page:
            result.append(
                {
                    "embedding_profile_marker": _marker(group),
                    "cluster_id": number,
                    "situation": group[0].detail,
                    "size": len(group),
                    "members": [
                        _member(entry, identifiers[entry.entry_key], labels) for entry in group
                    ]
                    if labels is not None
                    else [],
                }
            )
        return _ClusterPage(bool(groups), len(filtered), sum(len(g) for _, g in filtered), result)

    async def workbench_clusters(
        request: Request,
        token: str,
        offset: int,
        limit: int,
        *,
        search: str = "",
        multi_only: bool = False,
        detail: bool = False,
    ) -> _ClusterPage:
        if request.headers.get("sec-fetch-site") == "cross-site":
            raise HTTPException(403, "请从当前网页访问学习资料。", headers=_NO_STORE)
        if not await asyncio.to_thread(session_is_active, token):
            raise HTTPException(401, "请先登录。", headers=_NO_STORE)
        if workbench is None or language is None:
            return _ClusterPage(False, 0, 0, [])
        try:
            space = await active_space() if active_space else None
            labels = await asyncio.to_thread(workbench.scopes) if detail else None
            projected = await asyncio.to_thread(
                projection, space, labels, offset, limit, search, multi_only
            )
            current = await asyncio.to_thread(workbench.scopes) if detail else None
            current_space = await active_space() if active_space else None
        except sqlite3.Error:
            raise HTTPException(503, "暂时无法读取表达簇。", headers=_NO_STORE) from None
        if not await asyncio.to_thread(session_is_active, token):
            raise HTTPException(401, "请先登录。", headers=_NO_STORE)
        if projected is None or labels != current or space != current_space:
            if detail:
                raise HTTPException(404, _MISSING, headers=_NO_STORE)
            raise HTTPException(409, "表达簇可见范围已变更，请刷新。", headers=_NO_STORE)
        return projected

    @app.get(_WORKBENCH, response_model=WorkbenchClusterList)
    async def workbench_list(
        request: Request,
        token: Annotated[str, Depends(require_ready)],
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=WORKBENCH_CLUSTER_PAGE_SIZE)] = (
            WORKBENCH_CLUSTER_PAGE_SIZE
        ),
        search: Annotated[str, Query(max_length=200)] = "",
        multi_only: bool = False,
    ) -> JSONResponse:
        page = await workbench_clusters(
            request, token, offset, limit, search=search, multi_only=multi_only
        )
        return JSONResponse(
            {
                "success": True,
                "index_exists": page.has_groups,
                "index_path": "",
                "generated_at": None,
                "updated_at": None,
                "embedding_model": None,
                "embedding_dimension": None,
                "sample_count": page.sample_count,
                "total_clusters": page.total_clusters,
                "offset": offset,
                "limit": limit,
                "next_offset": offset + limit if offset + limit < page.total_clusters else None,
                "clusters": page.clusters,
            },
            headers=_NO_STORE,
        )

    @app.get(_WORKBENCH + "/{cluster_id}/members", response_model=WorkbenchClusterMembers)
    async def workbench_members(
        request: Request,
        token: Annotated[str, Depends(require_ready)],
        cluster_id: int,
        profile_marker: Annotated[str, Query(pattern=r"^[a-f0-9]{64}$")],
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=WORKBENCH_MEMBER_PAGE_SIZE)] = (
            WORKBENCH_MEMBER_PAGE_SIZE
        ),
    ) -> JSONResponse:
        page = await workbench_clusters(request, token, max(0, cluster_id - 1), 1, detail=True)
        for cluster in page.clusters:
            matched = (
                cluster["cluster_id"] == cluster_id
                and cluster["embedding_profile_marker"] == profile_marker
            )
            if matched:
                members = cluster["members"][offset : offset + limit]
                return JSONResponse(
                    {
                        "success": True,
                        "cluster": {**cluster, "members": members},
                        "data": members,
                        "total_members": len(cluster["members"]),
                        "offset": offset,
                        "limit": limit,
                        "next_offset": offset + limit
                        if offset + limit < len(cluster["members"])
                        else None,
                    },
                    headers=_NO_STORE,
                )
        raise HTTPException(404, _MISSING, headers=_NO_STORE)


def register_expression_cluster_grants(
    app: FastAPI,
    require_ready: Callable[..., Awaitable[str]],
    session_is_active: Callable[[str], bool],
    same_origin: Callable[[Request], bool],
    auth: WebAuth,
    display: ExpressionClusterDisplay | None,
    scopes: DisplayScopes | None,
) -> None:
    """授权只接受已登录管理员在表达列表中明确选择的原件。"""

    def active(token: str) -> bool:
        return session_is_active(token) and not auth.password_is_default

    async def is_active(token: str) -> bool:
        return await asyncio.to_thread(active, token)

    @app.get(_PATH + "/grants", response_model=ClusterGrantDisabled | ClusterGrantSelection)
    async def selection(
        token: Annotated[str, Depends(require_ready)],
        entry_key: Annotated[str, Query(min_length=1, max_length=4096)],
    ) -> JSONResponse:
        if display is None or scopes is None:
            return JSONResponse({"enabled": False}, headers=_NO_STORE)
        try:
            original = await scopes()
            version, saved = await asyncio.to_thread(display.selection, entry_key, original)
            current = await scopes()
        except sqlite3.Error:
            raise HTTPException(503, "暂时无法读取表达展示授权。", headers=_NO_STORE) from None
        if not await is_active(token):
            raise HTTPException(401, "请先登录。", headers=_NO_STORE)
        if not original <= current:
            raise HTTPException(409, "来源范围已变更，请重新选择。", headers=_NO_STORE)
        return JSONResponse(
            {"enabled": True, "version": version, "granted": saved}, headers=_NO_STORE
        )

    @app.put(_PATH + "/grants", response_model=ClusterGrantAcknowledgement)
    async def update(
        request: Request, token: Annotated[str, Depends(require_ready)]
    ) -> JSONResponse:
        if not same_origin(request):
            raise HTTPException(403, "请在当前网页操作。", headers=_NO_STORE)
        if display is None or scopes is None:
            raise HTTPException(503, "没有接入表达簇展示授权。", headers=_NO_STORE)
        try:
            body = ClusterGrant.model_validate(await request.json())
        except (ValidationError, ValueError, RecursionError):
            raise HTTPException(422, "请选择表达并确认密码。", headers=_NO_STORE) from None
        if not await is_active(token):
            raise HTTPException(401, "请先登录。", headers=_NO_STORE)
        try:
            await asyncio.to_thread(
                auth.confirm_password,
                body.password.get_secret_value(),
                request.client.host if request.client else "",
            )
        except LoginRejectedError:
            raise HTTPException(403, "密码不对。", headers=_NO_STORE) from None
        except LoginLockedError as error:
            seconds = max(1, math.ceil(error.retry_after.total_seconds()))
            raise HTTPException(
                429, str(error), headers={**_NO_STORE, "Retry-After": str(seconds)}
            ) from None
        try:
            allowed = await scopes() if body.version is not None else frozenset()
            applied = await asyncio.to_thread(
                display.set_grant, body.entry_key, body.version, allowed, lambda: active(token)
            )
        except sqlite3.Error:
            raise HTTPException(503, "暂时无法保存表达展示授权。", headers=_NO_STORE) from None
        if not await is_active(token):
            raise HTTPException(401, "请先登录。", headers=_NO_STORE)
        if not applied:
            raise HTTPException(409, "表达版本或来源已变更，请重新选择。", headers=_NO_STORE)
        return JSONResponse({}, headers=_NO_STORE)
