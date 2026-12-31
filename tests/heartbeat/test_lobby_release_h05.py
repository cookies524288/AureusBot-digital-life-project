"""H05: release idle conversation windows when recheck plans are unfulfilled."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from aureus.body import Body
from aureus.common import BodyConfig, DiaryConfig, HeartbeatConfig, ManualClock
from aureus.heartbeat import Heartbeat, Perception, TrustLevel
from aureus.heartbeat.chat_plugins import ChatPluginTools
from aureus.heartbeat.diary_runner import DiaryTracker
from aureus.heartbeat.events import EVENT_REPLY_DELIVERED
from aureus.heartbeat.heartbeat_navigation import WEB_KEY
from aureus.heartbeat.inbox_attention import InboxAttention
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore
from aureus.heartbeat.perception import MessageRoute, OutgoingMessage
from aureus.heartbeat.planner_continuation import PlannerContinuation
from aureus.heartbeat.planner_navigation import EnterPlatformConversation
from aureus.heartbeat.platform_directory import PlatformConversationEntry
from aureus.heartbeat.platform_history import PlatformHistory
from aureus.memory import DiaryBook
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.people import PeopleDirectory
from aureus.safety import Ledger
from aureus.timeline import ActorType, VisibilityScope
from aureus.timeline.platform_history import LegacyPlatformHistory
from tests.heartbeat.test_judging_flow import CALENDAR, ScriptedOrgans, make_rig
from tests.planner_fixtures import is_reply_review

pytestmark = pytest.mark.asyncio

BOT = "100"
OWNER = "300"
OTHER = "400"
OWNER_KEY = ConversationKey("qq", BOT, "private", OWNER)
OTHER_KEY = ConversationKey("qq", BOT, "private", OTHER)


class _FollowupOrgans(ScriptedOrgans):
    def __init__(self, *, followup_seconds: int = 10, reply_text: str = "好的") -> None:
        super().__init__(None)
        self.followup_seconds = followup_seconds
        self.reply_text = reply_text
        self.lobby_calls = 0
        self.diary_started = asyncio.Event()
        self.diary_release = asyncio.Event()
        self.diary_release.set()
        self.plan_gate: asyncio.Event | None = None
        self.plan_entered = asyncio.Event()
        self.plan_calls = 0
        self.reviews = 0

    async def call(self, request: OrganRequest) -> OrganResponse:
        task = request.context.get("task")
        if task == "diary":
            self.diary_started.set()
            await self.diary_release.wait()
            return OrganResponse("summarizer", "合成日记正文。")
        if task == "lobby":
            self.lobby_calls += 1
            return OrganResponse("planner", "", tool_calls=(ToolCall("stop", "idle", {}),))
        if task == "plan":
            self.plan_calls += 1
            if self.plan_calls >= 2 and self.plan_gate is not None:
                self.plan_entered.set()
                await self.plan_gate.wait()
            if is_reply_review(request):
                self.reviews += 1
                return OrganResponse("planner", "", tool_calls=(ToolCall("stop", "done", {}),))
            return OrganResponse(
                "planner",
                "",
                tool_calls=(
                    ToolCall(
                        "reply",
                        "reply-with-followup",
                        {
                            "reason": "回复并准备回看",
                            "intent": "正常回应",
                            "followup_seconds": self.followup_seconds,
                        },
                    ),
                ),
            )
        if task == "reply":
            return OrganResponse("replyer", self.reply_text)
        return OrganResponse("planner", "", tool_calls=(ToolCall("stop", "done", {}),))


def _make_qq_env(
    tmp_path: Path,
    organs: _FollowupOrgans,
    *,
    typing_delay_enabled: bool = False,
    fatigue_enabled: bool = False,
    idle_before_reading_seconds: float = 7200,
    chat_rechecks_enabled: bool = True,
    planner_max_rounds: int = 1,
    with_diary: bool = False,
) -> tuple[
    Heartbeat,
    InboxStore,
    ChatPluginTools,
    PeopleDirectory,
    ManualClock,
    list[OutgoingMessage],
    list[Any],
]:
    config = HeartbeatConfig(
        chat_rechecks_enabled=chat_rechecks_enabled,
        unified_lobby_wakeup_enabled=True,
        lobby_idle_wakeup_minutes=1,
        message_debounce_mode="off",
        short_reply_skip_split_max_chars=0,
        planner_max_rounds=planner_max_rounds,
        typing_delay_enabled=typing_delay_enabled,
        typing_han_seconds=0.1,
        typing_other_seconds=0.1,
        typing_jitter_min_seconds=0.0,
        typing_jitter_max_seconds=0.0,
        typing_speed_multiplier=1.0,
    )
    rig = make_rig([], tmp_path, None, organs=organs, config=config)
    heart = rig.heartbeat
    clock = heart._clock
    assert isinstance(clock, ManualClock)
    people = PeopleDirectory(tmp_path / "people.db", clock)
    people.open()
    people.ensure_user("维护员", [("qq", OWNER)])
    heart._people = people
    heart._conversation.context._people = people
    closables: list[Any] = [people, rig.timeline, rig.ledger]
    store = InboxStore(tmp_path / "inbox.db", clock)
    heart._conversation.context.inbox_store = store
    # Match the rig's UTC noon instead of treating it as night on some hosts.
    calendar = CALENDAR
    inbox = InboxAttention(
        store,
        rig.timeline,
        people,
        (("qq", OWNER),),
        enabled=True,
        read_limit=10,
        clock=clock,
        residence_seconds=60,
        idle_before_reading_seconds=idle_before_reading_seconds,
        mention_pull_enabled=False,
    )
    heart._platform_inbox = inbox
    heart._navigation.directory._inbox = store

    def allows(key: ConversationKey) -> bool:
        return key in (OWNER_KEY, OTHER_KEY)

    inbox.allows = allows
    chat = ChatPluginTools(store, clock, config)
    chat.allows = allows
    chat.is_owner = lambda account: account == OWNER
    chat.permitted = lambda source: (
        source.route is not None and allows(ConversationKey.from_perception(source))
    )
    heart._conversation.chat_plugins = chat
    heart._conversation.planning.chat_plugins = chat
    history = PlatformHistory(store, LegacyPlatformHistory(rig.timeline._db_path), clock)
    history.allows = allows
    heart._conversation.platform_history = history
    heart._conversation.planning.platform_history = history
    if fatigue_enabled:
        ledger = Ledger(tmp_path / "fatigue_ledger.db", clock, calendar=calendar)
        ledger.open()
        closables.append(ledger)
        body = Body(
            BodyConfig(fatigue_enabled=True, fatigue_high_at=0.65),
            None,
            ledger,
            clock,
            calendar,
            timeline=rig.timeline,
        )
        heart._body = body
        heart._reading = body.read()
    if with_diary:
        heart._available_organs = frozenset({"summarizer", "planner", "replyer"})
        tracker = DiaryTracker(
            rig.timeline,
            calendar,
            DiaryBook(tmp_path / "diary"),
            DiaryConfig(enabled=True, write_after_hour=4),
            people,
            None,
            has_organ=True,
        )
        heart._diary = tracker
        heart._nightly._diary = tracker
    heart.attach_channel("qq", rig.sent.append, confirms_delivery=True)
    # Register an allowed QQ account so inbox.allows(OWNER_KEY/OTHER_KEY) succeeds.
    heart._navigation.register_qq(BOT, lambda: _no_names(), lambda: _no_names())
    heart._conversation.planning.chat_plugins = chat
    return heart, store, chat, people, clock, rig.sent, closables


async def _no_names() -> list[tuple[str, str]]:
    return []


async def _finish_review(heart: Heartbeat, organs: _FollowupOrgans) -> None:
    await heart.wait_for_thought()
    assert organs.reviews == 1
    await heart.beat()
    assert heart._navigation.current is None


def _add_dm(
    store: InboxStore, message_id: str, sender_id: str = OWNER, *, is_owner: bool = True
) -> InboxMessage:
    perception = Perception(
        "qq",
        sender_id,
        "你好",
        VisibilityScope.USER_ONLY if is_owner else VisibilityScope.PRIVATE,
        TrustLevel.VERIFIED_USER if is_owner else TrustLevel.VERIFIED_CONTACT,
        MessageRoute(BOT, "private", sender_id, message_id),
    )
    row = store.add(perception, conversation_name="维护员" if is_owner else "朋友")
    assert row is not None
    return row


async def _drive_natural_wakeup(heart: Heartbeat, clock: ManualClock, minutes: int = 1) -> None:
    clock.advance(timedelta(minutes=minutes))
    await heart.beat()
    if heart._navigation.pending_lobby is not None and not heart.is_thinking:
        await heart.beat()
    if heart.is_thinking:
        await heart.wait_for_thought()
        await heart.beat()


@pytest.mark.parametrize("reply_text, reject_index", [("单段回复", 0), ("第一段///第二段", 1)])
async def test_h05_1_rejected_followup_reply_releases_window_and_wakes_lobby(
    tmp_path: Path, reply_text: str, reject_index: int
) -> None:
    organs = _FollowupOrgans(followup_seconds=10, reply_text=reply_text)
    heart, store, chat, _people, clock, sent, closables = _make_qq_env(
        tmp_path, organs, typing_delay_enabled=reject_index > 0
    )
    try:
        row = _add_dm(store, "m1")
        heart.on_inbox_message(row)
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        assert heart._navigation.current is not None
        assert heart._navigation.current.key == OWNER_KEY

        if reject_index == 0:
            assert len(sent) == 1 and sent[0].report_delivery_failure is not None
            sent[0].report_delivery_failure("模拟首段投递失败")
        else:
            assert len(sent) == 1 and sent[0].confirm_delivery is not None
            sent[0].confirm_delivery()
            await heart.beat()
            clock.advance(timedelta(seconds=5))
            await heart.beat()
            assert len(sent) == 2 and sent[1].report_delivery_failure is not None
            sent[1].report_delivery_failure("模拟第二段投递失败")

        await heart.beat()
        assert not chat.has_timed_items()
        assert heart._navigation.current is None
        await _drive_natural_wakeup(heart, clock, minutes=1)
        assert organs.lobby_calls == 1
    finally:
        await heart.shut_down()
        for item in closables:
            item.close()


async def test_h05_2_high_fatigue_due_recheck_releases_window_after_recovery(
    tmp_path: Path,
) -> None:
    organs = _FollowupOrgans(followup_seconds=10, reply_text="好的")
    heart, store, chat, _people, clock, sent, closables = _make_qq_env(
        tmp_path, organs, fatigue_enabled=True
    )
    try:
        row = _add_dm(store, "m1")
        heart.on_inbox_message(row)
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        assert len(sent) == 1 and sent[0].confirm_delivery is not None
        sent[0].confirm_delivery()
        await heart.beat()
        assert chat.has_timed_items()
        assert heart._navigation.current is not None
        await _finish_review(heart, organs)
        assert chat.has_timed_items()

        # Raise real fatigue above 0.65 using confirmed reply delivery records.
        for idx in range(5):
            heart._timeline.append(
                EVENT_REPLY_DELIVERED,
                f"历史回复{idx}",
                ActorType.ME,
                metadata={"reply_id": 100 + idx, "segment": 1},
            )

        clock.advance(timedelta(seconds=11))
        await heart.beat()
        assert not chat.has_timed_items()
        assert heart._navigation.current is None

        # Advance until fatigue recovers and idle interval passes with no new messages.
        await _drive_natural_wakeup(heart, clock, minutes=31)
        assert organs.lobby_calls == 1
    finally:
        await heart.shut_down()
        for item in closables:
            item.close()


async def test_h05_2_rejected_recheck_scheduling_releases_window(tmp_path: Path) -> None:
    organs = _FollowupOrgans(followup_seconds=10, reply_text="好的")
    heart, store, chat, _people, clock, sent, closables = _make_qq_env(tmp_path, organs)
    try:
        row = _add_dm(store, "m1")
        heart.on_inbox_message(row)
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        assert len(sent) == 1 and sent[0].confirm_delivery is not None
        # Disable rechecks right before confirmation so deferred schedule_recheck returns False.
        chat.config = chat.config.model_copy(update={"chat_rechecks_enabled": False})
        sent[0].confirm_delivery()
        await heart.beat()
        assert not chat.has_timed_items()
        await _finish_review(heart, organs)
        await _drive_natural_wakeup(heart, clock, minutes=1)
        assert organs.lobby_calls == 1
    finally:
        await heart.shut_down()
        for item in closables:
            item.close()


@pytest.mark.parametrize("owner", ["none", "same", "other", "wait"])
async def test_invalidated_recheck_releases_only_its_observed_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, owner: str
) -> None:
    organs = _FollowupOrgans()
    heart, store, chat, _, clock, _, closables = _make_qq_env(tmp_path, organs)
    navigation = heart._navigation
    try:
        row = _add_dm(store, "m1")
        store.mark_read([row.id])
        assert await chat.recheck("wait", row.perception, 1)
        clock.advance(timedelta(seconds=1))
        title = navigation.title

        async def invalidate(target: Perception) -> str:
            result = await title(target)
            assert navigation.current and navigation.current.key == OWNER_KEY
            chat.allows = lambda _: False
            if owner in ("same", "other"):
                navigation.current = PlatformConversationEntry(
                    OWNER_KEY if owner == "same" else OTHER_KEY, "新一轮"
                )
            elif owner == "wait":
                assert navigation.wait_conversation(OWNER_KEY, 5)
            return result

        monkeypatch.setattr(navigation, "title", invalidate)
        await heart._maybe_recheck_chat()
        assert not heart.is_thinking and not chat.has_timed_items()
        if owner == "none":
            assert navigation.current is None
            await _drive_natural_wakeup(heart, clock)
            assert organs.lobby_calls == 1
        else:
            assert navigation.current is not None
            if owner == "wait":
                assert navigation.conversation_wait is not None
            else:
                assert navigation.current.key == (OWNER_KEY if owner == "same" else OTHER_KEY)
                assert navigation.current.display_name == "新一轮"
    finally:
        await heart.shut_down()
        for item in closables:
            item.close()


@pytest.mark.parametrize("success", [True, False])
async def test_due_recheck_sleeps_until_resident_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, success: bool
) -> None:
    organs = _FollowupOrgans()
    heart, store, chat, _, clock, sent, closables = _make_qq_env(tmp_path, organs)
    try:
        inbox = heart._platform_inbox
        assert inbox
        await inbox.enter_navigation(
            OWNER_KEY, 10, now=clock.now(), allowed=lambda: True, on_enter=lambda _: None
        )
        row = _add_dm(store, "m1")
        heart.on_inbox_message(row)
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        [message] = sent
        assert heart._residence_waiting_for_delivery()
        assert await chat.recheck("wait", row.perception, 1)
        clock.advance(timedelta(seconds=1))
        calls = 0
        take_due = chat.take_due

        async def count_due() -> Any:
            nonlocal calls
            calls += 1
            return await take_due()

        monkeypatch.setattr(chat, "take_due", count_due)
        heart._wake.clear()
        assert await heart.seconds_until_next_beat() > 0
        with monkeypatch.context() as patch:
            patch.setattr(heart._reply_outbox, "seconds_until_due", lambda: 0.01)
            assert await heart.seconds_until_next_beat() == 0.01
        await heart.beat()
        assert not calls and chat.remaining() == 0
        assert message.confirm_delivery and message.report_delivery_failure
        heart._wake.clear()
        if success:
            message.confirm_delivery()
        else:
            message.report_delivery_failure("拒收")
        assert heart._wake.is_set()
        await heart.flush_channel_records()
        assert await heart.seconds_until_next_beat() == 0
        await heart.beat()
        assert calls == 1 and not chat.has_timed_items()
        await heart.wait_for_thought()
        assert organs.plan_calls == 2
    finally:
        await heart.shut_down()
        for item in closables:
            item.close()


async def test_h05_2_invalid_due_recheck_releases_stale_window(tmp_path: Path) -> None:
    organs = _FollowupOrgans(followup_seconds=10, reply_text="好的")
    heart, store, chat, _people, clock, sent, closables = _make_qq_env(tmp_path, organs)
    try:
        row = _add_dm(store, "m1")
        heart.on_inbox_message(row)
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        assert len(sent) == 1 and sent[0].confirm_delivery is not None
        sent[0].confirm_delivery()
        await heart.beat()
        assert chat.has_timed_items()
        assert heart._navigation.current is not None
        await _finish_review(heart, organs)
        assert chat.has_timed_items()
        # Disable rechecks after scheduling so take_due discards the row and returns None.
        chat.config = chat.config.model_copy(update={"chat_rechecks_enabled": False})
        clock.advance(timedelta(seconds=11))
        await heart.beat()
        assert not chat.has_timed_items()
        assert heart._navigation.current is None
        await _drive_natural_wakeup(heart, clock, minutes=1)
        assert organs.lobby_calls == 1
    finally:
        await heart.shut_down()
        for item in closables:
            item.close()


async def test_h05_3_preserves_scheduled_wait_continuation_and_newer_session(
    tmp_path: Path,
) -> None:
    organs = _FollowupOrgans(followup_seconds=10, reply_text="好的")
    heart, store, chat, _people, _clock, sent, closables = _make_qq_env(tmp_path, organs)
    try:
        # 1. Valid continuation and pending navigation protect current window.
        heart._navigation.current = PlatformConversationEntry(OWNER_KEY, "维护员")
        heart._navigation.continuation = PlannerContinuation(rounds=1)
        heart._navigation.leave_idle_conversation()
        assert heart._navigation.current is not None
        heart._navigation.continuation = None

        heart._navigation.pending_entry = EnterPlatformConversation(
            PlatformConversationEntry(OWNER_KEY, "维护员"), 12
        )
        heart._navigation.leave_idle_conversation()
        assert heart._navigation.current is not None
        heart._navigation.pending_entry = None

        heart._navigation.pending_lobby = "待打开大厅"
        heart._navigation.leave_idle_conversation()
        assert heart._navigation.current is not None
        heart._navigation.pending_lobby = None

        heart._navigation.current = PlatformConversationEntry(WEB_KEY, "网页")
        assert heart._navigation.wait_conversation(WEB_KEY, 5)
        heart._navigation.leave_idle_conversation()
        assert heart._navigation.current is not None
        heart._navigation.conversation_wait = None
        heart._navigation.current = None

        # 2. Old receipt arriving after switching to a newer session preserves the newer window.
        row = _add_dm(store, "m1")
        heart.on_inbox_message(row)
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        assert len(sent) == 1 and sent[0].report_delivery_failure is not None
        # Switch to a newer session before the old receipt fails.
        other_entry = PlatformConversationEntry(OTHER_KEY, "朋友")
        heart._navigation.current = other_entry
        sent[0].report_delivery_failure("旧会话迟到的失败回执")
        await heart.beat()
        assert heart._navigation.current is not None
        assert heart._navigation.current.key == OTHER_KEY

        # 3. Old receipt arriving after a newer turn on the same session preserves current window.
        heart._navigation.current = PlatformConversationEntry(OWNER_KEY, "维护员")
        older_msg = _add_dm(store, "m2")
        store.mark_read([older_msg.id])
        older_rec = inbox_message_to_record(older_msg)
        heart._navigation.observe(older_msg.perception, older_rec)
        gen_before = heart._navigation.window_generation
        # Simulate another turn starting on the same session.
        heart._navigation.observe(older_msg.perception, older_rec)
        assert heart._navigation.window_generation > gen_before
        heart._navigation.leave_idle_conversation(key=OWNER_KEY, window_generation=gen_before)
        assert heart._navigation.current is not None
        assert heart._navigation.current.key == OWNER_KEY

        # 4. Successfully scheduled QQ followup preserves window and avoids duplicate wake-up.
        heart._navigation.current = None
        row3 = _add_dm(store, "m3")
        heart.on_inbox_message(row3)
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        assert len(sent) == 2 and sent[1].confirm_delivery is not None
        sent[1].confirm_delivery()
        sent[1].confirm_delivery()  # duplicate confirmation is ignored
        await heart.beat()
        assert heart._navigation.current is not None
        assert heart._navigation.current.key == OWNER_KEY
        await _finish_review(heart, organs)
        assert chat.has_timed_items()
        assert organs.lobby_calls == 0
    finally:
        await heart.shut_down()
        for item in closables:
            item.close()


@pytest.mark.parametrize("with_diary", [False, True])
async def test_h05_1_rejected_delivery_during_diary_releases_window_and_wakes_each_interval(
    tmp_path: Path, with_diary: bool
) -> None:
    organs = _FollowupOrgans(followup_seconds=10, reply_text="单段回复")
    heart, store, chat, _people, clock, sent, closables = _make_qq_env(
        tmp_path, organs, with_diary=with_diary
    )
    try:
        if with_diary:
            organs.diary_release.clear()
        row = _add_dm(store, "m1")
        heart.on_inbox_message(row)
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        assert len(sent) == 1 and sent[0].report_delivery_failure is not None
        assert heart._navigation.current is not None
        assert heart._navigation.current.key == OWNER_KEY

        if with_diary:
            await heart.beat()
            await asyncio.wait_for(organs.diary_started.wait(), timeout=2)
            assert heart._thought is not None
            assert heart._thought.task.get_name() == "aureus-diary"

        sent[0].report_delivery_failure("日记期间投递失败")
        await heart.beat()
        assert not chat.has_timed_items()
        assert heart._navigation.current is None

        if with_diary:
            organs.diary_release.set()
            await heart.wait_for_thought()
            await heart.beat()
            assert heart._thought is None

        await _drive_natural_wakeup(heart, clock, minutes=1)
        assert organs.lobby_calls == 1
        await _drive_natural_wakeup(heart, clock, minutes=1)
        assert organs.lobby_calls == 2
    finally:
        organs.diary_release.set()
        await heart.shut_down()
        for item in closables:
            item.close()


async def test_h05_2_rejected_deferred_scheduling_during_diary_releases_window(
    tmp_path: Path,
) -> None:
    organs = _FollowupOrgans(followup_seconds=10, reply_text="好的")
    heart, store, chat, _people, clock, sent, closables = _make_qq_env(
        tmp_path, organs, with_diary=True
    )
    try:
        organs.diary_release.clear()
        row = _add_dm(store, "m1")
        heart.on_inbox_message(row)
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        assert len(sent) == 1 and sent[0].confirm_delivery is not None

        await heart.beat()
        await asyncio.wait_for(organs.diary_started.wait(), timeout=2)
        assert heart._thought is not None
        assert heart._thought.task.get_name() == "aureus-diary"

        chat.config = chat.config.model_copy(update={"chat_rechecks_enabled": False})
        sent[0].confirm_delivery()
        await heart.beat()
        assert not chat.has_timed_items()
        assert heart._navigation.pending_entry is not None and not organs.reviews

        organs.diary_release.set()
        await heart.wait_for_thought()
        await heart.beat()
        await _finish_review(heart, organs)
        assert heart._thought is None

        await _drive_natural_wakeup(heart, clock, minutes=1)
        assert organs.lobby_calls == 1
        await _drive_natural_wakeup(heart, clock, minutes=1)
        assert organs.lobby_calls == 2
    finally:
        organs.diary_release.set()
        await heart.shut_down()
        for item in closables:
            item.close()


async def test_h05_3_old_receipt_during_newer_turn_on_same_key_preserves_window(
    tmp_path: Path,
) -> None:
    organs = _FollowupOrgans(followup_seconds=10, reply_text="好的")
    heart, store, _chat, _people, _clock, sent, closables = _make_qq_env(tmp_path, organs)
    plan_gate = asyncio.Event()
    organs.plan_gate = plan_gate
    try:
        first = _add_dm(store, "m1")
        heart.on_inbox_message(first)
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        assert len(sent) == 1 and sent[0].report_delivery_failure is not None
        old_gen = heart._navigation.window_generation

        second = _add_dm(store, "m2")
        heart.on_inbox_message(second)
        await heart.beat()
        await asyncio.wait_for(organs.plan_entered.wait(), timeout=2)
        assert heart._thought is not None
        assert heart._thought.task.get_name() == "aureus-thought"
        assert heart._navigation.window_generation > old_gen

        sent[0].report_delivery_failure("旧回合迟到的失败回执")
        await heart.beat()
        assert heart._navigation.current is not None
        assert heart._navigation.current.key == OWNER_KEY

        plan_gate.set()
        await heart.wait_for_thought()
        await heart.beat()
    finally:
        plan_gate.set()
        await heart.shut_down()
        for item in closables:
            item.close()
