"""通道 channels：OneBot 正向 WebSocket 的连接、动作和 echo。

协议参考 snowluma-adapter 1.1.8（GPL-v3.0-or-later）；对应路径见 THIRD_PARTY.md。
"""

import asyncio
import inspect
import json
import logging
from base64 import b64decode
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from sqlite3 import Error as SQLiteError
from typing import Any
from urllib.parse import urlencode
from uuid import uuid4

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import WebSocketException

from aureus.common import QQConfig
from aureus.common.async_cleanup import wait_for_cleanup
from aureus.common.sqlite import WriteGateTimeoutError

from .onebot import account_id
from .qq_rich import short_text

logger = logging.getLogger(__name__)
_wire_logger = logging.getLogger(f"{__name__}.wire")
# DEBUG 帧包含握手令牌、聊天正文及尚未消费的绑定验证码。
_wire_logger.setLevel(logging.INFO)
_IMAGE_DOWNLOAD_ACTION = "download_file_image_stream"
_IMAGE_LIMIT = 8 * 1024 * 1024
_IMAGE_CHUNK_SIZE = 64 * 1024


class OneBotError(RuntimeError):
    """OneBot 动作失败或连接不可用"""


class OneBotAccountMismatchError(OneBotError):
    """连接已建立，但登录账号不是配置的账号。"""


class OneBotUnsupportedError(OneBotError):
    """连接明确返回未知动作。"""


def decode_media_base64(value: object, limit: int) -> bytes | None:
    """在解码前后检查附件长度，拒绝畸形数据。"""
    if not isinstance(value, str) or len(value) > (limit + 2) // 3 * 4:
        return None
    try:
        result = b64decode(value, validate=True)
    except ValueError:
        return None
    return result if 0 < len(result) <= limit else None


@dataclass
class _ImageStream:
    """组合同一 echo 的文件头、连续数据块和结束帧。"""

    result: asyncio.Future[bytes | None]
    data: bytearray = field(default_factory=bytearray)
    declared_size: int | None = None
    chunks: int = 0

    def receive(self, response: dict[str, Any]) -> None:
        packet = response.get("data")
        if (
            response.get("status") != "ok"
            or response.get("retcode") != 0
            or response.get("stream") != "stream-action"
            or not isinstance(packet, dict)
        ):
            self.result.set_result(None)
            return
        match packet.get("type"), packet.get("data_type"):
            case "stream", "file_info" if self.declared_size is None:
                size = packet.get("file_size")
                if type(size) is int and 0 <= size <= _IMAGE_LIMIT:
                    self.declared_size = size
                    return
            case "stream", "file_chunk" if self.declared_size is not None:
                if self._append(packet):
                    return
            case "response", "file_complete" if self.declared_size is not None:
                if (
                    self.data
                    and packet.get("total_bytes") == len(self.data)
                    # SnowLuma uses zero when the source has no known length at open time.
                    and self.declared_size in (0, len(self.data))
                    and packet.get("total_chunks") == self.chunks
                ):
                    self.result.set_result(bytes(self.data))
                    return
        self.result.set_result(None)

    def _append(self, packet: dict[str, Any]) -> bool:
        if packet.get("index") != self.chunks:
            return False
        chunk = decode_media_base64(packet.get("data"), _IMAGE_LIMIT - len(self.data))
        if chunk is None or packet.get("size") != len(chunk):
            return False
        self.data.extend(chunk)
        self.chunks += 1
        return True


class _Connect(connect):
    def process_redirect(self, exc: Exception) -> Exception:
        # 握手携带密钥，只能访问部署者指定的端点。
        return exc


class OneBotTransport:
    """管理单个收发账号的 WebSocket 和在途动作"""

    def __init__(
        self,
        config: QQConfig,
        token: str | Callable[[], str | None] | None,
        receive: Callable[[dict[str, Any]], Awaitable[None] | None],
        *,
        connect_guard: Callable[[], bool] | None = None,
    ) -> None:
        self._config = config
        self._token = token
        self._receive = receive
        self._connect_guard = connect_guard
        self.socket: ClientConnection | None = None
        self._pending: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._receipt_timeouts: dict[str, asyncio.Timeout] = {}
        self._paused_receipts: dict[str, float] = {}
        self._reader_backpressured = False
        self._image_streams: dict[str, _ImageStream] = {}
        self._last_error: str | None = None

    def status(self) -> dict[str, bool | str | None]:
        """返回网页可展示的连接快照，不暴露地址、令牌或原始异常。"""
        return {
            "connected": self.socket is not None,
            "last_error": self._last_error,
        }

    def _record_error(self, category: str) -> None:
        self._last_error = category

    async def run(self) -> None:
        """保持连接，断开后重新验证收发账号"""
        try:
            while True:
                if self._connect_guard and not await asyncio.to_thread(self._connect_guard):
                    self._record_error("connection")
                    await asyncio.sleep(self._config.reconnect_seconds)
                    continue
                try:
                    # D87 refreshes the resolver without interrupting an established socket.
                    token = self._token() if callable(self._token) else self._token
                    url = self._config.endpoint
                    headers = None
                    if token:
                        url += "?" + urlencode({"access_token": token})
                        headers = {"Authorization": f"Bearer {token}"}
                    async with _Connect(
                        url,
                        additional_headers=headers,
                        logger=_wire_logger,
                        proxy=None,
                        close_timeout=self._config.action_timeout_seconds,
                    ) as socket:
                        verified = await self._serve(socket)
                        if verified:
                            self._record_error("disconnected")
                except SQLiteError:
                    self._record_error("database")
                    logger.exception("QQ 连接处理数据库失败，等待重连")
                except TimeoutError:
                    self._record_error("timeout")
                    logger.warning("QQ 连接结束（timeout），等待重连")
                except OneBotAccountMismatchError:
                    self._record_error("account_mismatch")
                    logger.warning("QQ 登录账号核验失败，等待重连")
                except OneBotError:
                    self._record_error("protocol")
                    logger.warning("QQ 连接结束（protocol），等待重连")
                except (OSError, WebSocketException):
                    self._record_error("connection")
                    logger.warning("QQ 连接结束（connection），等待重连")
                await asyncio.sleep(self._config.reconnect_seconds)
        finally:
            self.socket = None
            self._last_error = None

    async def _serve(self, socket: ClientConnection) -> bool:
        ready = asyncio.Event()
        events = asyncio.Queue[dict[str, Any] | None](
            maxsize=self._config.inbound_event_queue_limit
        )
        reader = asyncio.create_task(self._read(socket, ready, events), name="aureus-onebot-reader")
        receiver = asyncio.create_task(self._dispatch_events(events), name="aureus-onebot-events")
        verified = False
        try:
            login = await self.call(socket, "get_login_info", {})
            if account_id(login.get("user_id")) != self._config.account_id:
                raise OneBotAccountMismatchError("OneBot 登录账号与部署配置不一致")
            self.socket = socket
            verified = True
            self._last_error = None
            ready.set()
            done, _ = await asyncio.wait({reader, receiver}, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            self.socket = None
            if verified:
                self._record_error("disconnected")
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)
            if not receiver.done():
                await events.put(None)
            await wait_for_cleanup(receiver)
        return verified

    async def _read(
        self,
        socket: ClientConnection,
        ready: asyncio.Event,
        events: asyncio.Queue[dict[str, Any] | None],
    ) -> None:
        try:
            async for raw in socket:
                if not isinstance(raw, str):
                    continue
                try:
                    payload = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(payload, dict):
                    continue
                if "echo" in payload:
                    echo = payload["echo"]
                    if not isinstance(echo, str):
                        continue
                    stream = self._image_streams.get(echo)
                    if stream is not None and not stream.result.done():
                        stream.receive(payload)
                        continue
                    future = self._pending.get(echo)
                    if future is not None and not future.done():
                        future.set_result(payload)
                        # 首个 echo 后可能紧接消息，等账号核对完再继续读。
                        await ready.wait()
                elif self.socket is socket:
                    await self._put_event(events, payload)
        finally:
            self.socket = None
            for future in self._pending.values():
                if not future.done():
                    # 用结果唤醒，避免发送本身失败时留下无人取回的 Future 异常。
                    future.set_result({})
            for stream in self._image_streams.values():
                if not stream.result.done():
                    stream.result.set_result(None)

    async def _put_event(
        self, events: asyncio.Queue[dict[str, Any] | None], payload: dict[str, Any]
    ) -> None:
        """满载时只为读取器暂停阶段单独等待背压预算。"""
        if not events.full():
            await events.put(payload)
            return
        self._reader_backpressured = True
        for echo, timeout in self._receipt_timeouts.items():
            self._pause_receipt_timeout(echo, timeout)
        try:
            async with asyncio.timeout(self._config.inbound_event_backpressure_timeout_seconds):
                await events.put(payload)
        except TimeoutError:
            logger.warning("QQ 入站队列满载，回执背压等待超时，结束当前连接")
            raise
        finally:
            self._reader_backpressured = False
            now = asyncio.get_running_loop().time()
            for echo, remaining in self._paused_receipts.items():
                timeout = self._receipt_timeouts.get(echo)
                if timeout is not None:
                    timeout.reschedule(now + remaining)
            self._paused_receipts.clear()

    def _pause_receipt_timeout(self, echo: str, timeout: asyncio.Timeout) -> None:
        """暂停停读期间的普通回执预算，发送与图片下载不参与。"""
        deadline = timeout.when()
        if deadline is not None and not timeout.expired():
            self._paused_receipts[echo] = max(0.0, deadline - asyncio.get_running_loop().time())
            timeout.reschedule(None)

    async def _dispatch_events(self, events: asyncio.Queue[dict[str, Any] | None]) -> None:
        """按收到顺序处理事件；慢写在工作线程里等待，不挡 echo 读取。"""
        while (payload := await events.get()) is not None:
            try:
                result = self._receive(payload)
                if inspect.isawaitable(result):
                    await result
            except (SQLiteError, WriteGateTimeoutError):
                logger.exception("QQ 入站事件数据库处理失败")

    async def download_image(self, socket: ClientConnection, file_id: str) -> bytes:
        """从已核对的连接取 SnowLuma 缓存中的图片，限制等待时间与字节数。"""
        return await self._download(socket, _IMAGE_DOWNLOAD_ACTION, {"file_id": file_id})

    async def download_platform_media(self, socket: ClientConnection, url: str) -> bytes:
        """只由核对原件后的调用方传入平台解析的媒体地址，走同一有界流。"""
        return await self._download(socket, "download_file_stream", {"file": url})

    async def _download(
        self, socket: ClientConnection, action: str, params: dict[str, str]
    ) -> bytes:
        echo = uuid4().hex
        result: asyncio.Future[bytes | None] = asyncio.get_running_loop().create_future()
        self._image_streams[echo] = _ImageStream(result)
        try:
            async with asyncio.timeout(self._config.action_timeout_seconds):
                await socket.send(
                    json.dumps(
                        {
                            "action": action,
                            "params": {**params, "chunk_size": _IMAGE_CHUNK_SIZE},
                            "echo": echo,
                        }
                    )
                )
                media = await result
        finally:
            self._image_streams.pop(echo, None)
        if media is None:
            raise OneBotError("OneBot 图片下载失败")
        return media

    async def call(
        self, socket: ClientConnection, action: str, params: dict[str, Any]
    ) -> dict[str, Any]:
        """发送动作并等待同一连接上对应 echo，出错时结束等待"""
        data = await self._request(socket, action, params)
        return data if isinstance(data, dict) else {}

    async def call_action(
        self, socket: ClientConnection, action: str, params: dict[str, Any]
    ) -> Any:
        """保留已通过 OneBot 成功码检查的原始 data。"""
        return await self._request(socket, action, params)

    async def group_list(self, socket: ClientConnection) -> list[Any]:
        """群列表的成功回执是数组；缺失或错误结构不是成功的空名单。"""
        data = await self._request(socket, "get_group_list", {})
        if not isinstance(data, list):
            raise OneBotError("QQ 未返回有效群名单")
        return data

    async def friend_list(self, socket: ClientConnection) -> list[tuple[str, str]]:
        """读取已登录账号的好友号码及主名称。"""
        data = await self._request(socket, "get_friend_list", {})
        if not isinstance(data, list):
            raise OneBotError("QQ 未返回有效好友名单")
        return [
            (
                identifier,
                short_text(item.get("remark"), 80)
                or short_text(item.get("nickname"), 80)
                or identifier,
            )
            for item in data
            if isinstance(item, dict) and (identifier := account_id(item.get("user_id")))
        ]

    async def _request(self, socket: ClientConnection, action: str, params: dict[str, Any]) -> Any:
        echo = uuid4().hex
        future = asyncio.get_running_loop().create_future()
        self._pending[echo] = future
        try:
            async with asyncio.timeout(self._config.action_timeout_seconds) as timeout:
                await socket.send(json.dumps({"action": action, "params": params, "echo": echo}))
                self._receipt_timeouts[echo] = timeout
                if self._reader_backpressured:
                    self._pause_receipt_timeout(echo, timeout)
                response = await future
        finally:
            self._pending.pop(echo, None)
            self._receipt_timeouts.pop(echo, None)
            self._paused_receipts.pop(echo, None)
        if not response:
            raise OneBotError("OneBot 连接已断开")
        if response.get("status") != "ok" or response.get("retcode") != 0:
            retcode = response.get("retcode")
            if retcode == 1404:
                raise OneBotUnsupportedError("当前 OneBot 连接不支持此操作")
            if type(retcode) is int:
                raise OneBotError(f"OneBot 拒绝了 {action}（错误码 {retcode}）")
            raise OneBotError("OneBot 拒绝了动作")
        return response.get("data")
