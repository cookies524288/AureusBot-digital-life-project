"""Emoji workbench routes adapted from MaiBot 062d45c, GPL-3.0.

Source: https://github.com/Mai-with-u/MaiBot/tree/062d45c/src/webui/routers
"""

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable
from hashlib import sha256
from os import stat_result
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.datastructures import UploadFile as MultipartFile
from starlette.formparsers import MultiPartException, MultiPartParser

from aureus.memory.emoji import MAX_EMOJI_BYTES
from aureus.web import learning_emoji_contracts as contracts
from aureus.web.learning_workbench_contracts import WorkbenchData, WorkbenchPage, WorkbenchUpdate
from aureus.web.learning_workbench_service import LearningWorkbench

_MAX_BATCH_EMOJIS = 20
_MAX_BATCH_EMOJI_BYTES = _MAX_BATCH_EMOJIS * MAX_EMOJI_BYTES + 64 * 1024


def _etag_matches(header: str | None, etag: str) -> bool:
    """按 HTTP If-None-Match 的逗号列表比较强、弱 ETag。"""
    if not header:
        return False
    values = {value.strip() for value in header.split(",")}
    return "*" in values or etag in values or f"W/{etag}" in values


def _thumbnail_metadata(path: Path) -> tuple[dict[str, str], stat_result] | None:
    """按缓存文件名、大小和修改时间生成 ETag；文件已消失时返回 None。"""
    try:
        stat = path.stat()
    except OSError:
        return None
    value = f"{path.name}:{stat.st_size}:{stat.st_mtime_ns}".encode()
    headers = {"Cache-Control": "private, no-cache", "ETag": f'"{sha256(value).hexdigest()}"'}
    return headers, stat


class EmojiFields(BaseModel):
    """目录状态与独立审批保持各自接口。"""

    model_config = ConfigDict(extra="forbid")
    description: str | None = Field(default=None, max_length=500)
    emotion: str | None = Field(default=None, max_length=1000)
    is_registered: bool | None = None
    is_banned: bool | None = None


class EmojiBatch(BaseModel):
    """批量目标仅接受同源、当前可管理整数编号。"""

    model_config = ConfigDict(extra="forbid")
    emoji_ids: list[int] = Field(min_length=1, max_length=100)


class EmojiUpload(BaseModel):
    """JSON-less媒体上传的头部字段；原件通过请求流读取。"""

    description: str = Field(default="", max_length=500)
    emotion: str = Field(default="", max_length=1000)
    is_registered: bool = True


def register_workbench_emoji_routes(
    router: APIRouter,
    service: LearningWorkbench,
    authenticated: Callable[..., Awaitable[str]],
    session_is_active: Callable[[str], bool],
    run: Callable[..., Awaitable[Any]],
    review_emoji: Callable[..., Awaitable[dict[str, Any]]],
) -> None:
    """Use the workbench router's authentication and shared storage error mapping."""

    @router.get("/emoji/list", response_model=WorkbenchPage[contracts.WorkbenchEmoji])
    async def emojis(
        page: Annotated[int, Query(ge=1)] = 1,
        page_size: Annotated[int, Query(ge=1, le=100)] = 20,
        search: str = "",
        is_registered: bool | None = None,
        is_banned: bool | None = None,
        status: str | None = None,
        format: str | None = None,
        sort_by: Literal["recent", "most_used", "most_collected", "last_used"] = "recent",
        sort_order: Literal["asc", "desc"] = "desc",
        review: Literal["approved", "rejected", "unreviewed"] | None = None,
        removed: bool = False,
    ) -> dict[str, Any]:
        rows, total = await run(
            service.emoji_page,
            search=search,
            page=page,
            page_size=page_size,
            status=status,
            review=review,
            format=format,
            sort=sort_by,
            ascending=sort_order == "asc",
            removed=removed,
            is_registered=is_registered,
            is_banned=is_banned,
        )
        return {
            "success": True,
            "total": total,
            "page": page,
            "page_size": page_size,
            "data": rows,
        }

    @router.get("/emoji/{identifier}", response_model=WorkbenchData[contracts.WorkbenchEmoji])
    async def emoji(identifier: int) -> dict[str, Any]:
        return {"success": True, "data": await run(service.emoji_payload, identifier)}

    @router.get(
        "/emoji/stats/summary", response_model=WorkbenchData[contracts.WorkbenchEmojiStatistics]
    )
    async def emoji_stats() -> dict[str, Any]:
        counts = await service.emoji_stats()
        assert service.emojis is not None
        return {
            "success": True,
            "data": {
                "total": counts["total"],
                "registered": counts["registered"],
                "registration_limit": service.emojis.registration_limit,
                "review_auto_register": service.emojis.review_auto_register,
                "banned": counts["banned"],
                "unregistered": counts["unregistered"],
                "known": counts["known"],
                "unknown": counts["unknown"],
                "adopted": counts["registered"],
                "discarded": counts["banned"],
                "removed": counts["removed"],
                "candidate_count": counts["candidate_count"],
                "formats": counts["formats"],
                "top_used": [],
            },
        }

    @router.get(
        "/emoji/stats/vector-coverage",
        response_model=WorkbenchData[contracts.WorkbenchEmojiVectors],
    )
    async def emoji_vector_coverage() -> dict[str, Any]:
        return {"success": True, "data": await service.emoji_vector_coverage()}

    @router.post(
        "/emoji/{identifier}/register", response_model=WorkbenchUpdate[contracts.WorkbenchEmoji]
    )
    async def register_emoji(identifier: int) -> dict[str, Any]:
        entry = await run(service.find_emoji, identifier)
        assert service.emojis is not None and entry.digest is not None
        if entry.is_removed:
            raise HTTPException(409, "已移除的表情不能登记。")
        await run(service.update_emoji_catalog, entry.digest, is_registered=True)
        return {**await emoji(identifier), "message": "表情包已登记。"}

    @router.post(
        "/emoji/{identifier}/ban", response_model=WorkbenchUpdate[contracts.WorkbenchEmoji]
    )
    async def ban_emoji(identifier: int) -> dict[str, Any]:
        entry = await run(service.find_emoji, identifier)
        assert service.emojis is not None and entry.digest is not None
        await run(service.update_emoji_catalog, entry.digest, is_banned=True)
        return {**await emoji(identifier), "message": "表情包已封禁。"}

    @router.post("/emoji/batch/delete", response_model=contracts.WorkbenchEmojiDeletion)
    async def batch_delete_emoji(body: EmojiBatch) -> dict[str, Any]:
        if not await run(service.set_emoji_removed, body.emoji_ids, True):
            raise HTTPException(409, "所选表情已变化，没有修改。")
        return {
            "success": True,
            "message": "已移入回收站。",
            "deleted_count": len(body.emoji_ids),
            "failed_count": 0,
            "failed_ids": [],
        }

    @router.delete("/emoji/{identifier}", response_model=contracts.WorkbenchEmojiDeletion)
    async def delete_emoji(identifier: int) -> dict[str, Any]:
        if identifier <= 0:
            raise HTTPException(422, "请选择有效的表情编号。")
        return await batch_delete_emoji(EmojiBatch(emoji_ids=[identifier]))

    @router.post("/emoji/upload", response_model=contracts.WorkbenchEmojiUpload)
    async def upload_emoji(
        token: Annotated[str, Depends(authenticated)],
        file: Annotated[UploadFile, File(...)],
        description: Annotated[str, Form(...)],
    ) -> dict[str, Any]:
        try:
            data = await file.read(MAX_EMOJI_BYTES + 1)
            if len(data) > MAX_EMOJI_BYTES:
                raise HTTPException(413, f"图片不能超过 {MAX_EMOJI_BYTES // (1024 * 1024)} MiB。")
        except HTTPException:
            raise
        except (OSError, ValueError):
            raise HTTPException(422, "无法读取表情上传文件。") from None
        if not file.filename or not description.strip():
            raise HTTPException(422, "请选择有效图片并填写情感标签。")
        tags = tuple(tag.strip() for tag in description.split(",") if tag.strip())
        if service.emojis is None:
            raise HTTPException(409, "表情库当前关闭。")
        digest, created = await run(
            service.upload_emoji,
            bytes(data),
            description=description,
            tags=tags,
            is_registered=False,
            allowed=lambda: session_is_active(token),
        )
        return {
            "success": True,
            "digest": digest,
            "created": created,
            "registered": await run(service.emojis.is_registered, digest),
        }

    @router.post("/emoji/batch/upload", response_model=contracts.WorkbenchEmojiBatchUpload)
    async def batch_upload_emoji(
        request: Request,
        token: Annotated[str, Depends(authenticated)],
    ) -> dict[str, Any]:
        if service.emojis is None:
            raise HTTPException(409, "表情库当前关闭。")
        if (
            request.headers.get("content-type", "").split(";", 1)[0].lower()
            != "multipart/form-data"
        ):
            raise HTTPException(422, "请使用批量表情上传表单。")
        too_large = False

        async def bounded_body() -> AsyncGenerator[bytes, None]:
            nonlocal too_large
            size = 0
            async for chunk in request.stream():
                size += len(chunk)
                if size > _MAX_BATCH_EMOJI_BYTES:
                    too_large = True
                    raise MultiPartException("批量表情文件超过总大小上限。")
                yield chunk

        try:
            form = await MultiPartParser(
                request.headers,
                bounded_body(),
                max_files=_MAX_BATCH_EMOJIS,
                max_fields=2,
            ).parse()
        except MultiPartException as error:
            raise HTTPException(413 if too_large else 422, error.message) from None
        try:
            files = form.getlist("files")
            if (
                not files
                or any(not isinstance(file, MultipartFile) for file in files)
                or not set(form.keys()) <= {"files", "emotion", "is_registered"}
            ):
                raise HTTPException(422, "请选择批量上传的表情图片。")
            emotion = form.get("emotion", "")
            registered_value = form.get("is_registered", "true")
            if not isinstance(emotion, str) or registered_value not in ("true", "false", "1", "0"):
                raise HTTPException(422, "上传的登记状态或情感标签无效。")
            registered = registered_value in ("true", "1")
            tags = tuple(part.strip() for part in emotion.split(",") if part.strip())
            details = []
            for file in files:
                assert isinstance(file, MultipartFile)
                if not await asyncio.to_thread(session_is_active, token):
                    raise HTTPException(401, "请先登录。")
                filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
                try:
                    data = await file.read(MAX_EMOJI_BYTES + 1)
                    if len(data) > MAX_EMOJI_BYTES:
                        raise ValueError(f"图片不能超过 {MAX_EMOJI_BYTES // (1024 * 1024)} MiB。")
                    digest, created = await asyncio.to_thread(
                        service.upload_emoji,
                        data,
                        description=emotion,
                        tags=tags,
                        is_registered=registered,
                        allowed=lambda: session_is_active(token),
                    )
                except PermissionError:
                    raise HTTPException(401, "请先登录。") from None
                except ValueError as error:
                    details.append({"filename": filename, "success": False, "error": str(error)})
                    continue
                except OSError:
                    details.append(
                        {"filename": filename, "success": False, "error": "无法保存图片。"}
                    )
                    continue
                key = f"asset:{digest}"
                identifiers = await run(service.emojis.workbench_ids, (key,))
                details.append(
                    {
                        "filename": filename,
                        "success": True,
                        "id": identifiers[key],
                        "existed": not created,
                        "registered": await run(service.emojis.is_registered, digest),
                    }
                )
            uploaded = sum(item["success"] for item in details)
            return {
                "success": True,
                "total": len(details),
                "uploaded": uploaded,
                "failed": len(details) - uploaded,
                "details": details,
                "message": f"成功上传 {uploaded} 个，失败 {len(details) - uploaded} 个。",
            }
        finally:
            await form.close()

    @router.get("/emoji/thumbnail-cache/stats", response_model=contracts.ThumbnailCacheStatistics)
    async def thumbnail_cache_stats() -> dict[str, Any]:
        if service.emojis is None:
            raise HTTPException(409, "表情库当前关闭。")
        return {"success": True, **await run(service.emojis.thumbnails.statistics)}

    @router.post("/emoji/thumbnail-cache/cleanup", response_model=contracts.ThumbnailCleanup)
    async def thumbnail_cache_cleanup() -> dict[str, Any]:
        return await clean_thumbnails(False)

    @router.post("/emoji/thumbnail-cache/preheat", response_model=contracts.ThumbnailPreheat)
    async def thumbnail_cache_preheat(
        token: Annotated[str, Depends(authenticated)],
        limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    ) -> dict[str, Any]:
        if service.emojis is None:
            raise HTTPException(409, "表情库当前关闭。")
        digests = await run(service.emojis.thumbnail_digests)
        generated = skipped = failed = 0
        for digest in sorted(digests)[:limit]:
            if not await asyncio.to_thread(session_is_active, token):
                raise HTTPException(401, "请先登录。")
            try:
                cached = await run(service.emojis.thumbnails.cached, digest)
                if cached is not None:
                    skipped += 1
                    continue
                source = await run(service.emojis.read_catalog_media, digest)
                if source is None:
                    failed += 1
                    continue
                _, created = await asyncio.to_thread(
                    service.emojis.thumbnails.render, digest, source
                )
                generated += created
                skipped += not created
            except (OSError, ValueError):
                failed += 1
        return {
            "success": True,
            "message": "预热结束。",
            "generated_count": generated,
            "skipped_count": skipped,
            "failed_count": failed,
        }

    @router.delete("/emoji/thumbnail-cache/clear", response_model=contracts.ThumbnailCleanup)
    async def thumbnail_cache_clear() -> dict[str, Any]:
        return await clean_thumbnails(True)

    async def clean_thumbnails(clear: bool) -> dict[str, Any]:
        if service.emojis is None:
            raise HTTPException(409, "表情库当前关闭。")
        removed, kept = await run(service.emojis.thumbnails.cleanup, clear=clear)
        return {
            "success": True,
            "message": "缓存清理完成。",
            "cleaned_count": removed,
            "kept_count": kept,
        }

    @router.patch("/emoji/{identifier}", response_model=WorkbenchUpdate[contracts.WorkbenchEmoji])
    async def update_emoji(identifier: int, body: EmojiFields) -> dict[str, Any]:
        entry = await run(service.emoji_target, identifier)
        if entry.digest is None:
            raise HTTPException(409, "该表情缺少原件。")
        assert service.emojis is not None
        tags = (
            tuple(part.strip() for part in body.emotion.split(",") if part.strip())
            if body.emotion is not None
            else None
        )
        await run(
            service.update_emoji_catalog,
            entry.digest,
            description=body.description,
            tags=tags,
            is_registered=body.is_registered,
            is_banned=body.is_banned,
        )
        return {**await emoji(identifier), "message": "已保存表情。"}

    router.patch("/emoji/{identifier}/review", response_model=contracts.WorkbenchEmojiReview)(
        review_emoji
    )

    @router.get(
        "/emoji/{identifier}/thumbnail",
        response_class=Response,
        responses={
            200: {
                "content": {
                    mime: {"schema": {"type": "string", "format": "binary"}}
                    for mime in ("image/png", "image/jpeg", "image/gif", "image/webp")
                }
            },
            202: {"description": "Thumbnail generation pending", "content": {}},
            304: {"description": "Unchanged image", "content": {}},
        },
    )
    async def media(identifier: int, request: Request, original: bool = False) -> Response:
        emojis = service.emojis
        assert emojis is not None
        entry = await run(service.emoji_target, identifier)
        if entry.digest is None or not entry.has_file:
            raise HTTPException(404, "原件不存在。")
        digest = entry.digest
        if original:
            data = await run(emojis.read_catalog_media, digest)
            if data is None:
                raise HTTPException(404, "原件不存在。")
            etag = f'"{sha256(data).hexdigest()}"'
            headers = {"Cache-Control": "private, no-cache", "ETag": etag}
            if _etag_matches(request.headers.get("if-none-match"), etag):
                return Response(status_code=304, headers=headers)
            return Response(data, media_type=entry.media_type, headers=headers)
        path = await run(emojis.thumbnails.cached_path, digest)
        metadata = await asyncio.to_thread(_thumbnail_metadata, path) if path is not None else None
        if metadata is None:
            # 未命中（或被外部删掉）时交给后台池生成，前端按 Retry-After 重试（D211 第三条）。
            await run(
                emojis.thumbnails.schedule,
                digest,
                lambda: emojis.read_catalog_media(digest),
            )
            return Response(status_code=202, headers={"Retry-After": "1"})
        assert path is not None
        headers, stat = metadata
        if _etag_matches(request.headers.get("if-none-match"), headers["ETag"]):
            return Response(status_code=304, headers=headers)
        return FileResponse(path, media_type="image/webp", headers=headers, stat_result=stat)
