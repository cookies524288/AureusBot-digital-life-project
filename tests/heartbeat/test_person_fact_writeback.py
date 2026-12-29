"""T3. Bind confirmed delivery to real inbox and web originals with synthetic actors."""

import asyncio
import json
from dataclasses import dataclass, replace
from datetime import timedelta

import pytest

from aureus.channels.web import WebChannel
from aureus.common import MemoryConfig
from aureus.heartbeat.conversation_round import _Heard, _Thought, _ThoughtOutcome
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore
from aureus.heartbeat.main_loop import Heartbeat
from aureus.heartbeat.memory_consolidation import MemoryConsolidator
from aureus.heartbeat.memory_summary_source import WEB_PRIVATE_SCOPE
from aureus.heartbeat.perception import (
    MediaReference,
    MessageComponent,
    MessageRoute,
    Perception,
    TrustLevel,
)
from aureus.heartbeat.reply_adoption import AdoptedReply
from aureus.heartbeat.reply_outbox import PartReceipt
from aureus.heartbeat.reply_receipts import ReplyProgress, reply_receipt
from aureus.memory import SummaryWindow
from aureus.memory.person_work import ready_receipts
from aureus.memory.summary_proposal import parse_person_delta
from aureus.memory.summary_protocol import SummaryEvidenceError
from aureus.organs import OrganRequest, OrganResponse
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_memory_summary import _EMPTY, _PREFERENCE
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.memory.summary_inputs import summary_inputs

pytestmark = pytest.mark.asyncio
_GROUP = ConversationKey("qq", "100", "group", "300")
_SCOPE = (_GROUP.language_scope_key(), VisibilityScope.GROUP)


@dataclass
class Conversation:
    env: MemoryEnv
    heart: Heartbeat
    runner: MemoryConsolidator
    store: InboxStore

    def add(
        self,
        message: str,
        content: str,
        actor: str = "200",
        *,
        quote: str | None = None,
        to: str | None = None,
        components: tuple[MessageComponent, ...] = (),
        link: str | None = None,
        image: bool = False,
    ) -> InboxMessage:
        if to:
            components = (
                MessageComponent("at", 0, target_account_id=to),
                MessageComponent("text", 1, text=content),
            )
        perception = Perception(
            "qq",
            actor,
            content,
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("100", "group", "300", message),
            quoted_message_id=quote,
            components=components,
            source_message_id=link,
            attachments=(MediaReference("image", "asset"),) if image else (),
        )
        if actor == "100":
            entry = self.store.add_delivered(perception, sender_name="助手")
        else:
            entry = self.store.add(perception, sender_name="小林")
        assert entry is not None
        return entry

    async def adopt(
        self,
        original: InboxMessage,
        parts: int = 1,
        *,
        unsolicited: bool = False,
        callback: bool = False,
    ) -> PartReceipt:
        person = self.env.people.meet("qq", original.perception.sender_id, "小林")
        record = inbox_message_to_record(original, person=person)
        heard = _Heard(original.perception, record, False)
        outcome = _ThoughtOutcome()
        task = asyncio.create_task(asyncio.sleep(0, result=outcome))
        await task
        adopted = AdoptedReply(
            thought=_Thought(task, [heard], self.heart._current_strategy()),
            outcome=outcome,
            selected=heard,
            person_id=person.id,
            callback=callback,
            unsolicited=unsolicited,
            used_platform_history=False,
            inbox=None,
            residence=None,
        )
        draft = self.env.timeline.append(
            "message",
            "synthetic",
            ActorType.ME,
            visibility=original.perception.visibility,
            metadata={"channel": "qq", "outbox_internal": True},
        )
        return reply_receipt(
            self.heart,
            adopted,
            draft,
            ReplyProgress(text_count=parts, nontext_confirmed=False),
            bound_arrivals=0,
            release_recheck=None,
            can_deliver=lambda: True,
            sticker_receipt=None,
            followup_seconds=0,
            nudge_id=None,
        )

    async def confirm(self, original: InboxMessage) -> None:
        receipt = await self.adopt(original)
        receipt(1, True)
        await self.heart.flush_channel_records()

    def count(self) -> int:
        with self.env.index.read_connection() as conn:
            return conn.execute("SELECT COUNT(*) FROM memory_person_receipts").fetchone()[0]


@pytest.fixture
def chat(env: MemoryEnv) -> Conversation:
    inbox = InboxStore(env.database, env.clock)
    heart = env.build(MemoryConfig(), inbox_store=inbox)
    heart.set_inbox_route_filter(lambda key: key == _GROUP)
    heart.update_available_organs(frozenset({"utils"}))
    runner = heart._memory_consolidator
    assert runner is not None
    return Conversation(env, heart, runner, inbox)


def _fact(
    evidence: str, context: str | None = None, subject: str = "U1", text: str = "U1 目前骑公路车"
) -> str:
    return json.dumps(
        {
            "facts": [
                {
                    "id": "F1",
                    "subject": subject,
                    "predicate": "自行车类型",
                    "value": "公路车",
                    "text": text,
                    "evidence": [evidence],
                    "context": [context] if context else [],
                    "time": "current",
                }
            ]
        },
        ensure_ascii=False,
    )


@pytest.mark.parametrize(
    "parts,receipts,count",
    [
        (1, [], 0),
        (1, [(1, False)], 0),
        (2, [(1, True), (1, True), (2, True)], 1),
        (2, [(1, True), (2, False)], 1),
        (0, [(None, True), (None, True)], 1),
        (1, [(None, True), (1, False)], 0),
    ],
)
async def test_first_confirmed_part_once(
    chat: Conversation, parts: int, receipts: list[tuple[int | None, bool]], count: int
) -> None:
    row = chat.add("a", "我最近骑公路车。")
    receipt = await chat.adopt(row, parts)
    for part, accepted in receipts:
        receipt(part, accepted)
    assert chat.count() == 0
    await chat.heart.flush_channel_records()
    assert chat.count() == count
    if count:
        with chat.env.index.read_connection() as conn:
            batch = ready_receipts(conn, chat.env.clock.now(), lambda _: True)
            assert batch and batch.targets[0].sequence == row.id
            assert len(batch.reply_ids) == 1
    assert not chat.env.organs.requests


@pytest.mark.parametrize("kind", ["mention", "quote", "source", "no_response"])
async def test_short_answer_owner(chat: Conversation, kind: str) -> None:
    if kind == "source":
        chat.add("before", "我骑车去过小镇。")
    chat.add(
        "q",
        "你骑什么车？",
        "100",
        to=None if kind == "source" else "200",
        link="before" if kind == "source" else None,
    )
    if kind == "quote":
        chat.add("other", "我骑山地车。", "201")
        chat.env.clock.advance(timedelta(hours=2))
    answer = chat.add("a", "公路车", quote="q" if kind == "quote" else None)
    if kind != "no_response":
        await chat.confirm(answer)
    calls = []

    async def extract(request: OrganRequest) -> OrganResponse:
        assert request.organ_id == "utils" and request.context["task"] == "person_fact_writeback"
        material = summary_inputs(request.prompt.rsplit("目录：\n", 1)[1])
        messages = material["messages"]
        [target] = [row for row in messages if row["can_be_evidence"]]
        [question] = [row for row in messages if "你骑什么车" in row["content"]]
        assert target["sender_id"] == question["directed_to"]
        assert target["content"] == "公路车"
        calls.append(request)
        return OrganResponse(
            request.organ_id,
            _fact(
                target["message_id"],
                question["message_id"],
                target["sender_id"],
                text=f"{target['sender_id']} 目前骑公路车",
            ),
        )

    result = await chat.runner.run(extract, _PREFERENCE, daytime=True)
    assert len(calls) == (kind != "no_response")
    assert not chat.runner.daytime_gate(chat.env.clock.now())
    cursor, summaries, facts = chat.env.index.summary_reference(_SCOPE)
    assert cursor == 0 and summaries == ()
    if kind == "no_response":
        assert not result.completed and not facts
        return
    assert result.facts_written == 1
    assert [(fact.sender_id, fact.value) for fact in facts] == [("200", "公路车")]
    assert not (await chat.runner.run(extract, _PREFERENCE)).completed
    assert len(calls) == 1


@pytest.mark.parametrize("order", ["ordinary_only", "receipt_first", "ordinary_first"])
@pytest.mark.parametrize("quote", [True, False])
async def test_earlier_question_without_a_followup(
    chat: Conversation, order: str, quote: bool
) -> None:
    chat.runner.config = MemoryConfig(conversation_batch=2)
    chat.heart.update_available_organs(frozenset({"summarizer", "utils"}))
    chat.add("before", "周末去骑车。")
    chat.add("question", "你骑什么车？", "100", link="before")

    async def first_window(request: OrganRequest) -> OrganResponse:
        assert request.organ_id == "summarizer"
        return OrganResponse(request.organ_id, _EMPTY)

    assert (await chat.runner.run(first_window, _PREFERENCE)).completed
    if quote:
        chat.add("intervening", "我在看书。", "201")
        chat.env.clock.advance(timedelta(hours=2))
    answer = chat.add("answer", "公路车", quote="question" if quote else None)
    if not quote:
        chat.add("later", "好。", "201")

    async def extract(request: OrganRequest) -> OrganResponse:
        rows = summary_inputs(request.prompt.rsplit("目录：\n", 1)[1])["messages"]
        [question] = [row for row in rows if "你骑什么车" in row["content"]]
        [target] = [row for row in rows if row["content"] == "公路车"]
        assert target["sender_id"] == question["directed_to"]
        assert target["can_be_evidence"] and not question["can_be_evidence"]
        value = json.loads(
            _fact(
                target["message_id"],
                question["message_id"],
                target["sender_id"],
                text=target["sender_id"] + " 目前骑公路车",
            )
        )
        if request.organ_id == "summarizer":
            value.update(summary=[], relations=[], entities=[])
        return OrganResponse(request.organ_id, json.dumps(value))

    if order == "receipt_first":
        await chat.confirm(answer)
    assert (await chat.runner.run(extract, _PREFERENCE)).facts_written == 1
    if order == "ordinary_first":
        await chat.confirm(answer)
    if order != "ordinary_only":
        second = await chat.runner.run(extract, _PREFERENCE)
        assert second.completed and second.duplicates == 1
    cursor, summaries, facts = chat.env.index.summary_reference(_SCOPE)
    assert cursor == 4 and not summaries and len(facts) == 1 and facts[0].sender_id == "200"
    with chat.env.index.read_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM memory_fact_supports").fetchone()[0] == 1
    chat.store.mark_recalled(_GROUP, "question")
    assert not chat.env.index.summary_reference(_SCOPE)[2]


@pytest.mark.parametrize("case", ["different", "competitor", "late", "topic", "echo", "guess"])
async def test_crossed_answers(chat: Conversation, case: str) -> None:
    question = "你骑的是公路车吗？" if case == "guess" else "你骑什么车？"
    if case == "echo":
        chat.add("q", question, "201")
    else:
        chat.add("q", question, "100", to="201" if case == "different" else "200")
    if case in ("competitor", "topic"):
        chat.add("middle", "我骑自行车。", "201" if case == "competitor" else "200")
    if case == "late":
        chat.env.clock.advance(timedelta(days=2))
    await chat.confirm(chat.add("a", "是的。" if case == "guess" else "公路车"))

    async def extract(request: OrganRequest) -> OrganResponse:
        rows = summary_inputs(request.prompt.rsplit("目录：\n", 1)[1])["messages"]
        return OrganResponse(
            request.organ_id, _fact(rows[-1]["message_id"], "M1", rows[-1]["sender_id"])
        )

    result = await chat.runner.run(extract, _PREFERENCE)
    assert result.reason == "evidence"
    assert not chat.env.index.summary_reference(_SCOPE)[2]


@pytest.mark.parametrize("case", ["context", "name", "masked", "malformed", "guess"])
async def test_context_cannot_assert(chat: Conversation, case: str) -> None:
    chat.add("other", "我最近骑公路车。", "201")
    await chat.confirm(chat.add("mine", "我最近也骑公路车。"))
    window = await chat.runner.prepare()
    assert isinstance(window, tuple)
    assert isinstance(window[0], SummaryWindow)
    answers = {
        "context": _fact("M1"),
        "name": _fact("M2", subject="U1"),
        "masked": _fact("M2", subject="U2", text="同学[U1]目前骑公路车"),
        "malformed": _fact("M2", subject="U2", text="U2abc目前骑公路车"),
        "guess": _fact("M2", subject="U2", text="同学U1目前骑公路车"),
    }
    with pytest.raises(SummaryEvidenceError):
        parse_person_delta(answers[case], window[0])


@pytest.mark.parametrize(
    "case", ["callback", "unsolicited", "disabled", "forward", "revoke", "edited"]
)
async def test_no_receipt_from_unavailable_source(chat: Conversation, case: str) -> None:
    components = (MessageComponent("forward", 0, text="我骑公路车。"),) if case == "forward" else ()
    row = chat.add("target", "我骑公路车。", components=components)
    if case == "edited":
        row = replace(row, perception=replace(row.perception, content="我骑山地车。"))
    if case == "disabled":
        chat.runner.config = MemoryConfig(person_fact_writeback_enabled=False)
    receipt = await chat.adopt(row, callback=case == "callback", unsolicited=case == "unsolicited")
    receipt(1, True)
    if case == "revoke":
        chat.store.mark_recalled(_GROUP, "target")
    await chat.heart.flush_channel_records()
    assert chat.count() == 0


async def test_web_delivery_and_no_model_admission(env: MemoryEnv) -> None:
    env.people.ensure_user("小林", [("terminal", "local"), ("web", "local")])
    heart = env.build(MemoryConfig())
    heart.attach_channel("web", env.sent.append, confirms_delivery=True)
    env.organs.keywords = None
    assert WebChannel(heart).send_from_user("我每周末都骑公路车。")
    await heart.beat()
    await heart.wait_for_thought()
    await heart.beat()
    [part] = env.sent
    assert part.confirm_delivery
    part.confirm_delivery()
    part.confirm_delivery()
    await heart.flush_channel_records()
    runner = heart._memory_consolidator
    assert runner is not None
    with env.index.read_connection() as conn:
        batch = ready_receipts(conn, env.clock.now(), lambda _: True)
        assert batch and batch.partition.scope == WEB_PRIVATE_SCOPE
    assert not (await runner.run(env.organs.call, _PREFERENCE)).completed
    assert "utils" in heart.memory_work_status("person")[0]
    assert not heart.memory_work_status("person")[1]
    heart.update_available_organs(frozenset({"utils"}))
    assert heart.memory_work_status("person")[1] and not heart.memory_work_status()[1]
    assert "缺少" not in heart.memory_work_status("person")[0]

    async def extract(request: OrganRequest) -> OrganResponse:
        return OrganResponse(request.organ_id, _fact("M1"))

    assert (await runner.run(extract, _PREFERENCE)).facts_written == 1
    assert env.index.summary_reference(WEB_PRIVATE_SCOPE)[0] == 0
    runner.config = MemoryConfig(person_fact_writeback_enabled=False)
    status, enabled = heart.memory_work_status("person")
    assert "回复后提取已关闭" in status and not enabled


async def test_waiting_person_does_not_share_hourly_spacing(chat: Conversation) -> None:
    now = chat.env.clock.now()
    chat.runner.config = MemoryConfig(consolidation_min_interval_seconds=3600)
    chat.runner._daytime_until = now + timedelta(hours=1)
    await chat.confirm(chat.add("m1", "我每周末骑公路车。"))
    calls = []

    async def extract(request: OrganRequest) -> OrganResponse:
        calls.append(request.organ_id)
        return OrganResponse(request.organ_id, "{}" if len(calls) == 1 else _fact("M1"))

    assert (await chat.runner.run(extract, _PREFERENCE, daytime=True)).reason == "format"
    chat.env.clock.advance(timedelta(seconds=59))
    result = await chat.runner.prepare(ordinary=False)
    assert not isinstance(result, tuple) and result.reason == "idle"
    chat.runner.finish(result, chat.env.clock.now())
    assert not chat.runner.person_due
    chat.env.clock.advance(timedelta(seconds=1))
    assert chat.runner.person_due and chat.runner.due(chat.env.clock.now())
    assert chat.runner.daytime_gate(chat.env.clock.now())
    assert "白天冷却" not in chat.heart.memory_work_status("person")[0]
    prepared = await chat.runner.prepare(ordinary=False)
    assert isinstance(prepared, tuple)
    result = await chat.runner.run(extract, _PREFERENCE, prepared=prepared, daytime=True)
    assert result.facts_written == 1 and calls == ["utils", "utils"]
    assert chat.runner._daytime_until == now + timedelta(hours=1)


async def test_bounded_coalescing_and_frozen_targets(chat: Conversation) -> None:
    for i in range(12):
        chat.add(f"older{i}", "旧消息", "201")
    for i in range(4):
        await chat.confirm(chat.add(f"own{i}", f"我每周末骑公路车，路线{i}。"))
    seen: list[int] = []

    async def extract(request: OrganRequest) -> OrganResponse:
        rows = summary_inputs(request.prompt.rsplit("目录：\n", 1)[1])["messages"]
        targets = [row for row in rows if row["can_be_evidence"]]
        assert len(rows) <= len(targets) + 8
        seen.append(len(targets))
        if len(seen) == 1:
            await chat.confirm(chat.add("late", "我今天安排公路车训练。"))
        return OrganResponse(request.organ_id, '{"facts":[]}')

    for _ in range(2):
        assert (await chat.runner.run(extract, _PREFERENCE)).completed
    assert seen == [3, 2]
    assert chat.count() == 5
    assert chat.env.index.summary_reference(_SCOPE)[0] == 0


async def test_revoked_receiver_and_inflight_target_are_rechecked(chat: Conversation) -> None:
    await chat.confirm(chat.add("old", "我常骑公路车。"))
    await chat.confirm(chat.add("valid", "我也骑公路车。"))
    chat.store.mark_recalled(_GROUP, "old")

    async def extract(request: OrganRequest) -> OrganResponse:
        chat.store.mark_recalled(_GROUP, "valid")
        return OrganResponse(request.organ_id, _fact("M1"))

    assert (await chat.runner.run(extract, _PREFERENCE)).reason == "source_changed"
    assert (await chat.runner.run(extract, _PREFERENCE)).reason == "source_changed"
    assert not chat.env.index.summary_reference(_SCOPE)[2]


@pytest.mark.parametrize("path", ["0", "8"])
async def test_only_original_image_path_can_support_a_person(chat: Conversation, path: str) -> None:
    await chat.confirm(chat.add("photo", "我每周末骑公路车。", image=True))

    async def extract(request: OrganRequest) -> OrganResponse:
        proposal = json.loads(_fact("M1"))
        proposal["facts"][0]["image_evidence"] = [{"message_id": "M1", "component_path": path}]
        return OrganResponse(request.organ_id, json.dumps(proposal))

    result = await chat.runner.run(extract, _PREFERENCE)
    assert result.facts_written == int(path == "0")
    assert result.reason == ("accepted" if path == "0" else "evidence")
