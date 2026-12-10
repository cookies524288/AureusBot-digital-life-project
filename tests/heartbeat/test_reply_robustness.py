"""通过合成会话验证回复批次边界和回执语义。"""

import asyncio
from datetime import timedelta
from pathlib import Path

import pytest

from aureus.heartbeat.conversation import _ThoughtOutcome
from aureus.heartbeat.perception import MessageRoute, Perception, QQChatAction, TrustLevel
from aureus.heartbeat.planning import Commitment, Plan
from aureus.heartbeat.reply_outbox import EmojiReplyPart
from aureus.organs import OrganRequest, OrganResponse
from aureus.safety import CallRejectedError
from aureus.timeline import TimelineQuery, VisibilityScope
from tests.heartbeat.test_agenda_flow import Env
from tests.heartbeat.test_residence import (
    Organs,
    active_inbox,
    finish_round,
    immediate_config,
    running_heart,
    save,
)

pytestmark = pytest.mark.asyncio


async def test_active_residence_batch_respects_working_memory_capacity(tmp_path: Path) -> None:
    organs = Organs()
    config = immediate_config()
    async with running_heart(tmp_path, config, organs) as (heart, store, _, _):
        first = save(store, "group", "入场", mentioned=True)
        heart.on_inbox_message(first)
        await finish_round(heart)
        assert active_inbox(heart).active_conversation == first.conversation

        organs.wait = asyncio.Event()
        heart.on_inbox_message(save(store, "group", "思考中"))
        await heart.beat()
        await asyncio.wait_for(organs.entered.wait(), timeout=2)
        messages = [f"间隔消息 #{number:02d}" for number in range(60)]
        for start in range(0, len(messages), 15):
            for message in messages[start : start + 15]:
                heart.on_inbox_message(save(store, "group", message))
            await heart.beat()
        organs.wait.set()
        await heart.wait_for_thought()
        await finish_round(heart)

        originals = store.list_messages(first.conversation, limit=100)
        source_ids = {row.perception.content: row.id for row in originals}
        assert all(content in source_ids for content in messages)
        assert store.find_platform_message(first.conversation, messages[0]) is not None
        assert organs.plans[-1].context["in_reply_to_inbox_ids"] == [
            source_ids[content] for content in messages[-config.working_memory_capacity :]
        ]
        assert not list(heart._unanswered)


@pytest.mark.parametrize(
    ("scenario", "reason"),
    [
        ("model-error", "规划调用失败"),
        ("target-missing", "目标不在本批"),
        ("gateway-rejected", "合成额度不足"),
        ("stop", ""),
    ],
)
async def test_multi_message_failure_records_interrupted_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scenario: str, reason: str
) -> None:
    organs = Organs()
    async with running_heart(tmp_path, immediate_config(), organs) as (heart, store, _, sent):
        heart.on_inbox_message(save(store, "group", "入场", mentioned=True))
        await finish_round(heart)
        sent.clear()

        if scenario == "target-missing":

            async def wrong_target(*args: object) -> _ThoughtOutcome:
                return _ThoughtOutcome(target_record_id=-1)

            monkeypatch.setattr(heart._conversation, "_think", wrong_target)
        elif scenario == "stop":
            organs.reply = False
        else:

            async def failed_model(request: OrganRequest) -> OrganResponse:
                if scenario == "gateway-rejected":
                    raise CallRejectedError(request.organ_id, reason)
                raise OSError("合成模型不可用")

            monkeypatch.setattr(organs, "call", failed_model)
        for text in ("问题一", "问题二"):
            heart.on_inbox_message(save(store, "group", text))
        await finish_round(heart)

        interrupted = heart._timeline.query(TimelineQuery(event_type="planning_interrupted"))
        if reason:
            [record] = interrupted
            assert len(record.metadata["in_reply_to_inbox_ids"]) == 2
            assert reason in record.content
        else:
            assert not interrupted
        assert not sent


@pytest.mark.parametrize("sticker", [True, False], ids=["sticker", "poke"])
@pytest.mark.parametrize("accepted", [True, False], ids=["delivered", "failed"])
async def test_sticker_only_updates_last_conversation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sticker: bool, accepted: bool
) -> None:
    env = Env(tmp_path)
    rig, agenda, _ = env.build([])
    assert agenda is not None
    heart = rig.heartbeat
    assert heart._people is not None
    heart._people.ensure_user("阿明", [("qq", "owner")])
    plan = Plan(True, "回应", None, "", commit=Commitment("明天提醒", None))

    async def nontext(*args: object) -> _ThoughtOutcome:
        return _ThoughtOutcome(
            plan=plan,
            emoji=EmojiReplyPart("a" * 64) if sticker else None,
            qq_action=None if sticker else QQChatAction("poke", target_id="owner"),
        )

    monkeypatch.setattr(heart._conversation, "_think", nontext)
    heart.attach_channel("qq", rig.sent.append, confirms_delivery=True)
    try:
        assert heart.submit(
            Perception(
                "qq",
                "owner",
                "合成来信",
                VisibilityScope.USER_ONLY,
                TrustLevel.VERIFIED_USER,
                route=MessageRoute("bot", "private", "owner", "123"),
            )
        )
        await finish_round(heart)
        [message] = rig.sent
        assert not message.content and bool(message.emoji_digest) == sticker
        assert heart._last_conversation_at is None
        env.clock.advance(timedelta(seconds=3))
        if accepted:
            assert message.confirm_platform_delivery is not None
            message.confirm_platform_delivery("321")
        else:
            assert message.report_delivery_failure is not None
            message.report_delivery_failure("平台拒绝")
        await heart.beat()
        assert heart._last_conversation_at == (env.clock.now() if accepted else None)
        assert len(rig.records("reply_delivered")) == int(accepted)
        assert len(rig.records("reply_delivery_failed")) == int(not accepted)
        assert not agenda.open_items() and not rig.records("agenda_added")
    finally:
        await heart.shut_down()
        env.close()
