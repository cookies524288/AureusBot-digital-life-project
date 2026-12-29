"""Legacy initiative uses QQ delivery evidence, even when receipt work is delayed."""

from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta
from unittest.mock import Mock

import pytest

from aureus.agenda import FindingStore, InterestStore
from aureus.common import HeartbeatConfig, InterestsConfig, PeopleConfig
from aureus.feedback import PROACTIVE_CONTACT, Outcome
from aureus.feedback.store import PROACTIVE_THREAD_FOLLOWUP
from aureus.heartbeat import EVENT_INITIATIVE_CONSIDERED, EVENT_INITIATIVE_RESULT, OutgoingMessage
from aureus.heartbeat.events import (
    EVENT_PROACTIVE_SHARED,
    EVENT_REPLY_DELIVERED,
    EVENT_REPLY_DELIVERY_FAILED,
)
from aureus.heartbeat.inbox_attention import InboxAttention
from aureus.heartbeat.inbox_store import InboxStore
from aureus.people.social_ledger import InteractionStats, SocialLedger, TopicThread
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_initiative_flow import Env, env, finish
from tests.heartbeat.test_initiative_inbox_recovery import _incoming
from tests.heartbeat.test_judging_flow import Rig

__all__ = ["env"]
pytestmark = pytest.mark.asyncio


async def _outreach(
    env: Env,
    *,
    split: bool = False,
    stop_on_failure: bool = False,
    findings: FindingStore | None = None,
) -> tuple[Rig, InboxStore, Mock]:
    rig = env.build(
        wake=False,
        heartbeat=HeartbeatConfig(
            typing_delay_enabled=False,
            stop_segments_on_failure=stop_on_failure,
            unified_lobby_wakeup_enabled=False,
            inbox_attention_enabled=False,
        ),
    )
    owner = env.people.ensure_user("阿明", [("qq", "owner")])
    heart = rig.heartbeat
    if findings is not None:
        heart._exploration.findings = findings
        heart._exploration.interests = Mock(
            spec=InterestStore, config=InterestsConfig(enabled=True)
        )
    heart.attach_channel("qq", rig.sent.append, confirms_delivery=True)
    store = InboxStore(env.path / "aureus.db", env.clock)
    heart._platform_inbox = InboxAttention(
        store,
        rig.timeline,
        env.people,
        env.people.user_accounts(),
        enabled=False,
        read_limit=10,
        clock=env.clock,
        residence_seconds=0,
        mention_pull_enabled=False,
    )
    assert heart._dialogue_feedback is not None
    heart._dialogue_feedback._inbox = store
    heart.set_inbox_route_filter(lambda key: key.account_id == "bot")
    original = store.add(_incoming("owner", "hello"))
    assert original
    store.mark_read([original.id])
    reflection = rig.timeline.append(
        "nightly_reflection",
        "昨夜看到了流星",
        ActorType.ME,
        visibility=VisibilityScope.PRIVATE,
        metadata={"day": env.clock.now().date().isoformat()},
    )
    ledger = Mock(spec=SocialLedger, config=PeopleConfig())
    ledger.interaction.return_value = InteractionStats()
    ledger.open_threads.return_value = [
        TopicThread(
            1,
            owner.id,
            "流星雨",
            "ref",
            "private",
            "open",
            env.clock.now(),
            env.clock.now() + timedelta(hours=1),
        )
    ]
    heart._social_ledger = heart._proactive._social_ledger = ledger
    heart._proactive._affinity = Mock()
    heart._proactive._affinity.current.return_value = 90.0
    env.organs.replies = ["昨夜看到了流星///还想聊聊吗" if split else "昨夜看到了流星"]
    heart.wake_up()
    await heart.beat()
    assert heart.is_thinking
    await finish(rig)
    assert len(rig.sent) == (2 if split and not stop_on_failure else 1)
    assert rig.sent[0].route is not None and rig.sent[0].route.recipient_id == "owner"
    assert rig.sent[0].timeline_id is not None
    draft = rig.timeline.get(rig.sent[0].timeline_id)
    assert draft is not None and draft.metadata["initiative"]
    assert any(reflection.content in reason for reason in draft.metadata["reasons"])
    assert heart._initiative.state.contacts_today == 0
    return rig, store, ledger


def _confirm(message: OutgoingMessage) -> None:
    assert message.confirm_platform_delivery is not None
    message.confirm_platform_delivery(str(100 + (message.reply_segment or 0)))


def _reject(message: OutgoingMessage, reason: str = "拒绝") -> None:
    assert message.report_delivery_failure is not None
    message.report_delivery_failure(reason)


def _not_sent(env: Env, rig: Rig, ledger: Mock) -> None:
    draft_id = rig.sent[0].timeline_id
    assert draft_id is not None
    assert env.feedback.find_by_source(PROACTIVE_CONTACT, draft_id) is None
    assert not env.feedback.pending_dialogue()
    assert not rig.records(EVENT_PROACTIVE_SHARED)
    assert not rig.records(EVENT_INITIATIVE_RESULT)
    assert rig.heartbeat._initiative.state.pending_since is None
    assert rig.heartbeat._initiative.state.last_sent_at is None
    assert rig.heartbeat._initiative.state.contacts_today == 0
    ledger.note_interaction.assert_not_awaited()


def _sent(env: Env, rig: Rig, ledger: Mock, confirmed_at: datetime, inbox_order: int) -> None:
    [considered] = rig.records(EVENT_INITIATIVE_CONSIDERED)
    assert considered.metadata["sent"] is True
    assert considered.metadata["message_id"] == rig.sent[0].timeline_id
    expectation = env.feedback.get(considered.metadata["feedback_id"])
    assert expectation and expectation.outcome is Outcome.UNKNOWN
    [followup] = env.feedback.pending_dialogue()
    assert followup.category == PROACTIVE_THREAD_FOLLOWUP
    [share] = rig.records(EVENT_PROACTIVE_SHARED)
    [reflection] = rig.records("nightly_reflection")
    assert share.metadata["reflection_id"] == reflection.id
    assert share.metadata["message_id"] == rig.sent[0].timeline_id
    owner = env.people.find("qq", "owner")
    assert owner is not None
    ledger.note_interaction.assert_awaited_once_with(
        owner.id, outbound=True, at=confirmed_at, inbox_order=inbox_order
    )
    first = rig.records(EVENT_REPLY_DELIVERED)[0]
    assert first.metadata["confirmed_at"] == confirmed_at.isoformat()
    assert first.metadata["inbox_water"] == inbox_order
    assert rig.heartbeat._initiative.state.contacts_today == 1


@pytest.mark.parametrize(
    "reason", ["QQ 未确认这段回复投递成功。", "等待 QQ 投递确认超时，无法确认这段回复是否送达。"]
)
async def test_legacy_qq_does_not_count_rejection_or_timeout_as_sent(env: Env, reason: str) -> None:
    rig, _, ledger = await _outreach(env)
    [message] = rig.sent
    assert not rig.records(EVENT_INITIATIVE_CONSIDERED)
    _not_sent(env, rig, ledger)
    _reject(message, reason)
    _confirm(message)
    await rig.heartbeat.flush_channel_records()
    [failure] = rig.records(EVENT_REPLY_DELIVERY_FAILED)
    assert reason in failure.content
    assert not rig.records(EVENT_REPLY_DELIVERED)
    [considered] = rig.records(EVENT_INITIATIVE_CONSIDERED)
    assert considered.metadata["sent"] is False
    env.clock.advance(timedelta(hours=7))
    await rig.heartbeat._initiative.settle_timeout(env.clock.now())
    _not_sent(env, rig, ledger)


@pytest.mark.parametrize("results", [(True, False), (False, True), (True, True), (False, False)])
async def test_legacy_qq_first_confirmed_part_settles_once(
    env: Env, results: tuple[bool, bool]
) -> None:
    rig, store, ledger = await _outreach(env, split=True)
    _not_sent(env, rig, ledger)
    first_confirmation = None
    for i, (part, success) in enumerate(zip(rig.sent, results, strict=True)):
        env.clock.advance(timedelta(minutes=1))
        if success and first_confirmation is None:
            first_confirmation = env.clock.now(), store.committed_message_id()
        (_confirm if success else _reject)(part)
        _confirm(part)
        _reject(part)
        await rig.heartbeat.flush_channel_records()
        if any(results[: i + 1]):
            assert first_confirmation is not None
            _sent(env, rig, ledger, *first_confirmation)
        else:
            _not_sent(env, rig, ledger)
            if i == 0:
                assert not rig.records(EVENT_INITIATIVE_CONSIDERED)
    assert len(rig.records(EVENT_REPLY_DELIVERED)) == sum(results)
    assert len(rig.records(EVENT_REPLY_DELIVERY_FAILED)) == 2 - sum(results)
    [considered] = rig.records(EVENT_INITIATIVE_CONSIDERED)
    assert considered.metadata["sent"] is any(results)


async def test_legacy_qq_rejected_first_discards_unsent_tail(env: Env) -> None:
    rig, _, ledger = await _outreach(env, split=True, stop_on_failure=True)
    _reject(rig.sent[0])
    await rig.heartbeat.beat()
    assert len(rig.sent) == 1
    assert len(rig.records(EVENT_REPLY_DELIVERY_FAILED)) == 2
    [considered] = rig.records(EVENT_INITIATIVE_CONSIDERED)
    assert considered.metadata["sent"] is False
    _not_sent(env, rig, ledger)


async def test_legacy_qq_shares_finding_on_first_positive_receipt_in_reverse_order(
    env: Env,
) -> None:
    with closing(FindingStore(env.path / "aureus.db", env.clock)) as findings:
        findings.open()
        finding = findings.add(1, "流星雨", "天文", "https://example.test")
        rig, store, ledger = await _outreach(env, split=True, findings=findings)
        first, second = rig.sent
        assert findings.get(finding.id) == finding
        env.clock.advance(timedelta(minutes=1))
        sent_at = env.clock.now()
        inbox_order = store.committed_message_id()
        _confirm(second)
        intervening = store.add(_incoming("other", "between"))
        assert intervening and intervening.id > inbox_order
        env.clock.advance(timedelta(minutes=1))
        _confirm(first)
        await rig.heartbeat.flush_channel_records()
        _sent(env, rig, ledger, sent_at, inbox_order)
        [shared] = rig.records(EVENT_PROACTIVE_SHARED)
        assert shared.metadata["finding_id"] == finding.id
        assert findings.get(finding.id) == replace(
            finding, shared_at=sent_at, shared_record_id=second.timeline_id
        )
        assert rig.heartbeat._initiative.state.pending_since == sent_at


@pytest.mark.parametrize("mode", ["live", "unread", "before_only"])
async def test_legacy_qq_response_starts_at_confirmation(env: Env, mode: str) -> None:
    rig, store, ledger = await _outreach(env)
    heart = rig.heartbeat
    [message] = rig.sent
    env.clock.advance(timedelta(minutes=2))
    sent_at = env.clock.now()
    stamp = int(sent_at.timestamp())
    early = store.add(replace(_incoming("owner", "before"), source_timestamp=stamp))
    assert early
    _confirm(message)
    _confirm(message)
    answer = None
    if mode != "before_only":
        answer = store.add(replace(_incoming("owner", "after"), source_timestamp=stamp))
        assert answer
    env.clock.advance(timedelta(seconds=10))
    await heart.flush_channel_records()
    _sent(env, rig, ledger, sent_at, early.id)
    [followup] = env.feedback.pending_dialogue()
    assert heart._initiative.state.pending_since == heart._initiative.state.last_sent_at == sent_at
    heart._submit_inbox([early])
    await heart._take_in_perceptions()
    assert not rig.records(EVENT_INITIATIVE_RESULT)
    if mode == "live":
        assert answer is not None
        heart._submit_inbox([answer])
        await heart._take_in_perceptions()
        assert len(rig.records(EVENT_INITIATIVE_RESULT)) == 1
    env.clock.advance(timedelta(hours=6))
    await heart._initiative.settle_timeout(env.clock.now())
    assert heart._dialogue_feedback is not None
    await heart._dialogue_feedback.settle()
    [result] = rig.records(EVENT_INITIATIVE_RESULT)
    assert message.timeline_id is not None
    answered = mode != "before_only"
    assert result.metadata == {
        "answered": answered,
        "message_id": message.timeline_id,
        "action_memory": {
            "version": 1,
            "action": "initiative",
            "status": "answered" if answered else "expired",
            "text": "主动联系后，在观察期内收到回应。"
            if answered
            else "主动联系后，观察期内未收到回应。",
            "account_id": "",
            "target": str(message.timeline_id),
            "observation_id": None,
        },
    }
    record = env.feedback.find_by_source(PROACTIVE_CONTACT, message.timeline_id)
    outcome = Outcome.FAILURE if mode == "before_only" else Outcome.SUCCESS
    assert record and record.outcome is outcome
    settled = env.feedback.get(followup.id)
    assert settled and settled.outcome is outcome
