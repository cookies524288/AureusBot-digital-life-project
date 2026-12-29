"""以假 QQ 平台、假时钟和合成图片穿透 D171 生产链路。"""

import asyncio
from base64 import b64encode
from collections.abc import Awaitable, Callable
from datetime import timedelta
from pathlib import Path

import pytest

from aureus.common import ManualClock
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.memory.emoji_types import EmojiTags
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from tests.channels import test_qq_behavior_replay as scenarios
from tests.channels.test_native_chat_actions import ActionPeer, settle
from tests.channels.test_qq_behavior_replay import START, Replay, open_replay
from tests.channels.test_qq_runtime import ACCOUNT, GROUP, event
from tests.channels.test_sticker_play_replay import FollowupEmbedding, ask, notify
from tests.heartbeat.test_emoji_embeddings import synthetic_gif, synthetic_image
from tests.planner_fixtures import plan_response

pytestmark = pytest.mark.asyncio
KEY = ConversationKey("qq", str(ACCOUNT), "group", str(GROUP))


@pytest.fixture(name="action_peer")
def make_action_peer(monkeypatch: pytest.MonkeyPatch) -> ActionPeer:
    instance = ActionPeer()
    monkeypatch.setattr(scenarios, "FakeOneBot", lambda: instance)
    return instance


async def settle_social(replay: Replay) -> None:
    await asyncio.gather(*replay.core.heartbeat._pending_social.values())
    await settle(replay)


async def receive_text(replay: Replay, identifier: int, text: str, *, group: int = GROUP) -> None:
    await replay.fake.send(replay.remote, **event(identifier, 2291, text, group=group))
    incoming = await asyncio.wait_for(replay.accepted.get(), 2)
    assert incoming.perception.route is not None
    assert incoming.perception.route.message_id == str(identifier)


async def test_reaction_uses_keyword_rate_and_exact_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, action_peer: ActionPeer
) -> None:
    peer = action_peer
    clock = ManualClock(START)
    async with open_replay(
        tmp_path,
        monkeypatch,
        clock,
        random_actions={"qq_reaction_probability": 0.04, "qq_reaction_keyword_probability": 0.1},
    ) as replay:
        heart = replay.core.heartbeat
        inbox_attention = heart._platform_inbox
        assert inbox_attention is not None
        inbox_attention._wants_to_read = True
        monkeypatch.setattr(heart, "_social_random", lambda: 0.08)
        release = asyncio.Event()
        started = asyncio.Event()
        prompts: list[str] = []

        async def respond(request: OrganRequest) -> OrganResponse:
            assert request.context["task"] == "emoji_react"
            prompts.append(request.prompt)
            started.set()
            await release.wait()
            return OrganResponse(request.organ_id, "76")

        monkeypatch.setattr(replay.replyer, "process", respond)
        await notify(replay, 100, 2291, [{"type": "text", "data": {"text": "天气不错"}}])
        assert not heart._pending_social
        await notify(replay, -101, 2291, [{"type": "text", "data": {"text": " WWW "}}])
        await asyncio.wait_for(started.wait(), 2)
        release.set()
        await settle_social(replay)
        await heart.beat()
        assert len(prompts) == 1 and "WWW" in prompts[0]
        assert peer.writes == [
            ("set_msg_emoji_like", {"message_id": "-101", "emoji_id": "76", "set": True})
        ], (
            prompts,
            peer.requests,
            [(row.content, row.metadata) for row in replay.records("reply_delivery_failed")],
        )
        assert (
            "get_group_member_info",
            {"group_id": str(GROUP), "user_id": "2291", "no_cache": True},
        ) in peer.requests
        assert [row.metadata["social_action"] for row in replay.records("reply_delivered")] == [
            "reaction"
        ]


@pytest.mark.parametrize("first", ["reject", "invalid", "revoked", "bad_member"])
async def test_failed_reaction_does_not_cool_down_and_explicit_react_is_independent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, action_peer: ActionPeer, first: str
) -> None:
    peer = action_peer
    clock = ManualClock(START)
    async with open_replay(
        tmp_path,
        monkeypatch,
        clock,
        random_actions={"qq_reaction_probability": 1.0, "qq_reaction_keyword_probability": 1.0},
    ) as replay:
        heart = replay.core.heartbeat
        chosen = "9999" if first == "invalid" else "66"

        async def respond(request: OrganRequest) -> OrganResponse:
            assert request.context["task"] == "emoji_react"
            return OrganResponse(request.organ_id, chosen)

        monkeypatch.setattr(replay.replyer, "process", respond)
        peer.failure = "reject" if first == "reject" else ""
        peer.bad_member = first == "bad_member"
        if first == "revoked":

            def halt_heart() -> None:
                heart.halt("合成急停")

            peer.on_member = halt_heart
        await receive_text(replay, 110, "第一条测试内容")
        await settle_social(replay)
        assert not replay.records("reply_delivered")
        assert len(peer.writes) == int(first == "reject")
        assert len(replay.records("reply_delivery_failed")) == int(first != "invalid")
        peer.on_member = None
        if first == "revoked":
            assert heart.resume()
        peer.failure = ""
        peer.bad_member = False
        chosen = "66"
        peer.writes.clear()
        await receive_text(replay, 111, "第二条测试内容")
        await settle_social(replay)
        await receive_text(replay, 112, "此条仍在同群冷却中")
        await settle_social(replay)
        assert [params["message_id"] for _, params in peer.writes] == ["111"]
        await receive_text(replay, 113, "另一群不共享冷却", group=GROUP + 1)
        await settle_social(replay)
        assert [params["message_id"] for _, params in peer.writes] == ["111", "113"]
        assert not heart._social_receipts.get(KEY).reaction_ready(
            clock.now(), heart._config.qq_reaction_cooldown_seconds
        )
        await ask(replay, 114)

        async def plan_reaction(request: OrganRequest) -> OrganResponse:
            assert request.context["task"] == "plan"
            if request.tool_history:
                return OrganResponse(
                    request.organ_id, "", tool_calls=(ToolCall("stop", "done", {}),)
                )
            inbox = replay.core.inbox_store
            assert inbox is not None
            message = inbox.find_platform_message(KEY, "114")
            assert message is not None
            target = message.id
            assert "qq_react" in {tool.name for tool in request.tools}
            return OrganResponse(
                request.organ_id,
                "",
                tool_calls=(
                    ToolCall(
                        "qq_react",
                        "synthetic-explicit-react",
                        {"target_record_id": target, "emoji_id": "76"},
                    ),
                ),
            )

        monkeypatch.setattr(replay.planner, "process", plan_reaction)
        await replay.step()
        await settle(replay)
        assert len(peer.writes) == 3
        assert peer.writes[-1] == (
            "set_msg_emoji_like",
            {"message_id": "114", "emoji_id": "76", "set": True},
        )


async def test_duel_uses_image_vectors_and_shares_only_image_cooldown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, action_peer: ActionPeer
) -> None:
    peer = action_peer
    clock = ManualClock(START)
    async with open_replay(
        tmp_path,
        monkeypatch,
        clock,
        emoji_followup_enabled=True,
        random_actions={
            "qq_reaction_probability": 1.0,
            "qq_reaction_keyword_probability": 1.0,
            "qq_emoji_duel_probability": 1.0,
        },
    ) as replay:
        heart, store = replay.core.heartbeat, replay.core.emoji_store
        assert store is not None
        monkeypatch.setattr(heart, "_social_random", lambda: 0.0)
        green = synthetic_image("green")
        red = synthetic_image("red")
        # 红图只匹配正文补图的标签，绿图只匹配斗图的图片向量。
        far = store.collect(red, description="不近", register=True)
        assert far.digest and store.fill_missing_tags(far.digest, EmojiTags(("欢呼",), ("庆祝",)))
        followup = FollowupEmbedding(replay)
        followup.release.set()
        near = store.collect(green, description="相近", register=True)
        assert near.digest is not None
        assert store.write_vector(near.digest, "image", "", "duel-space", (1.0, 0.0))
        assert store.write_vector(far.digest, "image", "", "duel-space", (0.0, 1.0))
        selector = heart._conversation.emoji_selector
        assert selector is not None
        selector.update_spaces(((1, followup.space),), ((1, "duel-space"),))
        call = selector._call
        embeddings: list[OrganRequest] = []

        async def embed(request: OrganRequest) -> OrganResponse:
            if request.organ_id == followup.organ_id:
                return await call(request)
            if request.context.get("task") == "emoji":
                return OrganResponse(request.organ_id, '{"selected":1}')
            assert request.organ_id == "image_embedding"
            embeddings.append(request)
            return OrganResponse(
                request.organ_id,
                "",
                metadata={"embedding_space": "duel-space"},
                embeddings=((1.0, 0.0),),
            )

        async def respond(request: OrganRequest) -> OrganResponse:
            return OrganResponse(
                request.organ_id, "76" if request.context["task"] == "emoji_react" else "太好了！"
            )

        monkeypatch.setattr(selector, "_call", embed)
        monkeypatch.setattr(replay.replyer, "process", respond)
        gif = synthetic_gif()

        async def read_image(_source, _attachment):
            return gif, "image/gif"

        monkeypatch.setattr(heart._conversation.inbox_media, "read", read_image)
        sticker = {
            "type": "image",
            "data": {"file": "duel-sticker", "sub_type": 1},
        }
        await notify(replay, 120, 2291, [sticker])
        await settle_social(replay)
        assert not peer.writes and not embeddings
        await notify(replay, 123, 2292, [sticker])
        await settle_social(replay)
        assert len(embeddings) == 1 and len(peer.writes) == 1
        assert peer.writes[0][1]["message"][0]["type"] == "image"
        assert peer.writes[0][1]["message"][0]["data"]["file"] == (
            "base64://" + b64encode(green).decode()
        )
        state = heart._social_receipts.get(KEY)
        assert state.image_cooldown_at == clock.now() and state.reaction_cooldown_at is None
        assert not state.image_ready(clock.now(), heart._config.qq_emoji_followup_cooldown_seconds)
        assert not state.image_ready(
            clock.now(), heart._config.effective_qq_emoji_duel_cooldown_seconds
        )
        after_one_minute = clock.now() + timedelta(seconds=60)
        assert state.image_ready(after_one_minute, heart._config.qq_emoji_followup_cooldown_seconds)
        assert not state.image_ready(
            after_one_minute, heart._config.effective_qq_emoji_duel_cooldown_seconds
        )
        outgoing = await replay.wait_for_archived()
        assert outgoing.direction == "outgoing" and outgoing.conversation == KEY
        assert outgoing.perception.route is not None
        assert outgoing.perception.route.message_id == "-6001"
        await receive_text(replay, 124, "天气适合散步")
        await settle_social(replay)
        assert [kind for kind, _ in peer.writes] == ["send_msg", "set_msg_emoji_like"], (
            [request[1].context for request in replay.replyer.calls],
            heart._social_receipts.get(KEY),
            peer.requests,
            replay.records("reply_delivery_failed"),
        )
        reaction_delivered = [
            row
            for row in replay.records("reply_delivered")
            if row.metadata.get("social_action") == "reaction"
        ]
        assert len(reaction_delivered) == 1
        assert heart._social_receipts.get(KEY).reaction_cooldown_at == clock.now()
        assert heart._social_receipts.get(KEY).image_cooldown_at == START
        clock.advance(timedelta(seconds=20))
        await ask(replay, 125)
        first_target = replay.incoming("125").id
        plans: list[tuple[tuple[int, ...], OrganResponse]] = []

        def planner_for(target: int) -> Callable[[OrganRequest], Awaitable[OrganResponse]]:
            replied = False

            async def plan(request: OrganRequest) -> OrganResponse:
                nonlocal replied
                if request.tool_history or replied:
                    return plan_response(request, {"reply": False})
                assert target in request.context["in_reply_to_inbox_ids"]
                response = plan_response(
                    request, {"reply": True, "intent": "回复群友", "target_record_id": target}
                )
                replied = True
                plans.append((tuple(request.context["in_reply_to_inbox_ids"]), response))
                return response

            return plan

        monkeypatch.setattr(replay.planner, "process", planner_for(first_target))
        await replay.step()
        await settle(replay)
        clock.advance(timedelta(seconds=4))
        await heart.beat()
        await settle_social(replay)
        await heart.wait_for_thought()
        await heart.beat()
        await settle(replay)
        [(first_ids, first_plan)] = plans
        assert first_target in first_ids
        assert first_plan.tool_calls[0].name == "reply"
        assert first_plan.tool_calls[0].arguments["target_record_id"] == first_target
        assert peer.writes[2][1]["group_id"] == str(GROUP)
        assert peer.writes[2][1]["message"] == [{"type": "text", "data": {"text": "太好了！"}}]
        assert [kind for kind, _ in peer.writes] == [
            "send_msg",
            "set_msg_emoji_like",
            "send_msg",
        ]
        assert [row.metadata.get("social_action") for row in replay.records("reply_delivered")] == [
            "duel",
            "reaction",
            None,
        ]
        assert not followup.queries

        clock.advance(timedelta(seconds=32))
        await ask(replay, 126)
        second_target = replay.incoming("126").id
        assert first_target != second_target
        monkeypatch.setattr(replay.planner, "process", planner_for(second_target))
        await replay.step()
        await settle(replay)
        assert len(plans) == 2
        second_ids, second_plan = plans[1]
        assert second_target in second_ids
        assert second_plan.tool_calls[0].name == "reply"
        assert second_plan.tool_calls[0].arguments["target_record_id"] == second_target
        assert peer.writes[3][0] == "send_msg"
        assert peer.writes[3][1]["group_id"] == str(GROUP)
        assert peer.writes[3][1]["message"] == [{"type": "text", "data": {"text": "太好了！"}}]
        clock.advance(timedelta(seconds=4))
        await heart.beat()
        await heart._sticker_followups.wait()
        await heart.beat()
        await settle(replay)
        assert peer.writes[-1][1]["message"][0]["type"] == "image"
        assert peer.writes[-1][1]["message"][0]["data"]["file"] == (
            "base64://" + b64encode(red).decode()
        )
        assert followup.queries == ["我们完成啦！\n太好了！", "高兴"]
        last_success = START + timedelta(seconds=60)
        assert heart._social_receipts.get(KEY).image_cooldown_at == last_success

        clock.advance(timedelta(seconds=179))
        writes_before_duel = len(peer.writes)
        await notify(replay, 127, 2291, [sticker])
        await notify(replay, 128, 2292, [sticker])
        await settle_social(replay)
        assert len(peer.writes) == writes_before_duel and len(embeddings) == 1

        clock.advance(timedelta(seconds=1))
        peer.failure = "reject"
        await notify(replay, 129, 2291, [sticker])
        await settle_social(replay)
        assert len(peer.writes) == writes_before_duel + 1 and len(embeddings) == 2
        assert heart._social_receipts.get(KEY).image_cooldown_at == last_success
        await heart.beat()
        await settle_social(replay)
        assert len(peer.writes) == writes_before_duel + 1

        peer.failure = ""
        await notify(replay, 130, 2292, [sticker])
        await settle_social(replay)
        assert len(peer.writes) == writes_before_duel + 2 and len(embeddings) == 3
        assert heart._social_receipts.get(KEY).image_cooldown_at == clock.now()
