"""D250：真实心跳与合成回执只累计当前驻留群的已交付文字轮次。"""

from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from aureus.heartbeat import Perception, TrustLevel
from aureus.heartbeat.conversation import _ThoughtOutcome
from aureus.heartbeat.perception import MessageComponent, MessageRoute, QQChatAction
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.reply_outbox import EmojiReplyPart
from aureus.organs import OrganRequest, OrganResponse
from aureus.timeline import TimelineQuery, VisibilityScope
from tests.heartbeat.test_residence import (
    Organs,
    active_inbox,
    finish_round,
    immediate_config,
    running_heart,
    save,
)
from tests.planner_fixtures import plan_response

pytestmark = pytest.mark.asyncio


class ColdOrgans(Organs):
    async def call(self, request: OrganRequest) -> OrganResponse:
        if request.context.get("task") == "plan":
            self.plans.append(request)
            return plan_response(
                request,
                {
                    "reply": True,
                    "intent": "回应",
                    "stay_in_conversation": True,
                    "addressed_to_me": "no",
                },
            )
        return await super().call(request)


@pytest.mark.parametrize("accepted", [True, False])
async def test_text_receipts_count_once_and_failure_counts_zero(
    tmp_path: Path, accepted: bool
) -> None:
    organs = ColdOrgans()
    organs.response = "第一段<n>第二段"
    config = immediate_config(
        reply_split_mode="explicit",
        typing_delay_enabled=True,
        typing_jitter_min_seconds=1,
        typing_jitter_max_seconds=1,
    )
    async with running_heart(tmp_path, config, organs, confirms_delivery=True) as (
        heart,
        store,
        clock,
        sent,
    ):
        heart.on_inbox_message(save(store, "current", "入场", mentioned=True))
        await finish_round(heart)
        assert [message.content for message in sent] == ["第一段"]
        assert heart._boredom.reading(clock.now()).sample_count == 0
        first = sent[0]
        assert first.confirm_delivery is not None and first.report_delivery_failure is not None
        if accepted:
            first.confirm_delivery()
            first.confirm_delivery()
        else:
            first.report_delivery_failure("合成拒绝")
            first.confirm_delivery()
        clock.advance(timedelta(seconds=10))
        await heart.beat()
        assert heart._boredom.reading(clock.now()).sample_count == int(accepted)
        if accepted:
            assert len(sent) == 2
            assert sent[1].confirm_delivery is not None
            sent[1].confirm_delivery()
            await heart.beat()
            reading = heart._boredom.reading(clock.now())
            assert (reading.sample_count, reading.cold_count) == (1, 1)
        records = heart._timeline.query(
            TimelineQuery(event_type="message", metadata={"outbox_internal": True})
        )
        assert records[-1].metadata["plan"]["addressed_to_me"] == "no"
        assert all("会话无聊值" not in request.prompt for request in organs.plans)


@pytest.mark.parametrize("switch_group", [True, False])
async def test_late_receipt_after_leave_and_same_group_reentry_is_ignored(
    tmp_path: Path, switch_group: bool
) -> None:
    organs = ColdOrgans()
    async with running_heart(tmp_path, immediate_config(), organs, confirms_delivery=True) as (
        heart,
        store,
        clock,
        sent,
    ):
        first = save(store, "current", "入场", mentioned=True)
        heart.on_inbox_message(first)
        await finish_round(heart)
        old = sent[0]
        if switch_group:
            for group in ("other", "current"):
                clock.advance(timedelta(seconds=1))
                heart.on_inbox_message(
                    save(
                        store, group, f"主人{group}", sender="owner", trust=TrustLevel.VERIFIED_USER
                    )
                )
                await finish_round(heart)
        else:
            inbox = active_inbox(heart)
            residence = inbox.residence
            started_at = inbox.residence_started_at
            record = heart._timeline.query(
                TimelineQuery(event_type="message", metadata={"inbox_message_id": first.id})
            )[0]
            leave = Plan(False, "结束驻留", None, "", stay_in_conversation=False)
            await inbox.apply_plan(leave, first.perception, record, now=clock.now())
            await heart.beat()
            assert inbox.active_conversation is None
            await inbox.apply_plan(
                replace(leave, stay_in_conversation=True), first.perception, record, now=clock.now()
            )
            assert inbox.residence is residence and inbox.residence_started_at == started_at
            heart.on_inbox_message(save(store, "current", "重新进入"))
            await finish_round(heart)
        assert old.confirm_delivery is not None
        old.confirm_delivery()
        await heart.beat()
        assert heart._boredom.reading(clock.now()).sample_count == 0
        assert sent[-1].confirm_delivery is not None
        sent[-1].confirm_delivery()
        await heart.beat()
        assert heart._boredom.reading(clock.now()).sample_count == 1


@pytest.mark.parametrize("kind", ["emoji", "action", "missing-plan", "missing-addressed"])
async def test_nontext_and_unknown_plans_do_not_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    async with running_heart(
        tmp_path, immediate_config(), ColdOrgans(), confirms_delivery=True
    ) as (heart, store, clock, sent):
        plan = Plan(True, "回应", None, "", stay_in_conversation=True, addressed_to_me="no")

        async def outcome(*args: object) -> _ThoughtOutcome:
            return _ThoughtOutcome(
                plan=None
                if kind == "missing-plan"
                else replace(plan, addressed_to_me=None)
                if kind == "missing-addressed"
                else plan,
                emoji=EmojiReplyPart("a" * 64) if kind == "emoji" else None,
                qq_action=QQChatAction("poke", target_id="visitor") if kind == "action" else None,
                response=OrganResponse("replyer", "文字") if kind.startswith("missing-") else None,
                reply_segments=("文字",) if kind.startswith("missing-") else (),
            )

        monkeypatch.setattr(heart._conversation, "_think", outcome)
        heart.on_inbox_message(save(store, "current", "入场", mentioned=True))
        await finish_round(heart)
        assert len(sent) == 1 and sent[0].confirm_delivery is not None
        sent[0].confirm_delivery()
        await heart.beat()
        assert heart._boredom.reading(clock.now()).sample_count == 0


@pytest.mark.parametrize(
    "contact", ["mention", "quote", "poke", "other-group", "unverified", "reaction"]
)
async def test_direct_contact_only_changes_current_latest_cold_sample(
    tmp_path: Path, contact: str
) -> None:
    async with running_heart(
        tmp_path, immediate_config(), ColdOrgans(), confirms_delivery=True
    ) as (heart, store, clock, sent):
        for number in range(2):
            heart.on_inbox_message(save(store, "current", str(number), mentioned=number == 0))
            await finish_round(heart)
            assert sent[-1].confirm_platform_delivery is not None
            sent[-1].confirm_platform_delivery(f"reply-{number}")
            await heart.beat()
        before = heart._boredom.reading(clock.now())
        assert (before.cold_count, before.sample_count) == (2, 2)
        clock.advance(timedelta(seconds=30))
        if contact == "quote":
            store.add_delivered(
                Perception(
                    "qq",
                    "bot",
                    "已确认回复",
                    VisibilityScope.GROUP,
                    TrustLevel.VERIFIED_CONTACT,
                    route=MessageRoute("bot", "group", "current", "reply-1"),
                ),
                sender_name="bot",
            )
        message = save(
            store,
            "other" if contact == "other-group" else "current",
            "直接来信",
            mentioned=contact != "quote",
            quote="reply-1" if contact == "quote" else None,
            trust=TrustLevel.UNVERIFIED if contact == "unverified" else TrustLevel.VERIFIED_CONTACT,
        )
        perception = message.perception
        if contact in ("poke", "reaction"):
            perception = replace(perception, components=(MessageComponent(contact, 0),))
        assert heart.submit(perception)
        await heart._take_in_perceptions()
        after = heart._boredom.reading(clock.now())
        assert after.sample_count == 2
        assert after.cold_count == (1 if contact in ("mention", "quote", "poke") else 2)
        assert after.stay_seconds == before.stay_seconds + 30
        active_inbox(heart).interrupt()
        await heart.beat()
        assert heart._boredom.reading(clock.now()).sample_count == 0
