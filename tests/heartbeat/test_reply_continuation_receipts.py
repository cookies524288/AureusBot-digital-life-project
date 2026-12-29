"""D498. Resume only the owner of a fully confirmed reply."""

import asyncio
from pathlib import Path

import pytest

from aureus.common import InitiativeConfig
from aureus.heartbeat.events import EVENT_REPLY_DELIVERED, EVENT_REPLY_DELIVERY_FAILED
from aureus.heartbeat.heartbeat_navigation import WEB_KEY
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage
from aureus.heartbeat.planner_navigation import EnterPlatformConversation
from aureus.heartbeat.platform_directory import PlatformConversationEntry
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
        ToolCall("reply", "answer", {"monologue": "先回应。", "after_reply": "continue"})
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


@pytest.mark.parametrize("limit", ["planner_max_rounds", "planner_max_total_calls"])
async def test_confirmed_reply_respects_exhausted_budget(tmp_path: Path, limit: str) -> None:
    organs = _ReplyOnce()
    config = immediate_config(**{limit: 1})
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
        assert nav.current is nav.pending_entry is nav.continuation is None
        assert nav.window_generation == generation
        await heart.beat()
        assert len(organs.plans) == 1 and sent == [message]


@pytest.mark.parametrize("preempt", ["same", "other", "clear", "revoked", "late", "disabled"])
async def test_new_foreground_or_clear_retires_the_reply(tmp_path: Path, preempt: str) -> None:
    organs = _ReplyOnce()
    config = immediate_config(inbox_attention_enabled=preempt != "disabled")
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
                reply = ToolCall("reply", "answer", {"monologue": "我先打个招呼。"})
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
