"""从当前 QQ 会话解析原生工具并等待平台回执（D340）。"""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from typing import Literal

from aureus.heartbeat.dialogue_format import qq_record_author
from aureus.heartbeat.events import EVENT_MESSAGE
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore
from aureus.heartbeat.perception import MessageKind, MessageRoute, OutgoingMessage, QQChatAction
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.qq_native_tools import (
    QQAssetArguments,
    QQFaceArguments,
    QQImageArguments,
    QQLikeArguments,
    QQMemberArguments,
    QQNativeRequest,
    QQOpenPrivateArguments,
    QQReactionArguments,
    QQRecallArguments,
)
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope


class QQNativeRefusedError(ValueError):
    """供 Planner 读取的会话或参数拒绝。"""


@dataclass(frozen=True)
class QQNativeResult:
    """提供工具回执和时间线上可公开的状态。"""

    status: Literal["completed", "rejected", "failed"]
    detail: str


@dataclass(frozen=True)
class QQNativePlatform:
    """从 QQ 通道接入的能力，只接收已经解析的参数。"""

    send: Callable[[OutgoingMessage], Awaitable[str]]
    verify_member: Callable[[ConversationKey, str], Awaitable[str]]
    is_friend: Callable[[str], Awaitable[bool]]
    open_private: Callable[[ConversationKey, str, int], str | Plan]
    errors: tuple[type[Exception], ...]
    like: (
        Callable[[str, int, frozenset[str], Callable[[], bool]], Awaitable[QQNativeResult]] | None
    ) = None


@dataclass(frozen=True)
class QQNativeConversation:
    """以同一会话实际可见的记录解析动作目标。"""

    platform: QQNativePlatform
    store: InboxStore
    key: ConversationKey
    visibility: VisibilityScope
    source: MessageRoute
    window_records: Callable[[], Sequence[TimelineRecord]]
    authorized: Callable[[], bool]
    sender_name: str

    def target_guide(self) -> str:
        """显示当前窗口的 QQ 动作候选编号。"""
        lines = [
            f"{record.id}　"
            f"{'我' if record.actor_type is ActorType.ME else qq_record_author(record)}："
            f"{' '.join(record.content.split())[:100]}"
            for record in self.window_records()
            if self._identifier(record)
        ]
        return "【QQ 动作可选消息记录编号】\n" + "\n".join(lines) if lines else ""

    def _identifier(self, record: TimelineRecord) -> str:
        metadata = record.metadata
        if (
            record.event_type != EVENT_MESSAGE
            or record.visibility is not self.visibility
            or metadata.get("account_id") != self.key.account_id
            or metadata.get("recipient_id") != self.key.recipient_id
            or metadata.get("message_type") != self.key.kind
            or metadata.get("temporary_group_id") != self.key.temporary_group_id
        ):
            return ""
        value = metadata.get("message_id")
        return value if isinstance(value, str) else ""

    async def run(self, request: QQNativeRequest) -> QQNativeResult | Plan:
        """执行一次会话内原生工具，使用通道已确认的结果。"""
        if not self.authorized():
            return QQNativeResult("rejected", "当前会话已失去 QQ 动作权限。")
        try:
            args = request.arguments
            if request.name == "qq_open_private_chat" and isinstance(args, QQOpenPrivateArguments):
                return await self._open_private(args)
            if request.name == "qq_send_like" and isinstance(args, QQLikeArguments):
                return await self._like(args)
            action = await self._action(request)
            if not self.authorized():
                return QQNativeResult("rejected", "当前会话已失去 QQ 动作权限。")
            receipt = await self.platform.send(
                OutgoingMessage(
                    "qq",
                    self.key.recipient_id,
                    "",
                    MessageKind.REPLY,
                    self.sender_name,
                    route=self.source,
                    visibility=self.visibility,
                    can_deliver=self.authorized,
                    qq_action=action,
                )
            )
        except QQNativeRefusedError as error:
            return QQNativeResult("rejected", str(error))
        except self.platform.errors as error:
            return QQNativeResult("failed", str(getattr(error, "detail", str(error))))
        detail = f"QQ 已确认动作，消息号 {receipt}。" if receipt else "QQ 已确认动作。"
        return QQNativeResult("completed", detail)

    async def _action(self, request: QQNativeRequest) -> QQChatAction:
        args = request.arguments
        if isinstance(args, QQFaceArguments):
            return QQChatAction("face", emoji_id=str(args.face_id))
        if isinstance(args, QQAssetArguments):
            return QQChatAction("send_asset", target_id=args.name)
        if request.name == "qq_poke" and isinstance(args, QQMemberArguments):
            target, source = await self._member(args, allow_private=True)
            return QQChatAction("poke", target, source_message_id=source)
        if isinstance(args, QQRecallArguments):
            return await self._recall(args)
        if isinstance(args, QQReactionArguments) and self.key.kind == "group":
            identifier, _ = await self._record(args.target_record_id)
            return QQChatAction("react", identifier, args.emoji_id)
        if isinstance(args, QQImageArguments):
            identifier, original = await self._record(args.target_record_id)
            images = [
                index
                for index, item in enumerate(original.perception.attachments)
                if item.kind == "image"
            ]
            if args.image_number > len(images):
                raise QQNativeRefusedError("指定位置没有原图。")
            return QQChatAction(
                "resend_image",
                identifier,
                attachment_index=images[args.image_number - 1],
            )
        raise QQNativeRefusedError("当前会话不支持此 QQ 动作。")

    async def _recall(self, args: QQRecallArguments) -> QQChatAction:
        if args.target_record_id is not None:
            identifier, original = await self._record(args.target_record_id)
        else:
            identifier = args.message_id or ""
            original = await asyncio.to_thread(
                self.store.find_platform_message, self.key, identifier
            )
        if (
            original is None
            or original.perception.visibility is not self.visibility
            or original.direction != "outgoing"
            or original.perception.sender_id != self.key.account_id
        ):
            raise QQNativeRefusedError("只能撤回当前会话中自己的已送达消息。")
        return QQChatAction("recall", identifier)

    async def _record(self, record_id: int) -> tuple[str, InboxMessage]:
        record = next((item for item in self.window_records() if item.id == record_id), None)
        identifier = self._identifier(record) if record is not None else ""
        if not identifier:
            raise QQNativeRefusedError("未找到当前会话内有平台编号的指定消息。")
        original = await asyncio.to_thread(self.store.find_platform_message, self.key, identifier)
        if original is None or original.perception.visibility is not self.visibility:
            raise QQNativeRefusedError("未找到当前会话内的可用原件。")
        return identifier, original

    async def _member(self, args: QQMemberArguments, *, allow_private: bool) -> tuple[str, str]:
        source = ""
        if args.target_record_id is not None:
            source, original = await self._record(args.target_record_id)
            if original.direction != "incoming":
                raise QQNativeRefusedError("请通过对方的发言选择成员。")
            target = original.perception.sender_id
        else:
            target = args.user_id or (self.key.recipient_id if self.key.kind == "private" else "")
        if not target or target == self.key.account_id:
            raise QQNativeRefusedError("请选择当前会话中的其他成员。")
        if self.key.kind == "private" and (not allow_private or self.key.recipient_id != target):
            raise QQNativeRefusedError("私聊动作只能选择当前对方。")
        return target, source

    async def _open_private(self, args: QQOpenPrivateArguments) -> QQNativeResult | Plan:
        if self.key.kind != "group":
            return QQNativeResult("rejected", "只能从 QQ 群聊打开群成员的私聊。")
        target, _ = await self._member(args, allow_private=False)
        name = await self.platform.verify_member(self.key, target)
        friend = await self.platform.is_friend(target)
        if not self.authorized():
            return QQNativeResult("rejected", "当前群聊已失去权限。")
        route = replace(
            self.key,
            kind="private",
            recipient_id=target,
            temporary_group_id=None if friend else self.key.recipient_id,
        )
        result = self.platform.open_private(route, name, args.read_count)
        return QQNativeResult("rejected", result) if isinstance(result, str) else result

    async def _like(self, args: QQLikeArguments) -> QQNativeResult:
        if self.platform.like is None:
            return QQNativeResult("rejected", "QQ 名片点赞未开启。")
        target, source = await self._member(args, allow_private=True)
        if self.key.kind == "group" and not source:
            await self.platform.verify_member(self.key, target)
        known = frozenset({target}) if source or self.key.kind == "private" else frozenset()
        return await self.platform.like(target, args.times, known, self.authorized)
