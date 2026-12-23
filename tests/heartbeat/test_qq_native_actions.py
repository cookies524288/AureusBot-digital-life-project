"""会话内原生工具使用完整地址和平台回执。"""

from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from aureus.channels.onebot import encode_message
from aureus.common import ManualClock
from aureus.heartbeat.chat_play import plus_one_target
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.perception import (
    MediaReference,
    MessageComponent,
    MessageKind,
    MessageRoute,
    OutgoingMessage,
    Perception,
    QQChatAction,
    TrustLevel,
)
from aureus.heartbeat.planner_arguments import normalize_tool_arguments
from aureus.heartbeat.planner_tool_catalog import PlannerToolOptions, planner_tools
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.qq_native_actions import (
    QQNativeConversation,
    QQNativePlatform,
    QQNativeResult,
)
from aureus.heartbeat.qq_native_tools import (
    QQFaceArguments,
    QQGroupBanArguments,
    QQGroupKickArguments,
    QQNativeRequest,
    QQOpenPrivateArguments,
    QQPlusOneArguments,
)
from aureus.timeline import VisibilityScope
from tests.heartbeat.test_judging_flow import NOW


@pytest.mark.asyncio
@pytest.mark.parametrize("friend", [True, False])
async def test_open_private_preserves_group_origin_for_nonfriend(tmp_path: Path, friend: bool):
    origin = ConversationKey("qq", "9000", "group", "8000")
    opened = []

    async def send(_message: OutgoingMessage) -> str:
        pytest.fail("切换会话不应发送消息")

    async def verify(key: ConversationKey, user_id: str) -> str:
        assert (key, user_id) == (origin, "2100")
        return "群成员"

    async def is_friend(user_id: str) -> bool:
        assert user_id == "2100"
        return friend

    def open_private(key: ConversationKey, name: str, count: int) -> Plan:
        opened.append((key, name, count))
        return Plan(False, "", None, "进入私聊")

    service = QQNativeConversation(
        QQNativePlatform(send, verify, is_friend, open_private, ()),
        InboxStore(tmp_path / "test.db", ManualClock(NOW)),
        origin,
        VisibilityScope.GROUP,
        MessageRoute("9000", "group", "8000", ""),
        lambda: (),
        lambda: True,
        "Aureus",
    )
    result = await service.run(
        QQNativeRequest(
            "qq_open_private_chat",
            QQOpenPrivateArguments(user_id="2100", read_count=5),
        )
    )
    assert isinstance(result, Plan)
    assert opened == [
        (
            ConversationKey(
                "qq",
                "9000",
                "private",
                "2100",
                None if friend else "8000",
            ),
            "群成员",
            5,
        )
    ]


@pytest.mark.asyncio
async def test_native_returns_confirmed_or_failed_result(tmp_path: Path):
    class OfflinePlatformError(ValueError):
        pass

    async def send(message: OutgoingMessage) -> str:
        assert message.can_deliver is not None and message.can_deliver()
        assert message.qq_action is not None and message.qq_action.emoji_id == "14"
        return "6001"

    async def reject(_message: OutgoingMessage) -> str:
        raise OfflinePlatformError("平台未确认发送")

    async def verify(_key: ConversationKey, _user_id: str) -> str:
        pytest.fail("原生表情不需要核对成员")

    async def is_friend(_user_id: str) -> bool:
        pytest.fail("原生表情不需要读取好友名单")

    def open_private(_key: ConversationKey, _name: str, _count: int) -> str:
        pytest.fail("原生表情不切换会话")

    platform = QQNativePlatform(send, verify, is_friend, open_private, (OfflinePlatformError,))
    service = QQNativeConversation(
        platform,
        InboxStore(tmp_path / "test.db", ManualClock(NOW)),
        ConversationKey("qq", "9000", "private", "2100", "8000"),
        VisibilityScope.PRIVATE,
        MessageRoute("9000", "private", "2100", "", "8000"),
        lambda: (),
        lambda: True,
        "Aureus",
    )
    request = QQNativeRequest("qq_send_face", QQFaceArguments(face_id=14))
    result = await service.run(request)
    assert result == QQNativeResult("completed", "QQ 已确认动作，消息号 6001。")
    failed = await replace(service, platform=replace(platform, send=reject)).run(request)
    assert failed == QQNativeResult("failed", "平台未确认发送")
    rejected = await replace(service, authorized=lambda: False).run(request)
    assert isinstance(rejected, QQNativeResult) and rejected.status == "rejected"


def _qq_text(
    key: ConversationKey,
    visibility: VisibilityScope,
    sender_id: str,
    message_id: str,
    text: str,
    *,
    trust: TrustLevel = TrustLevel.VERIFIED_CONTACT,
) -> Perception:
    return Perception(
        "qq",
        sender_id,
        text,
        visibility,
        trust,
        route=MessageRoute(key.account_id, key.kind, key.recipient_id, message_id),
        components=(MessageComponent("text", 0, text=text),),
    )


@pytest.mark.parametrize(
    "kind,visibility",
    [("group", VisibilityScope.GROUP), ("private", VisibilityScope.PRIVATE)],
)
@pytest.mark.parametrize("same_sender", [False, True])
def test_plus_one_target_detects_streak_for_same_or_different_senders(
    tmp_path: Path, kind: str, visibility: VisibilityScope, same_sender: bool
) -> None:
    clock = ManualClock(NOW)
    store = InboxStore(tmp_path / "test.db", clock)
    key = ConversationKey("qq", "9000", "group" if kind == "group" else "private", "8000")
    first = "2100"
    second = "2100" if same_sender else "2200"

    store.add(_qq_text(key, visibility, first, "101", "草"))
    assert plus_one_target(store, key, visibility) is None

    clock.advance(timedelta(seconds=5))
    store.add(_qq_text(key, visibility, second, "102", "草"))
    target = plus_one_target(store, key, visibility)
    assert target is not None
    assert target.kind == "text"
    assert target.value == "草"
    assert target.count == 2
    assert target.message.perception.route is not None
    assert target.message.perception.route.message_id == "102"


def test_plus_one_target_supports_face_and_image_and_rejects_broken_streaks(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    store = InboxStore(tmp_path / "test.db", clock)
    key = ConversationKey("qq", "9000", "group", "8000")
    vis = VisibilityScope.GROUP

    # Face streak
    for mid, sender in (("201", "2100"), ("202", "2100")):
        store.add(
            Perception(
                "qq",
                sender,
                "[表情]",
                vis,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("9000", "group", "8000", mid),
                components=(MessageComponent("face", 0, emoji_id="14"),),
            )
        )
    target = plus_one_target(store, key, vis)
    assert (
        target is not None and target.kind == "face" and target.value == "14" and target.count == 2
    )

    # Image streak
    img = MediaReference("image", "file-abc")
    for mid, sender in (("203", "2100"), ("204", "2200")):
        store.add(
            Perception(
                "qq",
                sender,
                "[图片]",
                vis,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("9000", "group", "8000", mid),
                attachments=(img,),
                components=(MessageComponent("image", 0, attachment_indices=(0,)),),
            )
        )
    target = plus_one_target(store, key, vis)
    assert target is not None and target.kind == "image" and target.value == "file-abc"

    # Non-identical breaks streak
    store.add(_qq_text(key, vis, "2100", "205", "好耶"))
    assert plus_one_target(store, key, vis) is None

    # >300s gap breaks streak
    clock.advance(timedelta(seconds=301))
    store.add(_qq_text(key, vis, "2200", "206", "好耶"))
    assert plus_one_target(store, key, vis) is None

    # Recalled breaks streak
    clock.advance(timedelta(seconds=5))
    store.add(_qq_text(key, vis, "2100", "207", "好耶"))
    assert plus_one_target(store, key, vis) is not None
    store.mark_recalled(key, "207")
    assert plus_one_target(store, key, vis) is None

    # Outgoing bot message breaks streak
    store.add(_qq_text(key, vis, "2100", "208", "复读"))
    store.add_delivered(_qq_text(key, vis, "9000", "209", "复读"), sender_name="Aureus")
    store.add(_qq_text(key, vis, "2200", "210", "复读"))
    assert plus_one_target(store, key, vis) is None

    # Unverified sender breaks streak
    store.add(_qq_text(key, vis, "2100", "211", "未验证"))
    store.add(_qq_text(key, vis, "2200", "212", "未验证", trust=TrustLevel.UNVERIFIED))
    assert plus_one_target(store, key, vis) is None


def test_planner_tools_exposes_qq_plus_one_only_when_enabled() -> None:
    hint = "(调用后按下复读，这个按钮让人有种想按下去的冲动)"
    without = {
        tool.name: tool
        for tool in planner_tools(PlannerToolOptions(qq_conversation="group", qq_plus_one=False))
    }
    assert "qq_plus_one" not in without

    with_tool = {
        tool.name: tool
        for tool in planner_tools(PlannerToolOptions(qq_conversation="group", qq_plus_one=True))
    }
    assert "qq_plus_one" in with_tool
    assert hint in with_tool["qq_plus_one"].description


@pytest.mark.asyncio
async def test_native_plus_one_sends_and_guides(tmp_path: Path) -> None:
    sent: list[OutgoingMessage] = []

    async def send(message: OutgoingMessage) -> str:
        sent.append(message)
        return "7001"

    async def noop_member(_key: ConversationKey, _user_id: str) -> str:
        return ""

    async def noop_friend(_user_id: str) -> bool:
        return False

    def noop_open(_key: ConversationKey, _name: str, _count: int) -> str:
        return ""

    clock = ManualClock(NOW)
    store = InboxStore(tmp_path / "test.db", clock)
    key = ConversationKey("qq", "9000", "group", "8000")
    service = QQNativeConversation(
        QQNativePlatform(send, noop_member, noop_friend, noop_open, ()),
        store,
        key,
        VisibilityScope.GROUP,
        MessageRoute("9000", "group", "8000", ""),
        lambda: (),
        lambda: True,
        "Aureus",
    )

    # No streak -> rejected
    empty_res = await service.run(QQNativeRequest("qq_plus_one", QQPlusOneArguments()))
    assert isinstance(empty_res, QQNativeResult) and empty_res.status == "rejected"

    # Text streak
    store.add(_qq_text(key, VisibilityScope.GROUP, "2100", "301", "呜呜"))
    store.add(_qq_text(key, VisibilityScope.GROUP, "2200", "302", "呜呜"))
    target = service.plus_one_target()
    assert target is not None
    guide = service.target_guide(plus_one=target)
    assert "(调用后按下复读，这个按钮让人有种想按下去的冲动)" in guide

    res = await service.run(QQNativeRequest("qq_plus_one", QQPlusOneArguments()))
    assert res == QQNativeResult("completed", "已按下 +1 复读，消息号 7001。", message_id="302")
    assert sent[-1].content == "呜呜"
    assert sent[-1].qq_action == QQChatAction("plus_one", target_id="302")

    # Face streak
    for mid in ("303", "304"):
        store.add(
            Perception(
                "qq",
                "2100",
                "[表情]",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("9000", "group", "8000", mid),
                components=(MessageComponent("face", 0, emoji_id="66"),),
            )
        )
    res = await service.run(QQNativeRequest("qq_plus_one", QQPlusOneArguments()))
    assert res == QQNativeResult("completed", "已按下 +1 复读，消息号 7001。", message_id="304")
    assert sent[-1].qq_action == QQChatAction("face", emoji_id="66", source_message_id="304")

    # Image streak
    img = MediaReference("image", "img-1")
    for mid in ("305", "306"):
        store.add(
            Perception(
                "qq",
                "2100",
                "[图片]",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("9000", "group", "8000", mid),
                attachments=(img,),
                components=(MessageComponent("image", 0, attachment_indices=(0,)),),
            )
        )
    assert service.plus_one_target() is None
    denied = await service.run(QQNativeRequest("qq_plus_one", QQPlusOneArguments()))
    assert isinstance(denied, QQNativeResult) and denied.status == "rejected"
    service = replace(service, repeat_images=True)
    res = await service.run(QQNativeRequest("qq_plus_one", QQPlusOneArguments()))
    assert res == QQNativeResult("completed", "已按下 +1 复读，消息号 7001。", message_id="306")
    assert sent[-1].qq_action == QQChatAction("resend_image", target_id="306", attachment_index=0)

    # Unauthorized -> rejected
    unauth = await replace(service, authorized=lambda: False).run(
        QQNativeRequest("qq_plus_one", QQPlusOneArguments())
    )
    assert isinstance(unauth, QQNativeResult) and unauth.status == "rejected"


def test_encode_message_plus_one() -> None:
    route = MessageRoute("9000", "group", "8000", "302")
    msg = OutgoingMessage(
        "qq",
        "8000",
        "草",
        MessageKind.REPLY,
        "Aureus",
        route=route,
        visibility=VisibilityScope.GROUP,
        qq_action=QQChatAction("plus_one", target_id="302"),
    )
    params = encode_message(msg, route)
    assert params["message"] == [{"type": "text", "data": {"text": "草"}}]

    with pytest.raises(ValueError):
        encode_message(replace(msg, content="   "), route)


def test_group_moderation_tools_gated_by_group_admin() -> None:
    def names(conv: str, admin: bool) -> set[str]:
        return {
            t.name
            for t in planner_tools(
                PlannerToolOptions(qq_conversation=conv, qq_group_admin=admin, qq_moderation="kick")  # type: ignore[arg-type]
            )
        }

    assert {"qq_group_ban", "qq_group_kick"} <= names("group", True)
    assert {"qq_group_ban", "qq_group_kick"}.isdisjoint(names("group", False))
    assert {"qq_group_ban", "qq_group_kick"}.isdisjoint(names("private", True))
    assert {"qq_group_ban", "qq_group_kick"}.isdisjoint(names("private", False))


@pytest.mark.asyncio
async def test_native_is_group_admin_handles_scope_and_errors(tmp_path: Path) -> None:
    class AdminError(RuntimeError):
        pass

    async def send(_message: OutgoingMessage) -> str:
        pytest.fail("不应发送")

    async def verify(_key: ConversationKey, _user_id: str) -> str:
        pytest.fail("不应核对成员")

    async def is_friend(_user_id: str) -> bool:
        pytest.fail("不应读取好友")

    def open_private(_key: ConversationKey, _name: str, _count: int) -> str:
        pytest.fail("不应切换会话")

    async def ok_admin(group_id: str) -> bool:
        assert group_id == "8000"
        return True

    async def not_admin(_group_id: str) -> bool:
        return False

    async def boom_admin(_group_id: str) -> bool:
        raise AdminError("network down")

    store = InboxStore(tmp_path / "test.db", ManualClock(NOW))
    group_key = ConversationKey("qq", "9000", "group", "8000")
    private_key = ConversationKey("qq", "9000", "private", "2100")

    def make(key: ConversationKey, cb):
        return QQNativeConversation(
            QQNativePlatform(send, verify, is_friend, open_private, (AdminError,), None, cb),
            store,
            key,
            VisibilityScope.GROUP if key.kind == "group" else VisibilityScope.PRIVATE,
            MessageRoute("9000", key.kind, key.recipient_id, ""),
            lambda: (),
            lambda: True,
            "Aureus",
        )

    assert await make(group_key, ok_admin).is_group_admin() is True
    assert await make(group_key, not_admin).is_group_admin() is False
    assert await make(group_key, None).is_group_admin() is False
    assert await make(group_key, boom_admin).is_group_admin() is False
    assert await make(private_key, ok_admin).is_group_admin() is False


@pytest.mark.asyncio
async def test_group_ban_and_kick_execution_and_validation(tmp_path: Path) -> None:
    sent: list[OutgoingMessage] = []

    async def send(message: OutgoingMessage) -> str:
        sent.append(message)
        return ""

    async def verify(_key: ConversationKey, _user_id: str) -> str:
        pytest.fail("不应额外核对")

    async def is_friend(_user_id: str) -> bool:
        pytest.fail("不应读取好友")

    def open_private(_key: ConversationKey, _name: str, _count: int) -> str:
        pytest.fail("不应切换会话")

    store = InboxStore(tmp_path / "test.db", ManualClock(NOW))
    platform = QQNativePlatform(send, verify, is_friend, open_private, ())
    group = QQNativeConversation(
        platform,
        store,
        ConversationKey("qq", "9000", "group", "8000"),
        VisibilityScope.GROUP,
        MessageRoute("9000", "group", "8000", "10"),
        lambda: (),
        lambda: True,
        "Aureus",
    )

    refused = await group.run(
        QQNativeRequest("qq_group_ban", QQGroupBanArguments(user_id="2100", duration_seconds=600))
    )
    assert isinstance(refused, QQNativeResult) and refused.status == "rejected" and not sent
    group = replace(group, platform=replace(platform, moderation=lambda _: "kick"))
    denied = await group.run(
        QQNativeRequest(
            "qq_group_kick", QQGroupKickArguments(user_id="2100", reject_add_request=True)
        )
    )
    assert isinstance(denied, QQNativeResult) and denied.status == "rejected" and not sent
    group = replace(group, platform=replace(platform, moderation=lambda _: "kick_reject"))
    ban_res = await group.run(
        QQNativeRequest("qq_group_ban", QQGroupBanArguments(user_id="2100", duration_seconds=600))
    )
    assert ban_res == QQNativeResult("completed", "已禁言该群成员 600 秒。", user_id="2100")
    assert sent[-1].qq_action == QQChatAction("group_ban", "2100", duration_seconds=600)

    unban_res = await group.run(
        QQNativeRequest("qq_group_ban", QQGroupBanArguments(user_id="2100", duration_seconds=0))
    )
    assert unban_res == QQNativeResult("completed", "已解除该群成员禁言。", user_id="2100")
    assert sent[-1].qq_action == QQChatAction("group_ban", "2100", duration_seconds=0)

    kick_res = await group.run(
        QQNativeRequest(
            "qq_group_kick", QQGroupKickArguments(user_id="2100", reject_add_request=True)
        )
    )
    assert kick_res == QQNativeResult("completed", "已将该成员移出群聊。", user_id="2100")
    assert sent[-1].qq_action == QQChatAction("group_kick", "2100", reject_add_request=True)

    self_ban = await group.run(
        QQNativeRequest("qq_group_ban", QQGroupBanArguments(user_id="9000", duration_seconds=60))
    )
    assert isinstance(self_ban, QQNativeResult) and self_ban.status == "rejected"

    private = replace(
        group,
        key=ConversationKey("qq", "9000", "private", "2100"),
        visibility=VisibilityScope.PRIVATE,
        source=MessageRoute("9000", "private", "2100", "11"),
    )
    priv_ban = await private.run(
        QQNativeRequest("qq_group_ban", QQGroupBanArguments(user_id="2100", duration_seconds=60))
    )
    assert isinstance(priv_ban, QQNativeResult) and priv_ban.status == "rejected"


def test_normalize_group_moderation_arguments() -> None:
    ban = normalize_tool_arguments("qq_group_ban", {"user_id": 2100, "duration_seconds": "180"})
    assert ban == {"user_id": "2100", "duration_seconds": 180}

    kick = normalize_tool_arguments(
        "qq_group_kick", {"user_id": 2100, "reject_add_request": "true"}
    )
    assert kick == {"user_id": "2100", "reject_add_request": True}
