"""D498. Resume only the owner of a fully confirmed reply."""

import asyncio
from pathlib import Path
from typing import Never

import pytest

from aureus.channels.qq import QQChannel, QQHeartbeatCallbacks
from aureus.common import InitiativeConfig, QQConfig
from aureus.heartbeat import OutgoingMessage
from aureus.heartbeat.events import (
    EVENT_REPLY_DECLINED,
    EVENT_REPLY_DELIVERED,
    EVENT_REPLY_DELIVERY_FAILED,
    EVENT_REPLY_REFERENCE,
)
from aureus.heartbeat.heartbeat_navigation import WEB_KEY
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage
from aureus.heartbeat.planner_navigation import EnterPlatformConversation
from aureus.heartbeat.platform_directory import PlatformConversationEntry
from aureus.heartbeat.qq_native_actions import QQNativePlatform
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.timeline import TimelineQuery
from tests.heartbeat.test_lobby_release_h05 import OTHER_KEY, _add_dm, _FollowupOrgans, _make_qq_env
from tests.heartbeat.test_residence import (
    Organs,
    finish_round,
    immediate_config,
    running_heart,
    save,
)

pytestmark = pytest.mark.asyncio


def _decision(first: bool) -> OrganResponse:
    action = (
        ToolCall("reply", "answer", {"monologue": "先回应。"})
        if first
        else ToolCall("stop", "done", {})
    )
    return OrganResponse("planner", "", tool_calls=(action,))


class _ReplyOnce(Organs):
    async def call(self, request: OrganRequest) -> OrganResponse:
        if request.context["task"] == "plan":
            self.plans.append(request)
            return _decision(len(self.plans) == 1)
        return await super().call(request)


@pytest.mark.parametrize("accepted", [True, False])
async def test_patrol_waits_for_last_receipt_without_residence(
    tmp_path: Path, accepted: bool
) -> None:
    organs = _ReplyOnce()
    organs.response = "第一段///第二段"
    config = immediate_config(
        inbox_idle_before_reading_seconds=0, short_reply_skip_split_max_chars=0
    )
    async with running_heart(tmp_path, config, organs, confirms_delivery=True) as (
        heart,
        store,
        _,
        sent,
    ):
        heart.on_inbox_message(save(store, "1", "你好", mentioned=True))
        await finish_round(heart)
        nav = heart._navigation
        current = nav.current
        generation = nav.window_generation
        assert current and not heart._residence_waiting_for_delivery()
        heart.on_inbox_message(save(store, "2", "普通未读"))
        await heart.beat()
        assert nav.current is current and not nav.pending_entry
        assert sent[0].confirm_delivery
        sent[0].confirm_delivery()
        await heart.beat()
        assert len(sent) == 2 and len(organs.plans) == 1
        assert nav.current is current and not nav.pending_entry
        final = sent[1]
        assert final.confirm_delivery and final.report_delivery_failure
        if accepted:
            final.confirm_delivery()
            final.confirm_delivery()
        else:
            final.report_delivery_failure("模拟未送达")
            final.confirm_delivery()
        await heart.flush_channel_records()
        delivered = heart._timeline.query(TimelineQuery(event_type=EVENT_REPLY_DELIVERED))
        failed = heart._timeline.query(TimelineQuery(event_type=EVENT_REPLY_DELIVERY_FAILED))
        assert sorted(row.metadata["segment"] for row in delivered) == ([1, 2] if accepted else [1])
        assert [row.metadata["segment"] for row in failed] == ([] if accepted else [2])
        assert nav.window_generation == generation
        assert (nav.pending_entry is not None) == accepted
        assert (nav.current is not None) == accepted
        if accepted:
            await heart.beat()
            await heart.wait_for_thought()
            assert len(organs.plans) == 2
            assert organs.plans[-1].tool_history[-1].calls[-1].call_id == "answer"
            assert heart._platform_inbox and heart._platform_inbox.active_conversation is None


@pytest.mark.parametrize(
    "limit", ["planner_max_rounds", "planner_max_total_calls", "planner_tool_budget_seconds"]
)
async def test_confirmed_reply_respects_exhausted_budget(
    tmp_path: Path, limit: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    organs = _ReplyOnce()
    config = immediate_config(**{limit: 1})
    if limit == "planner_tool_budget_seconds":
        times = iter((0.0, 1.0))
        monkeypatch.setattr("aureus.heartbeat.planner_tools.timing_now", lambda: next(times))
    async with running_heart(tmp_path, config, organs, confirms_delivery=True) as (
        heart,
        store,
        _,
        sent,
    ):
        heart.on_inbox_message(save(store, "1", "第一条", mentioned=True))
        await finish_round(heart)
        [message] = sent
        assert message.confirm_delivery
        nav = heart._navigation
        generation = nav.window_generation
        message.confirm_delivery()
        message.confirm_delivery()
        await heart.flush_channel_records()
        [delivered] = heart._timeline.query(TimelineQuery(event_type=EVENT_REPLY_DELIVERED))
        assert delivered.metadata["segment"] == 1
        assert nav.pending_entry and nav.continuation and nav.continuation.reviewing_reply
        assert nav.continuation.rounds == nav.continuation.calls == 1
        if limit == "planner_tool_budget_seconds":
            assert nav.continuation.tool_seconds == 1
        assert nav.window_generation == generation
        await finish_round(heart)
        assert nav.current is nav.pending_entry is nav.continuation is None
        assert len(organs.plans) == 2 and sent == [message]
        assert [tool.name for tool in organs.plans[-1].tools] == ["stop"]
        assert organs.plans[-1].tool_history[-1].calls[-1].call_id == "answer"


@pytest.mark.parametrize("preempt", ["same", "other", "clear", "revoked", "late"])
async def test_new_foreground_or_clear_retires_the_reply(tmp_path: Path, preempt: str) -> None:
    organs = _ReplyOnce()
    config = immediate_config()
    async with running_heart(tmp_path, config, organs, confirms_delivery=True) as (
        heart,
        store,
        _,
        sent,
    ):
        source = save(store, "1", "第一条", mentioned=True)
        heart.on_inbox_message(source)
        await finish_round(heart)
        nav = heart._navigation
        [message] = sent
        assert message.confirm_delivery
        if preempt == "late":
            # A same-key window can change hands even with no active thought.
            nav.current = nav.current
        message.confirm_delivery()
        await heart.flush_channel_records()
        if preempt == "late":
            assert nav.pending_entry is nav.continuation is None
            assert nav.current and nav.current.key == source.conversation
            return
        assert nav.pending_entry and nav.continuation
        if preempt == "clear":
            await nav.refresh_after_clear(source.conversation)
        elif preempt == "revoked":
            assert heart._platform_inbox
            heart._platform_inbox.allows = lambda _: False
        elif preempt in ("same", "other"):
            group = "1" if preempt == "same" else "2"
            heart.on_inbox_message(save(store, group, "新来信", mentioned=True))
        await finish_round(heart)
        await heart.wait_for_thought()
        assert nav.pending_entry is nav.continuation is None
        assert len(organs.plans) == (2 if preempt in ("same", "other") else 1)
        assert all(not request.tool_history for request in organs.plans)
        assert sent == [message]


@pytest.mark.parametrize("attention", [True, False])
@pytest.mark.parametrize("exhausted", [True, False])
async def test_same_window_new_mail_takes_precedence_when_permitted(
    tmp_path: Path, attention: bool, exhausted: bool
) -> None:
    organs = _ReplyOnce()
    config = immediate_config(
        inbox_attention_enabled=attention, planner_max_rounds=1 if exhausted else 3
    )
    async with running_heart(tmp_path, config, organs, confirms_delivery=True) as (
        heart,
        store,
        _,
        sent,
    ):
        original = save(store, "1", "先回复我", mentioned=True)
        heart.on_inbox_message(original)
        await finish_round(heart)
        [message] = sent
        assert message.confirm_delivery
        message.confirm_delivery()
        pending = save(store, "1", "还有一个问题")
        await finish_round(heart)
        assert len(organs.plans) == 2 and sent == [message]
        review = organs.plans[-1]
        assert bool(review.tool_history) == (not attention or not exhausted)
        if exhausted and not attention:
            assert [tool.name for tool in review.tools] == ["stop"]
        unread = store.latest_unread(original.conversation, 5)
        assert (pending in unread) != attention
        declined = heart._timeline.query(TimelineQuery(event_type=EVENT_REPLY_DECLINED))
        assert len(declined) == int(attention)
        if attention:
            assert "还有一个问题" in review.prompt
            if not exhausted:
                assert "上一条回复已送达。收到新消息。" in review.prompt
            assert "reply" in {tool.name for tool in review.tools}
        else:
            assert "回复已送达" in review.tool_history[-1].results[-1].content
            assert heart._platform_inbox and heart._platform_inbox.active_conversation is None


@pytest.mark.parametrize("action", ["own", "other", "revoked"])
async def test_delivered_qq_reply_can_recall_only_its_own_visible_message(
    tmp_path: Path, action: str
) -> None:
    class RecallOrgans(_ReplyOnce):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context["task"] == "plan" and len(self.plans) == 1:
                self.plans.append(request)
                assert "qq_recall" in {tool.name for tool in request.tools}
                assert request.tool_history[-1].calls[-1].call_id == "answer"
                page = request.prompt.split("【当前页面信息】")[1].split("【本轮触发原因】")[0]
                assert self.response in page
                if action == "revoked":
                    heart.enable_qq_actions(False)
                target = original.id if action == "other" else archived_id
                revoke = ToolCall("qq_recall", "recall", {"target_record_id": target})
                return OrganResponse("planner", "", tool_calls=(revoke,))
            return await super().call(request)

    recalls: list[str] = []

    async def send(message: OutgoingMessage) -> str:
        assert message.can_deliver and message.can_deliver()
        assert message.route and message.route.recipient_id == "1"
        assert message.qq_action and message.qq_action.kind == "recall"
        recalls.append(message.qq_action.target_id)
        return ""

    async def unexpected(*args: object) -> Never:
        pytest.fail("撤回无须查询好友或群成员")

    organs = RecallOrgans()
    config = immediate_config()
    async with running_heart(tmp_path, config, organs, confirms_delivery=True) as (
        heart,
        store,
        clock,
        sent,
    ):
        channel = QQChannel(
            QQConfig(),
            None,
            heart,
            lambda _: False,
            inbox_store=store,
            clock=clock,
            callbacks=QQHeartbeatCallbacks(on_inbox_message=heart.on_inbox_message),
        )
        heart.enable_qq_actions(True)
        heart._navigation.qq_native = QQNativePlatform(
            send, unexpected, unexpected, heart._navigation.open_private, ()
        )
        original = save(store, "1", "能否复查答复", mentioned=True)
        heart.on_inbox_message(original)
        await finish_round(heart)
        [message] = sent
        assert message.route and message.confirm_after_archive and message.capture_confirmation
        segments = [{"type": "text", "data": {"text": message.content}}]
        await channel._confirm_sent(message, message.route, "801", segments, (), None)
        archived = store.find_platform_message(original.conversation, "801")
        assert archived and archived.direction == "outgoing"
        archived_id = archived.id
        await finish_round(heart)
        assert recalls == (["801"] if action == "own" else [])
        if action == "own":
            # 成功撤回后原画面失效，不使用过期上下文继续规划。
            assert len(organs.plans) == 2
            [reference] = heart._timeline.query(
                TimelineQuery(event_type=EVENT_REPLY_REFERENCE, latest=True, limit=1)
            )
            assert any(
                item["action"] == "qq_recall" and item["status"] == "completed"
                for item in reference.metadata["actions"]
            )
        else:
            assert len(organs.plans) == 3
            receipt = organs.plans[-1].tool_history[-1].results[-1]
            assert receipt.call_id == "recall"
            reason = "自己的已送达消息" if action == "other" else "失去 QQ 动作权限"
            assert reason in receipt.content
        assert sent == [message]


async def test_same_group_reentry_during_inbox_read_owns_the_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    organs = _ReplyOnce()
    async with running_heart(tmp_path, immediate_config(), organs, confirms_delivery=True) as (
        heart,
        store,
        _,
        sent,
    ):
        heart.on_inbox_message(save(store, "1", "第一条", mentioned=True))
        await finish_round(heart)
        [message] = sent
        assert message.confirm_delivery
        message.confirm_delivery()
        await heart.flush_channel_records()
        nav = heart._navigation
        inbox = heart._platform_inbox
        assert inbox and nav.pending_entry and nav.continuation
        generation = nav.window_generation
        window = inbox._window

        async def reenter(key: ConversationKey, limit: int) -> tuple[list[InboxMessage], int]:
            result = await window(key, limit)
            nav.current = nav.current
            return result

        monkeypatch.setattr(inbox, "_window", reenter)
        await heart.beat()
        assert nav.current and nav.window_generation == generation + 1
        assert nav.pending_entry is nav.continuation is None
        assert len(organs.plans) == 1


@pytest.mark.parametrize("window", ["same", "other", "qq"])
async def test_deferred_wait_belongs_to_original_window(tmp_path: Path, window: str) -> None:
    class WaitingOrgans(_FollowupOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") == "plan":
                args: dict[str, str | int] = {"monologue": "我先打个招呼。"}
                if window == "qq":
                    args["followup_seconds"] = 5
                reply = ToolCall("reply", "answer", args)
                wait = ToolCall("wait", "pause", {"seconds": 5})
                return OrganResponse("planner", "", tool_calls=(reply, wait))
            return await super().call(request)

    heart, store, chat, _, _, sent, closables = _make_qq_env(tmp_path, WaitingOrgans())
    try:
        nav = heart._navigation
        if window == "qq":
            heart.on_inbox_message(_add_dm(store, "original"))
        else:
            heart.attach_channel("web", sent.append, confirms_delivery=True)
            heart._initiative.config = InitiativeConfig(enabled=True)
            nav.pending_entry = EnterPlatformConversation(
                PlatformConversationEntry(WEB_KEY, "网页"), 12
            )
        await finish_round(heart)
        [message] = sent
        assert message.confirm_delivery and nav.current
        generation = nav.window_generation
        message.confirm_delivery()
        assert nav.conversation_wait is None and not chat.has_timed_items()
        nav.current = None
        key = WEB_KEY if window == "same" else OTHER_KEY
        replacement = PlatformConversationEntry(key, "新窗口")
        nav.current = replacement
        assert nav.window_generation > generation
        assert nav.wait_conversation(key, 30)
        waiting = nav.conversation_wait
        nav.pages.page_index = 2
        nav.pages.page_anchor = 23
        await heart.flush_channel_records()
        assert nav.current is replacement and nav.conversation_wait is waiting
        assert nav.pages.page_index == 2 and nav.pages.page_anchor == 23
        assert chat.has_timed_items() == (window == "qq")
        if window == "qq":
            assert chat.remaining() == 5
    finally:
        await heart.shut_down()
        for item in closables:
            item.close()


async def test_diary_finishes_before_confirmed_reply_resumes(tmp_path: Path) -> None:
    class DiaryOrgans(_FollowupOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context["task"] == "plan":
                self.plan_calls += 1
                self.requests.append(request)
                return _decision(self.plan_calls == 1)
            return await super().call(request)

    organs = DiaryOrgans()
    heart, store, _, people, _, sent, closables = _make_qq_env(
        tmp_path, organs, with_diary=True, planner_max_rounds=3
    )
    try:
        # The diary fixture adds these after constructing the conversation context.
        heart._conversation.context._people = people
        heart._conversation.context.inbox_store = store
        organs.diary_release.clear()
        heart.on_inbox_message(_add_dm(store, "one"))
        await finish_round(heart)
        await heart.beat()
        await asyncio.wait_for(organs.diary_started.wait(), timeout=2)
        [message] = sent
        assert message.confirm_delivery
        message.confirm_delivery()
        await heart.beat()
        assert heart._navigation.pending_entry and organs.plan_calls == 1
        assert heart._thought and heart._thought.task.get_name() == "aureus-diary"
        organs.diary_release.set()
        await heart.wait_for_thought()
        await finish_round(heart)
        assert organs.plan_calls == 2 and sent == [message]
        assert organs.requests[-1].tool_history[-1].calls[-1].call_id == "answer"
        assert heart._navigation.current is None
    finally:
        organs.diary_release.set()
        await heart.shut_down()
        for item in closables:
            item.close()
