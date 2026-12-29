"""Authenticated sticker and image catalogs and original media reads."""

import asyncio
import re
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import Response

from aureus.memory import EmojiStore, MemoryIndex
from aureus.memory.emoji import EmojiFormat, EmojiReview, EmojiSort, EmojiStatus, emoji_media_type
from aureus.web import media_resource_contracts as contracts

_ATTACHMENT = re.compile(r"attachments/([a-f0-9]{64})")


def _read_archived_image(memory_dir: Path, digest: str) -> Response:
    directory = (memory_dir / "attachments").resolve()
    path = (directory / digest).resolve()
    if path.parent != directory or not directory.is_relative_to(memory_dir.resolve()):
        raise HTTPException(404, "找不到归档图片。")
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise HTTPException(404, "找不到归档图片。") from None
    media_type = emoji_media_type(data)
    if media_type is None:
        raise HTTPException(415, "归档附件无法作为图片预览。")
    return Response(data, media_type=media_type, headers={"X-Content-Type-Options": "nosniff"})


def register_media_resource_routes(
    app: FastAPI,
    require_ready: Callable[..., Awaitable[str]],
    emojis: EmojiStore | None,
    memory: MemoryIndex | None,
    memory_dir: Path | None,
    emoji_vector_coverage: Callable[[], Awaitable[dict[str, object] | None]] | None,
    default_size: int,
    max_size: int,
    thumbnail: Callable[[str, str], Awaitable[Response]] | None = None,
) -> None:
    """Register media reads independently of picture search and catalog edits."""

    @app.get("/api/resources/media", response_model=contracts.MediaCatalogResponse)
    async def browse_media(
        _token: Annotated[str, Depends(require_ready)],
        kind: Literal["emoji", "image_assets"] = "emoji",
        q: Annotated[str, Query(max_length=200)] = "",
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=max_size)] = default_size,
        status: EmojiStatus = "",
        removed: bool = False,
        image_format: Annotated[EmojiFormat, Query(alias="format")] = "",
        sort: EmojiSort = "recent",
        review: EmojiReview | Literal[""] = "",
    ) -> dict[str, Any]:
        if kind == "emoji":
            entries, total = (
                await asyncio.to_thread(
                    emojis.browse_page,
                    q.strip(),
                    offset,
                    limit,
                    status,
                    removed=removed,
                    image_format=image_format,
                    sort=sort,
                    review=review,
                )
                if emojis is not None
                else ([], 0)
            )
            return {
                "enabled": emojis is not None,
                "total": total,
                "counts": await asyncio.to_thread(emojis.catalog_counts) if emojis else None,
                "capacity": {
                    "active": await asyncio.to_thread(emojis.registration_count),
                    "limit": emojis.registration_limit,
                    "candidate_count": await asyncio.to_thread(emojis.candidate_count),
                    "vector_coverage": await emoji_vector_coverage()
                    if emoji_vector_coverage
                    else None,
                }
                if emojis
                else None,
                "next_offset": offset + limit if offset + limit < total else None,
                "items": [
                    {
                        **asdict(entry),
                        "text": entry.description,
                        "digest": entry.digest if entry.has_file else None,
                        "entry_key": entry.entry_key,
                        "media_kind": "emoji",
                    }
                    for entry in entries
                ],
            }
        rows, total = (
            await asyncio.to_thread(
                memory.browse_history_page,
                q.strip(),
                "",
                offset,
                limit,
                source_table="image_assets",
            )
            if memory
            else ([], 0)
        )
        return {
            "enabled": memory is not None,
            "total": total,
            "next_offset": offset + limit if offset + limit < total else None,
            "items": [
                {
                    "text": row.text,
                    "source": asdict(row.source),
                    "status": row.status,
                    "digest": next(
                        (
                            match[1]
                            for item in row.evidence
                            if item.kind == "attachment_archived"
                            and (match := _ATTACHMENT.fullmatch(item.reference))
                        ),
                        None,
                    ),
                    "media_kind": next(
                        (item.reference for item in row.evidence if item.kind == "media_type"), ""
                    ),
                }
                for row in rows
            ],
        }

    @app.get(
        "/api/resources/media/{digest}",
        response_class=Response,
        responses={
            200: {
                "content": {
                    f"image/{suffix}": {"schema": {"type": "string", "format": "binary"}}
                    for suffix in ("png", "jpeg", "gif", "webp", "bmp", "tiff")
                },
                "headers": {
                    "X-Content-Type-Options": {
                        "schema": {"type": "string", "const": "nosniff"},
                        "required": True,
                    }
                },
            }
        },
    )
    async def read_media(
        digest: str,
        _token: Annotated[str, Depends(require_ready)],
        kind: Literal["emoji", "image_assets", "image_memory"] = "image_assets",
    ) -> Response:
        if kind == "image_memory":
            if thumbnail is None:
                raise HTTPException(503, "图片记忆服务未连接。")
            return await thumbnail(_token, digest)
        if kind == "emoji":
            data = await asyncio.to_thread(emojis.read_catalog_media, digest) if emojis else None
            if data is None:
                raise HTTPException(404, "找不到表情原件。")
            return Response(
                data,
                media_type=emoji_media_type(data),
                headers={"X-Content-Type-Options": "nosniff"},
            )
        if memory is not None and (
            bundled := await asyncio.to_thread(memory.read_bundle_image, digest)
        ):
            data, media_type = bundled
            return Response(
                data, media_type=media_type, headers={"X-Content-Type-Options": "nosniff"}
            )
        if memory_dir is None or _ATTACHMENT.fullmatch(f"attachments/{digest}") is None:
            raise HTTPException(404, "找不到归档图片。")
        return await asyncio.to_thread(_read_archived_image, memory_dir, digest)
