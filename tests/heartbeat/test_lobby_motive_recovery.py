"""D478 · A transient per-route denial cannot consume an unreviewed motive."""

from datetime import timedelta
from pathlib import Path
from typing import cast

import pytest

from aureus.agenda.findings import FindingStore
from aureus.common import HeartbeatConfig, InitiativeConfig
from aureus.heartbeat import OutgoingMessage, TrustLevel
from aureus.heartbeat.inbox_store import ConversationKey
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
