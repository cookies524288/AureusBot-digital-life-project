"""R71 · D477: an explicit reminder retains one optional tired decision."""

from datetime import timedelta
from pathlib import Path

import pytest

from aureus.heartbeat import Heartbeat
from aureus.heartbeat.chat_plugins import ChatRequest
from aureus.heartbeat.events import EVENT_REPLY_DELIVERED
from aureus.heartbeat.platform_directory import PlatformConversationEntry
from aureus.organs import CallPurpose, OrganRequest, OrganResponse, ToolCall
from aureus.safety import ACTION_REPLY_TO_USER, PermissionDecision
from aureus.timeline import ActorType, TimelineQuery
from tests.heartbeat.test_lobby_release_h05 import OWNER, OWNER_KEY, _add_dm, _make_qq_env
from tests.heartbeat.test_residence import finish_round
from tests.heartbeat.test_wait_accounting import _anger, _WaitOrgans
from tests.planner_fixtures import is_reply_review


def _raise_fatigue(heart: Heartbeat) -> None:
    for idx in range(6):
        heart._timeline.append(
            EVENT_REPLY_DELIVERED,
            f"合成回复{idx}",
            ActorType.ME,
            metadata={"reply_id": 100 + idx, "segment": 1},
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    [
        "valid",
        "revoked",
        "missing",
        "sink",
        "wait",
        "followup",
        "newer",
        "sibling",
        "muted",
        "denied",
    ],
)
async def test_tired_explicit_reminder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    organs = _WaitOrgans(wait=False)
    heart, store, chat, people, clock, sent, closables = _make_qq_env(
        tmp_path, organs, fatigue_enabled=True
    )
    try:
        owner = people.find("qq", OWNER)
        assert owner
        hormones = _anger(heart, owner.id)
        hormones.note_decline(owner.id, clock.now())
        row = _add_dm(store, "original")
        store.mark_read([row.id])
        monkeypatch.delattr(chat, "permitted")
        if case in ("wait", "followup"):
            assert await chat.recheck("wait" if case == "wait" else "followup", row.perception, 5)
        else:
            result = await chat.run(
                row.perception,
                ChatRequest("create_reminder", text="合成提醒", seconds=5),
                writable=True,
            )
            assert "已登记" in result
        navigation = heart._navigation
        if case == "sibling":
            assert await chat.recheck("wait", row.perception, 10)
            navigation.current = PlatformConversationEntry(OWNER_KEY, "等待中")
        elif case == "revoked":
            chat.is_owner = lambda _: False
        elif case == "missing":
            store.mark_recalled(OWNER_KEY, "original")
        elif case == "sink":
            heart._sinks.pop("qq")
        elif case == "muted":
            monkeypatch.setattr(heart, "_session_enabled", lambda _: False)
        elif case == "denied":
            original = heart._permissions.check

            def check(action: str) -> PermissionDecision:
                if action == ACTION_REPLY_TO_USER:
                    return PermissionDecision(False, "Synthetic denial")
                return original(action)

            monkeypatch.setattr(heart._permissions, "check", check)
        _raise_fatigue(heart)
        clock.advance(timedelta(seconds=4))
        await heart.beat()
        assert heart._reading and heart._reading.fatigue.high
        assert chat.has_timed_items() and not organs.plans
        clock.advance(timedelta(seconds=1))
        await heart.beat()
        await heart.wait_for_thought()
        valid = case in ("valid", "sibling", "newer")
        assert len(organs.plans) == int(valid)
        if valid:
            [plan] = organs.plans
            assert plan.purpose == CallPurpose.OPTIONAL
            assert "合成提醒" in plan.prompt
            assert "上次已经冷处理过一次" not in plan.prompt
        if case == "newer":
            navigation.current = PlatformConversationEntry(OWNER_KEY, "较新一轮")
        await heart.beat()
        if case == "newer":
            assert navigation.current and navigation.current.display_name == "较新一轮"
        elif case == "sibling":
            assert navigation.current and navigation.current.key == OWNER_KEY
            assert chat.has_timed_items()
            clock.advance(timedelta(seconds=5))
            await heart.beat()
            assert navigation.current is None
        else:
            assert navigation.current is None
        await heart.beat()
        assert not sent and not chat.has_timed_items()
        assert len(organs.plans) == int(valid)
        attempts = heart._timeline.query(TimelineQuery(event_type="chat_recheck"))
        assert [item.metadata["anchor_inbox_id"] for item in attempts] == (
            [row.id] if valid else []
        )
        assert hormones.effects(clock.now(), person_id=owner.id, viewer_is_user=True).must_reply
    finally:
        await heart.shut_down()
        for item in closables:
            item.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("result", ["accepted", "rejected", "revoked"])
async def test_tired_reminder_obeys_delivery_boundary(tmp_path: Path, result: str) -> None:
    class Reply(_WaitOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") == "plan" and not request.tool_history:
                self.plans.append(request)
                reply = ToolCall("reply", "reminder", {"intent": "提醒", "reason": "已到期"})
                return OrganResponse("planner", "", tool_calls=(reply,))
            return await super().call(request)

    organs = Reply(wait=False)
    heart, store, chat, people, clock, sent, closables = _make_qq_env(
        tmp_path, organs, fatigue_enabled=True
    )
    try:
        owner = people.find("qq", OWNER)
        assert owner
        hormones = _anger(heart, owner.id)
        hormones.note_decline(owner.id, clock.now())
        row = _add_dm(store, "original")
        store.mark_read([row.id])
        saved = await chat.run(
            row.perception,
            ChatRequest("create_reminder", text="合成提醒", seconds=5),
            writable=True,
        )
        assert "已登记" in saved
        _raise_fatigue(heart)
        clock.advance(timedelta(seconds=5))
        await heart.beat()
        assert heart._reading and heart._reading.fatigue.high
        await heart.wait_for_thought()
        if result == "revoked":
            chat.allows = lambda _: False
        await heart.beat()
        assert hormones.effects(clock.now(), person_id=owner.id, viewer_is_user=True).must_reply
        if result == "accepted":
            [reply] = sent
            assert reply.confirm_delivery
            reply.confirm_delivery()
        elif result == "rejected":
            [reply] = sent
            assert reply.report_delivery_failure
            reply.report_delivery_failure("模拟拒收")
        else:
            assert not sent
        await finish_round(heart)
        assert heart._navigation.current is None
        assert len(organs.plans) == 1 + int(result == "accepted")
        if result == "accepted":
            assert is_reply_review(organs.plans[-1])
            assert organs.plans[-1].purpose == CallPurpose.OPTIONAL
            assert len(sent) == 1
        assert not chat.has_timed_items()
        assert hormones.effects(
            clock.now(), person_id=owner.id, viewer_is_user=True
        ).must_reply is (result != "accepted")
    finally:
        await heart.shut_down()
        for item in closables:
            item.close()
