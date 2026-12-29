"""用合成会话和模拟 CDN 验证群头像权限及跨请求缓存。"""

import asyncio
from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from aureus.channels import QQAvatars, QQChannel
from aureus.common import ManualClock, QQConfig
from aureus.heartbeat import MessageRoute, Perception, TrustLevel, VisibilityScope
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from tests.channels.test_qq_inbox import Receiver
from tests.web.config_rig import ConfigRig
from tests.web.test_timeline_api import GOOD, NOW

PATH = "/api/inbox/conversations/avatar"
SCOPE = {"platform": "qq", "account_id": "1200", "kind": "group", "recipient_id": "4200"}
PNG = b"\x89PNG\r\n\x1a\n"


@pytest.mark.asyncio
async def test_inbox_group_avatar_cache_and_access(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    store = InboxStore(tmp_path / "inbox.db", clock)
    channel = QQChannel(QQConfig(), None, Receiver(), lambda _: False)
    group = ConversationKey(**SCOPE)
    hidden = ConversationKey("qq", "1200", "group", "4201")
    revoked = False
    redirect = False
    fetches: list[str] = []

    def allows(key: ConversationKey) -> bool:
        return not revoked and key in {group, hidden}

    def fetch(request: httpx.Request) -> httpx.Response:
        fetches.append(str(request.url))
        assert request.url.host == "p.qlogo.cn"
        assert "cookie" not in request.headers and "referer" not in request.headers
        if redirect:
            return httpx.Response(302, headers={"Location": "https://unlisted.invalid/avatar"})
        return httpx.Response(
            200, headers={"Content-Type": "image/png"}, stream=httpx.ByteStream(PNG)
        )

    for key, visibility in ((group, VisibilityScope.GROUP), (hidden, VisibilityScope.PRIVATE)):
        store.add(
            Perception(
                "qq",
                "2400",
                "合成消息",
                visibility,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute(key.account_id, key.kind, key.recipient_id, "1"),
            ),
            conversation_name="合成测试群",
        )
    rig = ConfigRig(
        tmp_path,
        clock=clock,
        inbox_store=store,
        allows_inbox_conversation=allows,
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
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=rig.app), base_url="http://testserver"
        ) as client:
            assert (await client.get(PATH, params=SCOPE)).status_code == 401
            assert (await client.post("/api/login", json={"password": GOOD})).is_success
            for params in (
                {**SCOPE, "recipient_id": hidden.recipient_id},
                {**SCOPE, "kind": "private"},
                {**SCOPE, "account_id": "1300"},
                {**SCOPE, "temporary_group_id": "4200"},
            ):
                assert (await client.get(PATH, params=params)).status_code == 404
            cross_site = {"Sec-Fetch-Site": "cross-site"}
            assert (await client.get(PATH, params=SCOPE, headers=cross_site)).status_code == 404
            assert not fetches

            avatar = await client.get(PATH, params=SCOPE)
            assert avatar.status_code == 200
            assert avatar.content == PNG
            assert avatar.headers["cache-control"] == "private, max-age=30"
            assert avatar.headers["vary"] == "Cookie"
            assert avatar.headers["cross-origin-resource-policy"] == "same-origin"
            assert (await client.get(PATH, params=SCOPE)).content == PNG
            source = "https://p.qlogo.cn/gh/4200/4200/640"
            assert fetches == [source]

            revoked = True
            denied = await client.get(PATH, params=SCOPE)
            assert denied.status_code == 404
            assert denied.headers["cache-control"] == "no-store"
            assert fetches == [source]

            revoked = False
            redirect = True
            clock.advance(timedelta(hours=2))
            assert (await client.get(PATH, params=SCOPE)).status_code == 404
            assert fetches == [source, source]
    finally:
        rig.close()


@pytest.mark.asyncio
async def test_avatar_survives_restart_and_temporary_failure(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    channel = QQChannel(QQConfig(), None, Receiver(), lambda _: False)
    group = ConversationKey(**SCOPE)
    requests = 0

    def fetch(request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        if requests > 1:
            raise httpx.ConnectError("模拟断线", request=request)
        return httpx.Response(
            200, headers={"Content-Type": "image/png"}, stream=httpx.ByteStream(PNG)
        )

    def new_service() -> QQAvatars:
        return QQAvatars(
            channel.desktop,
            clock,
            tmp_path,
            cache_hours=1,
            negative_seconds=60,
            retention_days=2,
            transport=httpx.MockTransport(fetch),
        )

    photo = PNG, "image/png"
    assert await new_service().read_group(group, lambda: True) == photo
    assert await new_service().read_group(group, lambda: True) == photo
    assert requests == 1
    clock.advance(timedelta(hours=2))
    assert await new_service().read_group(group, lambda: False) is None
    assert requests == 1
    assert await new_service().read_group(group, lambda: True) == photo
    assert requests == 2
    clock.advance(timedelta(days=3))
    assert await new_service().read_group(group, lambda: True) is None
    assert not list(tmp_path.glob("*.avatar"))


@pytest.mark.asyncio
async def test_cached_group_independent_of_pending_download(tmp_path: Path) -> None:
    cached = ConversationKey(**SCOPE)
    slow = ConversationKey("qq", "1200", "group", "4210")
    entered, release = asyncio.Event(), asyncio.Event()
    downloads: list[str] = []

    async def fetch(request: httpx.Request) -> httpx.Response:
        downloads.append(request.url.path)
        if slow.recipient_id in request.url.path:
            entered.set()
            await release.wait()
        return httpx.Response(
            200, headers={"Content-Type": "image/png"}, stream=httpx.ByteStream(PNG)
        )

    service = QQAvatars(
        QQChannel(QQConfig(), None, Receiver(), lambda _: False).desktop,
        ManualClock(NOW),
        tmp_path,
        cache_hours=1,
        negative_seconds=60,
        retention_days=2,
        transport=httpx.MockTransport(fetch),
    )
    photo = PNG, "image/png"
    assert await service.read_group(cached, lambda: True) == photo
    async with asyncio.TaskGroup() as group:
        first = group.create_task(service.read_group(slow, lambda: True))
        await asyncio.wait_for(entered.wait(), 2)
        second = group.create_task(service.read_group(slow, lambda: True))
        assert await asyncio.wait_for(service.read_group(cached, lambda: True), 2) == photo
        release.set()
    assert first.result() == second.result() == photo
    assert len(downloads) == 2
