"""复用 QQ 连接的 SnowLuma 空间协议（D300），不持有或建立连接。"""

import logging
from base64 import b64encode
from typing import Any, Literal

from aureus.channels.onebot_transport import OneBotError, OneBotTransport, OneBotUnsupportedError

logger = logging.getLogger(__name__)
QzoneAction = Literal[
    "get_qzone_feeds",
    "get_qzone_msg_detail",
    "get_qzone_msg_list",
    "send_qzone_msg",
    "delete_qzone_msg",
    "like_qzone",
    "unlike_qzone",
    "comment_qzone",
]
QZONE_ACTIONS = frozenset(
    {
        "get_qzone_feeds",
        "get_qzone_msg_detail",
        "get_qzone_msg_list",
        "send_qzone_msg",
        "delete_qzone_msg",
        "like_qzone",
        "unlike_qzone",
        "comment_qzone",
    }
)


class QzoneChannel:
    """把原始空间操作交给现有 QQ 传输，明确报告连接与能力失败。"""

    def __init__(self, transport: OneBotTransport) -> None:
        self._transport = transport

    @property
    def connected(self) -> bool:
        """当前 QQ 已建立通过账户核对的连接。"""
        return self._transport.socket is not None

    async def call(self, action: QzoneAction, params: dict[str, Any]) -> Any:
        """保持 SnowLuma 公开接口的透传参数及数据形状。"""
        if action not in QZONE_ACTIONS:
            raise ValueError("不是 QQ 空间动作")
        socket = self._transport.socket
        if socket is None:
            raise OneBotError("QQ 未连接，无法访问 QQ 空间")
        if action == "send_qzone_msg" and "images" in params:
            params = {
                **params,
                "images": [
                    "base64://" + b64encode(data).decode("ascii") for data in params["images"]
                ],
            }
        try:
            return await self._transport.call_action(socket, action, params)
        except OneBotUnsupportedError as error:
            logger.warning("当前连接不支持 QQ 空间动作 %s", action)
            raise OneBotUnsupportedError(
                "当前客户端不支持 QQ 空间，请检查 SnowLuma 能力"
            ) from error
