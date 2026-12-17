"""SnowLuma 协议仅使用共享传输。"""

from typing import cast

import pytest

from aureus.channels.onebot_transport import OneBotTransport, OneBotUnsupportedError
from aureus.channels.qzone import QZONE_ACTIONS, QzoneAction, QzoneChannel


@pytest.mark.asyncio
async def test_qzone_actions_reuse_onebot_transport() -> None:
    class Transport:
        def __init__(self) -> None:
            self.socket = object()
            self.calls = []

        async def call_action(self, socket, action, params):
            assert socket is self.socket
            self.calls.append((action, params))
            if params.get("unsupported"):
                raise OneBotUnsupportedError("unsupported")
            return ["平台原始回执"]

    transport = Transport()
    channel = QzoneChannel(cast(OneBotTransport, transport))
    for action in sorted(QZONE_ACTIONS):
        assert await channel.call(cast(QzoneAction, action), {"fixture": 1}) == ["平台原始回执"]
    assert len(transport.calls) == 8
    assert ("get_qzone_msg_detail", {"fixture": 1}) in transport.calls
    with pytest.raises(OneBotUnsupportedError, match="请检查 SnowLuma"):
        await channel.call("get_qzone_feeds", {"unsupported": True})
