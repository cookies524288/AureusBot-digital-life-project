"""D437: use real navigation, channel receipts and restart projections."""

from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import cast
from unittest.mock import Mock

import pytest

from aureus.agenda.findings import FindingStore
from aureus.common import HeartbeatConfig, InitiativeConfig, StyleGuardConfig, StyleRule
from aureus.heartbeat import OutgoingMessage, TrustLevel, navigation_enter
from aureus.heartbeat.conversation_round import _ThoughtOutcome
from aureus.heartbeat.events import (
    EVENT_INITIATIVE_CONSIDERED,
    EVENT_NIGHTLY_REFLECTION,
    EVENT_PROACTIVE_SHARED,
)
from aureus.heartbeat.heartbeat_idle_tasks import authorize_contact
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.initiative_history import read_initiative_histories
from aureus.heartbeat.proactive_candidates import group_target
from aureus.heartbeat.qq_native_actions import QQNativePlatform
from aureus.heartbeat.reply_outbox import EmojiReplyPart
from aureus.heartbeat.reply_records import INTERNAL_REPLY_RECORD
from aureus.organs import OrganRequest, OrganResponse, ToolCall, assemble_messages
from aureus.people.social_ledger import InteractionStats
from aureus.timeline import ActorType, TimelineQuery, VisibilityScope
from tests.heartbeat.test_autonomous_inbox import _lobby_beats
from tests.heartbeat.test_inbox_attention import _no_names
from tests.heartbeat.test_initiative_flow import SKIP
from tests.heartbeat.test_judging_flow import CALENDAR, NOW
from tests.heartbeat.test_proactive_entry_identity import (
    FRIEND_KEY,
    GROUP_KEY,
    OWNER_KEY,
    WEB_KEY,
    ProactiveEnv,
    ProactiveOrgans,
    _append_inbox,
    _enter_entry,
    _make_env,
    _reply_and_stop,
    _reply_records,
)
from tests.heartbeat.test_residence import finish_round
from tests.planner_fixtures import is_reply_review

pytestmark = pytest.mark.asyncio


async def _enter(env: ProactiveEnv, key: ConversationKey, *, timed: bool = False) -> None:
    await navigation_enter.enter(env.heartbeat._navigation, _enter_entry(key), timed=timed)
    await env.heartbeat.wait_for_thought()
    await env.heartbeat.beat()
    assert any(r.context.get("task") == "plan" for r in env.organs.requests)


def _seed(env: ProactiveEnv, key: ConversationKey, age: int) -> None:
    _append_inbox(
        env,
        key,
        "历史原文",
        message_id="old",
        timestamp=NOW - timedelta(seconds=age),
        trust=TrustLevel.VERIFIED_CONTACT,
        visibility=VisibilityScope.GROUP if key == GROUP_KEY else VisibilityScope.PRIVATE,
    )


@pytest.mark.parametrize("key", [OWNER_KEY, WEB_KEY, GROUP_KEY, FRIEND_KEY])
@pytest.mark.parametrize("timed", [False, True])
async def test_disabled_still_browses_without_sending(
    tmp_path: Path, key: ConversationKey, timed: bool
) -> None:
    env = _make_env(
        tmp_path, organs=ProactiveOrgans(on_plan=_reply_and_stop()), initiative=InitiativeConfig()
    )
    try:
        if key in (GROUP_KEY, FRIEND_KEY):
            _seed(env, key, 7200)
        await _enter(env, key, timed=timed)
        assert not env.inbox.list_unread_conversations()
        assert not env.sent
        assert not any(r.metadata.get("initiative") for r in _reply_records(env))
    finally:
        await env.heartbeat.shut_down()
        env.close_sync()


@pytest.mark.parametrize(
    ("key", "gate", "allowed"),
    [
        (FRIEND_KEY, "low", False),
        (FRIEND_KEY, "at", True),
        (FRIEND_KEY, "friends-off", False),
        (FRIEND_KEY, "backoff", False),
        (FRIEND_KEY, "neglect", False),
        (GROUP_KEY, "group-off", False),
        (GROUP_KEY, "recent", False),
        (GROUP_KEY, "cooldown", False),
        (GROUP_KEY, "boundary", True),
        (GROUP_KEY, "quota", False),
        (GROUP_KEY, "unrelated", True),
        (WEB_KEY, "owner", True),
        (OWNER_KEY, "blocked", False),
        (OWNER_KEY, "cortisol", False),
    ],
)
async def test_contact_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: ConversationKey, gate: str, allowed: bool
) -> None:
    config = InitiativeConfig(
        enabled=True,
        allow_friends=gate != "friends-off",
        allow_groups=gate != "group-off",
        group_answer_window_hours=1.0,
    )
    env = _make_env(tmp_path, organs=ProactiveOrgans(on_plan=_reply_and_stop()), initiative=config)
    tracker = env.heartbeat._initiative
    try:
        if key == GROUP_KEY:
            _seed(env, key, 5399 if gate == "recent" else 5400)
        monkeypatch.setattr(env.affinity, "current", lambda _: 54.99 if gate == "low" else 55.0)
        if gate in {"backoff", "unrelated"}:
            tracker._update_target(f"friend:{env.friend_id}", unanswered_streak=3)
        if gate == "neglect":
            monkeypatch.setattr(env.social, "interaction", lambda *_: InteractionStats(neglect=1.0))
        if gate in {"cooldown", "boundary"}:
            tracker._update_target(
                group_target(key),
                last_sent_at=NOW - timedelta(seconds=21599 if gate == "cooldown" else 21600),
            )
        if gate == "quota":
            tracker.state = replace(tracker.state, contacts_today=6)
        if gate == "blocked":
            tracker.state = replace(tracker.state, pending_since=NOW)
        if gate == "cortisol":
            cortisol = Mock()
            cortisol.should_defer.return_value = True
            env.heartbeat._cortisol = cortisol
        await _enter(env, key)
        assert len(env.sent) == int(allowed)
        if allowed:
            message = cast(OutgoingMessage, env.sent[0])
            assert message.confirm_delivery is not None
            assert tracker.state.contacts_today == 0
            assert not tracker.can_consider
            message.confirm_delivery()
            await env.heartbeat.flush_channel_records()
            assert tracker.state.contacts_today == 1
            assert tracker.can_consider
    finally:
        await env.heartbeat.shut_down()
        env.close_sync()


async def test_group_contact_rechecks_live_permission_before_delivery(tmp_path: Path) -> None:
    config = InitiativeConfig(enabled=True, allow_groups=True)
    env = _make_env(tmp_path, initiative=config)
    try:
        _seed(env, GROUP_KEY, 5400)
        last = env.inbox.last_incoming(GROUP_KEY)
        assert last is not None
        permit = await authorize_contact(env.heartbeat, last.perception, None)
        assert permit is not None and permit.current()
        config.__setstate__(config.model_copy(update={"allow_groups": False}).__getstate__())
        assert not permit.current()
    finally:
        await env.heartbeat.shut_down()
        env.close_sync()


@pytest.mark.parametrize("accepted", [False, True])
async def test_group_split_uses_first_receipt_after_restart(tmp_path: Path, accepted: bool) -> None:
    config = InitiativeConfig(enabled=True)
    env = _make_env(
        tmp_path,
        initiative=config,
        split_reply_enabled=True,
        organs=ProactiveOrgans(on_plan=_reply_and_stop(), reply_text="第一段///第二段"),
    )
    try:
        _seed(env, GROUP_KEY, 5400)
        await _enter(env, GROUP_KEY)
        tracker = env.heartbeat._initiative
        outgoing = cast(OutgoingMessage, env.sent[0])
        assert outgoing.confirm_delivery and outgoing.report_delivery_failure
        key = group_target(GROUP_KEY)
        assert tracker.target_state(key, NOW).pending_since is None
        env.clock.advance(timedelta(minutes=9))
        confirmed_at = env.clock.now()
        if accepted:
            outgoing.confirm_delivery()
            outgoing.confirm_delivery()
        else:
            outgoing.report_delivery_failure("拒绝")
        env.clock.advance(timedelta(minutes=2))
        await env.heartbeat.beat()
        if len(env.sent) > 1:
            second = cast(OutgoingMessage, env.sent[1])
            assert second.report_delivery_failure
            second.report_delivery_failure("第二段未送达")
        await env.heartbeat.flush_channel_records()
        assert len(env.sent) == (2 if accepted else 1)
        assert tracker.state.contacts_today == int(accepted)
        [considered] = env.timeline.query(TimelineQuery(event_type=EVENT_INITIATIVE_CONSIDERED))
        assert considered.metadata["sent"] is accepted
        states = read_initiative_histories(env.timeline, CALENDAR, env.clock.now(), config)
        assert states["user"].state.contacts_today == int(accepted)
        expected = confirmed_at if accepted else None
        assert states[key].state.pending_since == expected
        assert states[key].state.last_sent_at == expected
        assert states[key].last_send == expected
        assert tracker.target_state(key, env.clock.now()).pending_since == expected
        assert not tracker.state.pending_since
    finally:
        await env.heartbeat.shut_down()
        env.close_sync()


@pytest.mark.parametrize("action", ["emoji", "disabled", "empty", "notice"])
async def test_nontext_and_empty_outcomes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    env = _make_env(tmp_path, initiative=InitiativeConfig(enabled=action != "disabled"))
    try:

        async def think(*_args: object) -> _ThoughtOutcome:
            if action in {"empty", "notice"}:
                return _ThoughtOutcome(notice="未能生成回复" if action == "notice" else "")
            return _ThoughtOutcome(emoji=EmojiReplyPart("synthetic"))

        monkeypatch.setattr(env.heartbeat._conversation, "_think", think)
        await navigation_enter.enter(env.heartbeat._navigation, _enter_entry(OWNER_KEY))
        await env.heartbeat.wait_for_thought()
        await env.heartbeat.beat()
        if action == "emoji":
            [message] = cast(list[OutgoingMessage], env.sent)
            assert message.confirm_delivery and message.emoji_digest == "synthetic"
            message.confirm_delivery()
            await env.heartbeat.flush_channel_records()
        else:
            assert not env.sent
        assert env.heartbeat._initiative.state.contacts_today == int(action == "emoji")
    finally:
        await env.heartbeat.shut_down()
        env.close_sync()


@pytest.mark.parametrize("text", ["///", "诶", "第一段///第二段"])
async def test_group_mention_follows_final_text(tmp_path: Path, text: str) -> None:
    mention = True

    def plan(request: OrganRequest) -> OrganResponse:
        if request.tool_history:
            return OrganResponse("planner", "", tool_calls=(ToolCall("stop", "done", {}),))
        args = {"intent": "打招呼", "reason": "主动来看看"}
        if mention:
            tool = next(tool for tool in request.tools if tool.name == "reply")
            assert "mention_user_id" in tool.parameters["properties"]
            args["mention_user_id"] = "200002"
        return OrganResponse("planner", "", tool_calls=(ToolCall("reply", "say", args),))

    env = _make_env(
        tmp_path,
        config=HeartbeatConfig(
            split_reply_enabled=True,
            typing_delay_enabled=False,
            inbox_stale_message_seconds=300,
            planner_max_rounds=1,
        ),
        organs=ProactiveOrgans(on_plan=plan, reply_text=text),
    )
    heart = env.heartbeat
    try:
        _seed(env, GROUP_KEY, 5400)
        heart.enable_qq_actions(True)
        heart._navigation.qq_native = QQNativePlatform(
            Mock(), Mock(), Mock(), heart._navigation.open_private, (ValueError,)
        )
        heart._conversation.delivery._style_guard = StyleGuardConfig(
            rules=(StyleRule(name="去口癖", pattern="诶", replacement=""),)
        )
        await _enter(env, GROUP_KEY)
        assert any(r.context.get("task") == "reply" for r in env.organs.requests)
        sent = cast(list[OutgoingMessage], env.sent)

        async def finish_review() -> None:
            # 本轮唯一的操作额度已用于发言，必须先结束送达复查才能独立开始下一轮。
            before = len(env.organs.requests)
            count = len(sent)
            await finish_round(heart)
            [review] = env.organs.requests[before:]
            assert is_reply_review(review)
            assert [tool.name for tool in review.tools] == ["stop"]
            assert heart._navigation.pending_entry is heart._navigation.continuation is None
            assert len(sent) == count

        if text.startswith("第一段"):
            [first] = sent
            assert first.qq_action and first.qq_action.kind == "at"
            assert first.confirm_delivery and first.content == "第一段"
            first.confirm_delivery()
            await heart.beat()
            assert heart._navigation.pending_entry is None
            assert not any(is_reply_review(request) for request in env.organs.requests)
            _, second = sent
            assert second.qq_action is None and second.content == "第二段"
            assert second.confirm_delivery
            second.confirm_delivery()
        else:
            assert not sent and heart._initiative.can_consider
            assert not heart._initiative.state.contacts_today
            assert not heart._reply_outbox.pending and heart._navigation.current is None
            env.organs._reply_text = "新消息"
            mention = False
            await _enter(env, WEB_KEY)
            assert sum(r.context.get("task") == "reply" for r in env.organs.requests) == 2
            [fresh] = sent
            assert fresh.confirm_delivery and fresh.content == "新消息"
            fresh.confirm_delivery()
        await heart.flush_channel_records()
        assert heart._initiative.can_consider and heart._initiative.state.contacts_today == 1
        await finish_review()
        if mention:
            env.clock.advance(timedelta(hours=6))
            await heart._initiative.settle_timeout(env.clock.now())
            env.organs._reply_text = "下一轮"
            await _enter(env, GROUP_KEY)
            prior, _, later = sent
            assert later.timeline_id and later.timeline_id != prior.timeline_id
            assert later.route and not later.route.message_id
            assert later.qq_action == prior.qq_action
            assert later.confirm_delivery and later.content == "下一轮"
            later.confirm_delivery()
            await heart.flush_channel_records()
            await finish_review()
            assert heart._initiative.state.contacts_today == 2
    finally:
        await heart.shut_down()
        env.close_sync()


async def test_queued_dispatch_rechecks_live_switch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _make_env(tmp_path, organs=ProactiveOrgans(on_plan=_reply_and_stop()))
    try:
        outbox = env.heartbeat._reply_outbox
        with monkeypatch.context() as patch:
            patch.setattr(outbox, "_deliver_due", lambda *_: None)
            await _enter(env, OWNER_KEY)
            assert outbox.pending and not env.sent and not env.heartbeat._initiative.can_consider
        env.heartbeat._initiative.config = InitiativeConfig()
        outbox.deliver_due()
        await env.heartbeat.flush_channel_records()
        assert not env.sent and not outbox.pending
        assert not env.heartbeat._initiative.state.contacts_today
        [result] = env.timeline.query(TimelineQuery(event_type=EVENT_INITIATIVE_CONSIDERED))
        assert result.metadata["sent"] is False
    finally:
        await env.heartbeat.shut_down()
        env.close_sync()


async def test_failed_drafts_do_not_displace_confirmed_contacts(tmp_path: Path) -> None:
    env = _make_env(tmp_path)
    try:
        original = env.timeline.append(
            "message", "旧版直接发送", ActorType.ME, metadata={"initiative": True}
        )
        for _ in range(51):
            env.timeline.append(
                "message",
                "未确认",
                ActorType.ME,
                metadata={
                    "initiative": True,
                    INTERNAL_REPLY_RECORD: True,
                },
            )
        restored = read_initiative_histories(env.timeline, CALENDAR, NOW, InitiativeConfig())[
            "user"
        ]
        assert restored.state.contacts_today == 1
        assert restored.message == original
    finally:
        await env.heartbeat.shut_down()
        env.close_sync()


async def test_group_outreach_starts_with_a_real_lobby_decision(tmp_path: Path) -> None:
    class LobbyOrgans(ProactiveOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") == "lobby":
                self.requests.append(request)
                enter = ToolCall(
                    "enter_conversation",
                    "visit",
                    {"platform": "qq", "kind": "group", "recipient_id": GROUP_KEY.recipient_id},
                )
                return OrganResponse("planner", "", tool_calls=(enter,))
            return await super().call(request)

    organs = LobbyOrgans(on_plan=_reply_and_stop())
    env = _make_env(tmp_path, organs=organs, initiative=InitiativeConfig(enabled=True))
    try:
        heart = env.heartbeat
        heart._navigation.register_qq(GROUP_KEY.account_id, _no_names, _no_names)
        _seed(env, GROUP_KEY, 5400)
        heart._navigation.open_lobby("空闲时看看最近的会话")
        for _ in range(3):
            await heart.beat()
            await heart.wait_for_thought()
        [message] = cast(list[OutgoingMessage], env.sent)
        assert message.route and message.route.recipient_id == GROUP_KEY.recipient_id
        assert message.confirm_delivery
        message.confirm_delivery()
        await heart.flush_channel_records()
        assert heart._initiative.state.contacts_today == 1
        assert [r.context["task"] for r in organs.requests] == ["lobby", "plan", "reply"]
        for request in organs.requests[1:]:
            system, *messages = assemble_messages(request)
            assert "不要向对方透露" in request.system_suffix
            assert system["content"].endswith(request.system_suffix)
            assert all("不要向对方透露" not in str(message.get("content")) for message in messages)
        [draft] = [r for r in _reply_records(env) if r.metadata.get("initiative")]
        assert draft.visibility is VisibilityScope.GROUP and not draft.metadata.get("to_user")
        assert draft.metadata["initiative_target"] == group_target(GROUP_KEY)
    finally:
        await env.heartbeat.shut_down()
        env.close_sync()


@pytest.mark.parametrize(
    "source",
    [
        "finding",
        "reflection",
        "topic",
        "together",
        "friend",
        "cooldown",
        "legacy",
        "zero",
        "disabled",
        "finding_off",
        "reflection_off",
        "friend_off",
        "quota",
        "withdrawn",
    ],
)
async def test_one_lobby_for_motives(
    tmp_path: Path, source: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = InitiativeConfig(
        enabled=source != "disabled",
        allow_friends=source != "friend_off",
        share_findings_independently=source != "finding_off",
        share_reflection_independently=source != "reflection_off",
    )
    env = _make_env(
        tmp_path,
        initiative=policy,
        config=HeartbeatConfig(
            lobby_idle_wakeup_minutes=0 if source == "zero" else 15,
            unified_lobby_wakeup_enabled=source != "legacy",
            impulse_arbiter_enabled=False,
            message_debounce_mode="off",
            associative_thoughts_enabled=False,
        ),
    )
    heart = env.heartbeat
    heart._navigation.register_qq(OWNER_KEY.account_id, _no_names, _no_names)
    findings = FindingStore(env.db_path, env.clock)
    findings.open()
    heart._exploration.findings = heart._findings = findings
    try:
        friend = source in {"friend", "friend_off"}
        if friend:
            monkeypatch.setattr(env.affinity, "current", lambda _: policy.friend_min_affinity)
        target = FRIEND_KEY if friend else OWNER_KEY
        row = _append_inbox(
            env,
            target,
            "history",
            message_id="original",
            timestamp=NOW - timedelta(hours=2),
            trust=TrustLevel.VERIFIED_CONTACT if friend else TrustLevel.VERIFIED_USER,
            visibility=VisibilityScope.PRIVATE if friend else VisibilityScope.USER_ONLY,
        )
        env.inbox.mark_read([row.id])
        if not friend:
            heart._last_user_contact = row.perception
        await heart.beat()
        assert not env.organs.requests
        if source in {"reflection", "reflection_off", "together"}:
            env.timeline.append(
                EVENT_NIGHTLY_REFLECTION,
                "SYNTHETIC_NOTE",
                ActorType.ME,
                visibility=VisibilityScope.PRIVATE,
            )
            heart._reflection.restore()
            assert "SYNTHETIC_NOTE" in await heart._focus_memory.summary()
        if source in {"topic", "together", "friend", "friend_off", "withdrawn"}:
            person = env.friend_id if friend else env.owner_id
            assert env.affinity.current(person) >= env.social.config.reconciliation_affinity_below
            thread = await env.social.add_thread(
                person, "SYNTHETIC_TOPIC", "timeline:1", target.language_scope_key(), ttl_days=1
            )
            if source == "withdrawn":
                assert await env.social.close_thread(person, thread, fulfilled=False)
        if source not in {
            "reflection",
            "reflection_off",
            "friend",
            "friend_off",
            "topic",
            "withdrawn",
        }:
            finding = findings.add(1, "SYNTHETIC_FINDING", "page", "https://example.com")
            assert heart._exploration.finding_to_share(env.clock.now()) == finding
        if source == "legacy":

            async def skip(request: OrganRequest) -> OrganResponse:
                env.organs.requests.append(request)
                return OrganResponse(request.organ_id, SKIP)

            monkeypatch.setattr(env.organs, "call", skip)
            await _lobby_beats(heart)
            assert [r.context.get("task") for r in env.organs.requests] == ["initiative_plan"]
            assert "SYNTHETIC_FINDING" in env.organs.requests[0].prompt
            assert not env.sent and findings.recent(1)[0].shared_at is None
            return
        if source == "quota":
            heart._initiative.state = replace(
                heart._initiative.state, contacts_today=policy.max_per_day
            )
        if source == "cooldown":
            heart._initiative._last_send = (
                NOW - timedelta(hours=policy.min_interval_hours) + timedelta(microseconds=1)
            )
            await _lobby_beats(heart)
            assert not env.organs.requests
            env.clock.advance(timedelta(microseconds=1))
        await _lobby_beats(heart)
        should_open = source not in {
            "disabled",
            "finding_off",
            "reflection_off",
            "friend_off",
            "quota",
            "withdrawn",
        }
        assert [r.context.get("task") for r in env.organs.requests] == ["lobby"] * should_open
        for request in env.organs.requests:
            system, user = assemble_messages(request)
            assert system["role"] == "system" and user["role"] == "user"
            for message in (system, user):
                assert "SYNTHETIC_FINDING" not in message["content"]
                assert "SYNTHETIC_TOPIC" not in message["content"]
            assert "SYNTHETIC_NOTE" not in system["content"]
            # D500 shares valid reflection as memory, independent of the wake-up hint.
            prompt = user["content"]
            if source in {"reflection", "together"}:
                assert prompt.count("SYNTHETIC_NOTE") == 1
                assert (
                    prompt.index("【中期记忆】")
                    < prompt.index("[自主反思]")
                    < prompt.index("SYNTHETIC_NOTE")
                    < prompt.index("【当前状态】")
                )
            else:
                assert "SYNTHETIC_NOTE" not in prompt
        assert not env.sent and not env.timeline.query(
            TimelineQuery(event_type=EVENT_PROACTIVE_SHARED)
        )
        assert all(row.shared_at is None for row in findings.recent(5))
        probes = []
        for store, name in (
            (env.inbox, "list_conversations"),
            (env.social, "open_threads"),
            (findings, "oldest_unshared"),
        ):
            probe = Mock(wraps=getattr(store, name))
            monkeypatch.setattr(store, name, probe)
            probes.append(probe)
        await _lobby_beats(heart, 10)
        assert [probe.call_count for probe in probes] == [0, 0, 0]
        assert len(env.organs.requests) == int(should_open)
    finally:
        await heart.shut_down()
        findings.close()
        env.close_sync()
