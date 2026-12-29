"""将 QQ 发送队列的回执交还给调用原生工具的规划器。"""

import asyncio
from collections.abc import Callable
from dataclasses import replace

from aureus.heartbeat import MessageKind, MessageRoute, OutgoingMessage
from aureus.heartbeat.inbox_store import ConversationKey

from .onebot_transport import OneBotError


def allows_route(
    route: MessageRoute | ConversationKey,
    account: str,
    test_group: str | None,
    allowed_group: str | None,
    is_owner: Callable[[str], bool],
) -> bool:
    """按账号、测试群与部署范围核对普通及群临时会话。"""
    source_group = route.recipient_id if route.kind == "group" else route.temporary_group_id
    if route.account_id != account or (test_group is not None and source_group != test_group):
        return False
    if allowed_group is None:
        return True
    if source_group is not None:
        return source_group == allowed_group
    return route.kind == "private" and is_owner(route.recipient_id)


async def send_native_action(
    message: OutgoingMessage,
    enqueue: Callable[[OutgoingMessage], asyncio.Task[None] | None],
) -> str:
    """返回 OneBot 确认后的消息号，无消息号的动作返回空串。"""
    if message.kind is not MessageKind.REPLY or message.qq_action is None or not message.route:
        raise ValueError("原生动作需要明确的 QQ 会话")
    receipt: str | None = None
    failure = "QQ 没有返回动作结果。"
    cancelled = False

    def confirm(identifier: str = "") -> None:
        nonlocal receipt
        receipt = identifier

    def reject(reason: str) -> None:
        nonlocal failure
        failure = reason

    def can_deliver() -> bool:
        return not cancelled and (message.can_deliver is None or message.can_deliver())

    queued = enqueue(
        replace(
            message,
            confirm_delivery=confirm,
            confirm_platform_delivery=confirm,
            confirm_after_archive=True,
            report_delivery_failure=reject,
            can_deliver=can_deliver,
        )
    )
    assert queued is not None
    try:
        await asyncio.shield(queued)
    except asyncio.CancelledError:
        cancelled = True
        raise
    if receipt is None:
        raise OneBotError(failure)
    return receipt
