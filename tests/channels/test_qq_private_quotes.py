"""Exercise quote choices on actual OneBot frames with an aligned platform clock."""

import asyncio
from datetime import timedelta
from pathlib import Path

import pytest

from aureus.common import ManualClock
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.quote_distance import inbox_quote_distance
from aureus.organs import OrganRequest, OrganResponse
from tests.channels.test_qq_behavior_replay import START, open_replay
from tests.channels.test_qq_runtime import ACCOUNT, GROUP, event
from tests.planner_fixtures import plan_response

pytestmark = [pytest.mark.asyncio, pytest.mark.qq_integration]


@pytest.mark.parametrize(
    ("scope", "mode", "age", "delay", "newer", "expected"),
    [
        ("private", None, 0, 0, 0, False),
        ("private", "auto", 120, 0, 0, False),
        ("private", "auto", 1, 119, 0, False),
        ("private", "auto", 180, 0, 1, False),
        ("private", "auto", 0, 0, 8, True),
        ("private", "always", 0, 0, 0, True),
        ("private", "never", 120, 0, 8, False),
        ("owner", "auto", 180, 0, 0, False),
        ("group", "auto", 0, 0, 0, False),
        ("group", "auto", 120, 0, 0, True),
        ("group", "auto", 1, 119, 0, True),
    ],
)
async def test_quote_first_text_segment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    scope: str,
    mode: str | None,
    age: int,
    delay: int,
    newer: int,
    expected: bool,
) -> None:
    group = GROUP if scope == "group" else None
    key = ConversationKey("qq", str(ACCOUNT), "group" if group else "private", str(group or 2100))
    clock = ManualClock(START)
    async with open_replay(tmp_path, monkeypatch, clock, split_reply=True) as replay:
        channel, store = replay.core.qq, replay.core.inbox_store
        assert channel and store
        if scope == "owner":
            owner = replay.core.people.find("web", "local")
            assert owner and owner.is_user
            replay.core.people.bind_verified_account(owner, "qq", "2100", None)
        replay.fake.receipt_ids[:] = [9801, 9802]
        timestamp = int(clock.now().timestamp()) - age
        await replay.receive(
            *(event(4101 + i, 2100, "测试", group=group, time=timestamp) for i in range(newer + 1))
        )
        target = store.find_platform_message(key, "4101")
        assert target is not None
        before = inbox_quote_distance(store, target, clock.now())
        assert (before.distance, before.age_seconds) == (newer, age)

        async def plan(request: OrganRequest) -> OrganResponse:
            return plan_response(
                request,
                {
                    "reply": True,
                    "intent": "答复",
                    "target_record_id": target.id,
                    **({"quote_source": mode} if mode is not None else {}),
                },
            )

        async def reply(request: OrganRequest) -> OrganResponse:
            clock.advance(timedelta(seconds=delay))
            return OrganResponse("replyer", "第一段///第二段")

        monkeypatch.setattr(replay.planner, "process", plan)
        monkeypatch.setattr(replay.replyer, "process", reply)
        await replay.step()
        await asyncio.gather(*channel._sending)
        clock.advance(timedelta(seconds=15))
        await replay.core.heartbeat.beat()
        await asyncio.gather(*channel._sending)
        first, second = (replay.fake.messages.get_nowait() for _ in range(2))
        quote = [{"type": "reply", "data": {"id": "4101"}}] if expected else []
        assert first["message"] == [*quote, {"type": "text", "data": {"text": "第一段"}}]
        assert second["message"] == [{"type": "text", "data": {"text": "第二段"}}]
        [answer] = replay.records()
        assert answer.metadata["in_reply_to_inbox_ids"] == [target.id]
