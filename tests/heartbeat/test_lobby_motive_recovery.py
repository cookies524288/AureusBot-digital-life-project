"""D478 · A transient per-route denial cannot consume an unreviewed motive."""

from datetime import timedelta
from pathlib import Path
from typing import cast
from unittest.mock import Mock

import pytest

from aureus.agenda.findings import FindingStore
from aureus.common import HeartbeatConfig, InitiativeConfig
from aureus.heartbeat import OutgoingMessage, TrustLevel
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.judging import Judgment, TowardMe, TowardMeKind
from aureus.heartbeat.lobby_motives import eligible_motive
from aureus.heartbeat.perception import Perception
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_inbox_attention import _no_names
from tests.heartbeat.test_proactive_entry_identity import (
    FRIEND_KEY,
    OWNER_KEY,
    ProactiveEnv,
    _append_inbox,
    _make_env,
)


def _history(env: ProactiveEnv, key: ConversationKey) -> Perception:
    owner = key == OWNER_KEY
    row = _append_inbox(
        env,
        key,
        "已读来信",
        message_id=f"old-{key.recipient_id}",
        timestamp=env.clock.now() - timedelta(hours=2),
        trust=TrustLevel.VERIFIED_USER if owner else TrustLevel.VERIFIED_CONTACT,
        visibility=VisibilityScope.USER_ONLY if owner else VisibilityScope.PRIVATE,
    )
    env.inbox.mark_read([row.id])
    if owner:
        env.heartbeat._last_user_contact = row.perception
    return row.perception


async def _idle(env: ProactiveEnv) -> None:
    for _ in range(4):
        await env.heartbeat.beat()
        await env.heartbeat.wait_for_thought()


@pytest.mark.asyncio
@pytest.mark.parametrize("gate", ["directory", "friend_backoff", "two_receipts"])
async def test_private_motive_recovers_without_source_change(
    tmp_path: Path, gate: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = InitiativeConfig(enabled=True, allow_friends=True, share_findings_independently=True)
    env = _make_env(
        tmp_path,
        initiative=policy,
        config=HeartbeatConfig(
            lobby_idle_wakeup_minutes=0,
            unified_lobby_wakeup_enabled=True,
            impulse_arbiter_enabled=False,
            message_debounce_mode="off",
            associative_thoughts_enabled=False,
        ),
    )
    heart = env.heartbeat
    findings = FindingStore(env.db_path, env.clock)
    findings.open()
    heart._exploration.findings = heart._findings = findings
    try:
        friend = gate == "friend_backoff"
        key = FRIEND_KEY if friend else OWNER_KEY
        person_id = env.friend_id if friend else env.owner_id
        friend_target = f"friend:{env.friend_id}"
        target = _history(env, key)
        if gate != "directory":
            heart._navigation.register_qq(key.account_id, _no_names, _no_names)
        await heart.beat()
        if friend:
            monkeypatch.setattr(env.affinity, "current", lambda _: policy.friend_min_affinity)
            await env.social.add_thread(
                person_id, "合成待续话题", "timeline:1", key.language_scope_key(), ttl_days=1
            )
            heart._initiative._update_target(
                friend_target,
                unanswered_streak=policy.give_up_after,
                last_sent_at=env.clock.now() - timedelta(days=10),
            )
        else:
            findings.add(1, "合成收获", "天文资料", "https://example.org")
        sent = cast(list[OutgoingMessage], env.sent)
        if gate == "two_receipts":
            for destination in (target, _history(env, FRIEND_KEY)):
                record = env.timeline.append(
                    "message", "普通回复", ActorType.ME, visibility=destination.visibility
                )
                assert heart._deliver_reply(destination, record, (record.content,))
                assert heart._reply_outbox.has_pending(destination)
        assert await eligible_motive(heart, target, person_id) is None
        await _idle(env)
        assert not env.organs.requests

        if gate == "directory":
            heart._navigation.register_qq(key.account_id, _no_names, _no_names)
        elif friend:
            await heart._initiative.note_user_message_async(env.clock.now(), friend_target)
            assert not heart._initiative.target_state(
                friend_target, env.clock.now()
            ).unanswered_streak
        else:
            [owner_reply, _] = sent
            assert owner_reply.confirm_delivery
            owner_reply.confirm_delivery()
            await heart.flush_channel_records()
            assert not heart._reply_outbox.has_pending(target)
            assert heart._reply_outbox.has_pending_conversation(FRIEND_KEY)
        assert await eligible_motive(heart, target, person_id) is not None
        await _idle(env)
        assert [call.context["task"] for call in env.organs.requests] == ["lobby"]
        if friend:
            lists = Mock(wraps=env.inbox.list_conversations)
            monkeypatch.setattr(env.inbox, "list_conversations", lists)
            for _ in range(3):
                await heart._initiative.note_user_message_async(env.clock.now(), friend_target)
                await _idle(env)
            assert not lists.called and len(env.organs.requests) == 1
        if gate == "two_receipts":
            friend_reply = sent[1]
            assert friend_reply.confirm_delivery
            friend_reply.confirm_delivery()
            await heart.flush_channel_records()
            await _idle(env)
            assert len(env.organs.requests) == 1
        assert heart._initiative.state.contacts_today == 0
        assert len(sent) == (2 if gate == "two_receipts" else 0)
    finally:
        await heart.shut_down()
        findings.close()
        env.close_sync()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "gate", ["topic_affinity", "friend_affinity", "answered", "decay", "no_decay"]
)
async def test_relationship_restores_one_pending_topic(
    tmp_path: Path, gate: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _make_env(
        tmp_path,
        initiative=InitiativeConfig(
            enabled=True,
            allow_friends=True,
            friend_min_affinity=36 if gate == "friend_affinity" else 0,
        ),
        config=HeartbeatConfig(
            lobby_idle_wakeup_minutes=0,
            unified_lobby_wakeup_enabled=True,
            impulse_arbiter_enabled=False,
            message_debounce_mode="off",
            associative_thoughts_enabled=False,
        ),
    )
    heart = env.heartbeat
    person = env.friend_id
    try:
        heart._navigation.register_qq(FRIEND_KEY.account_id, _no_names, _no_names)
        judgment = Judgment((), (TowardMe(TowardMeKind.PRAISE, 1, 1),) * 3)
        source = env.timeline.append(
            "judgment", "合成好感判断", ActorType.ME, visibility=VisibilityScope.PRIVATE
        )
        if gate != "topic_affinity":
            await heart._record_affinity(person, judgment, source)
            assert env.affinity.current(person) == 35
            if gate == "friend_affinity":
                env.clock.advance(timedelta(days=1))
        target = _history(env, FRIEND_KEY)
        await heart.beat()
        await env.social.add_thread(
            person, "合成待续话题", "timeline:1", FRIEND_KEY.language_scope_key(), ttl_days=1
        )
        if gate == "no_decay":
            env.social.config = env.social.config.model_copy(update={"neglect_daily_decay": 0.0})
        if gate in {"answered", "decay", "no_decay"}:
            for _ in range(2):
                await env.social.note_interaction(person, outbound=True)
        assert await eligible_motive(heart, target, person) is None
        lists = Mock(wraps=env.inbox.list_conversations)
        monkeypatch.setattr(env.inbox, "list_conversations", lists)
        deadline = Mock(wraps=heart._navigation.motives._deadline)
        monkeypatch.setattr(heart._navigation.motives, "_deadline", deadline)
        await _idle(env)
        assert not env.organs.requests and lists.call_count == 1
        if gate in {"answered", "decay"}:
            now = env.clock.now()
            deadline.assert_called_once_with(now + timedelta(hours=16) + timedelta.resolution, now)
        else:
            deadline.assert_not_called()
        lists.reset_mock()

        if gate in {"topic_affinity", "friend_affinity"}:
            await heart._record_affinity(person, Judgment((), ()), source)
            await _idle(env)
            assert not lists.called
            await heart._record_affinity(person, judgment, source)
        elif gate == "answered":
            await env.social.note_interaction(person, outbound=False, inbox_order=1)
            assert env.social.interaction(person).neglect == 0
        else:
            # Two unanswered contacts give 2/3 neglect. At 0.1/day it reaches 0.6 in 16 h.
            env.clock.advance(timedelta(hours=16))
            await _idle(env)
            assert not lists.called and not env.organs.requests
            assert await eligible_motive(heart, target, person) is None
            env.clock.advance(timedelta.resolution)
            if gate == "no_decay":
                await _idle(env)
                assert not lists.called and not env.organs.requests
                return

        assert await eligible_motive(heart, target, person) is not None
        await _idle(env)
        assert [call.context["task"] for call in env.organs.requests] == ["lobby"]
        lists.reset_mock()
        for _ in range(3):
            await env.social.note_interaction(person, outbound=False)
            await _idle(env)
        assert not lists.called and len(env.organs.requests) == 1
        assert not env.sent and heart._initiative.state.contacts_today == 0
    finally:
        await heart.shut_down()
        env.close_sync()
