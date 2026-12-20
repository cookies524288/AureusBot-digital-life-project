"""Restart contact and settlement checks using real inbox and timeline tables."""

from dataclasses import replace
from datetime import timedelta
from threading import get_ident

import pytest

from aureus.common.config import CortisolConfig
from aureus.feedback import PROACTIVE_CONTACT, Outcome
from aureus.heartbeat import EVENT_INITIATIVE_RESULT, EVENT_MESSAGE, Perception, TrustLevel
from aureus.heartbeat.cortisol import CortisolTiming
from aureus.heartbeat.inbox_attention import InboxAttention
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.perception import MessageComponent, MessageRoute
from aureus.heartbeat.proactive_candidates import group_target
from aureus.heartbeat.reply_records import INTERNAL_REPLY_RECORD, DeliveryStamp, delivery_callbacks
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_initiative_flow import Env, consider, env
from tests.heartbeat.test_judging_flow import CHANNEL, Rig

__all__ = ["env"]
pytestmark = pytest.mark.asyncio


def _setup(env: Env) -> tuple[Rig, InboxStore]:
    rig = env.build(wake=False)
    env.people.ensure_user("阿明", [("qq", "owner")])
    store = InboxStore(env.path / "aureus.db", env.clock)
    heart = rig.heartbeat
    heart.attach_channel("qq", rig.sent.append)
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
    heart.set_inbox_route_filter(lambda key: key.account_id == "bot")
    return rig, store


def _incoming(who: str, ref: str, *, group: bool = False) -> Perception:
    return Perception(
        "qq",
        who,
        ref,
        VisibilityScope.GROUP if group else VisibilityScope.PRIVATE,
        TrustLevel.VERIFIED_USER if who == "owner" and not group else TrustLevel.VERIFIED_CONTACT,
        MessageRoute("bot", "group" if group else "private", "room" if group else who, ref),
    )


@pytest.mark.parametrize("seconds_before", [None, 0, 1])
async def test_lobby_settles_expired_contact_after_receiving_queued_original(
    env: Env, seconds_before: int | None
) -> None:
    rig, store = _setup(env)
    heart = rig.heartbeat
    heart._config = heart._config.model_copy(update={"unified_lobby_wakeup_enabled": True})
    sent = rig.timeline.append(
        EVENT_MESSAGE, "question", ActorType.ME, metadata={"initiative": True, "to_user": True}
    )
    heart._initiative.config = heart._initiative.config.model_copy(
        update={"answer_window_hours": 1.0}
    )
    heart.wake_up()
    env.clock.advance(timedelta(hours=1))
    if seconds_before is not None:
        source = int(env.clock.now().timestamp()) - seconds_before
        original = store.add(replace(_incoming("owner", "reply"), source_timestamp=source))
        assert original
        heart._submit_inbox([original])
    for _ in range(3):
        await heart.beat()
    [result] = rig.records(EVENT_INITIATIVE_RESULT)
    assert result.metadata == {"message_id": sent.id, "answered": seconds_before == 1}
    assert heart._initiative.state.unanswered_streak == int(seconds_before is None)
    assert not any(
        r.metadata.get("initiative") and r.id != sent.id for r in rig.records(EVENT_MESSAGE)
    )


@pytest.mark.parametrize("mode", ["live", "unread", "sync", "async"])
@pytest.mark.parametrize("reply_minutes", [None, 60, 120, 360])
async def test_group_windows_are_independent_across_restarts(
    env: Env, mode: str, reply_minutes: int | None
) -> None:
    rig, store = _setup(env)
    tracker = rig.heartbeat._initiative
    # Legacy groups keep the six-hour window even with a new one-hour setting.
    tracker.config = tracker.config.model_copy(
        update={"group_cooldown_hours": 0.5, "group_answer_window_hours": 1.0}
    )
    reply = _incoming("member", "answer", group=True)
    route = ConversationKey.from_perception(reply)
    key = group_target(route)
    if mode in {"live", "unread"}:
        rig.heartbeat.wake_up()
    ids: list[int] = []
    start = env.clock.now()
    for index in range(2):
        if index:
            env.clock.advance(timedelta(minutes=90))
        sent = rig.timeline.append(
            EVENT_MESSAGE,
            "question",
            ActorType.ME,
            visibility=VisibilityScope.GROUP,
            metadata={
                "initiative": True,
                "initiative_target": key,
                "channel": "qq",
                "account_id": route.account_id,
                "recipient_id": route.recipient_id,
                "message_type": "group",
            },
        )
        ids.append(sent.id)
        env.feedback.record_expectation(PROACTIVE_CONTACT, 0.6, source_id=sent.id)
        if mode in {"live", "unread"}:
            tracker._note_recorded(sent)
    env.clock.advance(timedelta(hours=7))
    if reply_minutes is not None:
        stamp = int((start + timedelta(minutes=reply_minutes)).timestamp())
        row = store.add(replace(reply, source_timestamp=stamp))
        assert row is not None
        if mode == "live":
            rig.heartbeat._submit_inbox([row])
            await rig.heartbeat._take_in_perceptions()
    if mode == "sync":
        rig.heartbeat.wake_up()
    if mode == "async":
        rig.heartbeat.request_stop()
        await rig.heartbeat.run()
    await tracker.settle_timeout(env.clock.now())
    await tracker.settle_timeout(env.clock.now())
    expected = {ids[0]: reply_minutes in (60, 120), ids[1]: reply_minutes in (120, 360)}
    results = rig.records(EVENT_INITIATIVE_RESULT)
    assert len(results) == 2
    assert {r.metadata["message_id"]: r.metadata["answered"] for r in results} == expected
    for message_id, answered in expected.items():
        feedback = env.feedback.find_by_source(PROACTIVE_CONTACT, message_id)
        assert feedback and feedback.outcome is (Outcome.SUCCESS if answered else Outcome.FAILURE)
    assert tracker.target_state(key, env.clock.now()).pending_since is None
    assert tracker.target_state(key, env.clock.now()).unanswered_streak == 0


@pytest.mark.parametrize("mode", ["live", "unread", "sync", "async"])
@pytest.mark.parametrize(("private_hours", "group_hours"), [(1, 6), (6, 1)])
@pytest.mark.parametrize("group", [False, True])
@pytest.mark.parametrize("offset", [-1, 0, 1])
async def test_j09_first_response_uses_confirmed_window_once(
    env: Env, mode: str, group: bool, private_hours: int, group_hours: int, offset: int
) -> None:
    rig, store = _setup(env)
    heart = rig.heartbeat
    tracker = heart._initiative
    hours = group_hours if group else private_hours
    tracker.config = tracker.config.model_copy(
        update={"answer_window_hours": private_hours, "group_answer_window_hours": group_hours}
    )
    heart.wake_up()
    who = "member" if group else "owner"
    answer = _incoming(who, "first", group=group)
    route = ConversationKey.from_perception(answer)
    key = group_target(route) if group else "user"
    details = {"initiative_target": key, "reasons": ["contact"]}
    sent = await tracker.record_message(
        "contact",
        answer.visibility,
        {
            **details,
            INTERNAL_REPLY_RECORD: True,
            "channel": "qq",
            "account_id": route.account_id,
            "recipient_id": route.recipient_id,
            "message_type": route.kind,
        },
    )
    assert sent.metadata["initiative_answer_window_hours"] == hours
    env.clock.advance(timedelta(minutes=5))
    stamp = DeliveryStamp(env.clock.now(), store.committed_message_id())
    notify = tracker.delivery_receipts(sent, details, 1, heart._defer_record)

    async def first_delivery() -> None:
        confirmed = notify(1, True)
        assert confirmed is not None
        await confirmed(stamp)

    confirm, _ = delivery_callbacks(
        rig.timeline,
        sent,
        sent.content,
        1,
        confirmation=lambda: stamp,
        on_confirm=first_delivery,
        defer=heart._defer_record,
    )
    confirm()
    await heart.flush_channel_records()
    assert tracker.target_state(key, env.clock.now()).pending_since == stamp.at
    assert tracker.state.contacts_today == 1
    env.clock.advance(timedelta(hours=hours, seconds=-1))
    await tracker.settle_timeout(env.clock.now())
    assert not rig.records(EVENT_INITIATIVE_RESULT)
    env.clock.advance(timedelta(seconds=offset + 1))
    first = store.add(answer)
    assert first is not None
    env.clock.advance(timedelta(hours=7))
    store.add(_incoming(who, "late", group=group))
    if mode == "live":
        heart._submit_inbox([first])
        await heart._take_in_perceptions()
    if mode in {"sync", "async"}:
        await heart.shut_down()
        rig, _ = _setup(env)
        heart = rig.heartbeat
        tracker = heart._initiative
        tracker.config = tracker.config.model_copy(
            update={"answer_window_hours": group_hours, "group_answer_window_hours": private_hours}
        )
        if mode == "sync":
            heart.wake_up()
        else:
            heart.request_stop()
            await heart.run()
    if mode != "unread":
        assert len(rig.records(EVENT_INITIATIVE_RESULT)) == 1
    await tracker.settle_timeout(env.clock.now())
    await tracker.settle_timeout(env.clock.now())
    [result] = rig.records(EVENT_INITIATIVE_RESULT)
    assert result.metadata["message_id"] == sent.id
    assert result.metadata["answered"] is (offset < 0)
    feedback = env.feedback.find_by_source(PROACTIVE_CONTACT, sent.id)
    assert feedback and feedback.outcome is (Outcome.SUCCESS if offset < 0 else Outcome.FAILURE)
    assert env.feedback.confidence(PROACTIVE_CONTACT).samples == 1
    assert tracker.target_state(key, env.clock.now()).pending_since is None
    await heart.shut_down()
    restarted, _ = _setup(env)
    restarted.heartbeat.wake_up()
    assert len(restarted.records(EVENT_INITIATIVE_RESULT)) == 1
    assert env.feedback.confidence(PROACTIVE_CONTACT).samples == 1


async def test_cortisol_reads_feedback_off_the_heartbeat(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = env.build(due_reminder=True)
    await rig.exchange("hello")
    rig.heartbeat._proactive._cortisol = CortisolTiming(
        CortisolConfig(enabled=True), env.clock.now().tzinfo, env.feedback
    )
    threads: list[int] = []
    lookup = env.feedback.commitment_failures

    def observe(*args):
        threads.append(get_ident())
        return lookup(*args)

    monkeypatch.setattr(env.feedback, "commitment_failures", observe)
    await consider(env, rig)
    assert threads and get_ident() not in threads


@pytest.mark.parametrize(
    ("actor", "sender", "scope", "metadata", "answered"),
    [
        (ActorType.USER, "", VisibilityScope.USER_ONLY, {}, True),
        (ActorType.USER, "", VisibilityScope.GROUP, {}, False),
        (ActorType.PERSON, "", VisibilityScope.USER_ONLY, {}, False),
        (ActorType.USER, "unknown", VisibilityScope.USER_ONLY, {}, False),
        (ActorType.USER, "", VisibilityScope.USER_ONLY, {"trust": "unverified"}, False),
        (ActorType.USER, "", VisibilityScope.USER_ONLY, {"qq_social_notice": "reaction"}, False),
        (ActorType.USER, "", VisibilityScope.USER_ONLY, {"direction": "recalled"}, False),
        (
            ActorType.USER,
            "web-user",
            VisibilityScope.USER_ONLY,
            {"channel": "web", "trust": "verified_user"},
            False,
        ),
    ],
)
async def test_legacy_private_answer_can_settle_but_never_authorize_a_channel(
    env: Env,
    actor: ActorType,
    sender: str,
    scope: VisibilityScope,
    metadata: dict[str, str],
    answered: bool,
) -> None:
    rig, _ = _setup(env)
    sent = rig.timeline.append(
        EVENT_MESSAGE,
        "最近怎么样",
        ActorType.ME,
        visibility=VisibilityScope.USER_ONLY,
        metadata={"initiative": True, "to_user": True, "channel": CHANNEL},
    )
    env.clock.advance(timedelta(minutes=1))
    rig.timeline.append(EVENT_MESSAGE, "我在", actor, sender, visibility=scope, metadata=metadata)
    rig.heartbeat.wake_up()
    assert rig.heartbeat._last_user_contact is None
    assert not rig.sent
    results = rig.records(EVENT_INITIATIVE_RESULT)
    if answered:
        assert [r.metadata for r in results] == [{"message_id": sent.id, "answered": True}]
    else:
        assert not results
        assert rig.heartbeat._initiative.state.pending_since == sent.timestamp


@pytest.mark.parametrize("mode", ["qq", "local", "blocked", "recalled", "backlog"])
async def test_restart_uses_latest_available_bound_private_original(env: Env, mode: str) -> None:
    rig, store = _setup(env)
    start = env.clock.now()
    env.clock.advance(timedelta(minutes=1))
    rig.timeline.append(
        EVENT_MESSAGE,
        "本地",
        ActorType.USER,
        "local",
        visibility=VisibilityScope.USER_ONLY,
        metadata={"channel": CHANNEL, "trust": TrustLevel.VERIFIED_USER},
    )
    env.clock.advance(timedelta(minutes=1))
    valid = _incoming("owner", "valid")
    if mode == "backlog":
        valid = replace(valid, source_timestamp=int(start.timestamp()))
    row = store.add(valid)
    assert row is not None
    if mode == "recalled":
        store.mark_recalled(row.conversation, "valid")
    if mode == "blocked":
        rig.heartbeat.set_inbox_route_filter(lambda _: False)
    env.clock.advance(timedelta(minutes=1))
    store.add(
        replace(_incoming("owner", "reaction"), components=(MessageComponent("reaction", 0),))
    )
    store.add(
        replace(
            _incoming("owner", "temp"),
            route=MessageRoute("bot", "private", "owner", "temp", "room"),
        )
    )
    store.add(
        replace(
            _incoming("owner", "other"), route=MessageRoute("another", "private", "owner", "other")
        )
    )
    store.add(replace(_incoming("stranger", "spoof"), trust=TrustLevel.VERIFIED_USER))
    store.add(_incoming("owner", "chat", group=True))
    if mode == "local":
        rig.timeline.append(
            EVENT_MESSAGE,
            "本地更新",
            ActorType.USER,
            "local",
            visibility=VisibilityScope.USER_ONLY,
            metadata={"channel": CHANNEL, "trust": TrustLevel.VERIFIED_USER},
        )
    rig.heartbeat.wake_up()
    restored = rig.heartbeat._last_user_contact
    assert restored is not None
    assert restored.content == (
        "valid" if mode == "qq" else "本地更新" if mode == "local" else "本地"
    )


@pytest.mark.parametrize("kind", ["user", "friend", "group"])
@pytest.mark.parametrize("when", ["before_restart", "live", "boundary"])
async def test_first_real_response_settles_once_per_target(env: Env, kind: str, when: str) -> None:
    rig, store = _setup(env)
    who = "owner" if kind == "user" else "friend"
    person = env.people.find("qq", "owner") if kind == "user" else env.people.meet("qq", who)
    assert person
    response = _incoming(who, "response", group=kind == "group")
    route = ConversationKey.from_perception(response)
    target = (
        group_target(route)
        if kind == "group"
        else "user"
        if kind == "user"
        else f"friend:{person.id}"
    )
    sent = rig.timeline.append(
        EVENT_MESSAGE,
        "最近怎么样",
        ActorType.ME,
        visibility=VisibilityScope.PRIVATE,
        metadata={
            "initiative": True,
            "initiative_target": target,
            "channel": "qq",
            "account_id": route.account_id,
            "recipient_id": route.recipient_id,
            "message_type": route.kind,
            "person_id": None if kind == "group" else person.id,
        },
    )
    env.clock.advance(timedelta(minutes=5))
    old = int((sent.timestamp - timedelta(minutes=1)).timestamp())
    stale = store.add(replace(_incoming(who, "old", group=kind == "group"), source_timestamp=old))
    assert stale is not None
    store.add(
        replace(
            _incoming(who, "reaction", group=kind == "group"),
            components=(MessageComponent("reaction", 0),),
        )
    )
    store.add(
        replace(_incoming(who, "unknown", group=kind == "group"), trust=TrustLevel.UNVERIFIED)
    )
    store.add(replace(_incoming(who, "self", group=kind == "group"), sender_id="bot"))
    store.add(_incoming(who, "withdrawn", group=kind == "group"))
    store.mark_recalled(route, "withdrawn")
    if when == "live":
        rig.heartbeat.wake_up()
        rig.heartbeat._submit_inbox([stale])
        await rig.heartbeat._take_in_perceptions()
        assert not rig.records(EVENT_INITIATIVE_RESULT)
    env.clock.advance(timedelta(minutes=355 if when == "boundary" else 55))
    first = store.add(response)
    assert first
    if when != "live":
        env.clock.advance(timedelta(hours=7))
        store.add(_incoming(who, "late", group=kind == "group"))
        rig.heartbeat.wake_up()
    else:
        rig.heartbeat._submit_inbox([first])
        await rig.heartbeat._take_in_perceptions()
    [result] = rig.records(EVENT_INITIATIVE_RESULT)
    assert result.metadata["answered"] is (when != "boundary")
    assert result.metadata["message_id"] == sent.id
    assert result.metadata.get("initiative_target", "user") == target
    assert rig.heartbeat._initiative.state.contacts_today == 1
    await rig.heartbeat.shut_down()
    restarted, _ = _setup(env)
    restarted.heartbeat.wake_up()
    assert len(restarted.records(EVENT_INITIATIVE_RESULT)) == 1
    state = restarted.heartbeat._initiative.target_state(target, env.clock.now())
    assert state.pending_since is None and state.unanswered_streak == 0


async def test_old_qq_backfill_does_not_displace_a_newer_live_contact(env: Env) -> None:
    rig, store = _setup(env)
    rig.heartbeat.wake_up()
    env.clock.advance(timedelta(minutes=5))
    old = int(env.clock.now().timestamp())
    env.clock.advance(timedelta(minutes=1))
    await rig.exchange("本地更新")
    stale = store.add(replace(_incoming("owner", "迟到"), source_timestamp=old))
    assert stale
    rig.heartbeat._submit_inbox([stale])
    await rig.heartbeat._take_in_perceptions()
    contact = rig.heartbeat._last_user_contact
    assert contact is not None and contact.channel == CHANNEL


@pytest.mark.parametrize("mode", ["async", "live", "blocked", "future", "queued"])
async def test_send_second_requires_actual_later_receipt_and_current_route(
    env: Env, mode: str
) -> None:
    rig, store = _setup(env)
    env.clock.advance(timedelta(microseconds=300000))
    stamp = int(env.clock.now().timestamp())
    incoming = replace(_incoming("owner", "同秒"), source_timestamp=stamp + int(mode == "future"))
    if mode == "queued":
        store.add(incoming)
    sent = rig.timeline.append(
        EVENT_MESSAGE,
        "最近怎么样",
        ActorType.ME,
        visibility=VisibilityScope.PRIVATE,
        metadata={"initiative": True, "initiative_target": "user", "channel": "qq"},
    )
    if mode == "live":
        rig.heartbeat.wake_up()
    env.clock.advance(timedelta(microseconds=100000))
    if mode == "blocked":
        rig.heartbeat.set_inbox_route_filter(lambda _: False)
    if mode != "queued":
        row = store.add(incoming)
        assert row
        if mode == "live":
            rig.heartbeat._submit_inbox([row])
            await rig.heartbeat._take_in_perceptions()
    if mode == "async":
        rig.heartbeat.request_stop()
        await rig.heartbeat.run()
    elif mode != "live":
        rig.heartbeat.wake_up()
    results = rig.records(EVENT_INITIATIVE_RESULT)
    if mode in ("live", "async"):
        assert [r.metadata for r in results] == [{"answered": True, "message_id": sent.id}]
    else:
        assert not results
