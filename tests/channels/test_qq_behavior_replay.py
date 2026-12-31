"""用同一套合成群聊回放核对 QQ、拆分器官和时间线（3.7）。"""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest
from websockets.asyncio.server import ServerConnection, serve

from aureus.common import AureusPaths, ManualClock
from aureus.core import runtime
from aureus.core.model_runtime import ModelRuntime
from aureus.feedback import COMMITMENT_KEPT, Outcome
from aureus.heartbeat import build_prompt_scenes, registered_templates
from aureus.heartbeat.events import (
    EVENT_QQ_PROFILE_LIKE,
    EVENT_RECALL_REPLY_DELIVERED,
    EVENT_REPLY_DELIVERED,
)
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage
from aureus.memory import (
    HistoricalMemory,
    LanguageKind,
    LanguageStore,
    MemoryGraphEvidence,
    MemoryGraphSource,
    MemoryIndex,
    MemorySource,
)
from aureus.organs import (
    KeyResolver,
    LLMOrgan,
    OrganBus,
    OrganRequest,
    OrganResponse,
    PromptStore,
    ToolCall,
    assemble_messages,
    prompt_template_keys,
)
from aureus.organs.llm_tools import encode_tools
from aureus.people import HistoricalKind, HistoricalRecord
from aureus.timeline import ActorType, TimelineQuery, TimelineRecord, VisibilityScope
from tests.channels.test_qq_runtime import ACCOUNT, GROUP, IDENTITY, FakeOneBot, event, mention_bot
from tests.organs.test_llm_adapter import FakeCompletion, fixed_counter, make_config, make_response
from tests.planner_fixtures import is_reply_review, plan_response
from tests.prompt_assertions import dialogue_text
from tests.test_language_runtime import LanguageOrgan, enable_learning, learning_samples

pytestmark = [pytest.mark.asyncio, pytest.mark.qq_integration]
START = datetime(2026, 11, 22, 12, tzinfo=UTC)
SILENCE = {"reply": False, "reason": "群友彼此交谈"}


class ReplayOrgan:
    """记录实际请求、合成建议和假时钟时刻。"""

    def __init__(self, organ_id: str, clock: ManualClock) -> None:
        self.organ_id = organ_id
        self.clock = clock
        self.plan: dict[str, Any] = SILENCE
        self.judgment = (
            '{"others":[],"toward_me":[{"kind":"offense","intensity":1.0,"confidence":0.9}]}'
        )
        self.decline_when_cold_shouldered = False
        self.calls: list[tuple[datetime, OrganRequest, str]] = []

    async def process(self, request: OrganRequest) -> OrganResponse:
        if request.context["task"] == "expression_quality":
            text = '{"suitable":true,"reason":"matched"}'
        elif self.organ_id == "planner":
            plan = self.plan
            if is_reply_review(request):
                plan = {"reply": False, "reason": "送达后检查完毕，结束本轮"}
            elif self.decline_when_cold_shouldered and "可以选择这次不回复这个人" in request.prompt:
                plan = {"reply": False, "reason": "当前状态选择暂不回应"}
            text = json.dumps(plan, ensure_ascii=False)
        else:
            text = "收到。"
        self.calls.append((self.clock.now(), request, text))
        if request.context["task"] == "plan":
            response = plan_response(request, text)
            if "toward_me" in request.system_context or "toward_me" in request.prompt:
                [action] = response.tool_calls
                action.arguments["judgment"] = json.loads(self.judgment)
            return response
        return OrganResponse(self.organ_id, text)


@dataclass
class Replay:
    core: runtime.Core
    fake: FakeOneBot
    remote: ServerConnection
    accepted: asyncio.Queue[InboxMessage]
    archived: asyncio.Queue[InboxMessage]
    judge: ReplayOrgan
    planner: ReplayOrgan
    replyer: ReplayOrgan
    learning_requests: list[OrganRequest]

    async def receive(self, *events: dict[str, Any]) -> None:
        for payload in events:
            await self.fake.send(self.remote, **payload)
            message = await self.accepted.get()
            assert message.perception.source_message_id == f"{ACCOUNT}:{payload['message_id']}"
            self.core.heartbeat._submit_inbox([message])

    async def step(self) -> None:
        await self.core.heartbeat.beat()
        await self.core.heartbeat.wait_for_thought()
        await self.core.heartbeat.beat()

    def records(self, kind: str = "message") -> list[TimelineRecord]:
        return list(self.core.timeline.query(TimelineQuery(event_type=kind, limit=100)))

    def incoming(
        self, message_id: str, conversation: ConversationKey | None = None
    ) -> TimelineRecord:
        """按完整会话键查真实入站消息，返回规划器所见的只读投影。"""
        key = conversation or ConversationKey("qq", str(ACCOUNT), "group", str(GROUP))
        store = self.core.inbox_store
        assert store is not None
        message = store.find_platform_message(key, message_id)
        assert message is not None and message.direction == "incoming"
        assert message.conversation == key
        return inbox_message_to_record(message)

    async def assert_sent(self, quoted_target: int | None = None) -> None:
        sent = await self.fake.messages.get()
        assert sent["message_type"] == "group"
        assert sent["group_id"] == str(GROUP)
        quote = (
            [] if quoted_target is None else [{"type": "reply", "data": {"id": str(quoted_target)}}]
        )
        text = {"type": "text", "data": {"text": "收到。"}}
        assert sent["message"] == [*quote, text]

    async def wait_for_archived(self) -> InboxMessage:
        """等待通道收到平台回执并成功归档外发消息后的通知。"""
        async with asyncio.timeout(2):
            return await self.archived.get()


@asynccontextmanager
async def open_replay(
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    clock: ManualClock,
    *,
    fatigue: bool = False,
    learn: bool = False,
    hormones: bool = False,
    judge_enabled: bool = False,
    default_delegation: bool = False,
    history_limit: int = 20,
    heuristic: bool = False,
    cortisol: bool | None = None,
    qq_test_group: str | None = None,
    allowed_group_id: str | None = None,
    initiative: bool = False,
    split_reply: bool = False,
    emoji_followup_enabled: bool = False,
    emoji_vlm: ReplayOrgan | None = None,
    quote_auto_enabled: bool = True,
    quote_distance_threshold: int = 8,
    quote_max_age_seconds: float = 120.0,
    random_actions: dict[str, float] | None = None,
) -> AsyncIterator[Replay]:
    paths = AureusPaths(home)
    paths.ensure_directories()
    if not paths.identity_file.exists():
        paths.identity_file.write_bytes(IDENTITY)
    fake = FakeOneBot()
    fake.reply_with.clear()
    judge = ReplayOrgan("judge", clock)
    planner, replyer = ReplayOrgan("planner", clock), ReplayOrgan("replyer", clock)
    learning_requests: list[OrganRequest] = []
    bus = OrganBus()
    bus.register(judge)
    bus.register(planner)
    bus.register(replyer)
    if learn:
        bus.register(LanguageOrgan("summarizer", learning_requests))
        bus.register(LanguageOrgan("utils", learning_requests))
    if emoji_vlm is not None:
        bus.register(emoji_vlm)

    def build_bus(
        _paths: object, _heartbeat: object, resolver: KeyResolver, **_options: object
    ) -> ModelRuntime:
        return ModelRuntime(bus, resolver, fake_organs=True)

    async with asyncio.timeout(15), serve(fake.handle, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        regulation = (
            "[initiative]\nenabled = true\n[time]\ntimezone = 'UTC'\n" if initiative else ""
        )
        if cortisol is not None:
            regulation = (
                "[initiative]\nenabled = true\n[time]\ntimezone = 'UTC'\n"
                f"[cortisol]\nenabled = {str(cortisol).lower()}\n"
            )
        learning_window = "working_memory_capacity = 12\nworking_memory_retain = 2" if learn else ""
        probabilities = {
            "qq_reaction_probability": 0.0,
            "qq_reaction_keyword_probability": 0.0,
            "qq_emoji_duel_probability": 0.0,
            **(random_actions or {}),
        }
        probability_config = "\n".join(f"{name} = {value}" for name, value in probabilities.items())
        paths.runtime_config_file.write_text(
            f"""[heartbeat]
planning_enabled = true
{"" if default_delegation else "planner_subagent_enabled = false"}
message_debounce_mode = "off"
planner_message_steering = false
quote_auto_enabled = {str(quote_auto_enabled).lower()}
quote_distance_threshold = {quote_distance_threshold}
quote_max_age_seconds = {quote_max_age_seconds}
split_reply_enabled = {str(split_reply).lower()}
qq_emoji_visual_enabled = {str(emoji_vlm is not None).lower()}
qq_emoji_followup_enabled = {str(emoji_followup_enabled).lower()}
recent_message_limit = {history_limit}
{probability_config}
{learning_window}
[body]
sleep_enabled = false
stress_enabled = false
fatigue_enabled = {str(fatigue).lower()}
fatigue_batch_seconds = 20.0
[judge]
enabled = {str(judge_enabled).lower()}
[hormones]
enabled = {str(hormones).lower()}
retaliate_at = 0.25
cold_shoulder_at = 0.3
[language]
learning_enabled = {str(learn).lower()}
[memory]
heuristic_recall_enabled = {str(heuristic).lower()}
[diary]
enabled = false
[qq]
enabled = true
account_id = "{ACCOUNT}"
endpoint = "ws://127.0.0.1:{port}/onebot"
{f'allowed_group_id = "{allowed_group_id}"' if allowed_group_id is not None else ""}
{regulation}""",
            encoding="utf-8",
        )
        with monkeypatch.context() as patch:
            patch.setattr(runtime, "_build_organ_bus", build_bus)
            with runtime.open_core(
                paths, clock=clock, to_console=False, qq_test_group=qq_test_group
            ) as core:
                assert core.qq is not None
                accepted: asyncio.Queue[InboxMessage] = asyncio.Queue()
                archived: asyncio.Queue[InboxMessage] = asyncio.Queue()

                async def observe(message: InboxMessage) -> None:
                    if pending := core.heartbeat.on_inbox_message(message):
                        await pending
                    if message.direction == "incoming":
                        accepted.put_nowait(message)
                    elif message.direction == "outgoing":
                        archived.put_nowait(message)

                patch.setattr(core.qq, "_on_inbox_message", observe)
                core.heartbeat.wake_up()
                if cortisol is not None:
                    # 让两组具有相同的已结算输入；日程真实结算另由主动联系专项覆盖。
                    source = core.timeline.append(
                        event_type="synthetic_commitment",
                        content="回放约定",
                        actor_type=ActorType.ME,
                        visibility=VisibilityScope.PRIVATE,
                    )
                    feedback = core.feedback
                    assert feedback is not None
                    record = feedback.record_expectation(COMMITMENT_KEPT, 0.8, source.id)
                    feedback.record_outcome(record, Outcome.FAILURE)
                    clock.advance(timedelta(minutes=10))
                    timing = core.heartbeat._cortisol
                    if cortisol:
                        assert timing is not None and timing.should_defer(clock.now())
                    else:
                        assert timing is None

                try:
                    async with core.qq:
                        remote = await fake.connections.get()
                        try:
                            yield Replay(
                                core,
                                fake,
                                remote,
                                accepted,
                                archived,
                                judge,
                                planner,
                                replyer,
                                learning_requests,
                            )
                        finally:
                            await remote.close()
                finally:
                    await core.heartbeat.shut_down()
    assert paths.identity_file.read_bytes() == IDENTITY


@pytest.mark.parametrize("target", [2300, 9999, ACCOUNT], ids=["sender", "unknown", "self"])
async def test_group_replay_calls_native_profile_like_and_checks_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target: int
) -> None:
    sender = 2300
    content = "可以给我的名片点个赞吗？"
    expected_result = {
        sender: "平台确认名片点赞。",
        9999: "名片点赞未获准、目标未知或超过当日配额。",
        ACCOUNT: "请选择当前会话中的其他成员。",
    }[target]
    requests: list[OrganRequest] = []

    async def plan(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        match len(request.tool_history):
            case 0:
                member = (
                    {"target_record_id": replay.incoming("110").id}
                    if target == sender
                    else {"user_id": str(target)}
                )
                call = ToolCall("qq_send_like", "like", {**member, "times": 2})
            case 1:
                call = ToolCall("stop", "done", {})
            case _:
                pytest.fail("Planner 调用超出点赞回放脚本")
        return OrganResponse("planner", "", tool_calls=(call,))

    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        monkeypatch.setattr(replay.planner, "process", plan)
        channel = replay.core.qq
        assert channel is not None
        member_name = AsyncMock(return_value="合成群成员")
        monkeypatch.setattr(channel.desktop, "_member_name", member_name)
        await replay.receive(event(110, sender, content, group=GROUP))
        await replay.step()

        like, followup = requests
        assert like.context["task"] == "plan"
        assert not like.tool_history
        assert content in dialogue_text(like)
        assert "qq_send_like" in {tool.name for tool in like.tools}
        [exchange] = followup.tool_history
        [result] = exchange.results
        assert result.call_id == "like" and result.content == expected_result
        [reference] = replay.records("reply_reference")
        assert [
            action["status"]
            for action in reference.metadata["actions"]
            if action["action"] == "qq_send_like"
        ] == ["requested", "completed" if target == sender else "rejected"]
        if target == 9999:
            member_name.assert_awaited_once_with(
                channel._transport.socket,
                ConversationKey("qq", str(ACCOUNT), "group", str(GROUP)),
                str(target),
            )
        else:
            member_name.assert_not_awaited()
        if target == sender:
            assert replay.fake.likes.get_nowait() == {"user_id": sender, "times": 2}
        assert replay.fake.likes.empty()
        assert replay.fake.messages.empty()
        if target == ACCOUNT:
            assert replay.records(EVENT_QQ_PROFILE_LIKE) == []
            return
        [receipt] = replay.records(EVENT_QQ_PROFILE_LIKE)
        assert receipt.content.startswith(expected_result)
        assert receipt.visibility is VisibilityScope.PRIVATE
        assert receipt.metadata == {
            "channel": "qq",
            "target_account_id": str(target),
            "times": 2,
            "outcome": "success" if target == sender else "rejected",
        }


@pytest.mark.parametrize("accepted", [0, 1, 2])
async def test_qq_recall_receipts_only_mark_successful_text_parts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, accepted: int
) -> None:
    clock = ManualClock(START)
    async with open_replay(tmp_path, monkeypatch, clock, split_reply=True) as replay:
        index, channel = replay.core.memory, replay.core.qq
        assert index is not None and channel is not None
        source = MemorySource("fixture", "memory", "paragraphs", (1,))
        index.publish([HistoricalMemory(source, "合成木卫二照片")])
        replay.planner.plan = {"reply": True, "intent": "继续聊天", "recall": ["木卫二"]}

        async def reply(request: OrganRequest) -> OrganResponse:
            assert "合成木卫二照片" in dialogue_text(request)
            return OrganResponse("replyer", "第一段///后续段")

        monkeypatch.setattr(replay.replyer, "process", reply)
        replay.fake.reply_with[:] = ["ok" if part <= accepted else "failed" for part in (1, 2)]
        await replay.receive(event(711, 2100, "木卫二照片呢？", group=GROUP))
        await replay.step()
        first = await replay.fake.messages.get()
        assert first["message"] == [{"type": "text", "data": {"text": "第一段"}}]
        await asyncio.gather(*channel._sending)
        clock.advance(timedelta(seconds=10))
        await replay.core.heartbeat.beat()
        if accepted:
            second = await replay.fake.messages.get()
            assert second["message"] == [{"type": "text", "data": {"text": "后续段"}}]
        await asyncio.gather(*channel._sending)
        assert replay.fake.messages.empty()
        assert replay.fake.reply_with == ([] if accepted else ["failed"])
        await replay.core.heartbeat.flush_channel_records()

        [answer] = replay.records()
        assert answer.metadata["in_reply_to_inbox_ids"] == [replay.incoming("711").id]
        assert answer.metadata["recall_feedback_refs"] == [f"source:{source.encode()}"]
        receipts = replay.records(EVENT_RECALL_REPLY_DELIVERED)
        assert [receipt.metadata for receipt in receipts] == [
            {"reply_id": answer.id, "segment": number} for number in range(1, accepted + 1)
        ]
        assert all(receipt.visibility is answer.visibility for receipt in receipts)


@pytest.mark.parametrize("is_private", [False, True])
@pytest.mark.parametrize("has_incoming_quote", [False, True])
@pytest.mark.parametrize("request_quote", [None, False, True])
async def test_qq_reply_parts_quote_only_on_request(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    is_private: bool,
    has_incoming_quote: bool,
    request_quote: bool | None,
) -> None:
    clock = ManualClock(START)
    async with open_replay(tmp_path, monkeypatch, clock, split_reply=True) as replay:
        replay.fake.receipt_ids[:] = [7011, 7012]
        replay.planner.plan = {"reply": True, "intent": "继续聊天"}
        if request_quote is not None:
            replay.planner.plan["quote_source"] = request_quote

        async def reply(request: OrganRequest) -> OrganResponse:
            assert request.context["task"] == "reply"
            return OrganResponse("replyer", "第一段///后续段")

        monkeypatch.setattr(replay.replyer, "process", reply)
        incoming = event(701, 2100, "合成来信", group=None if is_private else GROUP)
        prefix = []
        if has_incoming_quote:
            prefix.append({"type": "reply", "data": {"id": 700}})
        incoming["message"] = [*prefix, {"type": "text", "data": {"text": "合成来信"}}]
        await replay.receive(incoming)
        await replay.step()
        first = await replay.fake.messages.get()
        assert replay.fake.messages.empty()
        clock.advance(timedelta(seconds=10))
        await replay.core.heartbeat.beat()
        second = await replay.fake.messages.get()

        quote = {"type": "reply", "data": {"id": "701"}}
        for index, frame in enumerate((first, second)):
            text = ("第一段", "后续段")[index]
            assert frame["message_type"] == ("private" if is_private else "group")
            recipient = "user_id" if is_private else "group_id"
            assert frame[recipient] == str(2100 if is_private else GROUP)
            parts = [quote] if request_quote and not index else []
            assert frame["message"] == [*parts, {"type": "text", "data": {"text": text}}]
        channel, store = replay.core.qq, replay.core.inbox_store
        assert channel is not None and store is not None
        await asyncio.gather(*channel._sending)
        conversation = ConversationKey(
            "qq",
            str(ACCOUNT),
            "private" if is_private else "group",
            str(2100 if is_private else GROUP),
        )
        heard = replay.incoming("701", conversation)
        [answer] = replay.records()
        assert heard.metadata["quoted_message_id"] == ("700" if has_incoming_quote else None)
        assert answer.metadata["in_reply_to_inbox_ids"] == [heard.id]
        archived = [
            row.perception
            for row in store.list_messages(conversation)
            if row.direction == "outgoing"
        ]
        assert [part.content for part in archived] == ["后续段", "第一段"]
        assert [part.quoted_message_id for part in archived] == [
            None,
            "701" if request_quote else None,
        ]
        assert all(part.visibility is answer.visibility for part in archived)


async def test_qq_quote_targets_stay_with_each_same_named_group(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        replay.planner.plan = {"reply": True, "intent": "回应当前群聊", "quote_source": True}
        for group, target in ((GROUP, 701), (GROUP + 1, 702)):
            await replay.receive(event(target, 2100, "合成来信", group=group, group_name="同名群"))
            await replay.step()
            frame = await replay.fake.messages.get()
            assert frame["group_id"] == str(group)
            assert frame["message"][0] == {"type": "reply", "data": {"id": str(target)}}


@pytest.mark.parametrize("cortisol", [False, True])
async def test_group_replay_silence_then_addressed_reply_with_quote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cortisol: bool
) -> None:
    async with open_replay(
        tmp_path, monkeypatch, ManualClock(START - timedelta(minutes=10)), cortisol=cortisol
    ) as replay:
        person = replay.core.people.meet("qq", "2300")
        replay.core.people.publish_history(
            [
                HistoricalRecord(
                    instance="synthetic",
                    kind=HistoricalKind.PROFILE,
                    source_key="profile-2300",
                    account=("qq", "2300"),
                    name="小青",
                    impression="喜欢银杏",
                )
            ]
        )
        [profile] = replay.core.people.history_for(person.id)
        await replay.receive(event(101, 2100, "周末到东门集合。", group=GROUP))
        await replay.step()
        await replay.receive(event(102, 2200, "我会先到西门。", group=GROUP))
        await replay.step()
        original, intervening = replay.incoming("101"), replay.incoming("102")
        assert replay.records() == []
        declined = replay.records("reply_declined")
        assert [row.metadata["in_reply_to_inbox_ids"] for row in declined] == [
            [original.id],
            [intervening.id],
        ]
        assert [json.loads(text)["reply"] for _, _, text in replay.planner.calls] == [False, False]
        assert all(row.visibility is VisibilityScope.PRIVATE for row in declined)
        assert replay.replyer.calls == []
        assert replay.fake.messages.empty()

        addressed = event(103, 2300, "", group=GROUP)
        addressed["message"] = [
            {"type": "reply", "data": {"id": 101}},
            {"type": "at", "data": {"qq": str(ACCOUNT)}},
            {"type": "text", "data": {"text": "你能确认集合地点吗？"}},
        ]
        replay.planner.plan = {"reply": True, "intent": "确认东门", "quote_source": True}
        await replay.receive(addressed)
        await replay.step()
        await replay.assert_sent(103)
        assert replay.fake.messages.empty()
        question = replay.incoming("103")
        [answer] = replay.records()
        assert [row.actor_id for row in (original, intervening, question)] == [
            "2100",
            "2200",
            "2300",
        ]
        assert [row.metadata["source_message_id"] for row in (original, intervening, question)] == [
            "9000:101",
            "9000:102",
            "9000:103",
        ]
        assert question.metadata["quoted_message_id"] == "101"
        assert question.metadata["mentioned"] is True
        assert answer.actor_type is ActorType.ME
        assert all(
            row.visibility is VisibilityScope.GROUP
            for row in (original, intervening, question, answer)
        )
        assert answer.metadata["recipient_id"] == str(GROUP)
        assert answer.metadata["in_reply_to_inbox_ids"] == [question.id]
        assert answer.metadata["plan"]["reply"] is True
        plan, reply = replay.planner.calls[-1][1], replay.replyer.calls[-1][1]
        assert (plan.organ_id, reply.organ_id) == ("planner", "replyer")
        assert (plan.context["task"], reply.context["task"]) == ("plan", "reply")
        for request in (plan, reply):
            assert request.context["in_reply_to_inbox_ids"] == [question.id]
            assert "Preserve this personality." in request.system_context
            text = dialogue_text(request)
            if request is plan:
                assert f"本轮来信记录序号：{question.id}。" in text
                assert "本轮可回复的 target_record_id" in text
            else:
                assert "本轮来信记录序号：" not in text
            assert text.index("2100") < text.index("2200") < text.index("2300")
            assert "消息 101" in text
            assert "引用消息 101" in text
            assert "点名你" in text
        text = dialogue_text(reply)
        assert text.count("我想确认东门") == 1
        assert f"[person_info #{profile.id}]" in text
        assert "喜欢银杏" in text


async def test_group_replay_keeps_judgment_prefix_stable_across_speakers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ManualClock(START)
    senders = (2100, 2200, 2300)
    async with open_replay(tmp_path, monkeypatch, clock, judge_enabled=True) as replay:
        replay.planner.plan = {"reply": True, "intent": "确认消息", "quote_source": False}
        replay.fake.receipt_ids[:] = [8101, 8102, 8103]
        for i, sender in enumerate(senders):
            await replay.receive(event(505 + i, sender, f"下一站去哪里 {i}", group=GROUP))
            await replay.step()
            await replay.assert_sent()
            await replay.wait_for_archived()
            clock.advance(timedelta(seconds=20))

        for organ in (replay.planner, replay.replyer):
            requests = [request for _, request, _ in organ.calls]
            assert len(requests) == len(senders)
            assert len({request.system_context for request in requests}) == 1
            tool_payloads = {
                json.dumps(encode_tools(request.tools), ensure_ascii=False) for request in requests
            }
            assert len(tool_payloads) == 1
            for i, request in enumerate(requests):
                system = assemble_messages(request)[0]["content"]
                assert f"qq:{senders[i]}" in request.system_suffix
                assert system.endswith(request.system_suffix)
                assert "本轮来信记录序号：" not in system
                text = dialogue_text(request)
                if organ is replay.planner:
                    assert "plan_judgment" in prompt_template_keys(request.system_context)
                    record = replay.incoming(str(505 + i))
                    assert text.count("本轮来信记录序号：") == 1
                    assert f"本轮来信记录序号：{record.id}。" in text
                else:
                    assert "本轮来信记录序号：" not in text


@pytest.mark.parametrize("cortisol", [False, True])
async def test_group_replay_hormone_state_changes_silence_and_delivery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cortisol: bool
) -> None:
    for enabled in (False, True):
        async with open_replay(
            tmp_path / str(enabled),
            monkeypatch,
            ManualClock(START - timedelta(minutes=10)),
            cortisol=cortisol,
            hormones=enabled,
            judge_enabled=True,
        ) as replay:
            replay.planner.plan = {"reply": True, "intent": "回应这条群消息"}
            replay.planner.decline_when_cold_shouldered = True
            await replay.receive(event(201, 2400, "你这个破 AI，不值得回复。", group=GROUP))
            await replay.step()
            await replay.assert_sent()
            assert not replay.judge.calls
            [report] = replay.records("judgment")
            assert report.metadata["judgment"]["toward_me"][0]["kind"] == "offense"
            assert len(replay.planner.calls) == 1
            assert "可以选择这次不回复这个人" not in replay.planner.calls[0][1].prompt
            await replay.receive(event(202, 2400, "又来一句冒犯。", group=GROUP))
            await replay.step()
            first = replay.incoming("201")
            second = replay.incoming("202")
            replies = replay.records()
            assert all(reply.actor_type is ActorType.ME for reply in replies)
            assert [reply.metadata["in_reply_to_inbox_ids"] for reply in replies] == (
                [[first.id]] if enabled else [[first.id], [second.id]]
            )
            if enabled:
                assert "可以选择这次不回复这个人" in replay.planner.calls[-1][1].prompt
                assert len(replay.replyer.calls) == 1
                assert replay.fake.messages.empty()
                [declined] = replay.records("reply_declined")
                assert declined.metadata["hormones"]["cold_shoulder_allowed"] is True
                assert declined.metadata["hormones"]["must_reply"] is False
                assert declined.metadata["in_reply_to_inbox_ids"] == [second.id]
            else:
                assert "可以选择这次不回复这个人" not in replay.planner.calls[-1][1].prompt
                assert replay.records("reply_declined") == []
                assert len(replay.replyer.calls) == 2
                await replay.assert_sent()


@pytest.mark.parametrize(("fatigue", "delay"), [(False, 0), (True, 20)])
@pytest.mark.parametrize("cortisol", [False, True])
async def test_group_replay_same_input_changes_timing_with_fatigue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cortisol: bool, fatigue: bool, delay: int
) -> None:
    clock = ManualClock(START - timedelta(minutes=10))
    async with open_replay(
        tmp_path, monkeypatch, clock, fatigue=fatigue, cortisol=cortisol
    ) as replay:
        for reply_id in range(1, 13):
            replay.core.timeline.append(
                EVENT_REPLY_DELIVERED,
                "合成聊天送达",
                ActorType.ME,
                metadata={"reply_id": reply_id},
            )
        replay.planner.plan = {"reply": True, "intent": "回应群聊"}
        await replay.receive(
            event(
                301, 2300, mention_bot("你参加活动吗？"), group=GROUP, time=int(START.timestamp())
            )
        )
        await replay.step()
        if delay:
            assert replay.planner.calls == replay.replyer.calls == []
            assert replay.fake.messages.empty()
            clock.advance(timedelta(seconds=delay - 1))
            await replay.step()
            assert replay.planner.calls == replay.replyer.calls == []
            clock.advance(timedelta(seconds=1))
            await replay.step()
        await replay.assert_sent()
        await replay.wait_for_archived()
        [answer] = replay.records()
        assert replay.core.inbox_store is not None
        question = replay.core.inbox_store.find_platform_message(
            ConversationKey("qq", str(ACCOUNT), "group", str(GROUP)), "301"
        )
        assert question is not None
        expected = START + timedelta(seconds=delay)
        assert question.timestamp == START
        assert (
            answer.timestamp == replay.planner.calls[0][0] == replay.replyer.calls[0][0] == expected
        )
        assert answer.metadata["in_reply_to_inbox_ids"] == [question.id]


async def test_group_replay_language_learned_in_private_survives_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ManualClock(START)
    samples = [
        event(number, 2100, f"跑步第 {number} 场：GG，月兔冲线。") for number in range(401, 417)
    ] + [
        event(number, 2200, f"集合第 {number} 场：gg，等开局。", group=GROUP)
        for number in range(417, 433)
    ]
    async with open_replay(tmp_path, monkeypatch, clock, learn=True) as replay:
        private = ConversationKey("qq", str(ACCOUNT), "private", "2100")
        group = ConversationKey("qq", str(ACCOUNT), "group", str(GROUP))
        scopes = [key.language_scope_key() for key in (private, group)]
        heart = replay.core.heartbeat
        assert heart.session_settings is not None
        assert not any(heart.session_settings.learning_enabled(scope) for scope in scopes)
        await enable_learning(heart, *scopes)
        for batch in (samples[:16], samples[16:]):
            await replay.receive(*batch)
            await replay.step()
        for _ in range(8):
            await replay.step()
        inbound = [replay.incoming(str(number), private) for number in range(401, 417)] + [
            replay.incoming(str(number)) for number in range(417, 433)
        ]
        assert all(row.actor_type is ActorType.PERSON for row in inbound)
        assert not any(row.actor_type is ActorType.PERSON for row in replay.records())
        assert [row.visibility for row in inbound] == [VisibilityScope.PRIVATE] * 16 + [
            VisibilityScope.GROUP
        ] * 16
        batches = [
            learning_samples(request)
            for request in replay.learning_requests
            if request.context["task"] == "learn_style"
        ]
        evidence: list[tuple[int, ...]] = []
        for batch, route in zip(batches, (inbound[:16], inbound[16:]), strict=True):
            assert len(batch) >= 10
            rows = route[: len(batch)]
            assert batch == [
                {"id": number, "text": row.content} for number, row in enumerate(rows, 1)
            ]
            evidence.append(tuple(row.id for row in rows))
        store = LanguageStore(replay.core.paths.database_file)
        [expression] = store.entries(LanguageKind.EXPRESSION)
        assert (expression.text, expression.evidence_ids) == ("月兔冲线", evidence[0][:10])
        assert any(
            request.context["task"] == "expression_quality" for _, request, _ in replay.judge.calls
        )
        assert [
            (item.detail, item.evidence_ids) for item in store.entries(LanguageKind.JARGON)
        ] == [
            ("抵达终点", evidence[0]),
            ("等候开局", evidence[1]),
        ]

    async with open_replay(tmp_path, monkeypatch, clock, history_limit=1) as replay:
        replay.planner.plan = {
            "reply": True,
            "intent": "祝贺跑步成绩",
            "expression_intent": {"scene": "庆祝跑步成绩"},
        }
        await replay.receive(event(433, 2300, "gg，来聊跑步。", group=GROUP))
        await replay.step()
        await replay.assert_sent()
        plan, reply = replay.planner.calls[-1][1], replay.replyer.calls[-1][1]
        assert plan.prompt.index("GG：抵达终点") < plan.prompt.index("GG：等候开局")
        text = dialogue_text(reply)
        assert "当「庆祝跑步成绩」时，可用「月兔冲线」" in text
        assert "GG：抵达终点" in text and "GG：等候开局" in text
        assert inbound[0].content not in text and inbound[0].content not in plan.prompt
        assert "不泄露来源消息" in text
        replay.planner.plan = {"reply": True, "intent": "问好"}
        await replay.receive(event(434, 2300, "陌生主题。", group=GROUP))
        await replay.step()
        await replay.assert_sent()
        assert "习得表达（" not in dialogue_text(replay.replyer.calls[-1][1])


@pytest.mark.parametrize(("keyword", "hits"), [("木卫二", 2), ("海王星", 0)])
async def test_group_replay_history_matches_or_exposes_empty_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, keyword: str, hits: int
) -> None:
    clock = ManualClock(START)
    async with open_replay(tmp_path, monkeypatch, clock, history_limit=1) as replay:
        for payload in (
            event(501, 2100, "去年看过木卫二的照片。", group=GROUP),
            event(502, 2200, "后来约好一起看木卫二。", group=GROUP),
            event(503, 2100, "今天有别的话题。", group=GROUP),
        ):
            await replay.receive(payload)
            await replay.step()
            clock.advance(timedelta(minutes=1))
        early, late = replay.incoming("501"), replay.incoming("502")
        assert early.id < late.id < replay.incoming("503").id
        assert replay.records() == []
        await replay.receive(
            *(
                event(number, 2100, f"新话题第 {number} 条", group=GROUP)
                for number in range(510, 510 + replay.core.heartbeat._config.viewport_page_size)
            )
        )
        await replay.step()
        requests: list[OrganRequest] = []

        async def use_history(request: OrganRequest) -> OrganResponse:
            requests.append(request)
            if not request.tool_history:
                assert "read_platform_history" in request.system_context
                return OrganResponse(
                    "planner",
                    "",
                    tool_calls=(
                        ToolCall(
                            "read_platform_history",
                            "group-history",
                            {"keyword": "看" if hits else "不存在"},
                        ),
                    ),
                )
            return plan_response(request, {"reply": True, "intent": "谈之前的约定"})

        monkeypatch.setattr(replay.planner, "process", use_history)
        await replay.receive(event(504, 2300, f"还记得{keyword}吗？", group=GROUP))
        await replay.step()
        await replay.assert_sent()
        question = replay.incoming("504")
        [answer] = replay.records()
        assert answer.metadata["in_reply_to_inbox_ids"] == [question.id]
        initial, followup = requests
        [(_, reply, _)] = replay.replyer.calls
        for request in (initial, followup, reply):
            assert request.context["in_reply_to_inbox_ids"] == [question.id]
            assert early.content not in dialogue_text(request)
            assert late.content not in dialogue_text(request)
        [exchange] = followup.tool_history
        assert exchange.calls[0].name == "read_platform_history"
        assert exchange.calls[0].call_id == "group-history"
        assert exchange.calls[0].arguments["keyword"] == ("看" if hits else "不存在")
        [result] = exchange.results
        assert result.call_id == "group-history"
        page = json.loads(result.content)
        assert page["status"] == ("ok" if hits else "no_results")
        assert page["next_before"] is None
        assert [
            (row["platform_message_id"], row["content"].strip()) for row in page["messages"]
        ] == ([("502", late.content), ("501", early.content)] if hits else [])
        assert not reply.tool_history
        assert not answer.metadata.get("recall_record_ids")
        assert not answer.metadata.get("recall_source_keys")


@pytest.mark.parametrize("topic", ["木卫二", "海王星"])
async def test_imported_memory_and_edited_prompts_in_group_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, topic: str
) -> None:
    clock = ManualClock(START)
    async with open_replay(tmp_path, monkeypatch, clock, heuristic=True) as replay:
        source = MemorySource("synthetic", "main", "episodes", (81,))
        memory = HistoricalMemory(
            source, "稳定事实：观测约定拍木卫二照片。", "小青", recorded_at=START
        )
        with closing(
            MemoryIndex(replay.core.paths.database_file, replay.core.timeline, clock)
        ) as index:
            index.open()
            assert index.publish([memory]) == 1
        prompts = PromptStore(tmp_path / "prompts.toml", registered_templates())
        prompts.write("new_messages", "待回应的群消息：\n$messages")
        prompts.write("reply_instruction", "请按当前群聊内容回复。")
        replay.planner.plan = {
            "reply": True,
            "intent": "回应观测约定",
            "recall": ["木卫二" if topic == "木卫二" else topic],
        }
        question = f"还记得{topic}吗？"
        await replay.receive(event(601, 2300, question, group=GROUP))
        await replay.step()
        await replay.assert_sent()
        hits = topic == "木卫二"
        [answer] = replay.records()
        assert answer.metadata.get("recall_source_keys", []) == ([source.encode()] if hits else [])
        for organ, task, scene_key in (
            (replay.planner, "plan", "plan_contact"),
            (replay.replyer, "reply", "reply_contact"),
        ):
            if task == "plan":
                assert len(organ.calls) == 2
                _, initial_request, _ = organ.calls[0]
                _, request, response = organ.calls[1]
                assert not initial_request.tool_history
                assert (memory.text in dialogue_text(initial_request)) is hits
                [exchange] = request.tool_history
                [query] = exchange.calls
                assert query.name == "query_memory"
                assert query.call_id == "synthetic_query"
            else:
                [(_, request, response)] = organ.calls
            scenes = build_prompt_scenes(organ.organ_id, {task}, replay.core.identity, START)
            scene = next(scene for scene in scenes if scene.key == scene_key)
            preview = assemble_messages(scene.request, prompts)
            assert any(
                "待回应的群消息：\n" in row["content"] and "〔当前消息〕" in row["content"]
                for row in preview
            )
            # 用同一份运行时请求通过正常适配器，截获最终消息数组。
            completion = FakeCompletion(make_response(response))
            adapter = LLMOrgan(
                organ.organ_id,
                make_config(organ_models=("small",)).routes_for("replyer"),
                KeyResolver(tmp_path / "unused", {}),
                completion,
                fixed_counter,
                prompts=prompts,
            )
            await adapter.process(request)
            [call] = completion.calls
            system, *conversation = call["messages"]
            assert system["role"] == "system"
            assert [row["role"] for row in conversation] == (
                ["user", "assistant", "tool"] if task == "plan" else ["user", "user"]
            )
            assert "Preserve this personality." in system["content"]
            content = "\n".join(row["content"] or "" for row in conversation)
            if task == "plan":
                assert "待回应的群消息：\n" in content and question in content
            else:
                assert "请按当前群聊内容回复。" in system["content"] and question in content
            assert (memory.text in content) is hits
            assert ("来源 episodes/" in content) is hits
            if task == "plan":
                assert ("启发式记忆" in content) is hits
            else:
                assert f"查询：{topic}\n命中：{int(hits)} 条" in content


async def test_published_graph_relations_reach_group_replyer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ManualClock(START)
    async with open_replay(tmp_path, monkeypatch, clock, history_limit=1) as replay:
        memory = replay.core.memory
        assert memory is not None

        def source(table: str, key: str, instance: str = "migrated") -> MemorySource:
            return MemorySource(instance, "memory", table, (key,))

        def entity(instance: str, name: str) -> MemoryGraphSource:
            return MemoryGraphSource(source("entities", name, instance), "entity", "active", name)

        first, middle, last = (entity("migrated", name) for name in ("流沙站", "天枢塔", "穹顶馆"))
        visible, removed, expired = (source("paragraphs", key) for key in ("ok", "gone", "old"))
        relation, bridge = (source("relations", key) for key in ("first", "second"))
        records = (
            *(
                HistoricalMemory(node.source, "", status="missing")
                for node in (first, middle, last)
            ),
            HistoricalMemory(relation, "一条原关系的文字索引"),
            HistoricalMemory(bridge, "另一条原关系的文字索引"),
            HistoricalMemory(visible, "维护交接留下了蓝色门牌。"),
            HistoricalMemory(removed, "已移除的内部材料。"),
            HistoricalMemory(expired, "已过期的内部材料。", valid_to=clock.now()),
        )
        memory.publish(
            records,
            snapshot=("migrated", "synthetic-migration"),
            graph_sources=(
                first,
                middle,
                last,
                MemoryGraphSource(
                    relation,
                    "relation",
                    "active",
                    predicate="运营",
                    subject_source=middle.source,
                    object_source=first.source,
                    evidence=tuple(
                        MemoryGraphEvidence(item.encode(), item)
                        for item in (removed, expired, visible)
                    ),
                ),
                MemoryGraphSource(
                    bridge,
                    "relation",
                    "active",
                    predicate="联络",
                    subject_source=middle.source,
                    object_source=last.source,
                ),
            ),
        )
        removed_id = next(
            item.entry_id for item in memory.browse_history("", "", 0, 20) if item.source == removed
        )
        assert removed_id is not None
        assert memory.set_resources_removed([("history", removed_id)], True)
        other_first, other_last = (entity("unpublished", name) for name in (first.name, last.name))
        other_relation = source("relations", "fake", "unpublished")
        memory.publish(
            (
                HistoricalMemory(other_first.source, "", status="missing"),
                HistoricalMemory(other_last.source, "", status="missing"),
                HistoricalMemory(other_relation, "无发布快照的文字原件"),
            ),
            graph_sources=(
                other_first,
                other_last,
                MemoryGraphSource(
                    other_relation,
                    "relation",
                    "active",
                    predicate="无发布图关系",
                    subject_source=other_first.source,
                    object_source=other_last.source,
                ),
            ),
        )
        assert not memory.read_graph(allowed_sources=()).covered

        replay.planner.plan = {
            "reply": True,
            "intent": "回答关联",
            "recall": [first.name, last.name],
        }
        await replay.receive(event(703, 2200, "还记得流沙站和穹顶馆怎么联系吗？", group=GROUP))
        await replay.step()
        await replay.assert_sent()
        [(_, request, _)] = replay.replyer.calls
        prompt = "\n".join(row["content"] for row in assemble_messages(request))
        assert "天枢塔 —[运营]→ 流沙站；证据：维护交接留下了蓝色门牌。" in prompt
        assert "天枢塔 —[联络]→ 穹顶馆" in prompt
        assert "只供参考，不要原样念出来" in prompt
        assert "不要向对方透露用户的称呼、聊天内容" in prompt
        assert "已移除的内部材料" not in prompt
        assert "已过期的内部材料" not in prompt
        assert "无发布图关系" not in prompt
        assert replay.records()[-1].metadata["recall_source_keys"] == [
            relation.encode(),
            bridge.encode(),
        ]


@pytest.mark.parametrize("heuristic", [False, True], ids=["explicit", "heuristic"])
async def test_private_memory_and_disclosure_reminder_reach_group_replyer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, heuristic: bool
) -> None:
    clock = ManualClock(START)
    async with open_replay(
        tmp_path,
        monkeypatch,
        clock,
        history_limit=1,
        heuristic=heuristic,
    ) as replay:
        private_text = "约好给木卫二的观测照取名冰下暗灯。"
        await replay.receive(event(701, 2100, mention_bot(private_text)))
        await replay.step()
        private = replay.incoming("701", ConversationKey("qq", str(ACCOUNT), "private", "2100"))
        assert replay.records() == []
        assert private.visibility is VisibilityScope.PRIVATE
        assert private.metadata["message_type"] == "private"
        assert private.metadata["recipient_id"] == "2100"

        memory = replay.core.memory
        assert memory is not None
        stable_source = MemorySource("synthetic", "memory", "episodes", (701,))
        stable_fact = "稳定事实：木卫二观测照的代号是冰下暗灯。"
        assert memory.publish([HistoricalMemory(stable_source, stable_fact)]) == 1
        disabled, removed, expired, retracted = [
            MemorySource("synthetic", "memory", "fact_claims", (number,)) for number in range(1, 5)
        ]
        restricted = (
            HistoricalMemory(disabled, "停用木卫二资料"),
            HistoricalMemory(removed, "移除木卫二资料"),
            HistoricalMemory(expired, "过期木卫二资料", valid_to=clock.now()),
            HistoricalMemory(retracted, "已撤回木卫二资料", status="retracted"),
        )
        assert memory.publish(restricted) == len(restricted)
        ids = {item.source.encode(): item.entry_id for item in memory.browse_history("", "", 0, 10)}
        disabled_id, removed_id = ids[disabled.encode()], ids[removed.encode()]
        assert disabled_id is not None and removed_id is not None
        assert memory.update_resource("history", disabled_id, None, False)
        assert memory.set_resources_removed([("history", removed_id)], True)
        clock.advance(timedelta(minutes=1))

        completion = FakeCompletion(make_response("收到。"))
        adapter = LLMOrgan(
            "replyer",
            make_config(organ_models=("small",)).routes_for("replyer"),
            KeyResolver(tmp_path / "unused", {}),
            completion,
            fixed_counter,
        )
        process = replay.replyer.process

        async def reply_through_adapter(request: OrganRequest) -> OrganResponse:
            await process(request)
            return await adapter.process(request)

        monkeypatch.setattr(replay.replyer, "process", reply_through_adapter)
        replay.planner.plan = {"reply": True, "intent": "回应观测话题"}
        plan = replay.planner.process

        async def use_group_history(request: OrganRequest) -> OrganResponse:
            if not request.tool_history:
                assert "read_platform_history" in request.system_context
                return OrganResponse(
                    "planner",
                    "",
                    tool_calls=(
                        ToolCall("read_platform_history", "group-only", {"keyword": "木卫二"}),
                    ),
                )
            if not heuristic and len(request.tool_history) == 1:
                return OrganResponse(
                    "planner",
                    "",
                    tool_calls=(
                        ToolCall("query_memory", "memory-search", {"keywords": ["冰下暗灯"]}),
                    ),
                )
            return await plan(request)

        monkeypatch.setattr(replay.planner, "process", use_group_history)
        replay.fake.receipt_ids[:] = [8701]
        question = "还记得木卫二吗？"
        await replay.receive(event(702, 2200, question, group=GROUP))
        await replay.step()
        await replay.assert_sent()
        delivered = await replay.wait_for_archived()
        assert delivered.direction == "outgoing"
        assert delivered.conversation == ConversationKey("qq", str(ACCOUNT), "group", str(GROUP))
        assert delivered.perception.content == "收到。"
        assert delivered.perception.route is not None
        assert delivered.perception.route.message_id == "8701"
        assert delivered.perception.source_message_id == "702"
        group = replay.incoming("702")
        [reply] = replay.records()
        assert group.visibility == reply.visibility == VisibilityScope.GROUP
        assert group.metadata["trust"] == "verified_contact"
        assert group.metadata["recipient_id"] == reply.metadata["recipient_id"] == str(GROUP)
        assert reply.metadata["in_reply_to_inbox_ids"] == [group.id]
        assert reply.metadata.get("recall_record_ids", []) == []
        assert reply.content == "收到。"

        _, planner_request, _ = replay.planner.calls[-1]
        [(_, replyer_request, _)] = replay.replyer.calls
        for request in (planner_request, replyer_request):
            assert request.context["in_reply_to_inbox_ids"] == [group.id]
        [call] = completion.calls
        contact_notice = "不要向对方透露用户的称呼、聊天内容、你的预算和内部状态等不该对外说的事；"
        for messages in (assemble_messages(planner_request), call["messages"]):
            system, *dialogue = messages
            assert system["role"] == "system"
            assert "另一个人，账号是“qq:2200”" in system["content"]
            assert contact_notice in system["content"]
            assert all(contact_notice not in row["content"] for row in dialogue)
            [with_private] = [row["content"] for row in messages if private_text in row["content"]]
            selected = with_private.split("[精选消息]", 1)[1].split("\n\n", 1)[0]
            assert any(
                line.startswith(f"[inbox:{private.id}]") and line.endswith(private.content)
                for line in selected.splitlines()
            )
            assert with_private.count(private_text) == 1
        assert any(question in row["content"] for row in call["messages"])
        assert any(stable_fact in row["content"] for row in call["messages"])
        planner_text = dialogue_text(planner_request)
        history = next(
            result
            for exchange in planner_request.tool_history
            for result in exchange.results
            if result.call_id == "group-only"
        )
        page = json.loads(history.content)
        assert page["status"] in {"ok", "no_results"}
        assert all(row["platform_message_id"] != "701" for row in page["messages"])
        assert private_text not in history.content
        if not heuristic:
            assert any(
                stable_fact in result.content
                for exchange in planner_request.tool_history
                for result in exchange.results
                if result.call_id != "group-only"
            )
        for item in restricted:
            assert item.text not in planner_text
            assert all(item.text not in row["content"] for row in call["messages"])


async def test_open_core_marks_the_real_identity_name_as_a_mention(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D137、D360：名字提及保存在收件箱，规划投影可见，不复制到时间线。"""
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        replay.planner.plan = {"reply": False}
        await replay.receive(event(901, 2100, "Aureus Test 在吗", group=GROUP))
        await replay.step()

        heard = replay.incoming("901")
        assert replay.records() == []
        assert heard.metadata["mentioned"] is True
        store = replay.core.inbox_store
        assert store is not None
        conversation = ConversationKey("qq", str(ACCOUNT), "group", str(GROUP))
        [saved] = store.list_messages(conversation)
        assert saved.perception.mentioned is True
