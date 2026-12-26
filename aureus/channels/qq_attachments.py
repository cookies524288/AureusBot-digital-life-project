"""按原消息授权读取 QQ 附件，并在入箱后异步归档图片（D363）。"""

import asyncio
import logging
from collections.abc import Callable
from sqlite3 import Error as SQLiteError

from websockets.asyncio.client import ClientConnection
from websockets.exceptions import WebSocketException

from aureus.common.image_signatures import image_mime
from aureus.heartbeat.inbox_media_archive import InboxMediaArchive, OriginalImageChangedError
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore
from aureus.heartbeat.perception import MediaReference, Perception

from .onebot import media_file_id
from .onebot_transport import OneBotError, OneBotTransport, decode_media_base64
from .qq_desktop import DesktopError, QQDesktop
from .qq_rich import attachment_mime, image_file_id, platform_media_url

logger = logging.getLogger(__name__)
_MP3_LIMIT = 700 * 1024


class QQAttachments:
    """网页与心跳共用的本地和平台读取入口。"""

    def __init__(
        self,
        transport: OneBotTransport,
        desktop: QQDesktop,
        store: InboxStore | None,
        allows: Callable[[Perception], bool],
        queue_limit: int,
    ) -> None:
        self._transport = transport
        self._desktop = desktop
        self._store = store
        self._allows = allows
        self.archive: InboxMediaArchive | None = None
        self._queue: asyncio.Queue[InboxMessage] = asyncio.Queue(maxsize=queue_limit)
        self._worker: asyncio.Task[None] | None = None

    async def enqueue(self, message: InboxMessage) -> None:
        """成功入箱后排队；接收事件和 OneBot 回执由不同任务消费。"""
        if self.archive is None or not any(
            a.kind == "image" and not a.is_emoji and not a.forward_sender
            for a in message.perception.attachments
        ):
            return
        if self._worker is None:
            self._worker = asyncio.create_task(self._collect(), name="qq-inbox-images")
        await self._queue.put(message)

    async def close(self) -> None:
        """收尾已入箱的图片后再关闭通道。"""
        if self._worker is not None:
            await self._queue.join()
            self._worker.cancel()
            await asyncio.gather(self._worker, return_exceptions=True)
            self._worker = None

    async def _collect(self) -> None:
        while True:
            row = await self._queue.get()
            try:
                for attachment in row.perception.attachments:
                    if (
                        attachment.kind == "image"
                        and not attachment.is_emoji
                        and not attachment.forward_sender
                    ):
                        await self.read(row.perception, attachment)
            except Exception:
                logger.exception("QQ 入站图片归档失败（收件箱编号 %s）", row.id)
            finally:
                self._queue.task_done()

    async def read(
        self, perception: Perception, attachment: MediaReference
    ) -> tuple[bytes, str] | None:
        """先读取同会话原件，缺失时向当前连接取图并归档。"""
        route = perception.route
        store = self._store
        validate_id = image_file_id if attachment.kind == "image" else media_file_id
        file_id = validate_id(attachment.file_id)
        if (
            route is None
            or store is None
            or file_id is None
            or attachment not in perception.attachments
            or not self._allows(perception)
        ):
            return None
        key = ConversationKey.from_perception(perception)

        def lookup() -> InboxMessage | None:
            row = store.find_platform_message(key, route.message_id)
            if (
                row is not None
                and row.perception.sender_id == perception.sender_id
                and row.perception.visibility == perception.visibility
                and attachment in row.perception.attachments
            ):
                return row
            return None

        original = await asyncio.to_thread(lookup)
        if original is None or not self._allows(perception):
            return None
        archive = self.archive if attachment.kind == "image" and not attachment.is_emoji else None
        if archive is not None:
            media = await asyncio.to_thread(archive.read, original, attachment)
            if media is not None:
                return (
                    media if self._allows(perception) and await asyncio.to_thread(lookup) else None
                )
        socket = self._transport.socket
        if socket is None:
            return None

        def current() -> bool:
            return (
                self._transport.socket is socket
                and self._allows(perception)
                and lookup() is not None
            )

        media = await self._download(original, attachment, socket, file_id, current)
        if archive is not None and media is not None:
            try:
                await asyncio.to_thread(archive.save, original, attachment, *media)
            except OriginalImageChangedError:
                logger.warning("QQ 图片与已确认的原件不一致（收件箱编号 %s）", original.id)
                return None
            except (OSError, SQLiteError, ValueError) as error:
                logger.warning(
                    "QQ 会话图片归档失败，本次仍返回已下载原图（收件箱编号 %s，%s：%s）",
                    original.id,
                    type(error).__name__,
                    error,
                )
            if not self._allows(perception) or await asyncio.to_thread(lookup) is None:
                return None
        return media

    async def _download(
        self,
        original: InboxMessage,
        attachment: MediaReference,
        socket: ClientConnection,
        file_id: str,
        current: Callable[[], bool],
    ) -> tuple[bytes, str] | None:
        key = original.conversation
        try:
            if attachment.kind == "image":
                data = await self._transport.download_image(socket, file_id)
                if current() and (mime := image_mime(data)):
                    return data, mime
            elif attachment.kind == "record":
                response = await self._transport.call(
                    socket, "get_record", {"file_id": file_id, "out_format": "mp3"}
                )
                data = decode_media_base64(response.get("base64"), _MP3_LIMIT)
                if (
                    current()
                    and data
                    and (
                        data.startswith(b"ID3")
                        or (len(data) >= 4 and data[0] == 255 and data[1] >= 224)
                    )
                ):
                    return data, "audio/mpeg"
            elif key.temporary_group_id is None:
                response = await self._desktop.verified_message_data(socket, key, original)
                segments = response.get("message")
                if not isinstance(segments, list):
                    return None
                matched = next(
                    (
                        segment["data"]
                        for segment in segments
                        if isinstance(segment, dict)
                        and segment.get("type") == attachment.kind
                        and isinstance(segment.get("data"), dict)
                        and file_id
                        in (
                            segment["data"].get("id"),
                            segment["data"].get("file_id"),
                            segment["data"].get("file"),
                        )
                    ),
                    None,
                )
                if matched is None or not current():
                    return None
                if attachment.kind == "file":
                    method = "get_group_file_url" if key.kind == "group" else "get_private_file_url"
                    params = {
                        "group_id" if key.kind == "group" else "user_id": key.recipient_id,
                        "file_id": file_id,
                    }
                    if key.kind == "private" and (
                        file_hash := media_file_id(matched.get("file_hash"))
                    ):
                        params["file_hash"] = file_hash
                    matched = await self._transport.call(socket, method, params)
                url = platform_media_url(matched.get("url"))
                if url and current():
                    data = await self._transport.download_platform_media(socket, url)
                    if current() and (mime := attachment_mime(data, attachment.name)):
                        return data, mime
        except (
            OSError,
            TimeoutError,
            WebSocketException,
            OneBotError,
            DesktopError,
            SQLiteError,
        ) as error:
            logger.debug("QQ 附件暂不可用（%s）", type(error).__name__)
        return None
