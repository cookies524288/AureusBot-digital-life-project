"""已认证的收件箱历史浏览（D93）。"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Path, Query, Request, Response
from fastapi.responses import JSONResponse

from aureus.channels import QQAvatars
from aureus.common import Clock, SystemClock
from aureus.common.inbox_media_files import InboxMediaFiles
from aureus.heartbeat.chat_assets import ApprovedAssets
from aureus.heartbeat.inbox_media import AttachmentReader
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.media_context import CaptionIndex, MediaContext
from aureus.heartbeat.media_description import clean_description
from aureus.memory import EmojiStore
from aureus.memory.imported_messages import ImportedPlatformHistory
from aureus.timeline.platform_history import LegacyPlatformHistory, LegacyRoute

from .api_contracts import InboxCatalogResponse, InboxImageDescriptionResponse, InboxThreadResponse
from .chat_contracts import TypingResponse
from .core_bridge import Bridge, SameLoopBridge
from .inbox_contracts import InboxArchivePage
from .inbox_history import imported_message, inbox_message, timeline_message, timeline_page
from .inbox_parameters import conversation_key

DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 100
MAX_PAGE_NUMBER = 2**31 - 1
IMAGE_TYPES = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp"})
# 旧路由表要扫整条时间线，变化很慢；页面每次打开不必重新聚合（D121）。
ROUTE_CACHE_SECONDS = 60.0
_IMAGE_CONTENT = {
    mime: {"schema": {"type": "string", "format": "binary"}} for mime in sorted(IMAGE_TYPES)
}
# 头像与图片是私有媒体，只允许浏览器私有缓存；短 max-age 让重复进入会话命中缓存，
# 同时保证撤权后最多 MEDIA_CACHE_SECONDS 秒内失效（3.46）。
MEDIA_CACHE_SECONDS = 30
_MEDIA_HEADERS = {
    "Cache-Control": f"private, max-age={MEDIA_CACHE_SECONDS}",
    "Vary": "Cookie",
    "X-Content-Type-Options": "nosniff",
    "Cross-Origin-Resource-Policy": "same-origin",
}
# 不可读或已撤权的响应不能进缓存，否则重新授权后仍会命中旧的 404（3.46）。
_MEDIA_UNAVAILABLE = {"Cache-Control": "no-store"}
type RouteList = list[tuple[LegacyRoute, int, datetime]]


@dataclass(frozen=True, slots=True, kw_only=True)
class InboxHistorySources:
    """Keep legacy history and the archive account separate from imported messages."""

    timeline: LegacyPlatformHistory
    imported: ImportedPlatformHistory | None = None
    archive_account_id: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class InboxLiveCallbacks:
    """Read current reply and vision status on the core loop."""

    is_replying: Callable[[ConversationKey], bool] | None = None
    vlm_configured: Callable[[], bool] | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class InboxMediaServices:
    """Provide optional attachment, emoji catalog and QQ avatar readers."""

    read_attachment: AttachmentReader | None = None
    emojis: EmojiStore | None = None
    avatars: QQAvatars | None = None
    files: InboxMediaFiles | None = None
    assets: ApprovedAssets | None = None
    caption_index: CaptionIndex | None = None


def register_inbox_routes(
    app: FastAPI,
    store: InboxStore | None,
    require_ready: Callable[..., Awaitable[str]],
    allows_conversation: Callable[[ConversationKey], bool] | None,
    *,
    sources: InboxHistorySources,
    callbacks: InboxLiveCallbacks = InboxLiveCallbacks(),
    media_services: InboxMediaServices = InboxMediaServices(),
    is_active: Callable[[str], bool] | None = None,
    clock: Clock | None = None,
    bridge: Bridge | None = None,
) -> None:
    """注册只读查询；收件箱存储每次查询打开独立的数据库连接。"""
    bridge = bridge if bridge is not None else SameLoopBridge()
    history = sources.timeline
    imported = sources.imported
    archive_account_id = sources.archive_account_id
    is_replying = callbacks.is_replying
    vlm_configured = callbacks.vlm_configured
    read_attachment = media_services.read_attachment
    media = (
        MediaContext(
            store,
            media_services.emojis,
            allows_conversation,
            files=media_services.files,
            assets=media_services.assets,
            caption_index=media_services.caption_index,
        )
        if store is not None and allows_conversation is not None
        else None
    )
    avatars = media_services.avatars
    route_clock = clock or SystemClock()
    route_cache: tuple[datetime, RouteList] | None = None

    def avatar_response(media: tuple[bytes, str], if_none_match: str | None) -> Response:
        """以本地文件内容生成稳定验证器，命中条件请求时省去图片响应体。"""
        digest = sha256(media[0]).hexdigest()
        etag = f'"{digest}"'
        headers = {**_MEDIA_HEADERS, "ETag": etag}
        if _etag_matches(if_none_match, etag):
            return Response(status_code=304, headers=headers)
        return Response(media[0], media_type=media[1], headers=headers)

    def _etag_matches(header: str | None, etag: str) -> bool:
        if not header:
            return False
        return any(
            value == "*" or value.removeprefix("W/") == etag
            for value in (part.strip() for part in header.split(","))
        )

    async def cached_routes() -> RouteList:
        nonlocal route_cache
        now = route_clock.now()
        if route_cache is None or now - route_cache[0] >= timedelta(seconds=ROUTE_CACHE_SECONDS):
            route_cache = (now, await asyncio.to_thread(history.routes))
        return route_cache[1]

    @app.get("/api/inbox/typing", response_model=TypingResponse)
    async def inbox_typing(
        _token: Annotated[str, Depends(require_ready)],
        key: Annotated[ConversationKey, Depends(conversation_key)],
    ) -> JSONResponse:
        replying = False
        if (
            store is not None
            and allows_conversation is not None
            and allows_conversation(key)
            and is_replying is not None
        ):
            replying_service = is_replying
            replying = await bridge.run(
                lambda: replying_service(key), name="heartbeat.is_replying_to"
            )
        return JSONResponse(
            {"typing": replying},
            headers={"Cache-Control": "no-store"},
        )

    @app.get(
        "/api/inbox/conversations",
        response_model=InboxCatalogResponse,
        response_model_exclude_unset=True,
    )
    async def list_conversations(
        _token: Annotated[str, Depends(require_ready)],
    ) -> dict[str, Any]:
        enabled = store is not None and allows_conversation is not None
        candidates: dict[ConversationKey, dict[str, Any]] = {}
        if store is not None and allows_conversation is not None:
            rows = await asyncio.to_thread(
                store.list_conversations, visible_to_user=True, include_affinity=True
            )
            candidates = {row.key: asdict(row) for row in rows}
            for route, identifier, timestamp in await cached_routes():
                key = ConversationKey(*route)
                if key not in candidates:
                    name = f"群 {key.recipient_id}" if key.kind == "group" else key.recipient_id
                    candidates[key] = {
                        "key": asdict(key),
                        "name": name,
                        "unread_count": 0,
                        "conversation_affinity": 0,
                        "last_message_id": identifier,
                        "last_timestamp": timestamp,
                    }
        archives = []
        if await asyncio.to_thread(history.has_archive, archive_account_id):
            archives.append({"archive": "timeline", "name": "旧收件 · 未归类"})
        if imported is not None and await asyncio.to_thread(imported.has_any):
            archives.append({"archive": "imported", "name": "迁入消息 · 未归类"})
        conversations = [
            row
            for key, row in candidates.items()
            if allows_conversation is not None and allows_conversation(key)
        ]
        catalog: dict[str, Any] = {"enabled": enabled, "conversations": conversations}
        if archives:
            catalog["archives"] = archives
        return catalog

    @app.get(
        "/api/inbox/messages",
        response_model=InboxThreadResponse,
        response_model_exclude_unset=True,
    )
    async def list_messages(
        response: Response,
        token: Annotated[str, Depends(require_ready)],
        key: Annotated[ConversationKey, Depends(conversation_key)],
        before_id: Annotated[int | None, Query(gt=0)] = None,
        limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
        before_source: Literal["inbox", "timeline"] = "inbox",
        page: Annotated[int | None, Query(ge=1, le=MAX_PAGE_NUMBER)] = None,
    ) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        if page is not None and (before_id is not None or before_source != "inbox"):
            raise HTTPException(422, "页码不能与历史游标同时使用。")
        if store is None or media is None or not media.allows(key):
            return _response([], limit)
        messages: list[dict[str, Any]] = []
        offset = ((page or 1) - 1) * limit
        if before_source == "inbox":
            rows = await asyncio.to_thread(
                store.list_messages,
                key,
                before_id=before_id,
                limit=limit + 1,
                offset=offset,
                visible_to_user=True,
            )
            sent = [row for row in rows[:limit] if row.direction == "outgoing"]
            parts = await asyncio.to_thread(media.resolve, sent, purpose="console") if sent else {}
            messages.extend(
                inbox_message(row, include_attachment_ids=page is None, parts=parts.get(row.id, ()))
                for row in rows
            )
        remaining = limit + 1 - len(messages)
        if remaining > 0:
            if not media.allows(key):
                return _response([], limit)
            skip = 0
            if offset and not messages:
                size = await asyncio.to_thread(store.count_visible_messages, key)
                skip = max(0, offset - size)
            old, next_before = await asyncio.to_thread(
                timeline_page,
                store,
                history,
                key,
                before_id=before_id if before_source == "timeline" else None,
                limit=remaining,
                skip=skip,
            )
            messages.extend(map(timeline_message, old))
        else:
            next_before = None
        if is_active is not None and not await asyncio.to_thread(is_active, token):
            raise HTTPException(401, "请先登录。", headers=_MEDIA_UNAVAILABLE)
        if not media.allows(key):
            return _response([], limit)
        result = _response(messages, limit)
        if result["next_before_id"] is None and next_before is not None:
            result["next_before_id"] = next_before
            result["next_before_source"] = "timeline"
        return result

    @app.get(
        "/api/inbox/messages/{identifier}/images/{position}",
        response_model=InboxImageDescriptionResponse,
        response_description="Image bytes by default or for view=image. JSON for view=description.",
        responses={200: {"content": _IMAGE_CONTENT}},
    )
    async def read_image(
        token: Annotated[str, Depends(require_ready)],
        key: Annotated[ConversationKey, Depends(conversation_key)],
        identifier: Annotated[int, Path(gt=0, le=2**63 - 1)],
        position: Annotated[int, Path(ge=0)],
        view: Literal["image", "description"] = "image",
    ) -> Response:
        async def authorized() -> bool:
            return (
                is_active is not None
                and await asyncio.to_thread(is_active, token)
                and allows_conversation is not None
                and allows_conversation(key)
            )

        unavailable = HTTPException(404, "这个会话中的图片暂不可读取。", headers=_MEDIA_UNAVAILABLE)
        if store is None or media is None or not await authorized():
            raise unavailable
        image = await asyncio.to_thread(store.get_visible_image, key, identifier, position)
        if image is None or not await authorized():
            raise unavailable
        perception, attachment, note = image
        if view == "description":
            part = await asyncio.to_thread(
                media.describe_attachment, identifier, perception, position, note
            )
            result: InboxImageDescriptionResponse = {
                "description": part.text,
                "source": None,
                "reason": "failed" if note else "missing",
            }
            if part.text and note:
                if part.similar:
                    result["description"] = clean_description(f"（相似候选，未确认）{part.text}")
                result["source"] = "emoji_catalog" if note.source == "emoji_catalog" else "vlm"
                result["origin"] = part.origin
                result["reason"] = None
            elif vlm_configured is not None:
                result["vlm_available"] = await bridge.run(
                    vlm_configured, name="model_runtime.vlm_configured"
                )
            current = await asyncio.to_thread(store.get_visible_image, key, identifier, position)
            if current != image or not await authorized():
                raise unavailable
            return JSONResponse(result, headers={"Cache-Control": "no-store"})
        if read_attachment is None:
            raise unavailable
        attachment_reader = read_attachment
        original = await bridge.call(
            lambda: attachment_reader(perception, attachment), name="qq.read_attachment"
        )
        if original is None or original[1] not in IMAGE_TYPES or not await authorized():
            raise unavailable
        current = await asyncio.to_thread(store.get_visible_image, key, identifier, position)
        if current is None or current[:2] != image[:2] or not await authorized():
            raise unavailable
        return Response(original[0], media_type=original[1], headers=_MEDIA_HEADERS)

    @app.get(
        "/api/inbox/messages/{identifier}/avatar",
        response_class=Response,
        responses={200: {"content": _IMAGE_CONTENT}},
    )
    async def read_avatar(
        request: Request,
        token: Annotated[str, Depends(require_ready)],
        key: Annotated[ConversationKey, Depends(conversation_key)],
        identifier: Annotated[int, Path(gt=0, le=2**63 - 1)],
    ) -> Response:
        def authorized() -> bool:
            # 供头像读取在工作线程里同步复核；数据库读不发生在事件循环上。
            return (
                allows_conversation is not None
                and allows_conversation(key)
                and is_active is not None
                and is_active(token)
            )

        unavailable = HTTPException(
            404, "这条消息没有可读取的 QQ 头像。", headers=_MEDIA_UNAVAILABLE
        )
        if (
            request.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none")
            or avatars is None
            or store is None
            or not await asyncio.to_thread(authorized)
        ):
            raise unavailable
        message = await asyncio.to_thread(store.get_visible_message, key, identifier)
        avatar_service = avatars
        if (
            message is None
            or (
                avatar := await bridge.call(
                    lambda: avatar_service.read(message, authorized), name="qq.avatar"
                )
            )
            is None
        ):
            raise unavailable
        return Response(avatar[0], media_type=avatar[1], headers=_MEDIA_HEADERS)

    @app.get(
        "/api/inbox/conversations/avatar",
        response_class=Response,
        responses={
            200: {"content": _IMAGE_CONTENT},
            304: {"description": "The cached avatar is current."},
        },
    )
    async def read_conversation_avatar(
        request: Request,
        token: Annotated[str, Depends(require_ready)],
        key: Annotated[ConversationKey, Depends(conversation_key)],
        sender_id: Annotated[str | None, Query(min_length=1, max_length=20)] = None,
    ) -> Response:
        unavailable = HTTPException(
            404, "这个会话没有可读取的 QQ 头像。", headers=_MEDIA_UNAVAILABLE
        )
        if (
            request.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none")
            or key.platform != "qq"
            or (sender_id is None and (key.kind != "group" or key.temporary_group_id is not None))
            or (sender_id is not None and not sender_id.isdecimal())
            or avatars is None
            or store is None
        ):
            raise unavailable

        def authorized() -> bool:
            return (
                allows_conversation is not None
                and allows_conversation(key)
                and is_active is not None
                and is_active(token)
            )

        inbox, avatar_service = store, avatars

        def visible() -> bool:
            return authorized() and bool(inbox.visible_conversation_names([key]))

        if not await asyncio.to_thread(visible):
            raise unavailable
        if sender_id is None:
            avatar = await bridge.call(
                lambda: avatar_service.read_group(key, authorized), name="qq.group_avatar"
            )
        else:
            if key.kind == "private" and sender_id not in {key.account_id, key.recipient_id}:
                raise unavailable
            message = await asyncio.to_thread(store.find_visible_avatar_message, key, sender_id)
            if message is None:
                raise unavailable
            avatar = await bridge.call(
                lambda: avatar_service.read(message, authorized), name="qq.avatar"
            )
            if avatar is not None:
                current = await asyncio.to_thread(store.find_visible_avatar_message, key, sender_id)
                if (
                    current is None
                    or current.id != message.id
                    or current.perception.sender_id != sender_id
                ):
                    raise unavailable
        if avatar is None or not await asyncio.to_thread(visible):
            raise unavailable
        return avatar_response(avatar, request.headers.get("If-None-Match"))

    @app.get("/api/inbox/uncategorized", response_model=InboxArchivePage)
    async def list_uncategorized(
        _token: Annotated[str, Depends(require_ready)],
        source: Literal["timeline", "imported"],
        before_id: Annotated[int | None, Query(gt=0)] = None,
        limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
        page: Annotated[int | None, Query(ge=1, le=MAX_PAGE_NUMBER)] = None,
    ) -> dict[str, Any]:
        if page is not None and before_id is not None:
            raise HTTPException(422, "页码不能与历史游标同时使用。")
        messages: list[dict[str, Any]] = []
        offset = ((page or 1) - 1) * limit
        if source == "timeline":
            rows = await asyncio.to_thread(
                history.page,
                None,
                before_id=before_id,
                limit=limit + 1,
                archive_account_id=archive_account_id,
                offset=offset,
            )
            messages.extend(map(timeline_message, rows))
        elif imported is not None:
            records = await asyncio.to_thread(
                imported.page, before_id=before_id, limit=limit + 1, offset=offset
            )
            messages.extend(map(imported_message, records))
        return _response(messages, limit)


def _response(messages: list[dict[str, Any]], limit: int) -> dict[str, Any]:
    boundary = messages[limit - 1] if len(messages) > limit else None
    response: dict[str, Any] = {
        "messages": messages[:limit],
        "next_before_id": boundary["id"] if boundary else None,
    }
    if boundary and boundary["source"] == "timeline":
        response["next_before_source"] = "timeline"
    return response
