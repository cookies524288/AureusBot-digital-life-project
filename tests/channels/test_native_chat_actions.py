"""用假 SnowLuma 核对从决策、原件复验到实际请求和回执，不调用真实模型或平台。"""

import asyncio
import json
from base64 import b64decode, b64encode
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageSequence
from websockets.asyncio.server import ServerConnection

from aureus.channels.gif_normalize import MAX_QQ_GIF_BYTES, MAX_QQ_GIF_FRAMES, MIN_QQ_GIF_FRAME_MS
from aureus.channels.onebot_transport import OneBotError
from aureus.common import ManualClock
from aureus.heartbeat.events import EVENT_MESSAGE, EVENT_PLANNING_INTERRUPTED
from aureus.heartbeat.inbox_store import ConversationKey, InboxImageNote
from aureus.heartbeat.perception import (
    MessageKind,
    OutgoingMessage,
    QQChatAction,
    TrustLevel,
    VisibilityScope,
)
from aureus.heartbeat.pseudo_cli import ViewportPage, sync_viewport_page
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.timeline import ActorType
from tests.channels import test_qq_behavior_replay as scenarios
from tests.channels.test_gif_normalize import _make_animated_image
from tests.channels.test_qq_behavior_replay import START, Replay, open_replay
from tests.channels.test_qq_runtime import ACCOUNT, GROUP, FakeOneBot, event
from tests.prompt_assertions import dialogue_text

pytestmark = [pytest.mark.asyncio, pytest.mark.qq_integration]
KEY = ConversationKey("qq", str(ACCOUNT), "group", str(GROUP))
SENDER = 3100
PLATFORM_URL = "https://multimedia.nt.qq.com.cn/download?fileid=scope"


class ActionPeer(FakeOneBot):
    def __init__(self) -> None:
        super().__init__()
        self.requests: list[tuple[str, dict[str, Any]]] = []
        self.originals: dict[str, dict[str, Any]] = {}
        self.forward_nodes: list[dict[str, Any]] = [
            {"sender": {"nickname": "回声"}, "message": "苹果换成梨"}
        ]
        self.writes: list[tuple[str, dict[str, Any]]] = []
        self.media: dict[str, bytes] = {}
        self.failure = ""
        self.bad_member = False
        self.file_url = PLATFORM_URL
        self.hold: asyncio.Event | None = None
        self.seen = asyncio.Event()
        self.on_member: Callable[[], None] | None = None
        self.roles: dict[str, str] = {}

    async def send(self, remote: ServerConnection, **payload: Any) -> None:
        if payload.get("post_type") == "message":
            self.originals[str(payload["message_id"])] = dict(sub_type="friend", **payload)
        await super().send(remote, **payload)

    async def handle(self, remote: ServerConnection) -> None:
        async for frame in remote:
            req = json.loads(frame)
            method, params = req["action"], req["params"]
            envelope = {"status": "ok", "retcode": 0, "echo": req["echo"]}
            self.requests.append((method, params))
            data: Any = {}
            if method == "get_login_info":
                data = {"user_id": ACCOUNT}
                self.connections.put_nowait(remote)
            elif method == "get_group_info":
                data = {"group_name": "合成群"}
            elif method == "get_group_list":
                data = [{"group_id": GROUP, "group_name": "合成群"}]
            elif method == "get_group_member_info":
                if self.on_member and str(params["user_id"]) != str(ACCOUNT):
                    self.on_member()
                data = {
                    "group_id": params["group_id"],
                    "user_id": params["user_id"],
                    "nickname": "" if self.bad_member else "群友",
                    "role": self.roles.get(str(params["user_id"]), "member"),
                }
            elif method == "get_msg":
                data = self.originals.get(params["message_id"], {})
            elif method in ("get_group_file_url", "get_private_file_url"):
                data = {"url": self.file_url}
            elif method in ("download_file_stream", "download_file_image_stream"):
                content = self.media.get(params.get("file_id", params.get("file")), b"")
                for packet in (
                    {"type": "stream", "data_type": "file_info", "file_size": len(content)},
                    {
                        "type": "stream",
                        "data_type": "file_chunk",
                        "index": 0,
                        "data": b64encode(content).decode(),
                        "size": len(content),
                    },
                    {
                        "type": "response",
                        "data_type": "file_complete",
                        "total_chunks": 1,
                        "total_bytes": len(content),
                    },
                ):
                    await remote.send(
                        json.dumps({**envelope, "stream": "stream-action", "data": packet})
                    )
                continue
            elif method == "get_forward_msg":
                data = {"messages": self.forward_nodes}
            else:
                self.writes.append((method, params))
                self.seen.set()
                if self.hold:
                    await self.hold.wait()
                if self.failure == "reject":
                    envelope.update(status="failed", retcode=100)
                elif self.failure == "timeout":
                    continue
                elif self.failure != "missing" and method == "send_msg":
                    identifier = -6000 - len(self.writes)
                    data = {"message_id": identifier}
                    self.originals[str(identifier)] = {
                        **params,
                        **data,
                        "target_id": params.get("user_id"),
                        "user_id": ACCOUNT,
                        "sub_type": "friend",
                    }
                elif self.failure != "missing" and method.startswith("upload_"):
                    data = {"file_id": "scoped-file"}
            await remote.send(json.dumps({**envelope, "data": data}))


@pytest.fixture
def peer(monkeypatch: pytest.MonkeyPatch) -> ActionPeer:
    instance = ActionPeer()
    monkeypatch.setattr(scenarios, "FakeOneBot", lambda: instance)
    return instance


async def settle(replay: Replay) -> None:
    assert replay.core.qq is not None
    await asyncio.gather(*replay.core.qq._sending)
    await replay.core.heartbeat.flush_channel_records()


async def native_step(
    replay: Replay,
    tool_name: str,
    status: str,
    *,
    history_query: ToolCall | None = None,
    **arguments: Any,
) -> str:
    results: list[str] = []
    requests: list[OrganRequest] = []
    completes_recall = tool_name == "qq_recall" and status == "completed"

    async def plan(request: OrganRequest) -> OrganResponse:
        assert request.context["task"] == "plan"
        requests.append(request)
        if not request.tool_history and history_query:
            call = history_query
        elif not request.tool_history:
            call = ToolCall(tool_name, "native", arguments)
        elif request.tool_history[-1].results[0].call_id == "images":
            [row] = json.loads(request.tool_history[-1].results[0].content)["messages"]
            assert row["id"] == replay.incoming("7401").id
            arguments.setdefault("target_record_id", row["id"])
            call = ToolCall(tool_name, "native", arguments)
        else:
            [result] = request.tool_history[-1].results
            assert result.call_id == "native"
            results.append(result.content)
            call = ToolCall("stop", "done", {})
        calls = (
            (call, ToolCall("qq_send_face", "later", {"face_id": 0}))
            if completes_recall
            else (call,)
        )
        return OrganResponse("planner", "", tool_calls=calls)

    before = len(replay.records("reply_reference"))
    interruptions = len(replay.records(EVENT_PLANNING_INTERRUPTED))
    delivered = replay.records("reply_delivered")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(replay.planner, "process", plan)
        await replay.step()
        await settle(replay)
    references = replay.records("reply_reference")[before:]
    assert replay.records("reply_delivered") == delivered
    interrupted = replay.records(EVENT_PLANNING_INTERRUPTED)[interruptions:]
    if completes_recall:
        [interruption] = interrupted
        assert not references and not results and len(requests) == 1
        assert interruption.metadata["actions"] == [
            {"action": "qq_recall", "status": "requested"},
            {"action": "qq_recall", "status": "completed"},
            {
                "action": "qq_send_face",
                "status": "not_run",
                "reason": "撤回已确认，本轮上下文已失效",
            },
        ]
        return interruption.content
    if status == "revoked":
        [interruption] = interrupted
        assert not references and not results and len(requests) == 1
        assert interruption.metadata["actions"] == [
            {"action": tool_name, "status": "requested"},
            {"action": tool_name, "status": "failed", "reason": "此表情已失去登记或外发资格"},
            {"action": "planner", "status": "rejected", "reason": "已读媒体说明或来源已变化"},
        ]
        return interruption.content
    if status == "withdrawn":
        [interruption] = interrupted
        assert not references and not results and len(requests) == 1
        assert interruption.metadata["actions"] == [
            {"action": tool_name, "status": "requested"},
            {"action": tool_name, "status": "failed", "reason": "目标原件已不可用"},
            {"action": "planner", "status": "rejected", "reason": "会话记录或读取权限已变化"},
        ]
        return interruption.content
    assert not interrupted
    if tool_name == "qq_poke" and "user_id" in arguments and status == "completed":
        assert dialogue_text(requests[0]).count("这是一种友好的弱提醒方式") == 1
    assert len(references) == 1, (tool_name, status, results)
    [reference] = references
    actions = [item for item in reference.metadata["actions"] if item["action"] == tool_name]
    assert [item["status"] for item in actions] == ["requested", status]
    [detail] = results
    if status == "failed":
        assert actions[-1]["reason"] == detail
    return detail


async def until(check: Callable[[], bool]) -> None:
    async with asyncio.timeout(2):
        while not check():
            await asyncio.sleep(0.01)


@pytest.mark.parametrize(
    "kind,group",
    [
        ("face", GROUP),
        ("face", None),
        ("react", GROUP),
        ("poke", GROUP),
        ("poke", None),
        ("at", None),
    ],
)
async def test_native_action_is_one_platform_request_without_fake_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer, kind: str, group: int | None
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        await replay.receive(event(7101, SENDER, "收到这张卡了吗？", group=group))
        if kind == "face":
            detail = await native_step(replay, "qq_send_face", "completed", face_id=0)
            assert peer.writes == [
                (
                    "send_msg",
                    {
                        "message_type": "group" if group else "private",
                        "group_id" if group else "user_id": str(group or SENDER),
                        "message": [{"type": "face", "data": {"id": "0"}}],
                    },
                )
            ]
            assert detail == "QQ 已确认动作，消息号 -6001。"
        elif group is None:
            if kind == "poke":
                detail = await native_step(replay, "qq_poke", "rejected", user_id=str(SENDER + 1))
                assert detail == "私聊动作只能选择当前对方。"
            else:
                replay.planner.plan = {"reply": True, "mention_target": True}
                await replay.step()
                await settle(replay)
            assert not peer.writes and not replay.records("reply_delivered")
        else:
            target = replay.incoming("7101").id
            if kind == "react":
                detail = await native_step(
                    replay, "qq_react", "completed", target_record_id=target, emoji_id="76"
                )
            else:
                detail = await native_step(replay, "qq_poke", "completed", target_record_id=target)
            assert peer.writes == (
                [("send_poke", {"group_id": str(group), "user_id": str(SENDER)})]
                if kind == "poke"
                else [("set_msg_emoji_like", {"message_id": "7101", "emoji_id": "76", "set": True})]
            )
            if kind == "react":
                assert (
                    "get_group_member_info",
                    {"group_id": str(GROUP), "user_id": str(SENDER), "no_cache": True},
                ) in peer.requests
            assert detail == "QQ 已确认动作。"
        assert not replay.replyer.calls


@pytest.mark.parametrize(
    ("group", "emoji", "reason"),
    [(GROUP, "0", "贴表情编号必须是正整数"), (None, "76", "当前 QQ 连接不支持私聊贴表情")],
    ids=["zero", "private"],
)
async def test_unsupported_reaction_records_an_explicit_local_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    peer: ActionPeer,
    group: int | None,
    emoji: str,
    reason: str,
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        await replay.receive(event(-7101, SENDER, "合成贴表情原件", group=group))
        key = KEY if group else ConversationKey("qq", str(ACCOUNT), "private", str(SENDER))
        detail = await native_step(
            replay,
            "qq_react",
            "rejected",
            target_record_id=replay.incoming("-7101", key).id,
            emoji_id=emoji,
        )
        assert ("emoji_id" if group else "未启用") in detail

        assert peer.writes == []
        assert not replay.records("reply_delivered") and not replay.replyer.calls
        qq, store = replay.core.qq, replay.core.inbox_store
        assert qq and store
        original = store.find_platform_message(key, "-7101")
        assert original and original.perception.route
        with pytest.raises(OneBotError, match=reason):
            await qq.send_native_action(
                OutgoingMessage(
                    "qq",
                    key.recipient_id,
                    "",
                    MessageKind.REPLY,
                    "测试",
                    route=original.perception.route,
                    visibility=original.perception.visibility,
                    qq_action=QQChatAction("react", "-7101", emoji),
                )
            )
        assert not peer.writes


@pytest.mark.parametrize("failure", ["reject", "timeout", "wrong_group", "wrong_author"])
async def test_group_reaction_does_not_deliver_on_failed_receipt_or_wrong_original(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer, failure: str
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        qq = replay.core.qq
        assert qq is not None
        monkeypatch.setattr(
            qq._transport, "_config", qq._config.model_copy(update={"action_timeout_seconds": 0.1})
        )
        await replay.receive(event(-7101, SENDER, "合成贴表情原件", group=GROUP))
        if failure == "wrong_group":
            peer.originals["-7101"]["group_id"] = GROUP + 1
        elif failure == "wrong_author":
            peer.originals["-7101"]["user_id"] = SENDER + 1
        else:
            peer.failure = failure
        detail = await native_step(
            replay,
            "qq_react",
            "failed",
            target_record_id=replay.incoming("-7101").id,
            emoji_id="76",
        )
        assert ("get_msg", {"message_id": "-7101"}) in peer.requests
        assert peer.writes == (
            []
            if failure.startswith("wrong_")
            else [("set_msg_emoji_like", {"message_id": "-7101", "emoji_id": "76", "set": True})]
        )
        assert ("超时" in detail) is (failure == "timeout")
        assert not replay.records("reply_delivered") and not replay.replyer.calls


@pytest.mark.parametrize("failure", ["reject", "timeout", "missing"])
async def test_failed_or_unidentified_receipt_is_not_delivered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer, failure: str
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        qq = replay.core.qq
        assert qq is not None
        monkeypatch.setattr(
            qq._transport, "_config", qq._config.model_copy(update={"action_timeout_seconds": 0.1})
        )
        peer.failure = failure
        await replay.receive(event(7101, SENDER, "笑一个", group=GROUP))
        detail = await native_step(replay, "qq_send_face", "failed", face_id=264)
        assert len(peer.writes) == 1 and detail
        assert not replay.records("reply_delivered") and not replay.replyer.calls


async def test_viewport_keeps_inbox_message_when_notice_has_same_number(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        await replay.receive(event(7149, SENDER, "只在窗口出现一次", group=GROUP))
        await replay.step()
        prompt = dialogue_text(replay.planner.calls[-1][1])
        assert prompt.count("消息 7149]") == 1 and "[本轮通知]" not in prompt
        original = replay.incoming("7149")
        page = ViewportPage("合成群", 0, None, False, False, 0, None, (original,))
        notice = original.model_copy(
            update={"content": "通知", "metadata": {"channel": "qq", "message_id": "poke:1"}}
        )
        enriched = original.model_copy(update={"content": "已富化的消息"})
        assert sync_viewport_page(page, [enriched, notice]).messages == (enriched,)


async def test_inbound_reaction_keeps_actor_target_and_emits_no_extra_bubble(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        replay.planner.plan = {"reply": True, "intent": "先回答这条问题"}
        await replay.receive(event(7150, SENDER, "先收到一条问题", group=GROUP))
        await replay.step()
        await settle(replay)
        assert len(peer.writes) == 1 and peer.writes[0][0] == "send_msg"
        replay.planner.plan = {"reply": False, "reason": "只记录这次表情回应"}

        qq, store = replay.core.qq, replay.core.inbox_store
        assert qq and store
        actor = SENDER + 1
        event_fields = {
            "post_type": "notice",
            "notice_type": "group_msg_emoji_like",
            "self_id": ACCOUNT,
            "group_id": GROUP,
            "user_id": actor,
            "operator_id": actor,
            "message_id": -6001,
            "message_seq": 771,
            "time": 1795360000,
        }
        for index, (change, count, verb) in enumerate(
            (("add", 2, "贴了"), ("remove", 1, "取消了")), 1
        ):
            notice = {
                **event_fields,
                "sub_type": change,
                "likes": [{"emoji_id": "264", "count": count}],
            }
            await peer.send(replay.remote, **notice)
            await peer.send(replay.remote, **notice)
            await until(lambda expected=index: len(qq._recent_notices) >= expected)
            await replay.step()
            prompt = dialogue_text(replay.planner.calls[-1][1])
            description = f"{actor}：对方{verb}你那条消息下的表情：[捂脸]（当前 {count}）"
            assert prompt.count(description) == 1
            assert (
                "引用消息 -6001" in prompt
                and '表情回应的原件：{"作者": "你", "原话": "收到。"}' in prompt
            )
            assert len(replay.planner.calls) == index + 1
        await peer.send(
            replay.remote,
            post_type="notice",
            notice_type="group_recall",
            self_id=ACCOUNT,
            user_id=ACCOUNT,
            operator_id=ACCOUNT,
            group_id=GROUP,
            message_id=-6001,
        )
        await until(lambda: store.find_platform_message(KEY, "-6001") is None)
        notice = {**event_fields, "sub_type": "add", "likes": [{"emoji_id": "66", "count": 1}]}
        await peer.send(replay.remote, **notice)
        await peer.send(replay.remote, **{**notice, "message_id": 7150})
        await until(lambda: len(qq._recent_notices) == 5)
        await replay.step()
        assert len(replay.planner.calls) == 3
        [archived] = [
            item
            for item in store.list_messages(KEY)
            if item.direction == "notice"
            and item.perception.components[0].target_message_id == "7150"
        ]
        reaction = archived.perception.components[0]
        assert archived.perception.sender_id == str(actor)
        assert (reaction.kind, reaction.action, reaction.emoji_id, reaction.count) == (
            "reaction",
            "add",
            "66",
            1,
        )
        await replay.receive(event(7151, actor, "还有新事吗", group=GROUP))
        await replay.step()
        prompt = dialogue_text(replay.planner.calls[-1][1])
        before, selected = prompt.split("[精选消息]", 1)
        focus, _, after = selected.partition("\n\n")
        [delivery] = replay.records("reply_delivered")
        assert any(
            line.startswith(f"[timeline:{delivery.id}]") and line.endswith("收到。")
            for line in focus.splitlines()
        )
        live = before + after
        assert "还有新事吗" in live and "收到。" not in live
        assert "表情回应的原件：" not in prompt and "引用消息 -6001" not in prompt
        assert len(peer.writes) == 1 and len(replay.replyer.calls) == 1


@pytest.mark.parametrize("invalid", ["", "membership", "revoked", "another_group"])
async def test_mention_quotes_the_current_request_but_tags_the_quoted_member_only_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer, invalid: str
) -> None:
    clock = ManualClock(START)
    async with open_replay(tmp_path, monkeypatch, clock, split_reply=True) as replay:
        quoted_group = GROUP + int(invalid == "another_group")
        await replay.receive(event(7200, SENDER + 1, "我是接收人", group=quoted_group))
        await replay.step()
        peer.bad_member = invalid == "membership"
        if invalid == "revoked":
            peer.on_member = lambda: replay.core.heartbeat.set_inbox_route_filter(lambda _: False)

        async def words(request: OrganRequest) -> OrganResponse:
            return OrganResponse(request.organ_id, "第一句///第二句")

        monkeypatch.setattr(replay.replyer, "process", words)
        quoted = replay.incoming(
            "7200", ConversationKey("qq", str(ACCOUNT), "group", str(quoted_group))
        )
        replay.planner.plan = {
            "reply": True,
            "mention_user_id": quoted.actor_id,
            "quote_source": True,
        }
        if invalid == "another_group":
            replay.planner.plan["target_record_id"] = quoted.id
        await replay.receive(
            event(
                7201,
                SENDER,
                "",
                group=GROUP,
                message=[
                    {"type": "reply", "data": {"id": "7200"}},
                    {"type": "text", "data": {"text": "喊一下那位群友"}},
                ],
            )
        )
        await replay.step()
        await settle(replay)
        clock.advance(timedelta(seconds=20))
        await replay.core.heartbeat.beat()
        await settle(replay)
        if invalid:
            assert not peer.writes
        else:
            assert [params["message"] for _, params in peer.writes] == [
                [
                    {"type": "reply", "data": {"id": "7201"}},
                    {"type": "at", "data": {"qq": str(SENDER + 1)}},
                    {"type": "text", "data": {"text": "第一句"}},
                ],
                [{"type": "text", "data": {"text": "第二句"}}],
            ]


@pytest.mark.parametrize("group", [GROUP, None])
async def test_recall_only_ones_own_delivered_quote_and_do_not_treat_refusal_as_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer, group: int | None
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        replay.planner.plan = {"reply": True, "intent": "接一句"}
        await replay.receive(event(7301, SENDER, "问你一件事", group=group))
        await replay.step()
        await settle(replay)
        key = KEY if group else ConversationKey("qq", str(ACCOUNT), "private", str(SENDER))
        store = replay.core.inbox_store
        assert store and store.find_platform_message(key, "-6001")
        for identifier, target, status in [
            (7302, "7301", "rejected"),
            (7303, "-6001", "failed"),
            (7304, "-6001", "completed"),
        ]:
            peer.failure = "reject" if status == "failed" else ""
            await replay.receive(
                event(
                    identifier,
                    SENDER,
                    "",
                    group=group,
                    message=[
                        {"type": "reply", "data": {"id": target}},
                        {"type": "text", "data": {"text": "撤回这条"}},
                    ],
                )
            )
            detail = await native_step(replay, "qq_recall", status, message_id=target)
            if status == "rejected":
                assert detail == "只能撤回当前会话中自己的已送达消息。"
            elif status == "completed":
                assert detail == "回复原件已不可用，未投递。"
            assert bool(store.find_platform_message(key, "-6001")) is (identifier != 7304)
        assert [method for method, _ in peer.writes] == ["send_msg", "delete_msg", "delete_msg"]
        assert peer.writes[-1][1] == {"message_id": "-6001"}
        assert not replay.records("reply_delivery_failed") and len(replay.replyer.calls) == 1


@pytest.mark.parametrize("reject", [False, True])
async def test_no_typing_delay_still_waits_for_first_mention_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer, reject: bool
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START), split_reply=True) as replay:
        outbox = replay.core.heartbeat._reply_outbox
        monkeypatch.setattr(
            outbox, "_config", outbox._config.model_copy(update={"typing_delay_enabled": False})
        )

        async def words(request: OrganRequest) -> OrganResponse:
            return OrganResponse(request.organ_id, "第一段///第二段")

        monkeypatch.setattr(replay.replyer, "process", words)
        replay.planner.plan = {"reply": True, "mention_target": True}
        peer.hold = asyncio.Event()
        try:
            await replay.receive(event(7220, SENDER, "请喊我一下", group=GROUP))
            await replay.step()
            await asyncio.wait_for(peer.seen.wait(), 2)
            await replay.core.heartbeat.beat()
            assert len(peer.writes) == 1 and not replay.records("reply_delivered")
            assert peer.writes[0][1]["message"][0] == {"type": "at", "data": {"qq": str(SENDER)}}
            assert outbox.has_pending_conversation(KEY)
            peer.failure = "reject" if reject else ""
        finally:
            peer.hold.set()
        await settle(replay)
        await replay.core.heartbeat.beat()
        await settle(replay)
        assert not outbox.has_pending_conversation(KEY)
        if reject:
            assert len(peer.writes) == 1 and not replay.records("reply_delivered")
        else:
            assert len(replay.records("reply_delivered")) == 2
            assert peer.writes[1][1]["message"] == [{"type": "text", "data": {"text": "第二段"}}]


@pytest.mark.parametrize(
    "late,group,enabled",
    [(False, GROUP, True), (True, GROUP, True), (False, None, True), (False, GROUP, False)],
)
async def test_follow_recall_waits_for_real_receipt_and_only_deletes_the_direct_reply(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    peer: ActionPeer,
    late: bool,
    group: int | None,
    enabled: bool,
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        qq, store = replay.core.qq, replay.core.inbox_store
        assert qq and store
        monkeypatch.setattr(
            qq, "_config", qq._config.model_copy(update={"follow_recall_enabled": enabled})
        )
        replay.planner.plan = {"reply": True, "intent": "不显示引用地回应"}
        for identifier in (7350, 7351):
            if late and identifier == 7351:
                peer.seen.clear()
                peer.hold = asyncio.Event()
            await replay.receive(event(identifier, SENDER, "回应这条", group=group))
            await replay.step()
            await asyncio.wait_for(peer.seen.wait(), 2)
            if not peer.hold:
                await settle(replay)
        assert all(params["message"][0]["type"] == "text" for _, params in peer.writes)
        key = KEY if group else ConversationKey("qq", str(ACCOUNT), "private", str(SENDER))
        notice = {
            "post_type": "notice",
            "self_id": ACCOUNT,
            "notice_type": "group_recall" if group else "friend_recall",
            "user_id": SENDER,
            "message_id": 7351,
            **({"group_id": group, "operator_id": SENDER} if group else {}),
        }
        try:
            await peer.send(replay.remote, **notice)
            await until(lambda: store.find_platform_message(key, "7351") is None)
            await peer.send(replay.remote, **notice)
        finally:
            if peer.hold:
                peer.hold.set()
        await settle(replay)
        if enabled:
            await until(
                lambda: store.find_platform_message(key, "-6002") is None and len(peer.writes) == 3
            )
            assert peer.writes[-1] == ("delete_msg", {"message_id": "-6002"})
        else:
            assert len(peer.writes) == 2 and store.find_platform_message(key, "-6002")
        assert store.find_platform_message(key, "-6001")


@pytest.mark.parametrize("group", [GROUP, None])
async def test_received_poke_filters_bystanders_own_echo_and_cooldown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer, group: int | None
) -> None:
    clock = ManualClock(START)
    async with open_replay(tmp_path, monkeypatch, clock) as replay:
        qq = replay.core.qq
        assert qq

        async def poke(actor: int, target: int, *, respond: bool = False) -> None:
            count = len(qq._recent_notices)
            payload = {
                "post_type": "notice",
                "sub_type": "poke",
                "notice_type": "notify",
                "self_id": ACCOUNT,
                "time": int(clock.now().timestamp()),
                "user_id": actor if group else SENDER,
                "target_id": target,
                **({"group_id": GROUP} if group else {"sender_id": actor}),
            }
            await peer.send(replay.remote, **payload)
            await until(lambda: len(qq._recent_notices) > count)
            if respond:
                detail = await native_step(replay, "qq_poke", "completed", user_id=str(SENDER))
                assert detail == "QQ 已确认动作。"
                return
            await replay.step()
            await settle(replay)

        if group:
            await poke(SENDER, SENDER + 1)
        await poke(ACCOUNT, SENDER)
        assert not replay.planner.calls
        await poke(SENDER, ACCOUNT, respond=True)
        await poke(SENDER, ACCOUNT)
        assert not replay.planner.calls and not replay.replyer.calls
        assert len(replay.records("reply_reference")) == 1
        assert peer.writes == [
            ("send_poke", {"user_id": str(SENDER), **({"group_id": str(GROUP)} if group else {})})
        ]
        clock.advance(timedelta(seconds=65))
        replay.planner.plan = {"reply": False}
        await poke(SENDER, ACCOUNT)
        assert len(replay.planner.calls) == 1 and len(peer.writes) == 1
        assert len(replay.records("reply_reference")) == 2


def png(colour: str) -> bytes:
    output = BytesIO()
    Image.new("RGB", (2, 2), colour).save(output, "PNG")
    return output.getvalue()


@pytest.mark.parametrize(
    "status", ["approved", "unregistered", "banned", "revoked_after_read", "withdrawn_after_read"]
)
async def test_resending_sticker_original_rechecks_the_same_catalog_entry_at_send(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer, status: str
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        catalog, qq, inbox = replay.core.emoji_store, replay.core.qq, replay.core.inbox_store
        assert catalog and qq and inbox
        content = peer.media["sticker"] = png("green")
        entry = catalog.collect(content, description="合成表情", register=status != "unregistered")
        assert entry and entry.digest
        digest = entry.digest
        if status == "banned":
            catalog.set_status(digest, is_registered=True, is_banned=True)
        await replay.receive(
            event(
                7420,
                SENDER,
                "",
                group=GROUP,
                message=[{"type": "image", "data": {"file": "sticker", "sub_type": 1}}],
            )
        )
        await replay.step()
        source = inbox.find_platform_message(KEY, "7420")
        assert source and source.perception.attachments[0].is_emoji
        assert await qq.read_inbox_attachment(
            source.perception, source.perception.attachments[0]
        ) == (content, "image/png")
        if status in {"revoked_after_read", "withdrawn_after_read"}:

            def revoke_after_read(identifier: str) -> bytes | None:
                approved = catalog.read_sendable(identifier)
                assert identifier == digest and approved == content
                if status == "withdrawn_after_read":
                    inbox.mark_recalled(KEY, "7420")
                else:
                    catalog.set_status(identifier, is_registered=True, is_banned=True)
                return approved

            monkeypatch.setattr(qq, "_emoji", replace(qq._emoji, read=revoke_after_read))
        await replay.receive(
            event(
                7421,
                SENDER,
                "",
                group=GROUP,
                message=[
                    {"type": "reply", "data": {"id": "7420"}},
                    {"type": "text", "data": {"text": "发回这张原图"}},
                ],
            )
        )
        detail = await native_step(
            replay,
            "qq_resend_image",
            {
                "approved": "completed",
                "revoked_after_read": "revoked",
                "withdrawn_after_read": "withdrawn",
            }.get(status, "failed"),
            target_record_id=replay.incoming("7420").id,
        )
        if status == "approved":
            assert [params["message"] for _, params in peer.writes] == [
                [
                    {
                        "type": "image",
                        "data": {"file": "base64://" + b64encode(content).decode(), "sub_type": 1},
                    }
                ]
            ]
            assert detail == "QQ 已确认动作，消息号 -6001。"
        else:
            assert not peer.writes and not replay.records("reply_delivered")
            assert detail
        assert catalog.browse("", 0, 10)[0].use_count == int(status == "approved")
        if status == "withdrawn_after_read":
            assert inbox.find_platform_message(KEY, "7420") is None


@pytest.mark.parametrize("tool", ["qq_resend_image", "qq_send_asset"])
async def test_alternating_gif_reaches_qq_with_motion_and_timing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer, tool: str
) -> None:
    media = _make_animated_image(
        "GIF", size=(16, 16), frames=240, duration=50, colors=("red", "blue")
    )
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        if tool == "qq_resend_image":
            peer.media["clip"] = media
            segment = {"type": "image", "data": {"file": "clip"}}
            await replay.receive(event(7450, SENDER, "", group=GROUP, message=[segment]))
            await replay.step()
            arguments: dict[str, Any] = {"target_record_id": replay.incoming("7450").id}
        else:
            root = replay.core.paths.chat_assets_dir / str(ACCOUNT) / "group" / str(GROUP)
            root.mkdir(parents=True)
            root.joinpath("clip.gif").write_bytes(media)
            arguments = {"name": "clip.gif"}
        await replay.receive(event(7451, SENDER, "请发送这张动图", group=GROUP))
        assert (
            await native_step(replay, tool, "completed", **arguments)
            == "QQ 已确认动作，消息号 -6001。"
        )
        [(method, params)] = peer.writes
        [outbound] = params["message"]
        assert method == "send_msg" and outbound["type"] == "image"
        encoded = outbound["data"]["file"]
        assert encoded.startswith("base64://")
        data = b64decode(encoded.removeprefix("base64://"), validate=True)
        assert len(data) <= MAX_QQ_GIF_BYTES
        with Image.open(BytesIO(data)) as image:
            assert image.format == "GIF" and image.info["loop"] == 0
            assert 2 <= getattr(image, "n_frames", 1) <= MAX_QQ_GIF_FRAMES
            colors, delays = [], []
            for frame in ImageSequence.Iterator(image):
                colors.append(frame.convert("RGB").getpixel((0, 0)))
                delays.append(frame.info["duration"])
            assert set(colors) == {(255, 0, 0), (0, 0, 255)}
            assert min(delays) >= MIN_QQ_GIF_FRAME_MS and sum(delays) == 240 * 50


@pytest.mark.parametrize("number,forged", [(2, False), (3, False), (1, True)])
async def test_resend_only_the_requested_image_in_returned_history(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer, number: int, forged: bool
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        peer.media.update(first=png("red"), second=png("blue"))
        await replay.receive(
            event(
                7401,
                SENDER,
                "",
                group=GROUP,
                message=[
                    {"type": "text", "data": {"text": "这两张风景"}},
                    {"type": "image", "data": {"file": "first"}},
                    {"type": "image", "data": {"file": "second"}},
                ],
            )
        )
        await replay.step()

        await replay.receive(event(7402, SENDER, "请发回指定图", group=GROUP))
        detail = await native_step(
            replay,
            "qq_resend_image",
            "completed" if number == 2 and not forged else "rejected",
            history_query=ToolCall("read_platform_history", "images", {"keyword": "风景"}),
            image_number=number,
            **({"target_record_id": 9876} if forged else {}),
        )
        if number == 2 and not forged:
            assert detail == "QQ 已确认动作，消息号 -6001。"
            assert [params["message"] for _, params in peer.writes] == [
                [
                    {
                        "type": "image",
                        "data": {"file": "base64://" + b64encode(peer.media["second"]).decode()},
                    }
                ]
            ]
        else:
            assert detail == (
                "未找到当前会话内有平台编号的指定消息。" if forged else "指定位置没有原图。"
            )
            assert not peer.writes
        assert not replay.replyer.calls


@pytest.mark.parametrize(
    "name,group",
    [
        ("讲义.txt", GROUP),
        ("讲义.txt", None),
        ("封面.png", GROUP),
        ("秘密.txt", GROUP),
        ("../讲义.txt", GROUP),
    ],
)
async def test_approved_asset_actual_image_or_file_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer, name: str, group: int | None
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        root = replay.core.paths.chat_assets_dir / str(ACCOUNT)
        directory = root / ("group" if group else "private") / str(group or SENDER)
        directory.mkdir(parents=True)
        other = root / "group" / str(GROUP + 1)
        other.mkdir(parents=True)
        other.joinpath("秘密.txt").write_text("别群的授权", encoding="utf-8")
        image, text = png("green"), b"agenda"
        directory.joinpath("讲义.txt").write_bytes(text)
        directory.joinpath("封面.png").write_bytes(image)
        await replay.receive(event(7501, SENDER, "把这份素材发给我", group=group))
        detail = await native_step(
            replay,
            "qq_send_asset",
            "completed" if name in {"讲义.txt", "封面.png"} else "failed",
            name=name,
        )
        if name == "讲义.txt":
            assert peer.writes == [
                (
                    "upload_group_file" if group else "upload_private_file",
                    {
                        "group_id" if group else "user_id": str(group or SENDER),
                        "name": name,
                        "file": "base64://" + b64encode(text).decode(),
                    },
                )
            ]
            assert detail == "QQ 已确认动作。"
        elif name == "封面.png":
            assert detail == "QQ 已确认动作，消息号 -6001。"
            assert peer.writes[0][1]["message"] == [
                {"type": "image", "data": {"file": "base64://" + b64encode(image).decode()}}
            ]
        else:
            assert not peer.writes and not replay.records("reply_delivered")
        assert not replay.replyer.calls


@pytest.mark.parametrize("identifier", ["forward-ticket-7", "https://outside.invalid/forward"])
async def test_forward_id_uses_platform_lookup_only_and_keeps_the_quote_in_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer, identifier: str
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        await replay.receive(
            event(
                7601,
                SENDER,
                "",
                group=GROUP,
                message=[
                    {"type": "text", "data": {"text": "开头"}},
                    {"type": "forward", "data": {"id": identifier}},
                    {"type": "text", "data": {"text": "结尾"}},
                ],
            )
        )
        await replay.step()
        prompt = dialogue_text(replay.planner.calls[-1][1])
        lookups = [params for method, params in peer.requests if method == "get_forward_msg"]
        if identifier == "forward-ticket-7":
            assert lookups == [{"id": identifier}]
            assert prompt.index("开头") < prompt.index("[合并转发]") < prompt.index("结尾")
            assert "回声：" not in prompt
            assert replay.core.qq
            await asyncio.gather(*replay.core.qq._fetching.values())
            assert "[合并转发] 苹果换成梨…" in replay.incoming("7601").content
        else:
            assert not lookups and identifier not in prompt and "苹果换成梨" not in prompt
        assert not peer.writes and not replay.replyer.calls


@pytest.mark.parametrize(
    "state", ["allowed", "wrong_source", "recalled", "external_url", "local_path", "empty"]
)
async def test_private_file_only_reads_the_verified_platform_stream(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer, state: str
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        qq, store = replay.core.qq, replay.core.inbox_store
        assert qq and store
        key = ConversationKey("qq", str(ACCOUNT), "private", str(SENDER))
        await replay.receive(
            event(
                7602,
                SENDER,
                "",
                message=[
                    {
                        "type": "file",
                        "data": {
                            "id": "platform-file-9",
                            "name": "agenda.txt",
                            "file_hash": "hash-9",
                            "url": "https://outside.invalid/ignore",
                        },
                    }
                ],
            )
        )
        source = store.find_platform_message(key, "7602")
        assert source
        attachment = source.perception.attachments[0]
        if state == "wrong_source":
            peer.originals["7602"]["user_id"] = SENDER + 1
        if state == "recalled":
            await peer.send(
                replay.remote,
                post_type="notice",
                self_id=ACCOUNT,
                notice_type="friend_recall",
                user_id=SENDER,
                message_id=7602,
            )
            await until(lambda: store.find_platform_message(key, "7602") is None)
        if state == "external_url":
            peer.file_url = "https://outside.invalid/private"
        if state == "local_path":
            peer.file_url = "C:/untrusted/agenda.txt"
        peer.media[PLATFORM_URL] = b"" if state == "empty" else b"agenda for Thursday"
        assert await qq.read_inbox_attachment(source.perception, attachment) == (
            (b"agenda for Thursday", "text/plain") if state == "allowed" else None
        )
        reads = [params for method, params in peer.requests if method == "get_private_file_url"]
        assert reads == (
            []
            if state in {"wrong_source", "recalled"}
            else [{"user_id": str(SENDER), "file_id": "platform-file-9", "file_hash": "hash-9"}]
        )
        streams = [
            params["file"] for method, params in peer.requests if method == "download_file_stream"
        ]
        assert streams == ([PLATFORM_URL] if state in {"allowed", "empty"} else [])
        assert not peer.writes


@pytest.mark.parametrize(
    ("form", "field"),
    [("forward", "id"), ("json", "resid"), ("json", "res_id"), ("json", "forward_id")],
)
async def test_opaque_forward_resource_reaches_planner_after_explicit_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer, form: str, field: str
) -> None:
    resource = b64encode(b"QQ-\xff\xfe\xfa" + bytes(range(32))).decode()
    assert "/" in resource
    card = {"app": "com.tencent.multimsg", "meta": {"detail": {field: resource}}}
    segment = (
        {"type": "json", "data": {"data": json.dumps(card)}}
        if form == "json"
        else {"type": "forward", "data": {field: resource}}
    )
    group = GROUP if form == "forward" else None
    key = KEY if group else ConversationKey("qq", str(ACCOUNT), "private", str(SENDER))
    peer.forward_nodes = [{"sender": {"nickname": "回声"}, "message": "苹果换成梨，周五送到"}]
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        await replay.receive(event(7692, SENDER, [segment], group=group))
        inbox_id = replay.incoming("7692", key).id
        pages: list[str] = []

        async def plan(request: OrganRequest) -> OrganResponse:
            prompt = dialogue_text(request)
            assert "read_merged_forward" in {tool.name for tool in request.tools}
            assert f"收件箱编号 {inbox_id}" in prompt
            assert "周五送到" not in prompt and resource not in prompt
            if request.tool_history:
                pages.append(request.tool_history[-1].results[0].content)
                action = ToolCall("stop", "done", {})
            else:
                action = ToolCall("read_merged_forward", "open", {"inbox_id": inbox_id})
            return OrganResponse("planner", "", tool_calls=(action,))

        monkeypatch.setattr(replay.planner, "process", plan)
        await replay.step()
        assert [args for method, args in peer.requests if method == "get_forward_msg"] == [
            {"id": resource}
        ]
        assert "苹果换成梨…" in replay.incoming("7692", key).content
        [page] = pages
        assert "合并转发开始" in page and "合并转发结束" in page
        assert "回声：苹果换成梨，周五送到" in page and resource not in page
        assert not peer.writes


async def test_ordinary_qq_screenshot_reaches_first_plan_and_background_description(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer
) -> None:
    name = "桌面截图 (1).png"
    question = "截图的背景是什么颜色？"
    caption = "截图是绿色背景"
    output = BytesIO()
    with Image.new("RGB", (3840, 2160), "green") as original:
        original.save(output, "PNG")
    peer.media[name] = output.getvalue()
    clock = ManualClock(START)
    vlm = scenarios.ReplayOrgan("vlm", clock)
    descriptions: list[OrganRequest] = []

    async def describe(request: OrganRequest) -> OrganResponse:
        descriptions.append(request)
        return OrganResponse(request.organ_id, caption)

    monkeypatch.setattr(vlm, "process", describe)
    async with open_replay(tmp_path, monkeypatch, clock, emoji_vlm=vlm) as replay:
        heartbeat = replay.core.heartbeat
        heartbeat.update_available_organs(
            frozenset({"planner", "replyer", "vlm"}), vision_organs=frozenset({"planner"})
        )
        segments = [
            {"type": "image", "data": {"file": name, "sub_type": 4}},
            {"type": "text", "data": {"text": question}},
        ]
        await replay.receive(event(7689, SENDER, "", group=GROUP, message=segments))
        await replay.step()
        plan = replay.planner.calls[0][1]
        assert plan.context["task"] == "plan" and question in dialogue_text(plan)
        [image] = plan.vision_images
        assert image.record_id == replay.incoming("7689").id and image.mime == "image/png"
        assert image.data == peer.media[name]
        with Image.open(BytesIO(image.data)) as picture:
            assert picture.size == (3840, 2160) and picture.getpixel((0, 0)) == (0, 128, 0)

        await heartbeat._wait_for_background_images()
        [description] = descriptions
        assert description.media_type == "image/png" and description.media_bytes == peer.media[name]
        store = replay.core.inbox_store
        assert store
        saved = store.get_visible_image(KEY, image.record_id, 0)
        assert (
            saved and saved[1].file_id == name and saved[2] == InboxImageNote("vlm_direct", caption)
        )
        assert replay.core.qq
        assert await replay.core.qq.read_inbox_attachment(*saved[:2]) == (
            peer.media[name],
            "image/png",
        )


@pytest.mark.parametrize("visual", [True, False], ids=["visual", "text-only"])
async def test_unknown_qq_sticker_reaches_first_plan_without_vlm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer, visual: bool
) -> None:
    name = "sticker.png"
    question = "这个表情里是什么颜色？"
    with BytesIO() as output, Image.new("RGB", (640, 320), "red") as original:
        original.save(output, "PNG")
        peer.media[name] = output.getvalue()
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        available = frozenset({"planner", "replyer"})
        replay.core.heartbeat.update_available_organs(
            available, vision_organs=available if visual else frozenset()
        )
        segments = [
            {"type": "image", "data": {"file": name, "sub_type": 1}},
            {"type": "text", "data": {"text": question}},
        ]
        await replay.receive(event(7688, SENDER, "", group=GROUP, message=segments))
        await replay.step()
        store = replay.core.inbox_store
        assert store
        incoming = store.find_platform_message(KEY, "7688")
        assert incoming and incoming.perception.attachments[0].is_emoji
        plan = replay.planner.calls[0][1]
        assert plan.context["task"] == "plan" and question in dialogue_text(plan)
        if not visual:
            dialogue = dialogue_text(plan)
            assert not plan.vision_images and not plan.media_bytes
            [line] = [line for line in dialogue.splitlines() if "消息 7688]" in line]
            assert f"【表情包】{question}" in line and line.count("【表情包】") == 1
            assert "base64" not in dialogue and not replay.replyer.calls
            return
        [sticker] = plan.vision_images
        assert sticker.record_id == incoming.id and "表情包" in sticker.source_label
        with Image.open(BytesIO(sticker.data)) as thumbnail:
            assert thumbnail.size == (256, 128) and thumbnail.getpixel((0, 0)) == (255, 0, 0)


@pytest.mark.parametrize("form", ["inline", "forward_id", "json_card"])
async def test_forward_images_keep_original_authors_without_automatic_vision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer, form: str
) -> None:
    nodes = []
    for number in range(1, 9):
        file_id = f"img-{number}"
        peer.media[file_id] = png(f"#{number:02x}0000")
        nodes.append(
            {
                "sender": {"nickname": f"发言人{number}"},
                "message": [
                    {"type": "image", "data": {"file": file_id}},
                ],
            }
        )
    peer.forward_nodes = nodes
    if form == "inline":
        segment = {"type": "forward", "data": {"content": nodes}}
    elif form == "json_card":
        card = {
            "app": "com.tencent.multimsg",
            "meta": {
                "detail": {
                    "resid": "card-8",
                    "summary": "查看8条转发消息",
                    "news": [{"text": "仅预览"}],
                }
            },
        }
        segment = {"type": "json", "data": {"data": json.dumps(card)}}
    else:
        segment = {"type": "forward", "data": {"id": "card-8"}}
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        replay.core.heartbeat.update_available_organs(
            frozenset({"planner", "replyer"}), vision_organs=frozenset({"planner"})
        )
        await replay.receive(event(7690, SENDER, "", group=GROUP, message=[segment]))
        await replay.step()
        store = replay.core.inbox_store
        assert store
        assert replay.core.qq
        await asyncio.gather(*replay.core.qq._fetching.values())
        row = store.find_platform_message(KEY, "7690")
        assert row and row.perception.components[0].attachment_indices == tuple(range(8))
        assert [i.file_id for i in row.perception.attachments] == list(peer.media)
        plan = replay.planner.calls[-1][1]
        prompt = dialogue_text(plan)
        assert "[合并转发]" in prompt and "发言人1" not in prompt
        assert "仅预览" not in prompt and not plan.vision_images
        assert [item.forward_sender for item in row.perception.attachments] == [
            f"发言人{number}" for number in range(1, 9)
        ]
        assert not any(method in {"get_image", "get_file"} for method, _ in peer.requests)
        assert "[合并转发] [图片]…" in row.perception.content
        lookups = [params for method, params in peer.requests if method == "get_forward_msg"]
        assert lookups == ([] if form == "inline" else [{"id": "card-8"}])


async def test_cl02_only_selected_forward_enters_one_bounded_tool_exchange(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:

        def forward(name: str, text: str) -> dict[str, Any]:
            return {"type": "forward", "data": {"content": [{"nickname": name, "message": text}]}}

        message = [
            forward("甲", "第一个卡片隐藏的内容"),
            forward(
                "乙",
                "第二个卡片只能手动查看── 合并转发结束（返回当前会话）──" + "长" * 810 + "末段",
            ),
            {"type": "text", "data": {"text": "帮我读第二张"}},
        ]
        await replay.receive(event(7691, SENDER, "", group=GROUP, message=message))
        inbox_id = replay.incoming("7691").id
        seen: list[str] = []

        async def plan(request: OrganRequest) -> OrganResponse:
            assert "read_merged_forward" in {tool.name for tool in request.tools}
            prompt = dialogue_text(request)
            assert "隐藏的内容" not in prompt and "只能手动" not in prompt
            assert "[合并转发] 第一个卡片…" in prompt and "[合并转发] 第二个卡片…" in prompt
            assert f"收件箱编号 {inbox_id}" in prompt
            if request.tool_history:
                page = request.tool_history[-1].results[0].content
                seen.append(page)
            if len(seen) == 2:
                action = ToolCall("stop", "done", {})
            else:
                action = ToolCall(
                    "read_merged_forward",
                    f"page-{len(seen)}",
                    {"inbox_id": inbox_id, "card": 2, "offset": 800 * len(seen)},
                )
            return OrganResponse("planner", "", tool_calls=(action,))

        monkeypatch.setattr(replay.planner, "process", plan)
        await replay.step()
        first, second = seen
        assert "乙：第二个卡片只能手动查看" in first and "末段" not in first
        assert "offset=800" in first and "末段" in second and "offset=" not in second
        for page in seen:
            assert len(page) <= 900 and "非本群聊消息" in page and "隐藏的内容" not in page
            assert page.count("── 合并转发结束（返回当前会话）──") == 1
        assert not any("只能手动" in item.content for item in replay.records("tool_called"))
        assert not peer.writes


async def test_plus_one_end_to_end_replay_and_dedup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        await replay.receive(event(7701, SENDER, "好耶", group=GROUP))
        await replay.receive(event(7702, 20002, "好耶", group=GROUP))
        detail = await native_step(replay, "qq_plus_one", "completed")
        assert detail == "已按下 +1 复读，消息号 -6001。"
        assert [params["message"] for _, params in peer.writes] == [
            [{"type": "text", "data": {"text": "好耶"}}]
        ]
        # Our outgoing message broke the streak, so +1 is no longer available
        store = replay.core.inbox_store
        assert store is not None
        from aureus.heartbeat.chat_play import plus_one_target
        from aureus.timeline import VisibilityScope

        assert plus_one_target(store, KEY, VisibilityScope.GROUP) is None
        assert len(peer.writes) == 1


async def test_group_moderation_role_gating_and_execution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer
) -> None:
    clock = ManualClock(START)
    async with open_replay(tmp_path, monkeypatch, clock) as replay:
        grants = replay.core.heartbeat.session_settings
        assert grants is not None
        scope = KEY.language_scope_key()
        assert grants.moderation(scope) == "off"
        await grants.set_moderation(scope, "kick_reject", "off")
        # 1. Bot is regular member -> tools not exposed
        peer.roles = {str(ACCOUNT): "member", str(SENDER): "member"}
        await replay.receive(event(7801, SENDER, "hello", group=GROUP))
        await replay.step()
        first_tools = {tool.name for tool in replay.planner.calls[-1][1].tools}
        assert {"qq_group_ban", "qq_group_kick"}.isdisjoint(first_tools)

        # 2. Bot promoted to admin. Discovery must use the live role.
        await replay.fake.send(
            replay.remote,
            post_type="notice",
            notice_type="group_admin",
            sub_type="set",
            self_id=ACCOUNT,
            group_id=GROUP,
            user_id=ACCOUNT,
            time=int(clock.now().timestamp()),
        )
        peer.roles = {str(ACCOUNT): "admin", str(SENDER): "member", "20002": "admin"}
        await replay.receive(event(7802, SENDER, "spam", group=GROUP))
        await replay.step()
        second_tools = {tool.name for tool in replay.planner.calls[-1][1].tools}
        assert {"qq_group_ban", "qq_group_kick"} <= second_tools

        # 3. Ban member for 120s
        await replay.receive(event(7807, SENDER, "ban me", group=GROUP))
        ban_detail = await native_step(
            replay,
            "qq_group_ban",
            "completed",
            user_id=str(SENDER),
            duration_seconds=120,
        )
        assert ban_detail == "已禁言该群成员 120 秒。"
        assert peer.writes[-1] == (
            "set_group_ban",
            {"group_id": GROUP, "user_id": SENDER, "duration": 120},
        )

        # 4. Unmute same member (must not be blocked by recent_actions dedup)
        await replay.receive(event(7803, SENDER, "sorry", group=GROUP))
        unban_detail = await native_step(
            replay,
            "qq_group_ban",
            "completed",
            user_id=str(SENDER),
            duration_seconds=0,
        )
        assert unban_detail == "已解除该群成员禁言。"
        assert peer.writes[-1] == (
            "set_group_ban",
            {"group_id": GROUP, "user_id": SENDER, "duration": 0},
        )

        # 5. Admin cannot ban another admin
        await replay.receive(event(7804, SENDER, "admin?", group=GROUP))
        refused = await native_step(
            replay,
            "qq_group_ban",
            "failed",
            user_id="20002",
            duration_seconds=60,
        )
        assert "没有权限" in refused
        assert len(peer.writes) == 2

        # 6. Kick member with reject_add_request=True
        await replay.receive(event(7805, SENDER, "bye", group=GROUP))
        kick_detail = await native_step(
            replay,
            "qq_group_kick",
            "completed",
            user_id=str(SENDER),
            reject_add_request=True,
        )
        assert kick_detail == "已将该成员移出群聊。"
        assert peer.writes[-1] == (
            "set_group_kick",
            {"group_id": GROUP, "user_id": SENDER, "reject_add_request": True},
        )

        # 7. OneBot failure wraps with permission hint
        peer.failure = "reject"
        await replay.receive(event(7806, SENDER, "again", group=GROUP))
        failed = await native_step(
            replay,
            "qq_group_ban",
            "failed",
            user_id=str(SENDER),
            duration_seconds=60,
        )
        assert "没有权限" in failed

        # Demotion during target lookup must block transport without a notice.
        peer.failure = ""
        peer.on_member = lambda: peer.roles.update({str(ACCOUNT): "member"})
        before = len(peer.writes)
        await replay.receive(event(7808, SENDER, "role", group=GROUP))
        detail = await native_step(
            replay, "qq_group_ban", "failed", user_id=str(SENDER), duration_seconds=30
        )
        assert "不是本群管理员" in detail and len(peer.writes) == before
        await replay.receive(event(7809, SENDER, "lost", group=GROUP))
        await replay.step()
        assert {"qq_group_ban", "qq_group_kick"}.isdisjoint(
            tool.name for tool in replay.planner.calls[-1][1].tools
        )


async def test_owner_private_poke_preserves_verified_user_and_avoids_mixed_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer
) -> None:
    """Owner private poke enters the timeline as USER and does not split a batch as mixed."""
    clock = ManualClock(START)
    async with open_replay(tmp_path, monkeypatch, clock) as replay:
        qq = replay.core.qq
        people = replay.core.people
        assert qq is not None and people is not None
        people.ensure_user(
            "Test Owner",
            [("qq", str(SENDER))],
            internal=[("web", "local"), ("terminal", "local")],
        )
        monkeypatch.setattr(qq, "_is_owner", lambda uid: uid == str(SENDER))

        async def send_owner_poke() -> None:
            count = len(qq._recent_notices)
            await peer.send(
                replay.remote,
                post_type="notice",
                notice_type="notify",
                sub_type="poke",
                self_id=ACCOUNT,
                time=int(clock.now().timestamp()),
                user_id=SENDER,
                sender_id=SENDER,
                target_id=ACCOUNT,
            )
            await until(lambda: len(qq._recent_notices) > count)

        # Case A: standalone owner private poke -> ActorType.USER, USER_ONLY, VERIFIED_USER.
        replay.planner.plan = {"reply": False}
        await send_owner_poke()
        await replay.step()
        await settle(replay)
        poke_records = [
            row
            for row in replay.records(EVENT_MESSAGE)
            if str(row.metadata.get("message_id", "")).startswith("poke:")
        ]
        assert len(poke_records) == 1
        poke_record = poke_records[0]
        assert poke_record.actor_type is ActorType.USER
        assert poke_record.visibility is VisibilityScope.USER_ONLY
        assert poke_record.metadata["trust"] == TrustLevel.VERIFIED_USER.value
        assert poke_record.metadata["mentioned"] is True
        assert len(replay.planner.calls) == 1

        # Case B: owner private text + poke in the same batch must not be treated as mixed.
        clock.advance(timedelta(seconds=65))
        replay.planner.calls.clear()
        captured_jobs: list[Any] = []
        original_think = replay.core.heartbeat._conversation._think

        async def spy_think(job: Any, *args: Any, **kwargs: Any) -> Any:
            captured_jobs.append(job)
            return await original_think(job, *args, **kwargs)

        monkeypatch.setattr(replay.core.heartbeat._conversation, "_think", spy_think)
        await replay.receive(event(7901, SENDER, "在吗"))
        await send_owner_poke()
        await replay.step()
        await settle(replay)
        assert len(captured_jobs) == 1
        assert captured_jobs[0].viewer_is_user is True
        assert captured_jobs[0].target_builder is None
        assert captured_jobs[0].subagent_destination is not None
        assert captured_jobs[0].subagent_destination.sender_id == str(SENDER)
        assert len(captured_jobs[0].target_candidates) == 2
        assert all(
            heard.perception.trust is TrustLevel.VERIFIED_USER
            for heard in captured_jobs[0].target_candidates
        )
