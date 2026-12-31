"""从真实入箱通知、规划工具到回环 QQ，验证表情时序与复读。"""

import asyncio
from base64 import b64encode
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

import pytest
from PIL import Image

from aureus.common import ManualClock
from aureus.heartbeat import conversation_delivery
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.reply_records import (
    INTERNAL_REPLY_RECORD,
    PLANNED_REPLY_EMOJI,
    unsettled_reply_parts,
)
from aureus.memory.emoji_types import EmojiTags
from aureus.organs import CallPurpose, OrganRequest, OrganResponse
from tests.channels.test_qq_behavior_replay import START, Replay, open_replay
from tests.channels.test_qq_runtime import ACCOUNT, GROUP, event, mention_bot
from tests.planner_fixtures import is_reply_review

pytestmark = [pytest.mark.asyncio, pytest.mark.qq_integration]


def _synthetic_gif() -> bytes:
    with Image.new("RGB", (8, 8), "red") as frame, BytesIO() as buffer:
        frame.save(buffer, format="GIF", save_all=True, append_images=[frame], duration=50, loop=0)
        return buffer.getvalue()


MEDIA = _synthetic_gif()
IMAGE = {"type": "image", "data": {"file": "base64://" + b64encode(MEDIA).decode(), "sub_type": 1}}
HERE = ConversationKey("qq", str(ACCOUNT), "group", str(GROUP))
PRIVATE = ConversationKey("qq", str(ACCOUNT), "private", "2291")


class FollowupEmbedding:
    """Hold the final request at the synthetic organ, after real gateway admission."""

    organ_id = "text_embedding"
    space = "followup-test"

    def __init__(self, replay: Replay, *, neutral: bool = False, match: bool = True) -> None:
        self.pending = asyncio.Event()
        self.release = asyncio.Event()
        self.queries: list[str] = []
        self.expected = 1 if neutral else 2
        self.match = match
        store, models = replay.core.emoji_store, replay.core.models
        conversation = replay.core.heartbeat._conversation
        selector = conversation.emoji_selector
        assert store and models and selector
        [entry] = store.candidates()
        assert entry.digest
        assert store.write_vector(
            entry.digest,
            "tag",
            "content",
            self.space,
            (1.0, 0.0),
            expected_text=entry.vector_text("content"),
        )
        if not neutral:
            assert store.write_vector(
                entry.digest,
                "tag",
                "emotion",
                self.space,
                (0.0, 1.0),
                expected_text=entry.vector_text("emotion"),
            )
        models.bus.register(self)
        selector.update_spaces(((1, self.space),), ())
        conversation.has_text_embedding = True

    async def process(self, request: OrganRequest) -> OrganResponse:
        assert request.purpose == CallPurpose.OPTIONAL and request.embedding_space == self.space
        [query] = request.embedding_inputs
        assert isinstance(query, str)
        self.queries.append(query)
        if len(self.queries) == self.expected:
            self.pending.set()
            await self.release.wait()
        # A mismatch has valid vectors and a passing content score, but S = 0.36.
        if query == "高兴":
            vector = (0.0, 1.0) if self.match else (1.0, 0.0)
        else:
            vector = (1.0, 0.0) if self.match else (0.6, 0.8)
        return OrganResponse(
            self.organ_id, "", metadata={"embedding_space": self.space}, embeddings=(vector,)
        )


async def notify(replay: Replay, number: int, sender: int, parts: list[dict]) -> None:
    await asyncio.wait_for(replay.receive(event(number, sender, parts, group=GROUP)), 2)
    assert replay.incoming(str(number)).metadata["message_id"] == str(number)


async def ask(replay: Replay, number: int) -> None:
    await notify(
        replay,
        number,
        2291,
        [
            {"type": "at", "data": {"qq": str(ACCOUNT)}},
            {"type": "text", "data": {"text": "我们完成啦！"}},
        ],
    )


async def settle(replay: Replay) -> None:
    channel = replay.core.qq
    assert channel is not None
    await asyncio.gather(*channel._sending)
    await replay.core.heartbeat.flush_channel_records()


async def frame(replay: Replay, key: ConversationKey = HERE) -> list[dict]:
    message = await asyncio.wait_for(replay.fake.messages.get(), 2)
    assert message["message_type"] == key.kind
    assert message["group_id" if key.kind == "group" else "user_id"] == key.recipient_id
    await settle(replay)
    return message["message"]


def assert_sticker_receipts(
    replay: Replay, key: ConversationKey, *, explicit: bool, stop: str
) -> None:
    """Only a confirmed send can affect usage, recent choices and image cooldown."""
    heart, store = replay.core.heartbeat, replay.core.emoji_store
    selector = heart._conversation.emoji_selector
    assert store and selector
    [entry] = store.browse("", 0, 10)
    delivered = stop in ("", "neutral")
    assert list(selector._recent_sends) == ([entry.digest] if delivered else [])
    assert entry.use_count == int(delivered)
    receipts = replay.records("reply_delivered")
    expected = ["7101"] if stop == "failure" else ["7101", "7102"]
    if delivered:
        expected.append("7103")
    assert [row.metadata["message_id"] for row in receipts] == expected
    state = heart._social_receipts.get(key)
    if delivered and not explicit:
        now = heart._clock.now()
        assert state.image_cooldown_at == now
        assert not state.image_ready(now + timedelta(seconds=59), 60.0)
        assert state.image_ready(now + timedelta(seconds=60), 60.0)
        assert not state.image_ready(now + timedelta(seconds=60), 180.0)
    else:
        assert state.image_cooldown_at is None
    [draft] = [row for row in replay.records() if row.metadata.get(INTERNAL_REPLY_RECORD)]
    assert not draft.metadata.get(PLANNED_REPLY_EMOJI)
    adoptions = replay.records("reply_planned_emoji_adopted")
    assert [row.metadata["reply_id"] for row in adoptions] == (
        [draft.id] if explicit and delivered else []
    )
    failures = replay.records("reply_delivery_failed")
    if stop in ("unmatched", "sticker_rejected"):
        assert len(failures) == int(stop == "sticker_rejected")
        if failures:
            assert failures[0].metadata.get("segment") is None
    assert not unsettled_reply_parts(draft, [*adoptions, *receipts, *failures])


@pytest.mark.parametrize(
    ("explicit", "stop", "key"),
    [
        (False, "neutral", HERE),
        (False, "before_quiet", HERE),
        (False, "sticker_rejected", HERE),
        (False, "", PRIVATE),
        (False, "unmatched", PRIVATE),
        (False, "sticker_rejected", PRIVATE),
        *[
            (explicit, stop, HERE)
            for explicit in (True, False)
            for stop in ("", "unmatched", "failure", "expired", "arrival", "recall", "revoked")
        ],
    ],
)
async def test_followup_waits_for_all_text_receipts_and_valid_original(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, explicit: bool, stop: str, key: ConversationKey
) -> None:
    clock = ManualClock(START)
    async with open_replay(
        tmp_path,
        monkeypatch,
        clock,
        split_reply=True,
        emoji_followup_enabled=True,
    ) as replay:
        store, inbox, channel = replay.core.emoji_store, replay.core.inbox_store, replay.core.qq
        assert store is not None and inbox is not None and channel is not None
        heart = replay.core.heartbeat
        monkeypatch.setattr(heart, "_social_random", lambda: 1.0)
        entry = store.collect(MEDIA, description="欢呼", register=True)
        assert entry.digest
        replay.fake.receipt_ids[:] = [7101, 7102, 7103]
        if stop == "failure":
            replay.fake.reply_with[:] = ["ok", "failed"]
        elif stop == "sticker_rejected":
            replay.fake.reply_with[:] = ["ok", "ok", "failed"]
        replay.planner.plan = {"reply": True, "intent": "回应"}
        embedding = None
        if explicit:
            replay.planner.plan["select_emoji"] = {"emotion": "欢呼", "before_text": True}
            select, release = asyncio.Event(), asyncio.Event()
        else:
            assert store.fill_missing_tags(entry.digest, EmojiTags(("欢呼",), ("庆祝",)))
            embedding = FollowupEmbedding(
                replay, neutral=stop == "neutral", match=stop != "unmatched"
            )
            select, release = embedding.pending, embedding.release
        choices: list[str] = []
        opening = "计划已经记下。" if stop == "neutral" else "太好了！"

        async def respond(request: OrganRequest) -> OrganResponse:
            if request.context["task"] == "emoji":
                choices.append(request.prompt)
                select.set()
                await release.wait()
                result = '{"selected":0}' if stop == "unmatched" else '{"selected":1}'
                return OrganResponse(request.organ_id, result)
            if explicit:
                await select.wait()
            return OrganResponse(request.organ_id, opening + "///第二段。")

        monkeypatch.setattr(replay.replyer, "process", respond)
        if key == PRIVATE:
            await replay.receive(event(6100, 2291, "我们完成啦！"))
        else:
            await ask(replay, 6100)
        await replay.step()
        assert await frame(replay, key) == [{"type": "text", "data": {"text": opening}}]
        assert replay.fake.messages.empty() and (bool(choices) is explicit)
        pending = heart._sticker_followups.active[key]
        assert pending.remaining == 1 and (pending.selection is not None) is explicit
        assert [row.metadata["message_id"] for row in replay.records("reply_delivered")] == ["7101"]
        clock.advance(timedelta(seconds=9))
        await heart.beat()
        assert await frame(replay, key) == [{"type": "text", "data": {"text": "第二段。"}}]
        assert replay.fake.messages.empty()
        if embedding:
            assert not embedding.queries
            clock.advance(timedelta(seconds=3))
            await heart.beat()
            assert not embedding.queries and pending.selection is None
            if stop != "before_quiet":
                clock.advance(timedelta(seconds=1))
                await heart.beat()
        if stop not in ("failure", "before_quiet"):
            await asyncio.wait_for(select.wait(), 2)
            assert heart._sticker_followups.active[key].selection is not None
        if stop == "expired":
            clock.advance(timedelta(seconds=6 if explicit else 2))
            assert clock.now() == START + timedelta(seconds=15)
        elif stop in {"before_quiet", "arrival"}:
            await notify(replay, 6101, 2292, [{"type": "text", "data": {"text": "换个话题"}}])
        elif stop == "recall":
            await replay.fake.send(
                replay.remote,
                post_type="notice",
                notice_type="group_recall",
                self_id=ACCOUNT,
                group_id=GROUP,
                user_id=2291,
                operator_id=2291,
                message_id=6100,
            )
            async with asyncio.timeout(2):
                while inbox.find_platform_message(HERE, "6100") is not None:
                    await asyncio.sleep(0.005)
        elif stop == "revoked":
            monkeypatch.setattr(channel, "_allows_route", lambda _route: False)
        release.set()
        await heart._sticker_followups.wait()
        await heart.beat()
        if stop in ("", "neutral", "sticker_rejected"):
            assert await frame(replay, key) == [IMAGE]
        else:
            await settle(replay)
        assert key not in heart._sticker_followups.active
        assert replay.fake.messages.empty()
        assert_sticker_receipts(replay, key, explicit=explicit, stop=stop)
        if stop in ("unmatched", "sticker_rejected"):
            clock.advance(timedelta(seconds=1))
            await heart.beat()
            await settle(replay)
            assert replay.fake.messages.empty()
            assert_sticker_receipts(replay, key, explicit=explicit, stop=stop)
        assert len(choices) == int(explicit)
        if embedding:
            expected = (
                [] if stop in ("failure", "before_quiet") else [f"我们完成啦！\n{opening} 第二段。"]
            )
            if expected and stop != "neutral":
                expected.append("高兴")
            assert embedding.queries == expected


@pytest.mark.parametrize(("first", "second"), [(HERE, HERE), (PRIVATE, HERE), (HERE, PRIVATE)])
async def test_qq_followup_veto_applies_to_one_reply_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, first: ConversationKey, second: ConversationKey
) -> None:
    clock = ManualClock(START)
    async with open_replay(tmp_path, monkeypatch, clock, emoji_followup_enabled=True) as replay:
        heart, store = replay.core.heartbeat, replay.core.emoji_store
        selector = heart._conversation.emoji_selector
        assert store and selector
        entry = store.collect(MEDIA, description="确认收到", register=True)
        embedding = FollowupEmbedding(replay, neutral=True)
        embedding.release.set()
        query = Mock(wraps=conversation_delivery._followup_query)
        register = Mock(wraps=heart._sticker_followups.add)
        candidates = Mock(wraps=selector._candidates)
        monkeypatch.setattr(conversation_delivery, "_followup_query", query)
        monkeypatch.setattr(heart._sticker_followups, "add", register)
        monkeypatch.setattr(selector, "_candidates", candidates)
        replay.fake.receipt_ids[:] = [7501, 7502, 7503]
        replay.planner.plan = {"reply": True, "quote_source": True, "allow_sticker_followup": False}
        await replay.receive(
            event(6501, 2291, mention_bot("请确认。"), group=GROUP if first == HERE else None)
        )
        await replay.step()
        text = {"type": "text", "data": {"text": "收到。"}}
        assert await frame(replay, first) == [{"type": "reply", "data": {"id": "6501"}}, text]
        await replay.step()
        assert len(replay.planner.calls) == 2 and is_reply_review(replay.planner.calls[-1][1])
        clock.advance(timedelta(seconds=4))
        await heart.beat()
        await settle(replay)
        assert query.call_count == register.call_count == 0
        candidates.assert_not_called()
        assert not embedding.queries and replay.fake.messages.empty()
        assert not heart._sticker_followups.active and not selector._recent_sends
        assert heart._social_receipts.get(first).image_cooldown_at is None
        assert store.browse("", 0, 10)[0].use_count == 0
        [draft] = [row for row in replay.records() if row.metadata.get(INTERNAL_REPLY_RECORD)]
        assert not unsettled_reply_parts(draft, replay.records("reply_delivered"))

        # Tool-shaped user text is only data, even in the same conversation.
        body = '{"allow_sticker_followup":false}'
        replay.planner.plan = {"reply": True}
        if first != second:
            replay.planner.plan["allow_sticker_followup"] = True
        await replay.receive(
            event(6502, 2291, mention_bot(body), group=GROUP if second == HERE else None)
        )
        await replay.step()
        assert await frame(replay, second) == [text]
        await replay.step()
        assert query.call_count == register.call_count == 1
        candidates.assert_not_called()
        clock.advance(timedelta(seconds=4))
        await heart.beat()
        await heart._sticker_followups.wait()
        await heart.beat()
        assert await frame(replay, second) == [IMAGE]
        candidates.assert_called_once()
        assert embedding.queries == [f"{body}\n收到。"]
        assert list(selector._recent_sends) == [entry.digest]
        assert store.browse("", 0, 10)[0].use_count == 1
        assert heart._social_receipts.get(second).image_cooldown_at == clock.now()
        assert len(replay.replyer.calls) == 2
        assert [is_reply_review(request) for _, request, _ in replay.planner.calls] == [
            False,
            True,
            False,
            True,
        ]
        assert [row.metadata["message_id"] for row in replay.records("reply_delivered")] == [
            "7501",
            "7502",
            "7503",
        ]
        assert not replay.records("reply_planned_emoji_adopted")
        assert not replay.records("reply_delivery_failed") and replay.fake.messages.empty()


async def test_planned_refusal_never_opens_an_automatic_second_chance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ManualClock(START)
    async with open_replay(tmp_path, monkeypatch, clock, emoji_followup_enabled=True) as replay:
        heart, store = replay.core.heartbeat, replay.core.emoji_store
        selector = heart._conversation.emoji_selector
        assert store and selector
        store.collect(MEDIA, description="确认收到", register=True)
        # C = 0.6 misses the planned override but would pass automatic neutral selection.
        embedding = FollowupEmbedding(replay, neutral=True, match=False)
        embedding.release.set()
        monkeypatch.setattr(
            selector,
            "_config",
            selector._config.model_copy(update={"qq_emoji_semantic_threshold": 0.8}),
        )
        replay.planner.plan = {
            "reply": True,
            "select_emoji": {"emotion": "赞同", "before_text": True},
            "allow_sticker_followup": True,
        }
        refused = asyncio.Event()

        async def respond(request: OrganRequest) -> OrganResponse:
            if request.context["task"] == "emoji":
                refused.set()
                return OrganResponse(request.organ_id, '{"selected":0}')
            await asyncio.wait_for(refused.wait(), 2)
            return OrganResponse(request.organ_id, "收到。")

        monkeypatch.setattr(replay.replyer, "process", respond)
        await ask(replay, 6503)
        await replay.step()
        assert await frame(replay) == [{"type": "text", "data": {"text": "收到。"}}]
        assert refused.is_set() and not heart._sticker_followups.active
        clock.advance(timedelta(seconds=4))
        await heart.beat()
        await heart._sticker_followups.wait()
        await settle(replay)
        [planned] = embedding.queries
        assert "我们完成啦！" in planned and "收到。" not in planned
        assert replay.fake.messages.empty() and len(replay.records("reply_delivered")) == 1
        assert not replay.records("reply_planned_emoji_adopted") and not selector._recent_sends


@pytest.mark.parametrize("state", ["ok", "empty", "banned", "failed"])
async def test_sticker_alone_has_no_text_frame_or_phantom_use(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        store, inbox = replay.core.emoji_store, replay.core.inbox_store
        assert store is not None and inbox is not None
        if state != "empty":
            entry = store.collect(MEDIA, description="欢呼", register=True)
            assert entry.digest is not None
            if state == "banned":
                store.set_status(entry.digest, is_registered=True, is_banned=True)
        replay.planner.plan = {"reply": True, "intent": "用一张图回应", "reply_mode": "sticker"}
        replay.fake.receipt_ids[:] = [7201]
        if state == "failed":
            replay.fake.reply_with[:] = ["failed"]
        calls = []

        async def respond(request: OrganRequest) -> OrganResponse:
            calls.append(request.context["task"])
            return OrganResponse(request.organ_id, '{"selected":1}')

        monkeypatch.setattr(replay.replyer, "process", respond)
        await ask(replay, 6200)
        await replay.step()
        if state in ("ok", "failed"):
            assert await frame(replay) == [IMAGE]
        assert calls == (["emoji"] if state in ("ok", "failed") else [])
        assert replay.fake.messages.empty()
        assert bool(inbox.find_platform_message(HERE, "7201")) is (state == "ok")
        assert len(replay.records("reply_delivered")) == int(state == "ok")
        assert sum(row.use_count for row in store.browse("", 0, 10)) == int(state == "ok")


@pytest.mark.parametrize("stop", ["permission", "halt", "shutdown"])
async def test_discard_after_text_generation_cancels_an_unclaimed_selection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stop: str
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        heart, store, channel = replay.core.heartbeat, replay.core.emoji_store, replay.core.qq
        assert store and channel
        store.collect(MEDIA, description="欢呼", register=True)
        replay.planner.plan = {"reply": True, "intent": "回应", "select_emoji": {"emotion": "高兴"}}
        started, cancelled = asyncio.Event(), asyncio.Event()

        async def respond(request: OrganRequest) -> OrganResponse:
            if request.context["task"] == "emoji":
                started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelled.set()
            await started.wait()
            return OrganResponse(request.organ_id, "太好了！")

        monkeypatch.setattr(replay.replyer, "process", respond)
        await ask(replay, 6211)
        await heart.beat()
        await heart.wait_for_thought()
        if stop == "permission":
            monkeypatch.setattr(channel, "_allows_route", lambda _route: False)
        elif stop == "halt":
            heart.halt("合成演练")
        else:
            heart.request_stop()
        await heart.beat()
        if stop == "shutdown":
            await heart.shut_down()
        await asyncio.wait_for(cancelled.wait(), 2)
        await settle(replay)
        assert not replay.records("reply_delivered") and replay.fake.messages.empty()


async def enter(replay: Replay) -> None:
    replay.planner.plan = {"reply": False, "stay_in_conversation": True}
    await ask(replay, 6300)
    await replay.step()


@pytest.mark.parametrize(
    ("mode", "kind"),
    [
        ("sticker_duel", "sticker"),
        ("sticker_duel", "photo"),
        ("repeat", "text"),
        ("repeat", "protected_text"),
        ("repeat", "face"),
        ("repeat", "image"),
        ("repeat", "banned"),
        ("repeat", "alone"),
    ],
)
@pytest.mark.parametrize("selection", [True, False])
async def test_play_with_other_members_is_bounded_by_actual_delivery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, kind: str, selection: bool
) -> None:
    clock = ManualClock(START)
    async with open_replay(tmp_path, monkeypatch, clock) as replay:
        if not selection:
            replay.core.heartbeat._conversation.delivery.emoji_selector = None
        store = replay.core.emoji_store
        assert store is not None
        entry = store.collect(MEDIA, description="快乐的合成表情", register=True)
        assert entry.digest is not None
        if kind == "banned":
            store.set_status(entry.digest, is_registered=True, is_banned=True)

        async def read(_source, attachment):
            assert attachment.file_id == "same-file"
            return MEDIA, "image/gif"

        replay.core.heartbeat.set_inbox_attachment_reader(read)
        choices = []

        async def select(request: OrganRequest) -> OrganResponse:
            choices.append(request.context["task"])
            return OrganResponse(request.organ_id, '{"selected":1}')

        monkeypatch.setattr(replay.replyer, "process", select)
        replay.fake.receipt_ids[:] = [7301, 7302]
        await enter(replay)
        text = {
            "type": "text",
            "data": {"text": "前排围观。"},
        }
        face = {"type": "face", "data": {"id": "14"}}
        photo = {"type": "image", "data": {"file": "same-file", "sub_type": int(kind == "sticker")}}
        is_text = kind in ("text", "protected_text", "alone")
        part = text if is_text else face if kind == "face" else photo
        replay.planner.plan = {
            "reply": True,
            "intent": "跟一次",
            "reply_mode": mode,
            "stay_in_conversation": True,
        }
        if mode == "repeat":
            await notify(replay, 6301, 2293, [part])
            await replay.step()
            assert replay.fake.messages.empty()
        await notify(replay, 6302, 2293 if kind == "alone" else 2294, [part])
        await replay.step()
        good = kind in ("text", "protected_text") or (
            selection and kind in ("sticker", "face", "image")
        )
        if good:
            expected = face if kind == "face" else IMAGE
            if is_text:
                expected = {
                    "type": "text",
                    "data": {"text": "前排围观。"},
                }
            assert await frame(replay) == [expected]
        await notify(replay, 6303, 2293, [part])
        await replay.step()
        await settle(replay)
        assert replay.fake.messages.empty()
        assert len(replay.records("reply_delivered")) == int(good)
        assert store.browse("", 0, 10)[0].use_count == int(
            selection and kind in ("sticker", "image")
        )
        assert choices == (["emoji"] if selection and kind == "sticker" else [])


async def test_refused_repeat_does_not_cool_down_a_future_real_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ManualClock(START)
    async with open_replay(tmp_path, monkeypatch, clock) as replay:
        await enter(replay)
        replay.planner.plan = {
            "reply": True,
            "intent": "接龙一次",
            "reply_mode": "repeat",
            "stay_in_conversation": True,
        }
        replay.fake.reply_with[:] = ["failed", "ok", "ok"]
        replay.fake.receipt_ids[:] = [7401, 7402]
        part = {"type": "text", "data": {"text": "大家都到齐了"}}
        for number, sender, transmitted in [
            (6311, 2291, False),
            (6312, 2292, True),
            (6313, 2293, True),
            (6314, 2291, False),
            (6315, 2293, True),
        ]:
            if number == 6315:
                clock.advance(timedelta(minutes=3))
            await notify(replay, number, sender, [part])
            await replay.step()
            if transmitted:
                assert await frame(replay) == [part]
            assert replay.fake.messages.empty()
        assert [row.metadata["message_id"] for row in replay.records("reply_delivered")] == [
            "7401",
            "7402",
        ]
        assert len(replay.records("reply_delivery_failed")) == 1
