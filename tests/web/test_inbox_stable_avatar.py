from hashlib import sha256
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, create_autospec

import httpx
import pytest
from websockets.asyncio.client import ClientConnection

from aureus.channels import QQAvatars, QQChannel
from aureus.channels.qq import QQHeartbeatCallbacks
from aureus.common import ManualClock, QQConfig
from aureus.heartbeat import MessageRoute, Perception, TrustLevel, VisibilityScope
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from tests.channels.test_qq_inbox import Receiver
from tests.web.config_rig import ConfigRig
from tests.web.test_timeline_api import NOW

PNG = b"\x89PNG\r\n\x1a\n"


@pytest.mark.asyncio
async def test_stable_user_avatar_route_validates_sender_and_etag(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    store = InboxStore(tmp_path / "inbox.db", clock)
    user = ConversationKey("qq", "1200", "private", "2400")
    other = ConversationKey("qq", "1200", "private", "2500")
    channel = QQChannel(
        QQConfig(account_id="1200"),
        None,
        Receiver(),
        lambda sender: sender == "2400",
        inbox_store=store,
        callbacks=QQHeartbeatCallbacks(bot_names=lambda: ("Bot",)),
    )
    channel._transport.socket = create_autospec(ClientConnection, instance=True)
    channel.desktop._transport.socket = create_autospec(ClientConnection, instance=True)
    channel.desktop._is_owner = lambda sender: sender == "2400"
    channel.desktop._member_name = AsyncMock(return_value="合成人物")
    requests: list[str] = []

    async def call(socket: ClientConnection, action: str, params: dict[str, Any]) -> dict[str, Any]:
        if action == "_get_friend_dress":
            return {"target_uin": "2400", "avatar_url": "https://q1.qlogo.cn/g?b=qq&nk=2400&s=100"}
        raise AssertionError(action)

    async def fetch(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        return httpx.Response(
            200, headers={"Content-Type": "image/png"}, stream=httpx.ByteStream(PNG)
        )

    channel._transport.call = call
    inserted = []
    for key, message_id in ((user, "1"), (user, "2"), (other, "3")):
        inserted.append(
            store.add(
                Perception(
                    "qq",
                    "2400",
                    "合成消息",
                    VisibilityScope.USER_ONLY,
                    TrustLevel.VERIFIED_CONTACT,
                    route=MessageRoute(key.account_id, key.kind, key.recipient_id, message_id),
                ),
                sender_name="合成人物",
            )
        )
    assert all(inserted)
    assert store.visible_conversation_names([user])
    assert store.find_visible_avatar_message(user, "2400") is not None
    revoked = False
    rig = ConfigRig(
        tmp_path,
        clock=clock,
        inbox_store=store,
        allows_inbox_conversation=lambda key: key in {user, other} and not revoked,
        qq_desktop=channel.desktop,
        qq_avatars=QQAvatars(
            channel.desktop,
            clock,
            tmp_path / "avatar",
            cache_hours=1,
            negative_seconds=60,
            retention_days=30,
            transport=httpx.MockTransport(fetch),
        ),
    )
    try:
        rig.log_in()
        path = "/api/inbox/conversations/avatar"
        params = {
            "platform": "qq",
            "account_id": "1200",
            "kind": "private",
            "recipient_id": "2400",
            "sender_id": "2400",
        }
        first = rig.client.get(path, params=params)
        assert first.status_code == 200 and first.content == PNG
        assert first.headers["cache-control"] == "private, max-age=30"
        assert first.headers["vary"] == "Cookie"
        assert first.headers["etag"] == f'"{sha256(PNG).hexdigest()}"'
        assert (
            rig.client.get(
                path, params=params, headers={"If-None-Match": first.headers["etag"]}
            ).status_code
            == 304
        )
        assert (
            rig.client.get(
                path, params=params, headers={"If-None-Match": f"W/{first.headers['etag']}"}
            ).status_code
            == 304
        )
        assert (
            rig.client.get(path, params=params, headers={"If-None-Match": "*"}).status_code == 304
        )
        assert len(requests) == 1
        denied = rig.client.get(path, params={**params, "recipient_id": "2500"})
        assert denied.status_code == 404 and denied.headers["cache-control"] == "no-store"
        revoked = True
        denied_after_revoke = rig.client.get(
            path, params=params, headers={"If-None-Match": first.headers["etag"]}
        )
        assert denied_after_revoke.status_code == 404
        assert denied_after_revoke.headers["cache-control"] == "no-store"
    finally:
        rig.close()
