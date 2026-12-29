"""Respond only to platform-authorized incoming QQ requests (D577)."""

import asyncio
import logging
import re
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from hashlib import sha256
from typing import Any

from websockets.asyncio.client import ClientConnection

from aureus.common import QQConfig
from aureus.heartbeat.qq_requests import QQDecision, QQRequest

from .onebot import account_id
from .onebot_transport import OneBotTransport
from .qq_rich import short_text

logger = logging.getLogger(__name__)
_MAX_PENDING = 8
_RECENT_LIMIT = 1024
_REVIEW_SECONDS = 60

type DecideRequest = Callable[[QQRequest], Awaitable[QQDecision]]
type RecordRequest = Callable[[QQRequest, str, str], Awaitable[None]]


def _decode(payload: dict[str, Any], config: QQConfig, flag: str) -> QQRequest | None:
    account = config.account_id
    sender = payload.get("user_id")
    user = account_id(sender)
    if account_id(payload.get("self_id")) != account or user == account:
        return None
    comment = short_text(payload.get("comment"))
    if flag in comment:
        comment = ""
    if payload.get("request_type") == "friend":
        if config.allowed_group_id or payload.get("group_id") is not None:
            return None
        # SnowLuma reports numeric zero for a source UID absent from its UIN cache.
        if not user and not (
            type(sender) is int and sender == 0 and re.fullmatch(r"u_[\w-]+", flag, re.ASCII)
        ):
            return None
        return QQRequest("friend", user or "", "", comment)
    if payload.get("request_type") != "group" or payload.get("sub_type") != "invite" or not user:
        return None
    group = account_id(payload.get("group_id"))
    if not group or (config.allowed_group_id and group != config.allowed_group_id):
        return None
    if "invited_id" in payload and account_id(payload["invited_id"]) != account:
        return None
    # SnowLuma also emits invite events for third-party admission. Only its
    # type-2 unfiltered invitation card identifies the bot as the invitee.
    if flag.startswith("slreq:"):
        if "invited_id" not in payload or not re.fullmatch(
            rf"slreq:1:[1-9][0-9]*:{group}:2:0", flag
        ):
            return None
    elif flag.startswith("add:"):
        return None
    return QQRequest("invite", user, group, comment)


@dataclass
class _Pending:
    socket: ClientConnection
    request: QQRequest
    mode: str
    timestamp: int | None
    superseded: asyncio.Event = field(default_factory=asyncio.Event)


class QQRequests:
    """Keep each credential on its verified connection for at most one decision cycle."""

    def __init__(
        self,
        config: QQConfig,
        transport: OneBotTransport,
        decide: DecideRequest | None,
        record: RecordRequest | None,
        allowed: Callable[[], bool],
    ) -> None:
        self._config = config
        self._transport = transport
        self._decide = decide
        self._record = record
        self._allowed = allowed
        self._recent: OrderedDict[bytes, int | None] = OrderedDict()
        self._pending: dict[bytes, _Pending] = {}
        self.tasks: set[asyncio.Task[None]] = set()
        self._decision_slot = asyncio.Lock()

    def submit(self, payload: dict[str, Any]) -> None:
        """Admit a verified request without blocking OneBot event dispatch."""
        socket = self._transport.socket
        flag = payload.get("flag")
        if socket is None or not self._record or not isinstance(flag, str) or not flag.strip():
            return
        request = _decode(payload, self._config, flag)
        if not request:
            return
        mode = (
            self._config.friend_request_mode
            if request.kind == "friend"
            else self._config.group_invitation_mode
        )
        if mode == "off":
            return
        digest = sha256(f"{request.kind}:{flag}".encode(errors="surrogatepass")).digest()
        # A SnowLuma friend flag is the source UID, reused across applications.
        stamp = payload.get("time")
        if request.kind != "friend" or type(stamp) is not int or stamp <= 0:
            stamp = None
        current = self._pending.get(digest)
        if current or digest in self._recent:
            previous = current.timestamp if current else self._recent[digest]
            if stamp is None or previous is None or stamp <= previous:
                return
        if not current and len(self.tasks) >= _MAX_PENDING:
            logger.warning("QQ 申请处理繁忙，请在 QQ 中核对未处理的申请")
            return
        if any(
            payload.get(key)
            for key in (
                "suspicious",
                "is_suspicious",
                "filtered",
                "is_filtered",
                "doubt",
                "is_doubt",
            )
        ):
            mode = "manual"
        self._pending[digest] = _Pending(socket, request, mode, stamp)
        if current:
            current.superseded.set()
            return
        task = asyncio.create_task(self._run(digest, flag, self._record), name="aureus-qq-request")
        self.tasks.add(task)
        task.add_done_callback(self._finished)

    async def _run(self, digest: bytes, flag: str, record: RecordRequest) -> None:
        # Keep one worker per credential, including during an outstanding receipt.
        try:
            while True:
                item = self._pending[digest]
                await self._handle(item, flag, record)
                if not item.superseded.is_set():
                    break
        finally:
            self._recent[digest] = self._pending.pop(digest).timestamp
            self._recent.move_to_end(digest)
            if len(self._recent) > _RECENT_LIMIT:
                self._recent.popitem(last=False)

    def _finished(self, task: asyncio.Task[None]) -> None:
        self.tasks.discard(task)
        if not task.cancelled() and (error := task.exception()):
            logger.error("QQ 申请处理异常（%s）", type(error).__name__)

    async def _review(
        self, item: _Pending, active: Callable[[], bool], record: RecordRequest
    ) -> QQDecision | None:
        request = item.request
        for review in range(2):
            async with self._decision_slot:
                if item.superseded.is_set():
                    return None
                if not active():
                    await record(request, "failed", "连接已变化或当前已暂停处理")
                    return None
                if self._decide is None:
                    await record(request, "failed", "未启用申请决策")
                    return None
                try:
                    decision = await self._decide(request)
                except Exception as error:
                    logger.warning("QQ 申请决策失败（%s）", type(error).__name__)
                    await record(request, "failed", "未获得有效决定")
                    return None
            if item.superseded.is_set():
                return None
            if not isinstance(decision, QQDecision) or decision.choice not in (
                "accept",
                "reject",
                "defer",
            ):
                await record(request, "failed", "未获得有效决定")
                return None
            if decision.choice != "defer":
                return decision
            if not review:
                await record(request, "deferred", decision.reason)
                try:
                    await asyncio.wait_for(item.superseded.wait(), timeout=_REVIEW_SECONDS)
                except TimeoutError:
                    continue
                return None
        await record(request, "manual", "已复核一次，请在 QQ 中处理")
        return None

    async def _handle(
        self,
        item: _Pending,
        flag: str,
        record: RecordRequest,
    ) -> None:
        socket, request, mode = item.socket, item.request, item.mode

        def active() -> bool:
            return self._transport.socket is socket and self._allowed()

        if mode == "manual":
            await record(request, "manual", "请在 QQ 中核对并处理")
            return
        if mode == "accept_all" and request.kind == "friend":
            decision = QQDecision("accept", "按设置自动同意好友申请")
        elif mode == "auto":
            decision = await self._review(item, active, record)
            if decision is None:
                return
        else:
            return
        if not active():
            await record(request, "failed", "连接已变化或当前已暂停处理")
            return
        approve = decision.choice == "accept"
        params: dict[str, Any] = {"flag": flag, "approve": approve}
        action = "set_friend_add_request"
        if request.kind == "invite":
            action = "set_group_add_request"
            params["sub_type"] = "invite"
        try:
            await self._transport.call_action(socket, action, params)
        except Exception as error:
            logger.warning("QQ 申请处理失败（%s）", type(error).__name__)
            await record(request, "failed", "QQ 未确认处理结果")
            return
        await record(request, "accepted" if approve else "rejected", decision.reason)
