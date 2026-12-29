"""D496 synthetic OneBot reads and guarded updates of folded cards."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from aureus.channels.qq import QQChannel, QQHeartbeatCallbacks
from aureus.common import ManualClock, QQConfig
from aureus.common.sqlite import write_transaction
from aureus.heartbeat.inbox_store import InboxMessage, InboxStore
from aureus.heartbeat.perception import FORWARD_UNAVAILABLE, same_image_source
from tests.channels.test_qq_inbox import Receiver
from tests.channels.test_qq_runtime import ACCOUNT, event

pytestmark = [pytest.mark.qq_integration, pytest.mark.asyncio]


def card(ticket: str) -> dict[str, Any]:
    return {"type": "forward", "data": {"id": ticket}}


def image(file: str) -> dict[str, Any]:
    return {"type": "image", "data": {"file": file}}


class Replay:
    def __init__(self, path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.path = path
        clock = ManualClock(datetime(2026, 12, 20, tzinfo=UTC))
        self.store = InboxStore(path, clock)
        self.admitted: list[InboxMessage] = []
        self.channel = QQChannel(
            QQConfig(account_id=str(ACCOUNT)),
            None,
            Receiver(),
            lambda _: True,
            inbox_store=self.store,
            clock=clock,
            callbacks=QQHeartbeatCallbacks(on_inbox_message=self.admitted.append),
        )
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.calls: list[str] = []
        self.responses: dict[str, Any] = {
            "root": [{"nickname": "甲", "message": [card("left"), card("right"), card("root")]}],
            "left": [{"nickname": "乙", "message": [image("quote"), card("leaf")]}],
            "right": [{"nickname": "丙", "message": "右边"}],
            "leaf": [{"nickname": "丁", "message": "末层"}],
        }
        monkeypatch.setattr(self.channel._transport, "socket", object())
        monkeypatch.setattr(self.channel._transport, "call", self.fetch)

    async def fetch(self, socket: object, method: str, params: dict[str, str]) -> dict[str, Any]:
        assert method == "get_forward_msg"
        ticket = params["id"]
        self.calls.append(ticket)
        self.started.set()
        await self.release.wait()
        response = self.responses[ticket]
        if isinstance(response, Exception):
            raise response
        return {"messages": response}

    async def admit(self) -> InboxMessage:
        await self.channel._receive(event(48, 2200, [image("direct"), card("root")]))
        await asyncio.wait_for(self.started.wait(), 3)
        return self.admitted[0]

    def current(self) -> InboxMessage:
        row = self.store.get_message_by_id(self.admitted[0].id)
        assert row is not None
        return row


@pytest.fixture
def replay(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Replay:
    return Replay(tmp_path / "forward.db", monkeypatch)


async def test_delayed_admission_and_selected_nested_media(replay: Replay) -> None:
    original = await replay.admit()
    read = replay.channel.read_merged_forward
    waiting = asyncio.create_task(read(original, 1))
    replay.release.set()
    assert await waiting is None
    parent = replay.current()
    assert replay.calls == ["root"]
    for path in [(1, 1), (0,), (3,), (4,), (1,) * 6]:
        assert await read(parent, 1, path)
    assert replay.calls == ["root"]
    assert await asyncio.gather(read(parent, 1, (1,)), read(parent, 1, (1,))) == [None, None]
    left = replay.current()
    assert replay.calls == ["root", "left"]
    root = left.perception.components[1]
    assert root.attachment_indices == (1,)
    assert root.forward_children and root.forward_children[1].text == FORWARD_UNAVAILABLE
    assert "乙：[图片·附件 2]" in root.forward_children[0].text
    assert [(a.file_id, a.forward_sender) for a in left.perception.attachments] == [
        ("direct", ""),
        ("quote", "乙"),
    ]
    assert await asyncio.gather(read(left, 1, (2,)), read(left, 1, (1, 1))) == [None, None]
    assert await read(parent, 1, (1,)) is None
    assert replay.calls == ["root", "left", "right", "leaf"]
    latest = replay.current()
    assert latest.perception.content == parent.perception.content
    children = latest.perception.components[1].forward_children
    assert children and children[0].children[0].text == "丁：末层"
    assert children[1].text == "丙：右边"
    assert not replay.store.enrich_forwards(left, left.perception, current=lambda: True)
    assert replay.current() == latest


async def test_legacy_placeholder_can_resolve_by_retained_ticket(
    replay: Replay, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(replay.channel._transport, "socket", None)
    await replay.channel._receive(event(48, 2200, [card("root")]))
    legacy = "[合并转发：未取得转发内容]"
    with write_transaction(replay.path, operation="test.legacy") as db:
        db.execute(
            """UPDATE inbox_messages SET content=?,
               components=json_set(
                   json_remove(components, '$[0].forward_preview'), '$[0].text', ?
               )""",
            (legacy, legacy),
        )
    original = replay.current()
    assert original.perception.components[0].text == legacy
    monkeypatch.setattr(replay.channel._transport, "socket", object())
    replay.release.set()
    assert await replay.channel.read_merged_forward(original, 0) is None
    current = replay.current()
    assert current.perception.components[0].forward_children
    assert same_image_source(current.perception, original.perception)
    assert replay.calls == ["root"]


@pytest.mark.parametrize(
    ("payload", "reason"),
    [
        ([], "节点"),
        ({"bad": "private"}, "不支持"),
        (OSError("private"), "请求失败"),
        ([{"message": [{"type": "bad", "data": {}}]}], "不支持"),
    ],
)
async def test_joined_failures_are_distinct(replay: Replay, payload: Any, reason: str) -> None:
    replay.responses["root"] = payload
    original = await replay.admit()
    read = replay.channel.read_merged_forward
    waiting = asyncio.create_task(read(original, 1))
    replay.release.set()
    failure = await waiting
    assert failure and reason in failure and "private" not in failure
    assert replay.calls == ["root"]
    if payload == []:
        assert await read(replay.current(), 1) == failure
        assert replay.calls == ["root", "root"]


@pytest.mark.parametrize("case", ["disconnect", "revoke", "clear", "recall", "edit"])
async def test_stale_child_response_is_rejected(
    replay: Replay, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    replay.release.set()
    await replay.admit()
    await asyncio.gather(*replay.channel._fetching.values())
    original = replay.current()
    replay.release.clear()
    replay.started.clear()
    waiting = asyncio.create_task(replay.channel.read_merged_forward(original, 1, (1,)))
    await asyncio.wait_for(replay.started.wait(), 3)
    if case == "disconnect":
        monkeypatch.setattr(replay.channel._transport, "socket", object())
    elif case == "revoke":
        monkeypatch.setattr(replay.channel, "_allows_route", lambda _: False)
    elif case == "clear":
        with write_transaction(replay.path, operation="test.clear") as db:
            replay.store.archive_chat_window(db, original.conversation, original.id + 1, 1)
    elif case == "recall":
        replay.store.mark_recalled(original.conversation, "48")
    else:
        with write_transaction(replay.path, operation="test.edit") as db:
            db.execute("UPDATE inbox_messages SET components=replace(components,'left','new')")
    before = replay.store.get_message_by_id(original.id)
    replay.release.set()
    assert await waiting
    assert replay.store.get_message_by_id(original.id) == before
    if case == "disconnect":
        assert await replay.channel.read_merged_forward(original, 1, (1,)) is None
        assert replay.calls == ["root", "left", "left"]
    else:
        assert await replay.channel.read_merged_forward(original, 1, (1,))
        assert replay.calls == ["root", "left"]
