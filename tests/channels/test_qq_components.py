"""SnowLuma 结构化事件通过实际通道、回执和收件箱重放。"""

import asyncio
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest
from websockets.asyncio.server import serve

from aureus.channels.onebot import decode_poke_notice, read_message_segments
from aureus.channels.qq import QQChannel, QQHeartbeatCallbacks
from aureus.channels.qq_inbox import describe_poke
from aureus.channels.qq_native import allows_route
from aureus.channels.qq_rich import forward_summary
from aureus.common import ManualClock, QQConfig
from aureus.heartbeat import MessageKind, MessageRoute, OutgoingMessage, VisibilityScope
from aureus.heartbeat.chat_history import ChatHistory
from aureus.heartbeat.dialogue_format import _dialogue_line
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore
from aureus.heartbeat.perception import MediaReference, Perception, TrustLevel
from aureus.timeline import ActorType, TimelineRecord
from tests.channels.test_qq_inbox import Receiver
from tests.channels.test_qq_runtime import ACCOUNT, GROUP, FakeOneBot, event
from tests.web.config_rig import ConfigRig
from tests.web.test_timeline_api import NOW

OWNER = 2100
FRIEND = 2200
THIRD_PARTY = 2300


def segment(kind: str, **data: Any) -> dict[str, Any]:
    return {"type": kind, "data": data}


def poke(**fields: Any) -> dict[str, Any]:
    return {
        "post_type": "notice",
        "notice_type": "notify",
        "sub_type": "poke",
        "time": 1_795_360_000,
        "self_id": ACCOUNT,
        **fields,
    }


@pytest.mark.parametrize(
    ("kind", "nickname", "card", "expected"),
    [
        ("group", " 晓\n夏 ", "青松", "晓 夏（群名片：青松）"),
        ("group", "晓 夏", " 晓\n夏 ", "晓 夏"),
        ("group", "", "青松", "青松"),
        ("private", "晓夏", "群里专用", "晓夏"),
    ],
)
def test_poke_and_forward_use_the_original_speaker(
    kind: str, nickname: str, card: str, expected: str
) -> None:
    sender = {"nickname": nickname, "card": card}
    payload = poke(user_id=FRIEND, sender_id=FRIEND, target_id=ACCOUNT, sender=sender)
    if kind == "group":
        payload["group_id"] = GROUP
    notice = decode_poke_notice(payload, str(ACCOUNT))
    assert notice is not None and notice.route is not None
    described = describe_poke(notice, notice.route, payload, ("小测",))
    assert described.content == f"{expected}戳了戳小测"
    assert described.sender_id == str(FRIEND)
    attachments: list[MediaReference] = []
    node = segment(
        "node",
        sender=sender,
        message_type=kind,
        content=[segment("text", text="原件"), segment("image", file="fresh.png")],
    )
    assert f"{expected}：原件[图片·附件 1]" in forward_summary([node], attachments)
    assert attachments[0].forward_sender == expected


@pytest.mark.parametrize(
    ("first", "preview"),
    [
        ("今天下午一起散步", "今天下午一"),
        ("短！", "短！"),
        ("", ""),
        ([segment("image", file="img")], "[图片]"),
        ([segment("forward", content=[segment("node", content="内部不能暴露")])], "[转发]"),
        ([segment("text", text="前，"), segment("text", text="后。小岛")], "前，后。小"),
    ],
)
def test_cl02_preview_uses_only_first_node(first: object, preview: str) -> None:
    nodes = [segment("node", nickname="作者", content=first), segment("node", content="第二条")]
    card = segment("forward", content=nodes)
    body, _, _, _, _ = read_message_segments(
        [segment("text", text="前"), card, card, segment("text", text="后")], str(ACCOUNT)
    )
    assert body == "前" + f"[合并转发] {preview}…" * 2 + "后"


@pytest.mark.parametrize("field", ["id", "resid", "res_id", "forward_id"])
@pytest.mark.parametrize("form", ["forward", "json"])
def test_forward_resource_does_not_widen_attachment_ids_or_accept_paths(
    field: str, form: str
) -> None:
    resource = "UVEt//76AA=="
    invalid = ["https://example.invalid/", "/tmp/abc", "../local", r"C:\image", "abc/" * 65]

    def forward(value: str) -> dict[str, Any]:
        if form == "forward":
            return segment("forward", **{field: value})
        return segment("json", app="com.tencent.multimsg", meta={"detail": {field: value}})

    _, _, _, attachments, components = read_message_segments(
        [
            segment("image", file=resource),
            forward(resource),
            *(forward(value) for value in invalid),
        ],
        str(ACCOUNT),
    )
    assert not attachments
    assert components[1].forward_id == resource
    assert all(part.forward_id is None for part in components[2:])


def test_json_forward_uses_official_resource_only_and_never_inline_content() -> None:
    nodes = [segment("node", content=[segment("text", text="假正文"), segment("image", file="x")])]
    detail = {"id": "native", "resid": "original", "content": nodes, "messages": nodes}
    _, _, _, attachments, (official, other, native) = read_message_segments(
        [
            segment("json", app="com.tencent.multimsg", meta={"detail": detail}),
            segment("json", app="other", meta={"detail": detail}),
            segment("forward", id="native", resid="original"),
        ],
        str(ACCOUNT),
    )
    assert official.kind == "forward" and official.forward_id == "original"
    assert official.text == official.forward_preview == "[合并转发] …" and not attachments
    assert other.kind == "card" and other.forward_id is None
    assert native.forward_id == "native"


def test_forward_name_budget_keeps_the_primary_and_closes_shortened_aliases() -> None:
    nodes = [
        segment("node", sender={"nickname": "青" * 39, "card": "蓝"}, content="原件一"),
        segment("node", sender={"nickname": "青", "card": "蓝" * 40}, content="原件二"),
        segment("node", sender={"nickname": "金" * 25, "card": "金" * 25}, content="原件三"),
    ]
    summary = forward_summary(nodes, [])
    assert f"{'青' * 39}：原件一" in summary
    assert f"青（群名片：{'蓝' * 33}）：原件二" in summary
    assert f"{'金' * 25}：原件三" in summary


def test_qq_scope_defaults_to_all_conversations_and_optional_group_limits() -> None:
    """D136：不写 allowed_group_id 时允许所有群和私聊；填写后只放行该群和本人普通私聊。"""
    account = str(ACCOUNT)
    channel = QQChannel(
        QQConfig(account_id=account),
        None,
        Receiver(),
        lambda candidate: candidate == str(OWNER),
    )
    for conversation in (
        ConversationKey("qq", account, "group", str(GROUP)),
        ConversationKey("qq", account, "group", str(GROUP + 1)),
        ConversationKey("qq", account, "private", str(OWNER)),
        ConversationKey("qq", account, "private", str(FRIEND)),
        ConversationKey("qq", account, "private", str(OWNER), str(GROUP)),
    ):
        assert channel.allows_inbox_conversation(conversation)

    restricted = QQChannel(
        QQConfig(account_id=account, allowed_group_id=str(GROUP)),
        None,
        Receiver(),
        lambda candidate: candidate == str(OWNER),
    )
    assert restricted.allows_inbox_conversation(ConversationKey("qq", account, "group", str(GROUP)))
    assert restricted.allows_inbox_conversation(
        ConversationKey("qq", account, "private", str(OWNER))
    )
    assert restricted.allows_inbox_conversation(
        ConversationKey("qq", account, "private", str(FRIEND), str(GROUP))
    )
    for conversation in (
        ConversationKey("qq", account, "group", str(GROUP + 1)),
        ConversationKey("qq", account, "private", str(FRIEND)),
        ConversationKey("qq", account, "private", str(OWNER), str(GROUP + 1)),
    ):
        assert not restricted.allows_inbox_conversation(conversation)


@pytest.mark.parametrize("allowed_group", [None, str(GROUP)])
def test_qq_test_group_still_limits_the_owner_and_temporary_chats(
    allowed_group: str | None,
) -> None:
    account, group, owner = str(ACCOUNT), str(GROUP), str(OWNER)

    def allowed(route: ConversationKey) -> bool:
        return allows_route(route, account, group, allowed_group, lambda sender: sender == owner)

    assert allowed(ConversationKey("qq", account, "group", group))
    assert allowed(ConversationKey("qq", account, "private", str(FRIEND), group))
    assert not allowed(ConversationKey("qq", account, "private", owner))
    assert not allowed(ConversationKey("qq", account, "private", owner, str(GROUP + 1)))


def test_qq_route_for_another_account_is_rejected_without_a_group_limit() -> None:
    """D136：默认允许所有会话时，仍只能收发本账号的路由。"""
    account = str(ACCOUNT)
    channel = QQChannel(QQConfig(account_id=account), None, Receiver(), lambda _candidate: True)
    assert not channel._allows_route(MessageRoute(str(ACCOUNT + 1), "group", str(GROUP), "1"))
    assert not channel._allows_route(MessageRoute(str(ACCOUNT + 1), "private", str(OWNER), "2"))
    assert channel._allows_route(MessageRoute(account, "group", str(GROUP), "3"))
    assert channel._allows_route(MessageRoute(account, "private", str(FRIEND), "4"))


@pytest.mark.asyncio
@pytest.mark.qq_integration
async def test_snowluma_components_are_scoped_archived_and_replayed(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    path = tmp_path / "inbox.db"
    store = InboxStore(path, clock)
    fake = FakeOneBot()
    fake.reply_with = ["failed", "ok", "ok"]
    notified: asyncio.Queue[InboxMessage] = asyncio.Queue()
    async with asyncio.timeout(10), serve(fake.handle, "127.0.0.1", 0) as server:
        config = QQConfig(
            enabled=True,
            account_id=str(ACCOUNT),
            allowed_group_id=str(GROUP),
            endpoint=f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}/onebot",
        )
        async with QQChannel(
            config,
            None,
            Receiver(),
            lambda account: account == str(OWNER),
            inbox_store=store,
            callbacks=QQHeartbeatCallbacks(on_inbox_message=notified.put_nowait),
        ) as channel:
            remote = await fake.connections.get()
            await fake.send(
                remote,
                **event(
                    10,
                    THIRD_PARTY,
                    "原件",
                    group=GROUP,
                    group_name="演示群",
                    sender={
                        "nickname": "平台昵称",
                        "card": "群名片",
                        "title": " 头衔 ",
                        "level": "07",
                    },
                ),
            )
            await fake.send(
                remote,
                **event(11, OWNER, "同键的普通私聊", sender={"title": "伪群头衔", "level": 3}),
            )
            source = await notified.get()
            private = await notified.get()
            assert source.sender_name == "群名片"
            assert source.bot_sender_name == "平台昵称"
            assert source.perception.sender_group_title == "头衔"
            assert source.perception.sender_group_level == "07"
            assert private.perception.sender_group_title is None
            assert private.perception.sender_group_level is None
            await fake.send(
                remote,
                **event(
                    12,
                    FRIEND,
                    "",
                    group=GROUP,
                    sender={"nickname": "不同昵称", "card": "群名片", "title": 5, "level": True},
                    group_name="演示群",
                    message=[
                        segment("reply", id=10),
                        segment("text", text="第一段"),
                        segment("at", qq=ACCOUNT),
                        segment("image", file="image-token"),
                        segment("reply", id=11, qq=OWNER),
                        segment("at", qq="all"),
                        segment("text", text="最后一段"),
                    ],
                ),
            )
            mixed = await notified.get()
            assert mixed.sender_name == source.sender_name
            assert mixed.perception.sender_id != source.perception.sender_id
            assert mixed.perception.sender_group_title is None
            assert mixed.perception.sender_group_level is None
            for notice in (
                poke(
                    group_id=GROUP,
                    user_id=FRIEND,
                    target_id=THIRD_PARTY,
                    action="<img src=https://invalid.example/>",
                    suffix="肩膀",
                    action_img_url="https://invalid.example/personalized.png",
                ),
                poke(user_id=OWNER, sender_id=OWNER, target_id=ACCOUNT),
                poke(user_id=OWNER, sender_id=ACCOUNT, target_id=OWNER),
                poke(group_id=GROUP + 1, user_id=OWNER, target_id=ACCOUNT),
                poke(group_id=GROUP, user_id=OWNER, target_id=ACCOUNT, self_id=ACCOUNT + 1),
                poke(user_id=FRIEND, sender_id=FRIEND, target_id=ACCOUNT),
                poke(user_id=OWNER, sender_id=FRIEND, target_id=ACCOUNT),
                poke(group_id=0, user_id=OWNER, sender_id=OWNER, target_id=ACCOUNT),
            ):
                await fake.send(remote, **notice)
            await fake.send(
                remote,
                **event(
                    13,
                    FRIEND,
                    "",
                    group=GROUP,
                    message=[
                        segment("poke", type=42),
                    ],
                ),
            )
            poke_notice = await notified.get()
            assert (
                poke_notice.perception.content
                == str(FRIEND) + "<img src=https://invalid.example/>" + str(THIRD_PARTY) + "肩膀"
            )
            assert poke_notice.perception.components[0].target_name == str(THIRD_PARTY)
            await fake.send(remote, **event(14, OWNER, "同步屏障"))
            other_notices = [await notified.get() for _ in range(3)]
            assert {item.perception.content for item in other_notices} >= {
                str(OWNER) + "戳了戳" + str(ACCOUNT),
                str(ACCOUNT) + "戳了戳" + str(OWNER),
            }
            await fake.send(remote, **event(15, OWNER, "同步屏障"))
            assert (await notified.get()).perception.content == "同步屏障"
            assert notified.empty() and fake.messages.empty()
            route = mixed.perception.route
            assert route is not None
            for text in ("桥拒绝", "已发回复", "重复回执"):
                channel.show(
                    OutgoingMessage(
                        "qq",
                        str(FRIEND),
                        text,
                        MessageKind.REPLY,
                        "自己",
                        route=route,
                        quote_source=True,
                        visibility=VisibilityScope.GROUP,
                    )
                )
            await asyncio.gather(*channel._sending)
            actual = [await fake.messages.get() for _ in range(3)]
            assert actual[1]["message"][0] == segment("reply", id="12")

    reopened = InboxStore(path, clock)
    assert reopened.add(mixed.perception) is None
    group_rows = list(reversed(reopened.list_messages(source.conversation)))
    assert [row.direction for row in group_rows] == [
        "incoming",
        "incoming",
        "notice",
        "archived",
        "outgoing",
    ]
    assert [row.id for row in reopened.list_unread(source.conversation)] == [source.id, mixed.id]
    assert [
        row.direction
        for row in reopened.summary_queries.summary_window(
            source.conversation, VisibilityScope.GROUP, 0, 50
        )
    ] == ["incoming", "incoming", "outgoing"]
    components = group_rows[1].perception.components
    assert [part.position for part in components] == list(range(7))
    assert [part.kind for part in components] == [
        "reply",
        "text",
        "at",
        "image",
        "reply",
        "at",
        "text",
    ]
    assert components[0].target_message_id == "10"
    assert components[0].target_account_id == str(THIRD_PARTY)
    assert components[2].target_account_id == str(ACCOUNT) and components[3].attachment_index == 0
    assert components[4].target_message_id == "11" and components[4].target_account_id is None
    assert components[5].all_members
    archived = group_rows[3].perception
    assert archived.components[0].poke_type == 42 and archived.quoted_message_id is None
    delivered = group_rows[4].perception
    assert delivered.content == "已发回复" and delivered.sender_id == str(ACCOUNT)
    assert delivered.route == MessageRoute(str(ACCOUNT), "group", str(GROUP), "6000")
    assert delivered.components[0].target_message_id == "12"
    assert delivered.components[0].target_account_id == str(FRIEND)
    assert set(reopened.visible_conversation_keys()) == {source.conversation, private.conversation}

    allowed = {source.conversation, private.conversation}
    rig = ConfigRig(tmp_path, inbox_store=reopened, allows_inbox_conversation=allowed.__contains__)
    try:
        rig.log_in()
        group_params = {
            key: value for key, value in asdict(source.conversation).items() if value is not None
        }
        group_params["page"] = "1"
        response = rig.client.get("/api/inbox/messages", params=group_params)
        assert response.status_code == 200
        rows = response.json()["messages"]
        original = next(row for row in rows if row["platform_message_id"] == "10")
        assert (
            original["sender_name"],
            original["sender_group_title"],
            original["sender_group_level"],
        ) == (
            "群名片",
            "头衔",
            "07",
        )
        quoted = group_rows[1]
        history = ChatHistory(rig.timeline, reopened, allowed.__contains__)
        record = TimelineRecord(
            id=1,
            timestamp=NOW,
            actor_type=ActorType.PERSON,
            actor_id=quoted.perception.sender_id,
            event_type="message",
            visibility=quoted.perception.visibility,
            content=quoted.perception.content,
            metadata={
                "channel": "qq",
                "account_id": str(ACCOUNT),
                "message_type": "group",
                "recipient_id": str(GROUP),
                "message_id": "12",
                "inbox_message_id": quoted.id,
            },
        )
        projected = await history.project(record)
        assert projected is not None
        assert projected.metadata["sender_name"] == "不同昵称"
        assert projected.metadata["sender_group_card"] == "群名片"
        assert projected.metadata["conversation_name"] == "演示群"
        assert "sender_name" not in record.metadata
        for actor in ("", str(THIRD_PARTY), None):
            unmatched = record.model_copy(update={"actor_id": actor})
            assert await history.project(unmatched) == unmatched
        for person in ("不同昵称", "群名片", "另存的姓名"):
            linked = projected.model_copy(
                update={"metadata": {**projected.metadata, "person_name": person}}
            )
            line = _dialogue_line(linked, "维护者", None)
            assert f"不同昵称（群名片：群名片）（账号 {FRIEND}）" in line
            assert ("关联人物" in line) is (person == "另存的姓名")
        references = history.references(projected, set()).metadata["chat_references"]
        assert any(
            f"平台昵称（群名片：群名片）（账号 {THIRD_PARTY}）" in reference
            for reference in references
        )
        assert all("不同昵称" not in reference for reference in references)
        assert f'"作者": "账号 {OWNER}"' in history._excerpt(private)
        notice = next(row for row in rows if row["event_type"] == "poke_notice")
        assert notice["sender_id"] == str(FRIEND) and notice["platform_message_id"] is None
        assert notice["components"][0]["target_account_id"] == str(THIRD_PARTY)
        assert notice["components"][0]["action"] == "<img src=https://invalid.example/>"
        assert "personalized.png" not in response.text and "image-token" not in response.text
        assert rows[0]["platform_message_id"] == "6000"
        private_params = {**group_params, "kind": "private", "recipient_id": str(OWNER)}
        private_response = rig.client.get("/api/inbox/messages", params=private_params)
        assert private_response.status_code == 200
        private_rows = private_response.json()["messages"]
        assert [
            (row["direction"], row["sender_id"], row["components"][0]["target_account_id"])
            for row in private_rows
            if row["event_type"] == "poke_notice"
        ] == [("outgoing", str(ACCOUNT), str(OWNER)), ("incoming", str(OWNER), str(ACCOUNT))]
        allowed.remove(source.conversation)
        assert rig.client.get("/api/inbox/messages", params=group_params).json()["messages"] == []
    finally:
        rig.close()


@pytest.mark.asyncio
async def test_received_poke_sets_verified_user_only_for_owner_private_chat(
    tmp_path: Path,
) -> None:
    """Owner private poke gets VERIFIED_USER; group, friend, and archive stay downgraded."""
    clock = ManualClock(NOW)
    store = InboxStore(tmp_path / "poke-trust.db", clock)
    emitted: list[Perception] = []
    config = QQConfig(
        enabled=True,
        account_id=str(ACCOUNT),
        allowed_group_id=None,
        endpoint="ws://127.0.0.1:1/onebot",
    )
    channel = QQChannel(
        config,
        None,
        Receiver(),
        lambda account: account == str(OWNER),
        inbox_store=store,
        callbacks=QQHeartbeatCallbacks(on_social_notice=emitted.append),
        clock=clock,
    )
    # 1. Owner private poke -> VERIFIED_USER + USER_ONLY + mentioned
    await channel._receive(poke(user_id=OWNER, sender_id=OWNER, target_id=ACCOUNT))
    # 2. Non-owner private poke -> VERIFIED_CONTACT + PRIVATE + mentioned
    await channel._receive(poke(user_id=FRIEND, sender_id=FRIEND, target_id=ACCOUNT))
    # 3. Owner group poke -> VERIFIED_CONTACT + GROUP + mentioned
    await channel._receive(poke(group_id=GROUP, user_id=OWNER, target_id=ACCOUNT))

    assert [(p.sender_id, p.trust, p.visibility, p.mentioned) for p in emitted] == [
        (str(OWNER), TrustLevel.VERIFIED_USER, VisibilityScope.USER_ONLY, True),
        (str(FRIEND), TrustLevel.VERIFIED_CONTACT, VisibilityScope.PRIVATE, True),
        (str(OWNER), TrustLevel.VERIFIED_CONTACT, VisibilityScope.GROUP, True),
    ]
    # Archived notice row in inbox_messages must remain UNVERIFIED.
    owner_key = ConversationKey("qq", str(ACCOUNT), "private", str(OWNER))
    archived = store.list_messages(owner_key)
    assert len(archived) == 1
    assert archived[0].direction == "notice"
    assert archived[0].perception.trust is TrustLevel.UNVERIFIED
