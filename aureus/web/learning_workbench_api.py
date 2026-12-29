"""MaiBot 062d45c 学习工作台的同源资料契约，GPL-3.0。

来源 https://github.com/Mai-with-u/MaiBot/tree/062d45c/src/webui/routers。
使用 Aureus 登录、当前来源授权、权威存储和可逆移除，D109 不提供语言审批门槛。
"""

import asyncio
import json
import sqlite3
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import uuid4

from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    File,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from aureus.common import Clock
from aureus.memory import LanguageKind
from aureus.memory.language import LanguagePackageRow
from aureus.memory.language_package import read_package
from aureus.memory.workbench_id_backfill import BackfillProgress, WorkbenchIdBackfill
from aureus.web import learning_workbench_contracts as contracts
from aureus.web.learning_workbench_emoji import register_workbench_emoji_routes
from aureus.web.learning_workbench_models import (
    ExpressionFields,
    JargonBatch,
    JargonFields,
    LanguageBatch,
    LanguageExport,
    LanguageImport,
    LanguageListQuery,
    LegacyConfirmation,
    SessionLanguageDisable,
)
from aureus.web.learning_workbench_service import (
    JARGON_STATUSES,
    LearningWorkbench,
    emoji_review_message,
)
from aureus.web.legacy_expression_import import MAX_LEGACY_BYTES, read_legacy_expressions

_LEGACY_PREVIEW_TTL = timedelta(minutes=15)


# This schema shares its name with the memory type, so OpenAPI includes its module path.
class EmojiReview(BaseModel):
    """表情右下角审批保留三态中的明确结论。"""

    model_config = ConfigDict(extra="forbid")
    verdict: Literal["approved", "rejected"]


class TextCandidateImport(BaseModel):
    """用户在长文预览中勾选的候选。"""

    model_config = ConfigDict(extra="forbid")
    kind: LanguageKind
    targets: list[str] = Field(default_factory=list, max_length=100)
    is_global: bool = False
    candidates: list[dict[str, str]] = Field(min_length=1, max_length=100)


def register_learning_workbench_routes(
    app: FastAPI,
    service: LearningWorkbench,
    require_ready: Callable[..., Awaitable[str]],
    same_origin: Callable[[Request], bool],
    session_is_active: Callable[[str], bool],
    clock: Clock | None = None,
    workbench_id_backfill: WorkbenchIdBackfill | None = None,
) -> None:
    """原工作台路径直接服务同一库；所有变更要求同源和有效登录。"""

    async def authenticated(request: Request, token: Annotated[str, Depends(require_ready)]) -> str:
        if request.headers.get("sec-fetch-site") == "cross-site":
            raise HTTPException(403, "请从当前网页访问学习资料。")
        if request.method != "GET" and not same_origin(request):
            raise HTTPException(403, "请从当前网页维护学习资料。")
        if not await asyncio.to_thread(session_is_active, token):
            raise HTTPException(401, "请先登录。")
        return token

    router = APIRouter(prefix="/api/webui", dependencies=[Depends(authenticated)])
    workbench_clock = clock or service.clock
    previews: dict[str, tuple[str, datetime, dict[str, list[LanguagePackageRow]]]] = {}

    @router.get("/workbench-ids/status", response_model=BackfillProgress)
    async def workbench_ids_status() -> dict[str, Any]:
        """整理进度只读公开；没有接入整理任务时视为已完成（D208 第四条）。"""
        snapshot = (
            await asyncio.to_thread(workbench_id_backfill.progress)
            if workbench_id_backfill is not None
            else BackfillProgress(0, 0, True, None)
        )
        return {
            "done": snapshot.done,
            "total": snapshot.total,
            "finished": snapshot.finished,
            "error": snapshot.error,
        }

    async def run(function: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        try:
            return await asyncio.to_thread(function, *args, **kwargs)
        except LookupError as error:
            raise HTTPException(404, str(error)) from None
        except PermissionError as error:
            raise HTTPException(403, str(error)) from None
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        except OSError:
            raise HTTPException(503, "暂时无法读取或保存学习资料。") from None

    def register_language(kind: LanguageKind) -> None:
        path = f"/{kind}"
        expression = kind == LanguageKind.EXPRESSION
        page_model = (
            contracts.WorkbenchPage[contracts.ExpressionRow]
            if expression
            else contracts.WorkbenchPage[contracts.JargonRow]
        )
        detail_model = (
            contracts.WorkbenchData[contracts.ExpressionRow]
            if expression
            else contracts.WorkbenchData[contracts.JargonRow]
        )
        stats_model = (
            contracts.WorkbenchData[contracts.ExpressionStatistics]
            if expression
            else contracts.WorkbenchData[contracts.JargonStatistics]
        )
        export_model = contracts.ExpressionExport if expression else contracts.JargonExport

        @router.get(path + "/list", response_model=page_model)
        async def listing(query: Annotated[LanguageListQuery, Query()]) -> dict[str, Any]:
            if service.language is None:
                raise HTTPException(422, "学习功能当前关闭。")
            targets = query.targets()
            offset = (query.page - 1) * query.page_size
            if kind == LanguageKind.EXPRESSION:
                if (
                    query.is_jargon is not None
                    or query.is_global is not None
                    or query.is_complete is not None
                    or (query.jargon_status is not None and query.jargon_status in JARGON_STATUSES)
                ):
                    items, total = [], 0
                else:
                    items, total = await run(
                        service.expression_page,
                        targets,
                        query.search,
                        offset,
                        query.page_size,
                        ascending=query.sort_by.endswith("_asc"),
                        order_by="created" if query.sort_by.startswith("created") else "activity",
                        removed=query.removed,
                    )
            else:
                items, total = await run(
                    service.jargon_page,
                    targets,
                    query.search,
                    offset,
                    query.page_size,
                    jargon_status=JARGON_STATUSES.get(query.jargon_status, "")
                    if query.jargon_status is not None
                    else None,
                    created_by="MANUAL" if query.jargon_status == "manual_jargon" else None,
                    is_jargon=query.is_jargon,
                    is_global=query.is_global,
                    is_complete=query.is_complete,
                    ascending=query.sort_by.endswith("_asc"),
                    order_by="created" if query.sort_by.startswith("created") else "activity",
                    removed=query.removed,
                )
            return {
                "success": True,
                "total": total,
                "page": query.page,
                "page_size": query.page_size,
                "data": items,
            }

        @router.get(path + "/chats", response_model=contracts.WorkbenchChats)
        @router.get(path + "/chat-targets", response_model=contracts.WorkbenchChats)
        async def chats() -> dict[str, Any]:
            targets = await run(service.language_chats, kind)
            return {"success": True, "total": len(targets), "data": targets}

        @router.get(path + "/groups", response_model=contracts.WorkbenchGroups)
        async def groups() -> dict[str, Any]:
            return {"success": True, "data": [], "groups": []}

        @router.get(path + "/stats/summary", response_model=stats_model)
        async def stats() -> dict[str, Any]:
            return {"success": True, "data": await run(service.language_statistics, kind)}

        @router.post(path + "/batch/delete", response_model=contracts.WorkbenchDeletion)
        async def remove(body: LanguageBatch) -> dict[str, Any]:
            count = await run(service.remove_language, kind, body.ids)
            if count is None:
                raise HTTPException(409, "条目状态已变化，没有修改。")
            return {"success": True, "message": "已移入回收站。", "deleted_count": count}

        @router.post(path + "/export", response_model=export_model)
        async def export(body: LanguageExport) -> Response:
            scope = body.chat_id
            if body.ids == []:
                raise HTTPException(422, "请至少选择一条要导出的记录。")
            visible = await run(service.language_payloads, kind)
            selected = [
                row
                for row in visible
                if (body.ids is None or row["id"] in body.ids)
                and (
                    scope is None
                    or row.get("chat_id") == scope
                    or scope in row.get("session_ids", [])
                )
                and (not body.is_global or (not row.get("chat_id") and not row.get("session_ids")))
            ]
            if body.ids is not None and len(selected) != len(set(body.ids)):
                raise HTTPException(400, "部分记录不存在或不属于当前范围。")
            records = await run(service.export_language, kind, [row["id"] for row in selected])
            timestamp = workbench_clock.now().isoformat()
            if kind == LanguageKind.EXPRESSION:
                package = {
                    "success": True,
                    "version": 1,
                    "type": "maibot.expression.export",
                    "exported_at": timestamp,
                    "source_chat_name": "Aureus",
                    "count": len(records),
                    "expressions": records,
                }
            else:
                package = {
                    "success": True,
                    "version": 1,
                    "type": "maibot.jargon.export",
                    "exported_at": timestamp,
                    "include_chat_info": False,
                    "count": len(records),
                    "jargons": records,
                }
            return Response(
                json.dumps(package, ensure_ascii=False),
                media_type="application/json",
                headers={
                    "Cache-Control": "no-store",
                    "Content-Disposition": f'attachment; filename="aureus-{kind}.json"',
                },
            )

        @router.post(path + "/import", response_model=contracts.WorkbenchImport)
        async def import_entries(
            request: Request,
            token: Annotated[str, Depends(authenticated)],
        ) -> dict[str, Any]:
            raw = await request.body()
            if len(raw) > 8 * 1024 * 1024:
                raise HTTPException(413, "资源包不能超过8 MiB。")
            try:
                body = LanguageImport.model_validate_json(raw)
            except ValidationError:
                raise HTTPException(422, "导入字段格式不符合请求契约。") from None
            scopes = tuple(
                dict.fromkeys(
                    filter(
                        None,
                        (
                            body.chat_id,
                            body.session_id,
                            *body.session_ids,
                            *body.target_session_ids,
                        ),
                    )
                )
            )
            if body.is_global and scopes:
                raise HTTPException(422, "共享导入不能同时指定会话。")
            items = body.expressions if kind == LanguageKind.EXPRESSION else body.jargons
            if not items:
                raise HTTPException(422, "请选择至少一条候选。")
            if kind == LanguageKind.EXPRESSION:
                if body.chat_id and len(scopes) != 1:
                    raise HTTPException(422, "表达方式请选择一个目标会话。")
                package = {
                    "success": True,
                    "version": 1,
                    "type": "maibot.expression.export",
                    "exported_at": workbench_clock.now().isoformat(),
                    "source_chat_name": "Aureus",
                    "count": len(items),
                    "expressions": items,
                }
            else:
                adapted_items = [
                    {**item, "created_by": str(item.get("created_by", "manual")).lower()}
                    for item in items
                ]
                package = {
                    "success": True,
                    "version": 1,
                    "type": "maibot.jargon.export",
                    "exported_at": workbench_clock.now().isoformat(),
                    "include_chat_info": False,
                    "count": len(items),
                    "jargons": adapted_items,
                }
            try:
                rows = read_package(kind, json.dumps(package, ensure_ascii=False).encode())
            except ValueError as error:
                raise HTTPException(422, str(error)) from None
            try:
                added = await run(
                    service.import_language,
                    kind,
                    rows,
                    scopes,
                    overwrite=body.conflict_strategy == "overwrite",
                    active=lambda: session_is_active(token),
                )
            except ValueError as error:
                raise HTTPException(422, str(error)) from None
            return {
                "success": True,
                "imported_count": added,
                "skipped_count": len(rows) - added,
                "failed_count": 0,
                "message": "导入已完成。",
            }

        @router.post(path + "/clear", status_code=409, response_model=contracts.WorkbenchRejection)
        async def clear(body: dict[str, str]) -> dict[str, Any]:
            raise HTTPException(409, "按群清除已停用；请在全局目录中选择具体条目后移除。")

        @router.get(path + "/{identifier}", response_model=detail_model)
        async def detail(identifier: int) -> dict[str, Any]:
            await run(service.language_target, kind, identifier)
            rows = await run(service.language_payloads, kind)
            return {"success": True, "data": next(row for row in rows if row["id"] == identifier)}

        @router.delete(path + "/{identifier}", response_model=contracts.WorkbenchDeletion)
        async def delete(identifier: int) -> dict[str, Any]:
            return await remove(LanguageBatch(ids=[identifier]))

    for kind in LanguageKind:
        register_language(kind)

    @router.post("/session/disable-language", response_model=contracts.SessionLanguageDisabled)
    async def disable_session_language(
        body: SessionLanguageDisable,
        token: Annotated[str, Depends(authenticated)],
    ) -> dict[str, Any]:
        """一键停用指定会话下全部处于启用状态的表达方式与黑话。"""
        expression_count, jargon_count = await run(
            service.disable_session_language,
            body.scope,
            active=lambda: session_is_active(token),
        )
        total = expression_count + jargon_count
        message = (
            f"已停用该会话的 {expression_count} 条表达方式和 {jargon_count} 条黑话。"
            if total
            else "该会话当前没有处于启用状态的表达方式或黑话。"
        )
        return {
            "success": True,
            "scope": body.scope,
            "expression_disabled_count": expression_count,
            "jargon_disabled_count": jargon_count,
            "disabled_count": total,
            "message": message,
        }

    @router.post(
        "/expression/legacy-import/preview",
        status_code=422,
        response_model=contracts.WorkbenchRejection,
    )
    async def legacy_path_preview() -> dict[str, Any]:
        raise HTTPException(422, "只支持上传旧版数据库，不能访问服务器文件路径。")

    @router.post(
        "/expression/legacy-import/preview-file", response_model=contracts.LegacyExpressionPreview
    )
    async def legacy_preview(
        token: Annotated[str, Depends(authenticated)],
        file: Annotated[UploadFile, File(...)],
    ) -> dict[str, Any]:
        data = await file.read(MAX_LEGACY_BYTES + 1)
        if len(data) > MAX_LEGACY_BYTES:
            raise HTTPException(413, "旧版数据库不能超过 32 MiB。")
        try:
            groups = await run(read_legacy_expressions, data)
        except sqlite3.Error:
            raise HTTPException(422, "无法读取上传的旧版表达数据库。") from None
        labels = await run(service.scopes)
        if not await asyncio.to_thread(session_is_active, token):
            raise HTTPException(401, "请先登录。")
        now = workbench_clock.now()
        for identifier, (owner, deadline, _) in tuple(previews.items()):
            if (
                deadline <= now
                or owner == token
                or not await asyncio.to_thread(session_is_active, owner)
            ):
                del previews[identifier]
        if len(previews) >= 4:
            raise HTTPException(429, "其他旧版导入预览尚未完成。")
        identifier = uuid4().hex
        previews[identifier] = (token, now + _LEGACY_PREVIEW_TTL, groups)
        return {
            "success": True,
            "db_path": identifier,
            "total_count": sum(map(len, groups.values())),
            "matched_count": sum(len(rows) for key, rows in groups.items() if key in labels),
            "unmatched_count": sum(len(rows) for key, rows in groups.items() if key not in labels),
            "groups": [
                {
                    "old_chat_id": key,
                    "expression_count": len(rows),
                    "platform": None,
                    "target_id": None,
                    "chat_type": None,
                    "matched_session_id": key if key in labels else None,
                    "matched_chat_name": labels.get(key),
                    "matched": key in labels,
                    "matched_sessions": [{"session_id": key, "chat_name": labels[key]}]
                    if key in labels
                    else [],
                }
                for key, rows in groups.items()
            ],
        }

    @router.post(
        "/expression/legacy-import/import", response_model=contracts.LegacyExpressionImport
    )
    async def legacy_import(
        body: LegacyConfirmation,
        token: Annotated[str, Depends(authenticated)],
    ) -> dict[str, Any]:
        preview = previews.get(body.db_path)
        if preview is None or preview[0] != token or preview[1] <= workbench_clock.now():
            raise HTTPException(409, "旧版预览已失效，请重新上传。")
        if service.language is None:
            raise HTTPException(409, "学习功能当前关闭。")
        saved = preview[2]
        groups = []
        seen = set()
        for mapping in body.mappings:
            key = mapping.old_chat_id
            if key in seen or key not in saved:
                raise HTTPException(422, "所选旧会话不属于当前预览。")
            seen.add(key)
            targets = tuple(
                dict.fromkeys(filter(None, (mapping.target_chat_id, *mapping.target_chat_ids)))
            )
            if targets:
                groups.append((saved[key], targets))
        if not groups:
            raise HTTPException(422, "至少要映射一个当前会话。")
        previews.pop(body.db_path)
        added = await run(
            service.import_legacy_expressions,
            groups,
            workbench_clock.now(),
            lambda: session_is_active(token),
        )
        if added is None:
            raise HTTPException(409, "登录或来源已变更；没有写入。")
        return {
            "success": True,
            "message": "旧版表达已导入。",
            "imported_count": added,
            "skipped_count": sum(len(rows) for rows, _ in groups) - added,
            "failed_count": 0,
            "ignored_group_count": len(saved) - len(groups),
        }

    @router.post("/expression/", response_model=contracts.WorkbenchUpdate[contracts.ExpressionRow])
    async def create_expression(body: ExpressionFields) -> dict[str, Any]:
        if body.style is None or body.situation is None:
            raise HTTPException(422, "请填写情境和表达方式。")
        if body.is_global and body.chat_id:
            raise HTTPException(422, "共享创建不能同时指定来源会话。")
        row = await run(
            service.create_language,
            LanguageKind.EXPRESSION,
            body.style,
            body.situation,
            body.chat_id,
        )
        return {"success": True, "message": "已保存表达。", "data": row}

    @router.patch(
        "/expression/{identifier}",
        response_model=contracts.WorkbenchUpdate[contracts.ExpressionRow],
    )
    async def update_expression(identifier: int, body: ExpressionFields) -> dict[str, Any]:
        if body.chat_id is not None or body.is_global:
            raise HTTPException(422, "来源由原件确定，请通过会话授权入口维护。")
        row = await run(
            service.update_language,
            LanguageKind.EXPRESSION,
            identifier,
            body.style,
            body.situation,
            body.is_enabled,
        )
        return {"success": True, "message": "已保存修订。", "data": row}

    @router.post("/jargon/", response_model=contracts.WorkbenchUpdate[contracts.JargonRow])
    async def create_jargon(body: JargonFields) -> dict[str, Any]:
        if body.content is None:
            raise HTTPException(422, "请填写黑话。")
        targets = set(body.session_ids or []) | ({body.session_id} if body.session_id else set())
        if len(targets) > 1 or (body.is_global and targets):
            raise HTTPException(422, "创建时请选择单个来源，跨会话使用沿用当前召回规则。")
        row = await run(
            service.create_language,
            LanguageKind.JARGON,
            body.content,
            body.meaning or "",
            next(iter(targets), None),
        )
        return {"success": True, "message": "已保存黑话。", "data": row}

    @router.patch(
        "/jargon/{identifier}", response_model=contracts.WorkbenchUpdate[contracts.JargonRow]
    )
    async def update_jargon(
        identifier: int,
        body: JargonFields,
        token: Annotated[str, Depends(authenticated)],
    ) -> dict[str, Any]:
        if (
            body.session_id is not None
            or body.session_ids is not None
            or body.is_global is not None
        ):
            raise HTTPException(422, "来源由原件确定，请通过会话授权入口维护。")
        if body.is_jargon is not None:
            await run(
                service.classify_jargons,
                [identifier],
                body.is_jargon,
                lambda: session_is_active(token),
            )
        row = await run(
            service.update_language,
            LanguageKind.JARGON,
            identifier,
            body.content,
            body.meaning,
            body.is_enabled,
        )
        return {"success": True, "message": "已保存黑话。", "data": row}

    @router.post("/jargon/batch/set-jargon", response_model=contracts.WorkbenchJargonClassification)
    async def classify(
        body: JargonBatch,
        token: Annotated[str, Depends(authenticated)],
    ) -> dict[str, Any]:
        changed = await run(
            service.classify_jargons, body.ids, body.is_jargon, lambda: session_is_active(token)
        )
        return {"success": True, "message": "已保存定性。", "changed": changed}

    async def review_emoji(identifier: int, body: EmojiReview) -> dict[str, Any]:
        entry = await run(service.emoji_target, identifier)
        if entry.digest is None:
            raise HTTPException(409, "该表情缺少原件。")
        assert service.emojis is not None
        result = await run(service.review_emoji, entry.digest, body.verdict)
        if result is None:
            raise HTTPException(409, "表情已变化。")
        return {
            "success": True,
            "data": await run(service.emoji_payload, identifier),
            "is_registered": result.is_registered,
            "reason": result.reason,
            "message": emoji_review_message(result.reason),
        }

    register_workbench_emoji_routes(
        router, service, authenticated, session_is_active, run, review_emoji
    )
    app.include_router(router)
