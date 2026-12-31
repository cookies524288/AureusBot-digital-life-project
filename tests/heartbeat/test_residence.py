"""D148：用假时钟、假规划器和临时收件箱核对驻留及续期。"""

import asyncio
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event, get_ident
from typing import Any

import pytest

from aureus.common import HeartbeatConfig, ManualClock
from aureus.heartbeat import Heartbeat, OutgoingMessage, Perception, TrustLevel
from aureus.heartbeat.events import EVENT_PLANNING_INTERRUPTED
from aureus.heartbeat.heartbeat_rounds import _resume_conversation
from aureus.heartbeat.inbox_attention import InboxAttention, InboxResidence, InboxSelection
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore
from aureus.heartbeat.perception import MessageRoute
from aureus.heartbeat.planning import Plan
from aureus.identity import Identity
from aureus.organs import OrganRequest, OrganResponse, ToolCall, assemble_messages
from aureus.people import PeopleDirectory
from aureus.safety import (
    ACTION_CALL_ORGAN,
    ACTION_REPLY_TO_USER,
    EmergencyStop,
    PermissionChecker,
    PermissionLevel,
)
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineQuery,
    TimelineRecord,
    VisibilityScope,
)
from tests.planner_fixtures import is_reply_review, plan_response

DEFAULT_CONFIG = HeartbeatConfig()
WINDOW = timedelta(seconds=DEFAULT_CONFIG.inbox_residence_seconds)


def make_attention(
    tmp_path: Path, config: HeartbeatConfig = DEFAULT_CONFIG
) -> tuple[ManualClock, InboxAttention]:
    clock = ManualClock(datetime(2026, 11, 27, 12, tzinfo=UTC))
    database = tmp_path / "aureus.db"
    inbox = InboxAttention(
        InboxStore(database, clock),
        TimelineDatabase(database, clock),
        None,
        [],
        enabled=config.inbox_attention_enabled,
        read_limit=config.inbox_read_limit,
        clock=clock,
        residence_seconds=config.inbox_residence_seconds,
        mention_pull_enabled=config.mention_pull_enabled,
    )
    return clock, inbox


def save(
    store: InboxStore,
    group: str,
    message: str,
    *,
    mentioned: bool = False,
    sender: str = "visitor",
    trust: TrustLevel = TrustLevel.VERIFIED_CONTACT,
    quote: str | None = None,
) -> InboxMessage:
    row = store.add(
        Perception(
            "qq",
            sender,
            message,
            VisibilityScope.GROUP,
            trust,
            route=MessageRoute("bot", "group", group, message),
            mentioned=mentioned,
            quoted_message_id=quote,
        ),
        conversation_name=f"会话 {group}",
    )
    assert row is not None
    return row


@pytest.mark.asyncio
async def test_sliding_window_renews_on_message(tmp_path: Path) -> None:
    clock, inbox = make_attention(tmp_path)
    first = save(inbox.store, "current", "first")
    assert await inbox.read_selection(InboxSelection(first.conversation, 1), now=clock.now()) == [
        first
    ]
    residence = inbox.residence
    assert residence is not None
    assert inbox.deadline == clock.now() + WINDOW

    clock.advance(timedelta(minutes=4))
    save(inbox.store, "other", "unrelated")
    assert await inbox.active_messages(now=clock.now()) == []
    assert inbox.deadline == clock.now() + timedelta(minutes=1)
    latest = save(inbox.store, "current", "latest")
    assert await inbox.active_messages(now=clock.now()) == [latest]
    assert inbox.deadline == clock.now() + WINDOW
    assert inbox.residence is residence and inbox.permits(residence)

    clock.advance(timedelta(minutes=4))
    assert not inbox.expire_if_due(clock.now())
    clock.advance(timedelta(minutes=1))
    assert inbox.expire_if_due(clock.now())
    assert inbox.active_conversation is None and inbox.deadline is None
    assert inbox.residence is residence and inbox.permits(residence)
    assert not inbox.expire_if_due(clock.now())


@pytest.mark.asyncio
async def test_expiry_allows_immediate_browse(tmp_path: Path) -> None:
    clock, inbox = make_attention(tmp_path)
    first = save(inbox.store, "current", "first")
    waiting = save(inbox.store, "other", "waiting")
    assert await inbox.browse(can_browse=True) == []
    assert await inbox.read_selection(InboxSelection(first.conversation, 1), now=clock.now())
    clock.advance(WINDOW)
    assert await inbox.browse(can_browse=True) == []
    assert inbox.expire_if_due(clock.now())
    assert await inbox.browse(can_browse=False) == []
    assert [item.key for item in await inbox.browse(can_browse=True)] == [waiting.conversation]


@pytest.mark.asyncio
async def test_planner_stay_renews(tmp_path: Path) -> None:
    clock, inbox = make_attention(tmp_path)
    first = save(inbox.store, "current", "first")
    source = TimelineRecord(
        id=1,
        timestamp=clock.now(),
        actor_type=ActorType.PERSON,
        event_type="message",
        visibility=VisibilityScope.GROUP,
    )
    plan = Plan(True, "回应", None, "", stay_in_conversation=True)
    await inbox.apply_plan(plan, first.perception, source, now=clock.now())
    residence = inbox.residence
    assert residence is not None
    assert inbox.active_conversation == first.conversation
    assert inbox.deadline == clock.now() + WINDOW
    clock.advance(timedelta(minutes=4))
    await inbox.apply_plan(plan, first.perception, source, now=clock.now())
    assert inbox.residence is residence
    assert inbox.deadline == clock.now() + WINDOW

    inbox.interrupt()
    assert inbox.deadline is None and inbox.active_conversation is None
    assert not inbox.permits(residence)


@pytest.mark.asyncio
async def test_residence_disabled_by_zero(tmp_path: Path) -> None:
    clock, inbox = make_attention(tmp_path, HeartbeatConfig(inbox_residence_seconds=0))
    first = save(inbox.store, "current", "first")
    assert await inbox.read_selection(InboxSelection(first.conversation, 1), now=clock.now())
    clock.advance(timedelta(hours=1))
    inbox.renew(clock.now())
    assert inbox.deadline is None
    assert not inbox.expire_if_due(clock.now())
    assert inbox.active_conversation == first.conversation


@pytest.mark.asyncio
async def test_mention_counts_exclude_recalled_and_deduplicate_pending_ids(tmp_path: Path) -> None:
    _, inbox = make_attention(tmp_path)
    read = save(inbox.store, "allowed", "已读待答", mentioned=True)
    inbox.store.mark_read([read.id])
    unread = save(inbox.store, "allowed", "还未读", mentioned=True)
    recalled = save(inbox.store, "allowed", "已撤回", mentioned=True)
    assert recalled.perception.route is not None
    inbox.store.mark_recalled(recalled.conversation, recalled.perception.route.message_id)
    save(inbox.store, "allowed", "只是聊天")
    save(inbox.store, "allowed", "未经验证", mentioned=True, trust=TrustLevel.UNVERIFIED)
    save(inbox.store, "denied", "范围外", mentioned=True)
    current = save(inbox.store, "current", "本会话", mentioned=True)
    inbox.allows = lambda key: key.recipient_id != "denied"

    [summary] = await inbox.mention_pull_summary(
        current.conversation, pending_ids=[read.id, read.id, unread.id, recalled.id]
    )
    assert (summary.conversation, summary.name, summary.count) == (
        read.conversation,
        "会话 allowed",
        2,
    )


class Organs:
    def __init__(self) -> None:
        self.plans: list[OrganRequest] = []
        self.stay: bool | None = True
        self.reply = True
        self.response = "收到。"
        self.wait: asyncio.Event | None = None
        self.entered = asyncio.Event()
        self.selections = 0

    async def call(self, request: OrganRequest) -> OrganResponse:
        if request.context.get("task") == "plan":
            self.plans.append(request)
            if self.wait is not None:
                self.entered.set()
                await self.wait.wait()
            if self.stay is False and self.reply is False:
                self.stay = None
                self.reply = True
                return plan_response(request, {"reply": False, "stay_in_conversation": False})
            plan = {"reply": self.reply, "intent": "回应"}
            if self.stay is not None:
                plan["stay_in_conversation"] = self.stay
            return plan_response(request, plan)
        if request.context.get("task") == "inbox_select":
            self.selections += 1
            return OrganResponse(request.organ_id, '{"conversation":1,"count":1}')
        return OrganResponse(request.organ_id, self.response)


@asynccontextmanager
async def running_heart(
    tmp_path: Path,
    config: HeartbeatConfig,
    organs: Organs,
    *,
    confirms_delivery: bool = False,
    reject_first: bool = False,
    levels: dict[str, PermissionLevel] | None = None,
    special_contact: bool = False,
) -> AsyncIterator[tuple[Heartbeat, InboxStore, ManualClock, list[OutgoingMessage]]]:
    clock = ManualClock(datetime(2026, 11, 27, 12, tzinfo=UTC))
    database = tmp_path / "aureus.db"
    timeline = TimelineDatabase(database, clock)
    store = InboxStore(database, clock)
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    people = PeopleDirectory(database, clock) if special_contact else None
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(
            {
                "facts": {"name": "测试助手", "birthday": "2026-11-27"},
                "user": {"name": "维护员", "accounts": [{"platform": "qq", "id": "owner"}]},
                "persona": {"immutable": "温和。"},
            }
        ),
        config=config,
        permissions=PermissionChecker(stop) if levels is None else PermissionChecker(stop, levels),
        emergency_stop=stop,
        inbox_store=store,
        people=people,
    )
    sent: list[OutgoingMessage] = []

    def send(message: OutgoingMessage) -> None:
        sent.append(message)
        if reject_first and len(sent) == 1:
            raise RuntimeError("合成通道同步拒绝")

    heart.attach_channel("qq", send, confirms_delivery=confirms_delivery)
    timeline.open()
    try:
        if people is not None:
            people.open()
            people.ensure_user("维护员", [("qq", "owner")])
            friend = people.meet("qq", "friend")
            timeline.append(
                "special_contact_changed",
                "添加特别关心。",
                ActorType.ME,
                metadata={"person_id": friend.id, "add": True},
            )
        heart.wake_up()
        yield heart, store, clock, sent
    finally:
        if organs.wait is not None:
            organs.wait.set()
        await heart.shut_down()
        if people is not None:
            people.close()
        timeline.close()


def active_inbox(heart: Heartbeat) -> InboxAttention:
    inbox = heart._platform_inbox
    assert inbox is not None
    return inbox


async def finish_round(heart: Heartbeat) -> None:
    await heart.beat()
    await heart.wait_for_thought()
    await heart.beat()


async def _open_residence(heart: Heartbeat, group: str = "current") -> None:
    """先打开空会话，独立验证已有驻留的交接、续期和失效。"""
    inbox = active_inbox(heart)
    key = ConversationKey("qq", "bot", "group", group)
    await inbox.read_selection(InboxSelection(key, 1), now=heart._clock.now(), allow_empty=True)
    assert inbox.active_conversation == key


def immediate_config(**fields: object) -> HeartbeatConfig:
    return HeartbeatConfig.model_validate(
        {
            "message_debounce_mode": "off",
            "planner_message_steering": False,
            "typing_delay_enabled": False,
            **fields,
        }
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("stay", [True, False], ids=["wait", "stop"])
async def test_residence_starts_only_on_explicit_review_wait(tmp_path: Path, stay: bool) -> None:
    organs = Organs()
    organs.stay = stay
    async with running_heart(tmp_path, immediate_config(), organs, confirms_delivery=True) as (
        heart,
        store,
        clock,
        sent,
    ):
        current = save(store, "current", "入场", mentioned=True)
        heart.on_inbox_message(current)
        await finish_round(heart)
        inbox = active_inbox(heart)
        assert inbox.residence is None and len(organs.plans) == 1
        assert sent[0].confirm_delivery
        sent[0].confirm_delivery()
        await finish_round(heart)
        assert len(organs.plans) == 2 and is_reply_review(organs.plans[-1])
        assert inbox.active_conversation == (current.conversation if stay else None)
        assert inbox.deadline == (clock.now() + WINDOW if stay else None)
        assert bool(heart._navigation.conversation_wait) == stay


@pytest.mark.asyncio
async def test_maintenance_records_resident_reply_interruption_once(tmp_path: Path) -> None:
    organs = Organs()
    async with running_heart(tmp_path, immediate_config(), organs) as (heart, store, _, sent):
        await _open_residence(heart)
        heart.on_inbox_message(save(store, "current", "入场", mentioned=True))
        await finish_round(heart)
        [first] = sent
        organs.wait = asyncio.Event()
        message = save(store, "current", "暂停前的消息")
        heart.on_inbox_message(message)
        await heart.beat()
        await asyncio.wait_for(organs.entered.wait(), timeout=2)
        thought = heart._thought
        assert thought is not None and thought.round_trace is not None
        residence = active_inbox(heart).residence
        assert residence is not None and thought.replying_to[-1].residence is residence

        heart.set_maintenance_paused(True)
        assert heart._maintenance_task is thought.task and thought.task.cancelling() == 1
        with pytest.raises(asyncio.CancelledError):
            await thought.task
        heart.set_maintenance_paused(False)
        await heart.beat()
        await heart.flush_channel_records()
        assert sent == [first] and not heart._unanswered and len(organs.plans) == 2
        [interrupted] = heart._timeline.query(TimelineQuery(event_type=EVENT_PLANNING_INTERRUPTED))
        assert interrupted.metadata["round_id"] == thought.round_trace.id
        assert interrupted.content == "维护暂停时取消本批回复，未投递。"


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [True, False])
async def test_mention_pull_summary_has_no_content(tmp_path: Path, enabled: bool) -> None:
    organs = Organs()
    config = immediate_config(mention_pull_enabled=enabled, priority_handoff_enabled=False)
    async with running_heart(tmp_path, config, organs, confirms_delivery=True) as (
        heart,
        store,
        clock,
        sent,
    ):
        heart.set_inbox_route_filter(lambda key: key.recipient_id != "excluded")
        heart.on_inbox_message(save(store, "current", "入场", mentioned=True))
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        assert len(organs.plans) == 1 and "收件箱动态" not in organs.plans[0].prompt
        assert sent[0].confirm_delivery
        sent[0].confirm_delivery()
        await finish_round(heart)
        assert is_reply_review(organs.plans[-1])

        heart.on_inbox_message(save(store, "current", "继续聊天"))
        for group, count in (("first", 3), ("second", 2), ("third", 1), ("fourth", 1)):
            for offset in range(count):
                heart.on_inbox_message(
                    save(store, group, f"私密原文 {offset}", mentioned=True, sender="sender-secret")
                )
        save(store, "excluded", "范围外原文", mentioned=True)
        await heart.beat()
        await heart.wait_for_thought()
        assert len(organs.plans) == 3
        prompt = organs.plans[-1].prompt
        assert "继续聊天" in prompt
        assert all(text not in prompt for text in ("私密原文", "sender-secret", "会话 excluded"))
        assert "【当前界面】" in prompt
        if enabled:
            assert '群"会话 first" 点名 3 条' in prompt
            assert '群"会话 second" 点名 2 条' in prompt
            assert '群"会话 third" 点名 1 条' in prompt
            assert "另有 1 个会话" in prompt and "会话 fourth" not in prompt
            assert "当前会话最近 5 分钟有 2 条新消息" in prompt
        else:
            assert "收件箱动态" not in prompt
        await heart.beat()
        records = heart._timeline.query(TimelineQuery(event_type="reply_reference"))
        metadata = records[-1].metadata
        assert "residence_deadline" not in records[0].metadata
        assert metadata["residence_deadline"] == (clock.now() + WINDOW).isoformat()
        if enabled:
            assert metadata["mention_pull"] == {
                "conversations": [
                    {"name": "会话 first", "count": 3},
                    {"name": "会话 second", "count": 2},
                    {"name": "会话 third", "count": 1},
                ],
                "others": 1,
            }
        else:
            assert "mention_pull" not in metadata


@pytest.mark.asyncio
async def test_mention_pull_planner_can_leave_or_stay(tmp_path: Path) -> None:
    organs = Organs()
    config = immediate_config(priority_handoff_enabled=False)
    async with running_heart(tmp_path, config, organs) as (heart, store, _, sent):
        await _open_residence(heart)
        current = save(store, "current", "入场", mentioned=True)
        heart.on_inbox_message(current)
        await finish_round(heart)
        inbox = active_inbox(heart)
        assert inbox.active_conversation == current.conversation

        other = save(store, "other", "别群点名", mentioned=True)
        heart.on_inbox_message(other)
        await heart.beat()
        assert heart._thought is None and inbox.active_conversation == current.conversation
        assert store.list_unread(other.conversation) == []
        for text in ("第一轮继续", "第二轮继续"):
            heart.on_inbox_message(save(store, "current", text))
            await finish_round(heart)
            assert '群"会话 other" 点名 1 条' in organs.plans[-1].prompt
            assert inbox.active_conversation == current.conversation
            assert all(
                message.route and message.route.recipient_id == "current" for message in sent
            )

        organs.stay = organs.reply = False
        heart.on_inbox_message(save(store, "current", "这一轮聊完"))
        await finish_round(heart)
        assert '群"会话 other" 点名 1 条' in organs.plans[-1].prompt
        assert inbox.active_conversation is None
        await finish_round(heart)
        assert "别群点名" in organs.plans[-1].prompt and "收件箱动态" not in organs.plans[-1].prompt
        assert sent[-1].route and sent[-1].route.recipient_id == "other"


@pytest.mark.asyncio
@pytest.mark.parametrize("summary", [True, False])
async def test_priority_conversations_run_before_queued_followup(
    tmp_path: Path, summary: bool
) -> None:
    organs = Organs()
    config = immediate_config(
        mention_pull_enabled=summary,
        inbox_residence_seconds=0,
    )
    async with running_heart(tmp_path, config, organs, special_contact=True) as (
        heart,
        store,
        _,
        sent,
    ):
        await _open_residence(heart)
        current = save(store, "current", "入场", mentioned=True)
        heart.on_inbox_message(current)
        await finish_round(heart)
        inbox = active_inbox(heart)
        residence = inbox.residence
        assert residence is not None and inbox.deadline is None

        organs.wait = asyncio.Event()
        heart.on_inbox_message(save(store, "current", "当前正在谈"))
        await heart.beat()
        await asyncio.wait_for(organs.entered.wait(), timeout=2)
        thought = heart._thought
        assert thought is not None
        heart.on_inbox_message(save(store, "mention-first", "先到的点名", mentioned=True))
        heart.on_inbox_message(save(store, "special", "特别关心正文", sender="friend"))
        heart.on_inbox_message(save(store, "owner-group", "绑定用户正文", sender="owner"))
        heart.on_inbox_message(
            save(store, "special", "两种条件都满足", sender="friend", mentioned=True)
        )
        heart.on_inbox_message(
            save(store, "other", "伪造维护员", sender="forged", trust=TrustLevel.VERIFIED_USER)
        )
        heart.on_inbox_message(
            save(store, "other", "未认证账号", sender="owner", trust=TrustLevel.UNVERIFIED)
        )
        await heart.beat()
        assert heart._thought is thought and not thought.task.cancelling()
        assert inbox.residence is residence
        heart.on_inbox_message(save(store, "current", "回原群继续一轮"))
        await heart.beat()
        organs.wait.set()
        await heart.wait_for_thought()
        await heart.beat()
        for _ in range(4):
            await finish_round(heart)
        assert [message.route.recipient_id for message in sent if message.route] == [
            "current",
            "current",
            "owner-group",
            "mention-first",
            "special",
            "current",
        ]
        assert "回原群继续一轮" in organs.plans[-1].prompt
        for text in ("先到的点名", "特别关心正文", "绑定用户正文"):
            assert text not in organs.plans[1].prompt
        assert inbox.active_conversation == current.conversation


@pytest.mark.asyncio
async def test_bound_account_waits_before_any_residence_exists(tmp_path: Path) -> None:
    organs = Organs()
    async with running_heart(tmp_path, immediate_config(), organs, special_contact=True) as (
        heart,
        store,
        _,
        sent,
    ):
        organs.wait = asyncio.Event()
        heart.on_inbox_message(save(store, "current", "本轮尚未驻留", mentioned=True))
        await heart.beat()
        await asyncio.wait_for(organs.entered.wait(), timeout=2)
        assert active_inbox(heart).residence is None
        thought = heart._thought
        assert thought is not None and not thought.task.cancelling()

        owner = save(store, "owner-group", "绑定账号的群来信", sender="owner")
        heart.on_inbox_message(owner)
        assert not thought.task.cancelling()
        organs.wait.set()
        await finish_round(heart)
        await finish_round(heart)
        assert "绑定账号的群来信" in organs.plans[-1].prompt
        system, *dialogue = assemble_messages(organs.plans[-1])
        assert "不是你的用户" in system["content"] and "qq:owner" in system["content"]
        assert all("不是你的用户" not in message["content"] for message in dialogue)
        assert [message.route.recipient_id for message in sent if message.route] == [
            "current",
            "owner-group",
        ]


@pytest.mark.asyncio
@pytest.mark.parametrize("origin_status", ["valid", "revoked", "expired", "halted"])
async def test_priority_handoff_waits_for_last_segment_receipt(
    tmp_path: Path, origin_status: str
) -> None:
    organs = Organs()
    organs.response = "原会话的第一段。///原会话的第二段。"
    config = immediate_config(
        typing_delay_enabled=True, typing_jitter_min_seconds=10, typing_jitter_max_seconds=10
    )
    async with running_heart(tmp_path, config, organs, confirms_delivery=True) as (
        heart,
        store,
        clock,
        sent,
    ):
        await _open_residence(heart)
        current = save(store, "current", "分段回复", mentioned=True)
        heart.on_inbox_message(current)
        await finish_round(heart)
        assert [message.content for message in sent] == ["原会话的第一段。"]
        owner = save(store, "owner-group", "紧急来信", sender="owner")
        heart.on_inbox_message(owner)
        await heart.beat()
        assert len(organs.plans) == 1
        assert sent[0].confirm_delivery is not None
        sent[0].confirm_delivery()
        clock.advance(timedelta(seconds=30))
        await heart.beat()
        assert [message.content for message in sent] == ["原会话的第一段。", "原会话的第二段。"]
        assert len(organs.plans) == 1
        assert sent[1].confirm_delivery is not None
        sent[1].confirm_delivery()

        organs.response = "紧急消息已收到。"
        await finish_round(heart)
        assert [message.route.recipient_id for message in sent if message.route] == [
            "current",
            "current",
            "owner-group",
        ]
        if origin_status == "revoked":
            heart.set_inbox_route_filter(lambda key: key != current.conversation)
        elif origin_status == "expired":
            clock.advance(WINDOW)
        elif origin_status == "halted":
            assert heart.halt("紧急停止测试")
        assert sent[2].confirm_delivery is not None
        organs.stay = None
        sent[2].confirm_delivery()
        await heart.beat()
        if origin_status != "halted":
            assert active_inbox(heart).active_conversation == owner.conversation
            assert active_inbox(heart).has_suspended and heart.is_thinking
            await heart.wait_for_thought()
            assert len(organs.plans) == 3 and is_reply_review(organs.plans[-1])
            await heart.beat()
        else:
            assert len(organs.plans) == 2
        assert len(sent) == 3 and not active_inbox(heart).has_suspended
        assert active_inbox(heart).active_conversation == (
            current.conversation if origin_status == "valid" else None
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("after_receipt", ["stop", "revoked", "new_owner", "expired"])
async def test_handoff_review_yields_before_restoring_original(
    tmp_path: Path, after_receipt: str
) -> None:
    organs = Organs()
    organs.stay = None
    async with running_heart(tmp_path, immediate_config(), organs, confirms_delivery=True) as (
        heart,
        store,
        clock,
        sent,
    ):
        await _open_residence(heart)
        inbox = active_inbox(heart)
        original, deadline = inbox.residence, inbox.deadline
        priority = save(store, "priority", "优先来信", mentioned=True)
        heart.on_inbox_message(priority)
        await finish_round(heart)
        assert len(sent) == len(organs.plans) == 1
        assert inbox.active_conversation == priority.conversation and inbox.has_suspended
        assert sent[0].confirm_delivery
        sent[0].confirm_delivery()
        await heart.flush_channel_records()
        assert heart._navigation.pending_entry is not None
        if after_receipt == "revoked":
            heart.set_inbox_route_filter(lambda key: key != priority.conversation)
        elif after_receipt == "new_owner":
            heart.on_inbox_message(save(store, "third", "后到的用户来信", sender="owner"))
            organs.reply = False
        elif after_receipt == "expired":
            clock.advance(WINDOW)
        else:
            clock.advance(timedelta(seconds=2))
        await heart.beat()
        if after_receipt == "stop":
            assert inbox.active_conversation == priority.conversation and inbox.has_suspended
            await heart.wait_for_thought()
            _, review = organs.plans
            assert is_reply_review(review)
            tools = {tool.name for tool in review.tools}
            assert "stop" in tools and not {"wait", "leave_conversation"} & tools
            await heart.beat()
        elif after_receipt == "new_owner":
            assert inbox.active_conversation == ConversationKey("qq", "bot", "group", "third")
            assert inbox.has_suspended
            await heart.wait_for_thought()
            _, fresh = organs.plans
            assert not is_reply_review(fresh) and "后到的用户来信" in fresh.prompt
            await heart.beat()
        else:
            assert len(organs.plans) == 1
        assert not inbox.has_suspended and len(sent) == 1
        assert heart._navigation.conversation_wait is None
        assert heart._navigation.pending_entry is heart._navigation.continuation is None
        if after_receipt == "expired":
            assert inbox.active_conversation is None
        else:
            assert inbox.residence is original and inbox.deadline == deadline


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["valid", "revoked"])
async def test_nested_handoff_restores_original_residences_in_lifo_order(
    tmp_path: Path, status: str
) -> None:
    async with running_heart(tmp_path, immediate_config(), Organs()) as (heart, store, clock, _):
        await _open_residence(heart, "first")
        first = save(store, "first", "第一会话", mentioned=True)
        heart.on_inbox_message(first)
        await finish_round(heart)
        inbox = active_inbox(heart)
        first_residence = inbox.residence
        assert first_residence is not None
        first_started, first_deadline = inbox.residence_started_at, inbox.deadline

        clock.advance(timedelta(seconds=30))
        second = save(store, "second", "第二会话", mentioned=True)
        second_residence = inbox.handoff(second.conversation)
        second_started, second_deadline = inbox.residence_started_at, inbox.deadline

        clock.advance(timedelta(seconds=30))
        third = save(store, "third", "第三会话", mentioned=True)
        inbox.handoff(third.conversation)
        eligibility_checks: list[ConversationKey] = []
        discarded: list[InboxResidence] = []

        def allows(key: ConversationKey) -> bool:
            eligibility_checks.append(key)
            return status != "revoked" or key != second.conversation

        inbox.allows = allows
        inbox.interrupt()
        inbox.resume_suspended(inbox.allows, discarded.append)
        if status == "valid":
            assert inbox.residence is second_residence
            assert inbox.residence_started_at == second_started
            assert inbox.deadline == second_deadline
            assert eligibility_checks == [second.conversation]
            inbox.interrupt()
            inbox.resume_suspended(inbox.allows, discarded.append)

        assert inbox.residence is first_residence
        assert inbox.residence_started_at == first_started
        assert inbox.deadline == first_deadline
        assert eligibility_checks == [second.conversation, first.conversation]
        assert discarded == ([second_residence] if status == "revoked" else [])

        previous = inbox.residence, inbox.residence_started_at, inbox.deadline
        checked, removed = eligibility_checks.copy(), discarded.copy()
        inbox.resume_suspended(inbox.allows, discarded.append)
        assert (inbox.residence, inbox.residence_started_at, inbox.deadline) == previous
        assert eligibility_checks == checked and discarded == removed

        _resume_conversation(heart, inbox)
        assert inbox.residence is previous[0]


@pytest.mark.asyncio
async def test_all_expired_suspended_residences_leave_no_active_residence(
    tmp_path: Path,
) -> None:
    clock, inbox = make_attention(tmp_path, immediate_config(inbox_residence_seconds=180))
    first = save(inbox.store, "first", "原会话")
    source = TimelineRecord(
        id=1,
        timestamp=clock.now(),
        actor_type=ActorType.PERSON,
        event_type="message",
        visibility=VisibilityScope.GROUP,
    )
    await inbox.apply_plan(
        Plan(True, "回应", None, "", stay_in_conversation=True),
        first.perception,
        source,
        now=clock.now(),
    )
    first_residence = inbox.residence
    assert first_residence is not None

    second = save(inbox.store, "second", "临时会话")
    inbox.handoff(second.conversation)
    deadline = inbox.deadline
    assert deadline is not None
    inbox.interrupt()
    discarded: list[InboxResidence] = []

    assert inbox.deadline is None
    clock.advance(deadline - clock.now())
    inbox.resume_suspended(lambda _key: True, discarded.append)

    assert discarded == [first_residence]
    assert inbox.residence is None
    assert inbox.active_conversation is None and inbox.deadline is None


@pytest.mark.asyncio
async def test_empty_suspended_resume_does_not_interrupt_current_residence(tmp_path: Path) -> None:
    clock, inbox = make_attention(tmp_path)
    first = save(inbox.store, "first", "当前会话")
    await inbox.read_selection(InboxSelection(first.conversation, 1), now=clock.now())
    residence = inbox.residence
    started_at, deadline = inbox.residence_started_at, inbox.deadline
    assert residence is not None

    inbox.resume_suspended(inbox.allows, lambda _residence: None)

    assert not inbox.has_suspended
    assert inbox.residence is residence
    assert inbox.residence_started_at == started_at and inbox.deadline == deadline
    assert inbox.active_conversation == first.conversation


@pytest.mark.asyncio
async def test_priority_handoff_returns_when_planner_stays_silent(tmp_path: Path) -> None:
    organs = Organs()
    async with running_heart(tmp_path, immediate_config(), organs) as (heart, store, _, sent):
        await _open_residence(heart)
        current = save(store, "current", "原会话来信", mentioned=True)
        heart.on_inbox_message(current)
        await finish_round(heart)
        organs.reply = False
        priority = save(store, "priority", "另一会话的点名", mentioned=True)
        heart.on_inbox_message(priority)
        await finish_round(heart)
        assert "另一会话的点名" in organs.plans[-1].prompt
        assert [message.route.recipient_id for message in sent if message.route] == ["current"]
        assert active_inbox(heart).active_conversation == current.conversation


@pytest.mark.asyncio
@pytest.mark.parametrize("interrupt", ["bound_user", "emergency_stop"])
async def test_slow_draft_write_does_not_delay_delivery_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, interrupt: str
) -> None:
    async with running_heart(tmp_path, immediate_config(), Organs()) as (heart, store, _, sent):
        timeline = heart._timeline
        loop = asyncio.get_running_loop()
        loop_thread = get_ident()
        started = asyncio.Event()
        release = Event()
        original_write = timeline._write_record

        def slow_draft(
            listener_loop: asyncio.AbstractEventLoop | None,
            timestamp: datetime,
            event_type: str,
            content: str,
            actor_type: ActorType,
            *args: Any,
            **kwargs: Any,
        ) -> TimelineRecord:
            if event_type == "message" and actor_type is ActorType.ME:
                assert get_ident() != loop_thread
                loop.call_soon_threadsafe(started.set)
                assert release.wait(timeout=5)
            return original_write(
                listener_loop, timestamp, event_type, content, actor_type, *args, **kwargs
            )

        monkeypatch.setattr(timeline, "_write_record", slow_draft)
        heart.on_inbox_message(save(store, "current", "等待回复", mentioned=True))
        await heart.beat()
        await heart.wait_for_thought()
        settling = asyncio.create_task(heart.beat())
        try:
            async with asyncio.timeout(2):
                await started.wait()
                assert await timeline.async_query(TimelineQuery(event_type="reply_reference"))
                assert not settling.done()
                if interrupt == "bound_user":
                    owner = await asyncio.to_thread(save, store, "next", "换一会儿", sender="owner")
                    heart.on_inbox_message(owner)
                else:
                    assert heart.halt("不投递旧回复")
        finally:
            release.set()
            await settling
        assert [message.route.recipient_id for message in sent if message.route] == (
            ["current"] if interrupt == "bound_user" else []
        )


@pytest.mark.asyncio
async def test_priority_read_keeps_messages_beyond_the_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    organs = Organs()
    organs.stay = False
    async with running_heart(tmp_path, immediate_config(), organs) as (heart, store, _, _):
        first = save(store, "current", "第一条提及", mentioned=True)
        save(store, "current", "快照里的普通来信")
        heart.on_inbox_message(first)
        loop = asyncio.get_running_loop()
        started = asyncio.Event()
        release = Event()
        original_list = store.attention_queries.list_attention_unread

        def slow_read(*args: Any, **kwargs: Any) -> list[InboxMessage]:
            rows = original_list(*args, **kwargs)
            loop.call_soon_threadsafe(started.set)
            assert release.wait(timeout=5)
            return rows

        monkeypatch.setattr(store.attention_queries, "list_attention_unread", slow_read)
        reading = asyncio.create_task(heart.beat())
        try:
            await asyncio.wait_for(started.wait(), timeout=2)
            late = await asyncio.to_thread(save, store, "current", "迟到的提及", mentioned=True)
            heart.on_inbox_message(late)
        finally:
            release.set()
            await reading
        assert [row.id for row in store.list_unread(first.conversation)] == [late.id]
        await heart.wait_for_thought()
        await heart.beat()
        await heart.wait_for_thought()
        assert "迟到的提及" in organs.plans[-1].prompt
        assert store.list_unread(first.conversation) == []


@pytest.mark.asyncio
async def test_quote_without_mention_keeps_legacy_idle_switch(tmp_path: Path) -> None:
    organs = Organs()
    async with running_heart(tmp_path, immediate_config(), organs) as (heart, store, _, sent):
        await _open_residence(heart)
        heart.on_inbox_message(save(store, "current", "入场", mentioned=True))
        await finish_round(heart)
        store.add_delivered(
            Perception(
                "qq",
                "bot",
                "旧回复",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "other", "old-reply"),
            ),
            sender_name="测试助手",
        )
        quote = save(store, "other", "只引用旧答复", quote="old-reply")
        assert not quote.perception.mentioned
        heart.on_inbox_message(quote)
        await finish_round(heart)
        assert sent[-1].route and sent[-1].route.recipient_id == "other"
        assert "收件箱动态" not in organs.plans[-1].prompt


@pytest.mark.asyncio
async def test_idle_expiry_does_not_cut_active_thought(tmp_path: Path) -> None:
    organs = Organs()
    config = immediate_config(planner_message_steering=True)
    async with running_heart(tmp_path, config, organs) as (heart, store, clock, _):
        await _open_residence(heart)
        current = save(store, "current", "入场", mentioned=True)
        heart.on_inbox_message(current)
        await finish_round(heart)
        inbox = active_inbox(heart)
        residence = inbox.residence
        assert residence is not None
        organs.reply = False
        organs.wait = asyncio.Event()

        heart.on_inbox_message(save(store, "current", "慢规划"))
        await heart.beat()
        await asyncio.wait_for(organs.entered.wait(), timeout=2)
        thought = heart._thought
        assert thought is not None
        deadline = inbox.deadline
        clock.advance(WINDOW)
        heart.on_inbox_message(save(store, "other", "别群点名", mentioned=True))
        await heart.beat()
        assert heart._thought is thought and not thought.task.cancelling()
        assert inbox.active_conversation == current.conversation and inbox.deadline == deadline
        assert len(organs.plans) == 2

        organs.stay = None
        organs.wait.set()
        await heart.wait_for_thought()
        await heart.beat()
        assert inbox.active_conversation is None and inbox.deadline is None
        await heart.wait_for_thought()
        assert len(organs.plans) == 3 and "别群点名" in organs.plans[-1].prompt


@pytest.mark.asyncio
async def test_window_expires_into_immediate_selection(tmp_path: Path) -> None:
    class SelectOther(Organs):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") == "lobby":
                if not request.tool_history:
                    query = ToolCall("qq_list_conversations", "list", {"kind": "group"})
                    return OrganResponse("planner", "", tool_calls=(query,))
                page = request.prompt.split("【当前页面信息】")[1].split("【本轮触发原因】")[0]
                assert "会话 other [group] (other)" in page
                [listing] = request.tool_history
                assert listing.calls[0].call_id == "list"
                assert listing.results[0].content == "已打开页面，内容见当前页面信息。"
                self.selections += 1
                action = ToolCall(
                    "enter_conversation",
                    "open",
                    {
                        "platform": "qq",
                        "kind": "group",
                        "recipient_id": "other",
                    },
                )
                return OrganResponse("planner", "", tool_calls=(action,))
            return await super().call(request)

    async def empty_roster() -> list[tuple[str, str]]:
        return []

    organs = SelectOther()
    config = immediate_config(unified_lobby_wakeup_enabled=False)
    async with running_heart(tmp_path, config, organs) as (heart, store, clock, _):
        heart._navigation.register_qq("bot", empty_roster, empty_roster)
        await _open_residence(heart)
        current = save(store, "current", "入场", mentioned=True)
        heart.on_inbox_message(current)
        await finish_round(heart)
        inbox = active_inbox(heart)
        waiting = save(store, "other", "等会儿再看")
        clock.advance(WINDOW - timedelta(seconds=1))
        await heart.beat()
        assert await heart.seconds_until_next_beat() == 1
        assert inbox.active_conversation == current.conversation
        clock.advance(timedelta(seconds=1))
        await heart.beat()
        await heart.wait_for_thought()
        assert organs.selections == 1 and inbox.active_conversation is None
        await heart.beat()
        assert inbox.active_conversation == waiting.conversation


@pytest.mark.asyncio
async def test_planner_leave_stops_new_batches_and_finishes_segments(tmp_path: Path) -> None:
    organs = Organs()
    config = immediate_config(
        typing_delay_enabled=True,
        typing_jitter_min_seconds=10,
        typing_jitter_max_seconds=10,
    )
    async with running_heart(tmp_path, config, organs, confirms_delivery=True) as (
        heart,
        store,
        clock,
        sent,
    ):
        current = save(store, "current", "入场", mentioned=True)
        heart.on_inbox_message(current)
        await finish_round(heart)
        assert sent[0].confirm_delivery is not None
        sent[0].confirm_delivery()
        await finish_round(heart)
        assert is_reply_review(organs.plans[-1])

        organs.response = "留下第一段///留下第二段"
        heart.on_inbox_message(save(store, "current", "离开前最后一轮"))
        await finish_round(heart)
        assert [item.content for item in sent] == ["收到。", "留下第一段"]

        organs.stay = False
        organs.reply = False
        heart.on_inbox_message(save(store, "current", "现在退出"))
        await finish_round(heart)
        assert active_inbox(heart).active_conversation is None
        assert len(organs.plans) == 4

        organs.stay = True
        organs.reply = True
        ignored = save(store, "current", "不再开批")
        heart.on_inbox_message(ignored)
        heart.on_inbox_message(save(store, "other", "下一会话", mentioned=True))
        await heart.beat()
        assert [item.content for item in sent] == ["收到。", "留下第一段"]

        clock.advance(timedelta(seconds=30))
        await heart.beat()
        assert heart._thought is None
        assert [item.content for item in sent] == ["收到。", "留下第一段"]
        first = sent[1]
        assert first.can_deliver is not None and first.can_deliver()
        assert first.confirm_delivery is not None
        first.confirm_delivery()
        await heart.beat()
        assert [item.content for item in sent] == ["收到。", "留下第一段", "留下第二段"]
        second = sent[2]
        assert second.can_deliver is not None and second.can_deliver()
        assert second.confirm_delivery is not None
        second.confirm_delivery()
        await finish_round(heart)
        assert len(organs.plans) == 5 and "下一会话" in organs.plans[-1].prompt
        assert "不再开批" not in organs.plans[-1].prompt
        assert ignored.perception.route is not None
        assert store.find_platform_message(
            ignored.conversation, ignored.perception.route.message_id
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("result", ["accepted", "rejected", "sync_rejected", "no_receipt"])
async def test_reply_delivery_renews_window_only_on_success(tmp_path: Path, result: str) -> None:
    organs = Organs()
    config = immediate_config()
    async with running_heart(
        tmp_path,
        config,
        organs,
        confirms_delivery=result != "no_receipt",
        reject_first=result == "sync_rejected",
    ) as (heart, store, clock, sent):
        await _open_residence(heart)
        current = save(store, "current", "入场", mentioned=True)
        heart.on_inbox_message(current)
        await finish_round(heart)
        inbox = active_inbox(heart)
        assert inbox.deadline == clock.now() + WINDOW
        clock.advance(WINDOW)
        await heart.beat()
        if result in {"sync_rejected", "no_receipt"}:
            assert inbox.active_conversation is None
            return
        assert inbox.active_conversation == current.conversation
        assert inbox.deadline == clock.now()
        if result == "accepted":
            assert sent[0].confirm_delivery is not None
            sent[0].confirm_delivery()
            await heart.beat()
            assert inbox.deadline == clock.now() + WINDOW
        else:
            assert sent[0].report_delivery_failure is not None
            sent[0].report_delivery_failure("合成平台拒收")
            await heart.beat()
            assert inbox.active_conversation is None


@pytest.mark.asyncio
@pytest.mark.parametrize("revocation", ["route", "permission", "stop"])
async def test_residence_ends_immediately_when_access_is_lost(
    tmp_path: Path, revocation: str
) -> None:
    organs = Organs()
    levels = {
        ACTION_CALL_ORGAN: PermissionLevel.ROUTINE,
        ACTION_REPLY_TO_USER: PermissionLevel.ROUTINE,
    }
    async with running_heart(tmp_path, immediate_config(), organs, levels=levels) as (
        heart,
        store,
        clock,
        _,
    ):
        await _open_residence(heart)
        current = save(store, "current", "入场", mentioned=True)
        heart.on_inbox_message(current)
        await finish_round(heart)
        inbox = active_inbox(heart)
        assert inbox.active_conversation == current.conversation
        if revocation == "route":
            heart.set_inbox_route_filter(lambda _: False)
        elif revocation == "permission":
            levels[ACTION_CALL_ORGAN] = PermissionLevel.FORBIDDEN
        else:
            assert heart._emergency_stop.engage("合成急停")
        await heart.beat()
        assert inbox.residence is None and inbox.deadline is None
        assert clock.now() < current.timestamp + WINDOW


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status", ["valid", "quiet", "expired", "revoked", "disabled", "unverified"]
)
async def test_cl01_lifecycle(tmp_path: Path, status: str) -> None:
    organs = Organs()
    organs.response = "第一段。///第二段。"
    config = immediate_config(
        typing_delay_enabled=True,
        typing_jitter_min_seconds=4,
        typing_jitter_max_seconds=4,
        priority_handoff_enabled=status != "disabled",
    )
    async with running_heart(tmp_path, config, organs, confirms_delivery=True) as (
        heart,
        store,
        clock,
        sent,
    ):
        heart.attach_channel("web", sent.append, confirms_delivery=True)
        await _open_residence(heart)
        current = save(store, "current", "原会话", mentioned=True)
        heart.on_inbox_message(current)
        await finish_round(heart)
        inbox = active_inbox(heart)
        original = inbox.residence
        assert original and inbox.active_conversation == current.conversation
        assert heart.submit(
            Perception(
                "web",
                "local",
                "网页来信",
                VisibilityScope.USER_ONLY,
                TrustLevel.UNVERIFIED if status == "unverified" else TrustLevel.VERIFIED_USER,
            )
        )
        await heart.beat()
        assert len(organs.plans) == 1
        assert sent[0].confirm_delivery
        sent[0].confirm_delivery()
        clock.advance(timedelta(seconds=30))
        await heart.beat()
        assert [msg.channel for msg in sent] == ["qq", "qq"]
        assert len(organs.plans) == 1
        assert sent[1].confirm_delivery
        sent[1].confirm_delivery()
        organs.stay = None
        organs.response = "已收到。"
        if status in ("disabled", "unverified"):
            await heart.beat()
            if status == "unverified":
                # 未认证来信不抢占当前群聊的送达复查。
                await heart.wait_for_thought()
                assert len(organs.plans) == 2 and is_reply_review(organs.plans[-1])
                assert "网页来信" not in organs.plans[-1].prompt
                await heart.beat()
            assert not heart.is_thinking and not inbox.has_suspended
            assert inbox.active_conversation == current.conversation
            return
        if status != "quiet":
            heart.on_inbox_message(save(store, "current", "仍有群友继续讨论"))
        await finish_round(heart)
        assert len(organs.plans) == 2
        assert "网页来信" in organs.plans[-1].prompt
        assert [item.channel for item in sent] == ["qq", "qq", "web"]
        assert inbox.has_suspended and inbox.active_conversation is None
        deadline = clock.now() + WINDOW
        clock.advance(timedelta(seconds=5))
        await heart.beat()
        assert inbox.has_suspended and not heart.is_thinking
        if status == "revoked":
            heart.set_inbox_route_filter(lambda key: key != current.conversation)
        elif status == "expired":
            clock.advance(WINDOW)
        assert sent[-1].confirm_delivery
        sent[-1].confirm_delivery()
        await heart.beat()
        if status == "quiet":
            assert inbox.has_suspended and inbox.active_conversation is None
            await heart.wait_for_thought()
            assert len(organs.plans) == 3 and is_reply_review(organs.plans[-1])
            assert "已收到。" in organs.plans[-1].prompt
            await heart.beat()
        assert not inbox.has_suspended
        if status in ("valid", "quiet"):
            assert inbox.residence is original and inbox.deadline == deadline
        else:
            assert inbox.active_conversation is None


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["priority", "entry", "debounce", "resident"])
async def test_dq16_owner_overflow_retains_every_owner_once(tmp_path: Path, path: str) -> None:
    organs = Organs()
    organs.reply = False
    organs.stay = None
    config = immediate_config(working_memory_capacity=7, working_memory_retain=2)
    async with running_heart(tmp_path, config, organs) as (heart, store, clock, _):
        inbox = active_inbox(heart)
        room = "burst"
        key = ConversationKey("qq", "bot", "group", room)
        if path == "resident":
            save(store, room, "history")
            await inbox.read_selection(InboxSelection(key, 1), now=clock.now())
        owners = [save(store, room, f"owner-{n:02d}!", sender="owner") for n in range(53)]
        others = [save(store, room, f"rest-{n}", mentioned=n == 0) for n in range(16)]
        if path == "priority":
            for _ in range(3):
                await heart._take_inbox_priority(inbox)
                await heart._take_in_perceptions()
            assert not store.list_unread(key)
            assert [row.record.id for row in heart._unanswered] == [m.id for m in owners + others]
            for _ in range(12):
                if not heart._unanswered and not heart.is_thinking:
                    break
                await finish_round(heart)
            planned = []
            for request in organs.plans:
                identifiers = request.context["in_reply_to_inbox_ids"]
                assert len(identifiers) <= 7
                for row in owners:
                    if row.id in identifiers:
                        assert row.perception.content in request.prompt
                        planned.append(row.id)
            assert planned == [m.id for m in owners]
        else:
            readings = []
            for _ in range(10):
                if not store.list_unread(key):
                    break
                if path == "debounce":
                    rows = await inbox.debounce_messages(key)
                elif path == "entry" and not readings:
                    rows = await inbox.read_selection(InboxSelection(key, 3), now=clock.now())
                else:
                    rows = await inbox.active_messages(now=clock.now())
                assert 0 < len(rows) <= inbox.read_limit
                readings.extend(row.id for row in rows)
            assert not store.list_unread(key)
            assert readings == sorted(set(readings))
            assert readings[: len(owners)] == [m.id for m in owners]


@pytest.mark.asyncio
@pytest.mark.parametrize("mentions", [20, 21])
async def test_dq16_priority_rotation_and_late_arrival(tmp_path: Path, mentions: int) -> None:
    async with running_heart(tmp_path, immediate_config(), Organs()) as (heart, store, _, _):
        inbox = active_inbox(heart)
        addressed = [save(store, "burst", str(i), mentioned=True) for i in range(mentions)]
        recent = [save(store, "burst", str(i + mentions)) for i in range(15)]
        await heart._take_inbox_priority(inbox)
        got = [row.id for _, row in heart._pending if row]
        assert got == [row.id for row in addressed[-20:] + recent]
        assert not store.list_unread(addressed[0].conversation)
        for room in ("A", "B"):
            for n in range(21):
                save(store, room, f"{room}-{n}", mentioned=True)
        selected = (await inbox.priority_messages()).messages
        for room in ("A", "B"):
            assert [
                row.perception.content for row in selected if row.conversation.recipient_id == room
            ] == [f"{room}-{n}" for n in range(11, 21)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "phase",
    ["debounce", "all", "preparation", "empty-preparation", "dispatched", "expiry", "revoked"],
)
async def test_cl04_lifecycle(tmp_path: Path, phase: str, monkeypatch: pytest.MonkeyPatch) -> None:
    organs = Organs()
    organs.stay = None
    if phase == "dispatched":
        organs.wait = asyncio.Event()
    config = HeartbeatConfig(planner_message_steering=False, split_reply_enabled=False)
    async with running_heart(tmp_path, config, organs) as (heart, store, clock, sent):
        first = save(store, "current", "stale-secret", sender="owner")
        heart.on_inbox_message(first)
        await heart.beat()
        assert not sent and not organs.plans
        if phase == "expiry":
            clock.advance(timedelta(seconds=config.inbox_stale_message_seconds + 1))
        second = save(store, "current", "current-question", sender="visitor", mentioned=True)
        heart.on_inbox_message(second)
        key = first.conversation
        if phase in ("debounce", "all"):
            store.mark_recalled(key, "stale-secret")
            if phase == "all":
                store.mark_recalled(key, "current-question")
        elif phase in ("preparation", "empty-preparation"):
            build = heart._reply_job

            async def withdraw_during_build(batch: Any) -> Any:
                job = await build(batch)
                store.mark_recalled(key, "stale-secret")
                if phase == "empty-preparation":
                    store.mark_recalled(key, "current-question")
                return job

            monkeypatch.setattr(heart, "_reply_job", withdraw_during_build)
        elif phase == "revoked":
            heart.set_inbox_route_filter(lambda route: route != key)
        clock.advance(timedelta(seconds=10))
        await heart.beat()
        if phase == "dispatched":
            assert organs.wait is not None
            await asyncio.wait_for(organs.entered.wait(), timeout=3)
            store.mark_recalled(key, "stale-secret")
            organs.wait.set()
        for _ in range(3):
            await heart.wait_for_thought()
            await heart.beat()
        if phase in ("all", "revoked", "empty-preparation"):
            assert not organs.plans and not sent
            return
        [request] = organs.plans
        if phase == "dispatched":
            assert not sent
            return
        assert request.context["in_reply_to_inbox_ids"] == [second.id]
        if phase != "expiry":
            assert "stale-secret" not in request.prompt
        assert "current-question" in request.prompt
        [reply] = sent
        assert reply.route == second.perception.route


@pytest.mark.asyncio
@pytest.mark.parametrize("size", [1, 20])
async def test_admission_reads_are_batched(
    tmp_path: Path, size: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    organs = Organs()
    organs.reply = False
    organs.stay = None
    async with running_heart(tmp_path, immediate_config(), organs) as (heart, store, _, _):
        reads: list[tuple[tuple[ConversationKey, str], ...]] = []
        marks: list[tuple[int, ...]] = []
        find = store.find_platform_messages
        mark = store.async_mark_read

        def capture(
            keys: Iterable[tuple[ConversationKey, str]],
        ) -> dict[tuple[ConversationKey, str], InboxMessage]:
            batch = tuple(keys)
            reads.append(batch)
            return find(batch)

        async def confirm(ids: Iterable[int]) -> None:
            batch = tuple(ids)
            marks.append(batch)
            await mark(batch)

        monkeypatch.setattr(store, "find_platform_messages", capture)
        monkeypatch.setattr(store, "async_mark_read", confirm)
        rows = [save(store, "burst", f"msg-{n}", mentioned=True) for n in range(size)]
        await heart.beat()
        await heart.wait_for_thought()
        assert len(organs.plans) == 1
        assert marks == [tuple(row.id for row in rows)]
        batch = tuple((row.conversation, f"msg-{n}") for n, row in enumerate(rows))
        # 多条消息在组页前先复验一次，所有批次在调度前都要再复验。
        before_pages = [batch] if size > 1 else []
        # 两次组页和调度前的引用刷新各批读一遍原件。没有引用目标时空批不访问数据库。
        references = [batch, ()]
        assert reads == before_pages + references * 2 + [batch] + references
