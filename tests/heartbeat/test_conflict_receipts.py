"""D69 conflict counters follow the first confirmed reply to the selected person."""

import asyncio
from datetime import timedelta

import pytest

from aureus.heartbeat import OutgoingMessage, Perception, TrustLevel
from aureus.heartbeat.conversation_round import _Heard, _Thought, _ThoughtOutcome
from aureus.heartbeat.events import (
    EVENT_MESSAGE,
    EVENT_REPLY_DELIVERED,
    EVENT_REPLY_DELIVERY_FAILED,
)
from aureus.heartbeat.perception import MessageRoute, QQChatAction
from aureus.heartbeat.reply_outbox import EmojiReplyPart
from aureus.hormones import HormoneEffects, HormoneKind, HormoneTrigger, RetaliationMode
from aureus.organs import OrganResponse
from aureus.safety import ACTION_REPLY_TO_USER, PermissionDecision
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_hormones_behavior import ANGRY, DECLINE, Env, _judgment
from tests.heartbeat.test_hormones_behavior import env as env
from tests.heartbeat.test_judging_flow import CHANNEL, PLAN, Rig

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("required", [False, True])
async def test_failed_allowed_retort_preserves_conflict(env: Env, required: bool) -> None:
    rig, hormones = env.build(
        [_judgment(1.0)], config=ANGRY, plans=[PLAN, DECLINE, DECLINE] if required else [PLAN, PLAN]
    )
    assert hormones is not None
    await rig.exchange("First offense")
    person = rig.records(EVENT_MESSAGE)[0].metadata["person_id"]
    if required:
        await rig.exchange("Decline this time")
    before = hormones.effects(env.clock.now(), person_id=person, viewer_is_user=True)
    assert before.retaliation is RetaliationMode.ALLOWED and before.must_reply is required

    def reject(message: OutgoingMessage) -> None:
        raise OSError("Synthetic delivery error")

    rig.heartbeat.detach_channel(CHANNEL)
    rig.heartbeat.attach_channel(CHANNEL, reject)
    await rig.exchange("Please reply")
    draft = rig.records(EVENT_MESSAGE)[-1]
    assert draft.metadata["hormones"]["retaliation"] == "allowed"
    assert draft.metadata.get("forced_by_must_reply", False) is required
    [failure] = rig.records(EVENT_REPLY_DELIVERY_FAILED)
    assert failure.metadata["reply_id"] == draft.id
    after = hormones.effects(env.clock.now(), person_id=person, viewer_is_user=True)
    assert after.must_reply is required
    assert after.retaliations_used == 0


@pytest.mark.parametrize("blocked", ["invalid_plan", "permission"])
async def test_required_reply_still_requires_valid_plan_and_permission(
    env: Env, monkeypatch: pytest.MonkeyPatch, blocked: str
) -> None:
    plans = [PLAN, DECLINE] + (["invalid"] * 3 if blocked == "invalid_plan" else [DECLINE])
    rig, hormones = env.build([_judgment(1.0)], config=ANGRY, plans=plans)
    assert hormones is not None
    await rig.exchange("First offense")
    await rig.exchange("Decline this time")
    person = rig.records(EVENT_MESSAGE)[0].metadata["person_id"]
    assert hormones.effects(env.clock.now(), person_id=person, viewer_is_user=True).must_reply
    heart = rig.heartbeat
    assert heart.submit(
        Perception(
            CHANNEL, "local", "Please reply", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER
        )
    )
    await heart.beat()
    await heart.wait_for_thought()
    if blocked == "permission":
        # Revoke permission after a valid forced reply has been prepared.
        assert rig.organ_ids().count("replyer") == 2
        original = heart._permissions.check

        def check(action: str) -> PermissionDecision:
            if action == ACTION_REPLY_TO_USER:
                return PermissionDecision(False, "Synthetic denial")
            return original(action)

        monkeypatch.setattr(heart._permissions, "check", check)
    else:
        assert rig.organ_ids().count("replyer") == 1
    await heart.beat()
    assert len(rig.records(EVENT_REPLY_DELIVERED)) == 1
    assert len(rig.replies()) == 1
    assert hormones.effects(env.clock.now(), person_id=person, viewer_is_user=True).must_reply


def heard(rig: Rig, person_id: int) -> _Heard:
    sender = str(person_id)
    target = Perception(
        "qq",
        sender,
        "Synthetic message",
        VisibilityScope.PRIVATE,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "group", "group", sender),
    )
    record = rig.timeline.append(
        EVENT_MESSAGE,
        target.content,
        ActorType.PERSON,
        sender,
        metadata={"channel": "qq", "person_id": person_id},
    )
    return _Heard(target, record, False)


@pytest.mark.parametrize(
    "kind", ["split", "partial", "sticker", "poke", "sticker_before_failed_text"]
)
async def test_conflict_receipts_count_selected_person_once(env: Env, kind: str) -> None:
    rig, hormones = env.build([], config=ANGRY)
    assert hormones is not None
    heart = rig.heartbeat
    heart.attach_channel("qq", rig.sent.append, confirms_delivery=True)
    selected, other = 42, 43
    batch = [heard(rig, selected), heard(rig, other)]
    triggers = [
        HormoneTrigger(
            kind=HormoneKind.ANGER,
            rise=0.4,
            triggered_at=env.clock.now(),
            person_id=person,
            reason="Synthetic offense",
            source_record_id=source.record.id,
            source_visibility=VisibilityScope.PRIVATE,
        )
        for person, source in zip((selected, other), batch, strict=True)
    ]
    hormones.add(triggers, env.clock.now())
    for person in (selected, other):
        hormones.note_decline(person, env.clock.now())

    def effects(person: int) -> HormoneEffects:
        return hormones.effects(env.clock.now(), person_id=person, viewer_is_user=False)

    segments = ("Calm", "reply") if kind in ("split", "partial") else ()
    if kind == "sticker_before_failed_text":
        segments = ("Calm",)

    async def result() -> _ThoughtOutcome:
        return _ThoughtOutcome(
            response=OrganResponse("replyer", " ".join(segments)) if segments else None,
            reply_segments=segments,
            effects=effects(selected),
            target_record_id=batch[0].record.id,
            emoji=EmojiReplyPart("digest", before_text=True)
            if kind.startswith("sticker")
            else None,
            qq_action=QQChatAction("poke", target_id=str(selected)) if kind == "poke" else None,
        )

    task = asyncio.create_task(result())
    await task
    await heart._collect_outcome(_Thought(task, batch, heart._current_strategy()))
    first = rig.sent[0]
    if kind.startswith("sticker"):
        assert first.emoji_digest == "digest"
    assert first.recipient_id == str(selected)
    assert effects(selected).must_reply and effects(selected).retaliations_used == 0
    assert first.confirm_platform_delivery is not None
    first.confirm_platform_delivery("first")
    first.confirm_platform_delivery("first")
    await heart.flush_channel_records()
    mixed = kind == "sticker_before_failed_text"
    assert effects(selected).must_reply is mixed
    assert effects(selected).retaliations_used == (0 if mixed else 1)
    if kind in ("split", "partial", "sticker_before_failed_text"):
        env.clock.advance(timedelta(seconds=10))
        await heart.beat()
        _, second = rig.sent
        if kind == "split":
            assert second.confirm_platform_delivery is not None
            second.confirm_platform_delivery("second")
        else:
            assert second.report_delivery_failure is not None
            second.report_delivery_failure("Synthetic rejection")
        await heart.flush_channel_records()
    assert len(rig.records(EVENT_REPLY_DELIVERED)) == (2 if kind == "split" else 1)
    assert effects(selected).retaliations_used == (0 if mixed else 1)
    assert effects(selected).must_reply is mixed
    assert effects(other).retaliations_used == 0 and effects(other).must_reply
    env.clock.advance(timedelta(seconds=3 * ANGRY.anger_half_life_seconds))
    assert effects(selected).retaliation is RetaliationMode.OFF
    assert effects(selected).retaliations_used == 0 and not effects(other).must_reply
