"""Synthetic OneBot request authorization, decisions and receipts (D577)."""

import asyncio
import json
from typing import Any, cast
from unittest.mock import AsyncMock, Mock

import pytest
from websockets.asyncio.client import ClientConnection

from aureus.channels.qq import QQChannel, QQHeartbeatCallbacks
from aureus.common import QQConfig
from aureus.heartbeat.qq_requests import QQDecision, QQRequest
from tests.channels.test_onebot_transport import _MockSocket
from tests.channels.test_qq_inbox import Receiver

pytestmark = [pytest.mark.asyncio, pytest.mark.qq_integration]

FRIEND: dict[str, Any] = {
    "post_type": "request",
    "self_id": 9000,
    "user_id": 123,
    "request_type": "friend",
    "flag": "u_synthetic",
    "comment": "  认识一下 ",
}
INVITE = {
    **FRIEND,
    "request_type": "group",
    "sub_type": "invite",
    "group_id": 8000,
    "invited_id": 9000,
    "flag": "slreq:1:123:8000:2:0",
}


class Replay:
    def __init__(self, *, test_group: str | None = None, **settings: Any) -> None:
        self.decide = AsyncMock(return_value=QQDecision("reject", "暂不加入"))
        self.record = AsyncMock()
        self.allowed = Mock(return_value=True)
        self.channel = QQChannel(
            QQConfig(account_id="9000", **settings),
            None,
            Receiver(),
            lambda _: False,
            test_group=test_group,
            callbacks=QQHeartbeatCallbacks(
                decide_request=self.decide,
                record_request=self.record,
                requests_allowed=self.allowed,
            ),
        )
        self.transport = self.channel._transport
        self.transport.socket = cast(ClientConnection, _MockSocket())
        self.action = AsyncMock()
        self.transport.call_action = self.action

    async def receive(self, *events: dict[str, Any]) -> None:
        for event in events:
            await self.channel._receive(event)
        await asyncio.gather(*self.channel._requests.tasks)


@pytest.mark.parametrize("success", [True, False])
async def test_verified_invite_uses_one_checked_receipt(success: bool) -> None:
    peer = _MockSocket()
    record = AsyncMock()
    decide = AsyncMock(return_value=QQDecision("reject", "暂不加入"))
    channel = QQChannel(
        QQConfig(account_id="9000", group_invitation_mode="auto"),
        None,
        Receiver(),
        lambda _: False,
        callbacks=QQHeartbeatCallbacks(
            decide_request=decide,
            record_request=record,
            requests_allowed=lambda: True,
        ),
    )
    async with asyncio.timeout(3):
        serving = asyncio.create_task(channel._transport._serve(cast(ClientConnection, peer)))
        try:
            login = await peer.requests.get()
            await peer.frames.put(
                json.dumps(
                    {"echo": login["echo"], "status": "ok", "retcode": 0, "data": {"user_id": 9000}}
                )
            )
            for _ in range(2):
                await peer.frames.put(json.dumps(INVITE))
            wire = await peer.requests.get()
            assert wire["action"] == "set_group_add_request"
            assert wire["params"] == {
                "flag": INVITE["flag"],
                "approve": False,
                "sub_type": "invite",
            }
            await peer.frames.put(
                json.dumps({"echo": wire["echo"], "status": "ok", "retcode": 0 if success else 1})
            )
            await asyncio.gather(*channel._requests.tasks)
            request = QQRequest("invite", "123", "8000", "认识一下")
            decide.assert_awaited_once_with(request)
            record.assert_awaited_once_with(
                request,
                "rejected" if success else "failed",
                "暂不加入" if success else "QQ 未确认处理结果",
            )
            assert peer.requests.empty()
        finally:
            serving.cancel()
            await asyncio.gather(serving, return_exceptions=True)


async def test_friend_uid_never_reaches_decision_or_record() -> None:
    replay = Replay(friend_request_mode="accept_all")
    await replay.receive({**FRIEND, "user_id": 0}, FRIEND)
    replay.decide.assert_not_awaited()
    replay.action.assert_awaited_once_with(
        replay.transport.socket, "set_friend_add_request", {"flag": FRIEND["flag"], "approve": True}
    )
    replay.record.assert_awaited_once_with(
        QQRequest("friend", "", "", "认识一下"), "accepted", "按设置自动同意好友申请"
    )


async def test_requests_ignore_wrong_target_and_untrusted_shapes() -> None:
    replay = Replay(friend_request_mode="accept_all", group_invitation_mode="auto")
    missing = INVITE.copy()
    del missing["invited_id"]
    await replay.receive(
        *(
            {**FRIEND, **change}
            for change in (
                {"self_id": 1},
                {"user_id": 9000},
                {"user_id": 0, "flag": "wrong"},
                {"user_id": False},
                {"user_id": "0"},
                {"flag": ""},
                {"flag": True},
                {"flag": " "},
                {"post_type": "message", "message": "请加好友"},
            )
        ),
        missing,
        *(
            {**INVITE, **change}
            for change in (
                {"sub_type": "add"},
                {"group_id": 8001},
                {"invited_id": 123},
                {"flag": "slreq:1:12:8000:1:0"},
                {"flag": "slreq:1:12:8000:2:1"},
                {"flag": "add:8000:uid"},
                {"user_id": 0},
            )
        ),
    )
    replay.record.assert_not_awaited()
    replay.action.assert_not_awaited()
    replay.decide.assert_not_awaited()


async def test_off_manual_suspicious_and_scope() -> None:
    off = Replay()
    await off.receive(FRIEND, INVITE)
    off.record.assert_not_awaited()
    test = Replay(test_group="8000", friend_request_mode="auto", group_invitation_mode="auto")
    await test.receive(FRIEND, INVITE)
    test.record.assert_not_awaited()
    manual = Replay(friend_request_mode="manual", group_invitation_mode="auto")
    await manual.receive(FRIEND, {**INVITE, "is_suspicious": True})
    assert [call.args[1] for call in manual.record.await_args_list] == ["manual", "manual"]
    manual.decide.assert_not_awaited()
    manual.action.assert_not_awaited()
    scoped = Replay(
        allowed_group_id="8000", friend_request_mode="auto", group_invitation_mode="auto"
    )
    await scoped.receive(FRIEND, {**INVITE, "group_id": 8001, "flag": "wrong"}, INVITE)
    scoped.decide.assert_awaited_once_with(QQRequest("invite", "123", "8000", "认识一下"))


@pytest.mark.parametrize("again", [True, False])
async def test_at_most_one_review(monkeypatch: pytest.MonkeyPatch, again: bool) -> None:
    monkeypatch.setattr("aureus.channels.qq_requests._REVIEW_SECONDS", 0)
    replay = Replay(friend_request_mode="auto")
    replay.decide.side_effect = [
        QQDecision("defer", "稍后复核"),
        QQDecision("defer" if again else "accept", "已复核"),
    ]
    await replay.receive(FRIEND, FRIEND)
    await replay.receive(FRIEND)
    assert replay.decide.await_count == 2
    assert [call.args[1] for call in replay.record.await_args_list] == [
        "deferred",
        "manual" if again else "accepted",
    ]
    assert replay.action.await_count == int(not again)


@pytest.mark.parametrize("cause", ["halt", "reconnect", "invalid"])
async def test_no_application_after_a_failed_decision_or_lost_authority(
    cause: str, caplog: pytest.LogCaptureFixture
) -> None:
    replay = Replay(friend_request_mode="auto")

    async def decide(_: QQRequest) -> QQDecision:
        if cause == "invalid":
            raise ValueError("untrusted-output")
        if cause == "reconnect":
            replay.transport.socket = cast(ClientConnection, _MockSocket())
        else:
            replay.allowed.return_value = False
        return QQDecision("accept", "允许")

    replay.decide.side_effect = decide
    await replay.receive(FRIEND)
    replay.action.assert_not_awaited()
    assert replay.record.await_args is not None
    assert replay.record.await_args.args[1] == "failed"
    assert "untrusted-output" not in caplog.text + str(replay.record.await_args)


async def test_slow_decisions_bounded_and_cancelled_on_close(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("aureus.channels.qq_requests._MAX_PENDING", 2)
    replay = Replay(friend_request_mode="auto")
    started = asyncio.Event()

    async def slow(_: QQRequest) -> QQDecision:
        started.set()
        await asyncio.Event().wait()
        raise AssertionError

    replay.decide.side_effect = slow
    for i in range(3):
        await replay.channel._receive({**FRIEND, "flag": f"opaque-{i}"})
    assert len(replay.channel._requests.tasks) == 2
    await asyncio.wait_for(started.wait(), 1)
    await replay.channel.__aexit__(None, None, None)
    assert not replay.channel._requests.tasks
    replay.decide.assert_awaited_once()
    replay.action.assert_not_awaited()


@pytest.mark.parametrize("mark", ["doubt", "is_doubt"])
async def test_doubt_mark_overrides_friend_accept_all(mark: str) -> None:
    replay = Replay(friend_request_mode="accept_all")
    await replay.receive({**FRIEND, mark: True})
    replay.action.assert_not_awaited()
    replay.decide.assert_not_awaited()
    assert [call.args[1] for call in replay.record.await_args_list] == ["manual"]


async def test_reused_friend_uid_accepts_only_newer_applications() -> None:
    replay = Replay(friend_request_mode="accept_all")
    first = {**FRIEND, "time": 100}
    await replay.receive(first, first)
    await replay.receive({**FRIEND, "time": 101})
    await replay.receive(first, FRIEND, {**FRIEND, "time": 101}, {**FRIEND, "time": "102"})
    assert replay.action.await_count == 2
    assert replay.record.await_count == 2


@pytest.mark.parametrize("deferred", [False, True])
async def test_new_application_invalidates_old_suggestion_and_wakes_review(deferred: bool) -> None:
    replay = Replay(friend_request_mode="auto")
    started, release = asyncio.Event(), asyncio.Event()

    async def decide(request: QQRequest) -> QQDecision:
        if request.comment == "新的申请":
            return QQDecision("reject", "新决定")
        started.set()
        if deferred:
            return QQDecision("defer", "稍后复核")
        await release.wait()
        return QQDecision("accept", "旧决定")

    replay.decide.side_effect = decide
    async with asyncio.timeout(2):
        await replay.channel._receive({**FRIEND, "time": 100})
        await started.wait()
        await replay.channel._receive({**FRIEND, "time": 101, "comment": "新的申请"})
        assert len(replay.channel._requests.tasks) == 1
        release.set()
        await asyncio.gather(*replay.channel._requests.tasks)
    assert replay.decide.await_count == 2
    replay.action.assert_awaited_once_with(
        replay.transport.socket,
        "set_friend_add_request",
        {"flag": FRIEND["flag"], "approve": False},
    )
    outcomes = [call.args[1] for call in replay.record.await_args_list]
    assert outcomes == (["deferred", "rejected"] if deferred else ["rejected"])
