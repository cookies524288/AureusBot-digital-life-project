"""D437: use real navigation, channel receipts and restart projections."""

from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import cast
from unittest.mock import Mock

import pytest

from aureus.common import InitiativeConfig
from aureus.heartbeat import OutgoingMessage, TrustLevel, navigation_enter
from aureus.heartbeat.conversation_round import _ThoughtOutcome
from aureus.heartbeat.events import EVENT_INITIATIVE_CONSIDERED
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.initiative_history import read_initiative_histories
from aureus.heartbeat.proactive_candidates import group_target
from aureus.heartbeat.reply_outbox import EmojiReplyPart
from aureus.heartbeat.reply_records import INTERNAL_REPLY_RECORD
from aureus.organs import OrganRequest, OrganResponse, ToolCall, assemble_messages
from aureus.people.social_ledger import InteractionStats
from aureus.timeline import ActorType, TimelineQuery, VisibilityScope
from tests.heartbeat.test_inbox_attention import _no_names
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
        enabled=True, allow_friends=gate != "friends-off", allow_groups=gate != "group-off"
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
