"""R71: only a final refusal of a real input can spend a cold shoulder."""

from datetime import timedelta
from pathlib import Path

import pytest

from aureus.heartbeat import Heartbeat
from aureus.heartbeat.chat_plugins import ChatRequest
from aureus.heartbeat.events import EVENT_REPLY_DECLINED
from aureus.hormones import HormoneKind, Hormones, HormoneTrigger
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.timeline import TimelineQuery, VisibilityScope
from tests.heartbeat.test_hormones_behavior import ANGRY
from tests.heartbeat.test_lobby_release_h05 import OWNER, _add_dm, _FollowupOrgans, _make_qq_env
from tests.heartbeat.test_residence import finish_round
from tests.planner_fixtures import is_reply_review


class _WaitOrgans(_FollowupOrgans):
    def __init__(self, *, wait: bool = True) -> None:
        super().__init__()
        self.wait = wait
        self.plans: list[OrganRequest] = []

    async def call(self, request: OrganRequest) -> OrganResponse:
        if request.context.get("task") != "plan":
            return await super().call(request)
        self.plans.append(request)
        if self.wait and len(self.plans) == 1:
            action = ToolCall("wait", "pause", {"seconds": 5})
        else:
            action = ToolCall("stop", "silent", {})
        return OrganResponse("planner", "", tool_calls=(action,))


def _anger(heart: Heartbeat, person_id: int) -> Hormones:
    hormones = Hormones(ANGRY)
    now = heart._clock.now()
    hormones.add(
        [
            HormoneTrigger(
                HormoneKind.ANGER,
                0.4,
                now,
                person_id,
                "Synthetic offense",
                1,
                VisibilityScope.USER_ONLY,
            )
        ],
        now,
    )
    heart._hormones = heart._conversation.feedback._hormones = hormones
    return hormones


@pytest.mark.asyncio
@pytest.mark.parametrize("registration", ["success", "rejected"])
async def test_wait_is_not_decline(tmp_path: Path, registration: str) -> None:
    organs = _WaitOrgans()
    heart, store, chat, people, clock, sent, closables = _make_qq_env(
        tmp_path, organs, chat_rechecks_enabled=registration == "success"
    )
    try:
        owner = people.find("qq", OWNER)
        assert owner
        hormones = _anger(heart, owner.id)
        row = _add_dm(store, "original")
        heart.on_inbox_message(row)
        await finish_round(heart)
        assert "可以选择这次不回复" in organs.plans[0].prompt
        assert not sent
        declines = TimelineQuery(event_type=EVENT_REPLY_DECLINED)
        if registration == "success":
            assert chat.has_timed_items()
            assert not hormones.effects(
                clock.now(), person_id=owner.id, viewer_is_user=True
            ).must_reply
            assert not heart._timeline.query(declines)
            assert not await chat.recheck("wait", row.perception, 5)
            clock.advance(timedelta(seconds=5))
            await finish_round(heart)
            assert len(organs.plans) == 2
            assert "定时回看，并非新来信" in organs.plans[-1].prompt
        assert not chat.has_timed_items()
        assert not sent and len(heart._timeline.query(declines)) == 1
        assert hormones.effects(clock.now(), person_id=owner.id, viewer_is_user=True).must_reply
        if registration == "success":
            # Even a second external registration for this same anchor is not new input.
            assert await chat.recheck("wait", row.perception, 5)
            clock.advance(timedelta(seconds=5))
            await finish_round(heart)
            assert not sent and "上次已经冷处理过一次" not in organs.plans[-1].prompt
            assert "可以选择这次不回复" not in organs.plans[-1].prompt
        previous_declines = heart._timeline.query(declines)
        heart.on_inbox_message(_add_dm(store, "distinct"))
        await finish_round(heart)
        assert "上次已经冷处理过一次" in organs.plans[-1].prompt
        assert len(sent) == 1 and sent[0].confirm_delivery
        assert hormones.effects(clock.now(), person_id=owner.id, viewer_is_user=True).must_reply
        sent[0].confirm_delivery()
        await heart.flush_channel_records()
        assert not hormones.effects(clock.now(), person_id=owner.id, viewer_is_user=True).must_reply
        await finish_round(heart)
        review = organs.plans[-1]
        assert is_reply_review(review) and review.tool_history[-1].calls[-1].name == "stop"
        assert "上次已经冷处理过一次" not in review.prompt
        assert len(sent) == 1 and heart._timeline.query(declines) == previous_declines
        assert not hormones.effects(clock.now(), person_id=owner.id, viewer_is_user=True).must_reply
    finally:
        await heart.shut_down()
        for item in closables:
            item.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["followup", "answered", "reminder"])
@pytest.mark.parametrize("previous", [False, True])
async def test_recheck_has_no_new_conflict_turn(tmp_path: Path, kind: str, previous: bool) -> None:
    organs = _WaitOrgans(wait=False)
    heart, store, chat, people, clock, sent, closables = _make_qq_env(tmp_path, organs)
    try:
        owner = people.find("qq", OWNER)
        assert owner
        hormones = _anger(heart, owner.id)
        if previous:
            hormones.note_decline(owner.id, clock.now())
        row = _add_dm(store, "original")
        store.mark_read([row.id])
        if kind == "reminder":
            result = await chat.run(
                row.perception,
                ChatRequest("create_reminder", text="检查计划", seconds=5),
                writable=True,
            )
            assert "已登记" in result
        else:
            assert await chat.recheck(
                "wait" if kind == "answered" else "followup", row.perception, 5, answered=True
            )
        clock.advance(timedelta(seconds=5))
        await finish_round(heart)
        [plan] = organs.plans
        assert "定时回看，并非新来信" in plan.prompt
        assert "上次已经冷处理过一次" not in plan.prompt
        assert "可以选择这次不回复" not in plan.prompt
        assert not sent and not chat.has_timed_items()
        assert (
            hormones.effects(clock.now(), person_id=owner.id, viewer_is_user=True).must_reply
            is previous
        )
    finally:
        await heart.shut_down()
        for item in closables:
            item.close()
