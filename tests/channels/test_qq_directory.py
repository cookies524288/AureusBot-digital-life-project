"""OneBot 好友字段和 QQ 名单短缓存使用合成回执。"""

from datetime import UTC, datetime, timedelta
from typing import cast

import pytest
from websockets.asyncio.client import ClientConnection

from aureus.channels.onebot_transport import OneBotTransport
from aureus.channels.qq_directory import QQDirectory
from aureus.common import ManualClock, QQConfig
from aureus.heartbeat.platform_directory import DirectoryUnavailableError


@pytest.mark.asyncio
async def test_friend_directory_cache_expiry_filter_and_offline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = ManualClock(datetime(2026, 12, 7, tzinfo=UTC))

    async def receive(_payload: object) -> None:
        return None

    transport = OneBotTransport(QQConfig(account_id="100"), None, receive)
    socket = cast(ClientConnection, object())
    transport.socket = socket
    actions: list[str] = []

    async def request(_socket: ClientConnection, action: str, _params: object) -> object:
        actions.append(action)
        if action == "get_group_list":
            return [{"group_id": 20, "group_name": "读书群"}]
        return [
            {"user_id": 1, "remark": "阿甲", "nickname": "不应使用"},
            {"user_id": "2", "remark": " ", "nickname": "阿乙"},
            {"user_id": 3},
            {"user_id": "无效"},
        ]

    monkeypatch.setattr(transport, "_request", request)
    assert await transport.friend_list(socket) == [("1", "阿甲"), ("2", "阿乙"), ("3", "3")]
    blocked = {"2"}
    directory = QQDirectory(transport, clock, "100", lambda key: key.recipient_id not in blocked)
    assert await directory.list_available_friends() == [("1", "阿甲"), ("3", "3")]
    blocked.add("3")
    assert await directory.list_available_friends() == [("1", "阿甲")]
    assert actions == ["get_friend_list", "get_friend_list"]
    clock.advance(timedelta(seconds=60))
    assert await directory.list_available_friends() == [("1", "阿甲")]
    assert actions.count("get_friend_list") == 3
    assert await directory.list_available_groups() == [("20", "读书群")]
    transport.socket = None
    with pytest.raises(DirectoryUnavailableError, match="未连接"):
        await directory.list_available_groups()
