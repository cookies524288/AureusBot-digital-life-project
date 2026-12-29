"""原生 QQ 动作使用确认回执及完整群临时私聊路由。"""

import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from websockets.asyncio.server import ServerConnection, serve

from aureus.channels.onebot_transport import OneBotError
from aureus.channels.qq import QQChannel
from aureus.common import ManualClock, QQConfig
from aureus.heartbeat import MessageKind, MessageRoute, OutgoingMessage, QQChatAction
from tests.channels.test_qq_inbox import Receiver
from tests.channels.test_qq_runtime import ACCOUNT, GROUP


@pytest.mark.asyncio
async def test_native_receipt_and_temp_scope() -> None:
    requests: asyncio.Queue[dict] = asyncio.Queue()
    responses: asyncio.Queue[tuple[int, dict]] = asyncio.Queue()

    async def handle(remote: ServerConnection) -> None:
        async for frame in remote:
            request = json.loads(frame)
            if request["action"] == "get_login_info":
                code, data = 0, {"user_id": ACCOUNT}
            else:
                requests.put_nowait(request)
                code, data = await responses.get()
            await remote.send(
                json.dumps(
                    {
                        "echo": request["echo"],
                        "data": data,
                        "status": "ok" if code == 0 else "failed",
                        "retcode": code,
                    }
                )
            )

    async with asyncio.timeout(5), serve(handle, "127.0.0.1", 0) as server:
        config = QQConfig(
            account_id=str(ACCOUNT),
            allowed_group_id=str(GROUP),
            chat_actions_enabled=True,
            enabled=True,
            endpoint=f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}",
        )
        async with QQChannel(
            config,
            None,
            Receiver(),
            lambda _: False,
            test_group=str(GROUP),
            clock=ManualClock(datetime(2026, 12, 7, tzinfo=UTC)),
        ) as qq:
            while qq._transport.socket is None:
                await asyncio.sleep(0)
            route = MessageRoute(str(ACCOUNT), "private", "2100", "", str(GROUP))
            face = OutgoingMessage(
                "qq",
                "2100",
                "",
                MessageKind.REPLY,
                "Aureus",
                route=route,
                qq_action=QQChatAction("face", emoji_id="14"),
            )
            pending = asyncio.create_task(qq.send_native_action(face))
            request = await requests.get()
            assert request["action"] == "send_msg" and not pending.done()
            assert request["params"] == {
                "message_type": "private",
                "user_id": "2100",
                "group_id": str(GROUP),
                "message": [{"type": "face", "data": {"id": "14"}}],
            }
            responses.put_nowait((100, {}))
            with pytest.raises(OneBotError, match="100"):
                await pending

            pending = asyncio.create_task(qq.send_native_action(face))
            await requests.get()
            responses.put_nowait((0, {"message_id": 6001}))
            assert await pending == "6001"
            with pytest.raises(OneBotError, match="相同动作"):
                await qq.send_native_action(face)

            pending = asyncio.create_task(
                qq.send_native_action(
                    replace(
                        face,
                        qq_action=QQChatAction("face", emoji_id="15"),
                    )
                )
            )
            await requests.get()
            waiting = asyncio.create_task(
                qq.send_native_action(
                    replace(
                        face,
                        qq_action=QQChatAction("face", emoji_id="16"),
                    )
                )
            )
            await asyncio.sleep(0)
            waiting.cancel()
            with pytest.raises(asyncio.CancelledError):
                await waiting
            responses.put_nowait((0, {"message_id": 6002}))
            assert await pending == "6002"
            await asyncio.gather(*tuple(qq._sending))
            assert requests.empty()

            poke = replace(face, qq_action=QQChatAction("poke", target_id="2100"))
            pending = asyncio.create_task(qq.send_native_action(poke))
            request = await requests.get()
            assert request["action"] == "send_poke"
            assert request["params"] == {"user_id": "2100", "group_id": str(GROUP)}
            responses.put_nowait((0, {}))
            assert await pending == ""

            quoted = replace(
                face,
                content="测试引用",
                route=replace(route, message_id="501"),
                quote_source=True,
                qq_action=None,
            )
            qq.show(quoted)
            request = await requests.get()
            assert request["action"] == "send_msg"
            assert request["params"]["group_id"] == str(GROUP)
            assert request["params"]["message"][0] == {"type": "reply", "data": {"id": "501"}}
            responses.put_nowait((0, {"message_id": 6003}))
