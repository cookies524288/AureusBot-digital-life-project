"""会话内原生工具使用完整地址和平台回执。"""

from dataclasses import replace
from pathlib import Path

import pytest

from aureus.common import ManualClock
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.perception import MessageRoute, OutgoingMessage
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.qq_native_actions import (
    QQNativeConversation,
    QQNativePlatform,
    QQNativeResult,
)
from aureus.heartbeat.qq_native_tools import (
    QQFaceArguments,
    QQNativeRequest,
    QQOpenPrivateArguments,
)
from aureus.timeline import VisibilityScope
from tests.heartbeat.test_judging_flow import NOW


@pytest.mark.asyncio
@pytest.mark.parametrize("friend", [True, False])
async def test_open_private_preserves_group_origin_for_nonfriend(tmp_path: Path, friend: bool):
    origin = ConversationKey("qq", "9000", "group", "8000")
    opened = []

    async def send(_message: OutgoingMessage) -> str:
        pytest.fail("切换会话不应发送消息")

    async def verify(key: ConversationKey, user_id: str) -> str:
        assert (key, user_id) == (origin, "2100")
        return "群成员"

    async def is_friend(user_id: str) -> bool:
        assert user_id == "2100"
        return friend

    def open_private(key: ConversationKey, name: str, count: int) -> Plan:
        opened.append((key, name, count))
        return Plan(False, "", None, "进入私聊")

    service = QQNativeConversation(
        QQNativePlatform(send, verify, is_friend, open_private, ()),
        InboxStore(tmp_path / "test.db", ManualClock(NOW)),
        origin,
        VisibilityScope.GROUP,
        MessageRoute("9000", "group", "8000", ""),
        lambda: (),
        lambda: True,
        "Aureus",
    )
    result = await service.run(
        QQNativeRequest(
            "qq_open_private_chat",
            QQOpenPrivateArguments(user_id="2100", read_count=5),
        )
    )
    assert isinstance(result, Plan)
    assert opened == [
        (
            ConversationKey(
                "qq",
                "9000",
                "private",
                "2100",
                None if friend else "8000",
            ),
            "群成员",
            5,
        )
    ]


@pytest.mark.asyncio
async def test_native_returns_confirmed_or_failed_result(tmp_path: Path):
    class OfflinePlatformError(ValueError):
        pass

    async def send(message: OutgoingMessage) -> str:
        assert message.can_deliver is not None and message.can_deliver()
        assert message.qq_action is not None and message.qq_action.emoji_id == "14"
        return "6001"

    async def reject(_message: OutgoingMessage) -> str:
        raise OfflinePlatformError("平台未确认发送")

    async def verify(_key: ConversationKey, _user_id: str) -> str:
        pytest.fail("原生表情不需要核对成员")

    async def is_friend(_user_id: str) -> bool:
        pytest.fail("原生表情不需要读取好友名单")

    def open_private(_key: ConversationKey, _name: str, _count: int) -> str:
        pytest.fail("原生表情不切换会话")

    platform = QQNativePlatform(send, verify, is_friend, open_private, (OfflinePlatformError,))
    service = QQNativeConversation(
        platform,
        InboxStore(tmp_path / "test.db", ManualClock(NOW)),
        ConversationKey("qq", "9000", "private", "2100", "8000"),
        VisibilityScope.PRIVATE,
        MessageRoute("9000", "private", "2100", "", "8000"),
        lambda: (),
        lambda: True,
        "Aureus",
    )
    request = QQNativeRequest("qq_send_face", QQFaceArguments(face_id=14))
    result = await service.run(request)
    assert result == QQNativeResult("completed", "QQ 已确认动作，消息号 6001。")
    failed = await replace(service, platform=replace(platform, send=reject)).run(request)
    assert failed == QQNativeResult("failed", "平台未确认发送")
    rejected = await replace(service, authorized=lambda: False).run(request)
    assert isinstance(rejected, QQNativeResult) and rejected.status == "rejected"
