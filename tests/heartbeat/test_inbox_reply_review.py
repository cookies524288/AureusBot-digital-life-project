"""检验 QQ 防抖、会话摘要和回复再审的整条心跳流程。"""

import asyncio
import json
import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest

from aureus.agenda.thoughts import ThoughtDraft, ThoughtStore
from aureus.attention import WorkingMemory
from aureus.body import EnergyTier
from aureus.common import HeartbeatConfig, JudgeConfig, ManualClock
from aureus.heartbeat import (
    EVENT_JUDGMENT,
    EVENT_MESSAGE,
    EVENT_REPLY_REFERENCE,
    Heartbeat,
    OutgoingMessage,
    Perception,
    TrustLevel,
)
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.perception import MessageComponent, MessageRoute
from aureus.identity import Identity
from aureus.memory import EmojiStore
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.safety import EmergencyStop, PermissionChecker
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery, VisibilityScope
from tests.agenda.test_thoughts import database as database
from tests.prompt_assertions import dialogue_text

_REVIEW_REASON = "这个说法像通知，改成一句口语"
_FINAL_REPLY = "行呀，周六见"


class _StreamingOrgans:
    def __init__(self, *, speak: bool, stale_source: bool, allow_final: bool | None) -> None:
        self.stale_source = stale_source
        self.allow_final = allow_final
        self.speak = speak
        self.plans: list[OrganRequest] = []
        self.replies: list[OrganRequest] = []
        self.started: asyncio.Queue[int] = asyncio.Queue()
        self.cancelled: asyncio.Queue[int] = asyncio.Queue()
        self.old_result = asyncio.Event()
        self.current_result = asyncio.Event()
        self.review_result = asyncio.Event()

    async def call(self, request: OrganRequest) -> OrganResponse:
        task = request.context.get("task")
        if task == "working_memory_summary":
            assert request.organ_id == "utils"
            sources = json.loads(request.prompt)["经历"]
            facts = "、".join(item["content"] for item in sources if item["type"] == EVENT_MESSAGE)
            return OrganResponse(request.organ_id, f"滚动小结：{facts}")
        if task == "plan":
            assert request.stream
            self.plans.append(request)
            turn = len(self.plans)
            self.started.put_nowait(turn)
            try:
                if turn == 1:
                    await asyncio.Future[None]()
                elif turn == 2:
                    await self.current_result.wait()
                elif turn == 3:
                    await self.review_result.wait()
            except asyncio.CancelledError:
                self.cancelled.put_nowait(turn)
                if turn != 1:
                    raise
                await self.old_result.wait()
            plan = {
                1: '{"reply":true,"intent":"过期规划绝不能交给回复器"}',
                2: '{"reply":true,"intent":"用系统通知口吻确认"}',
                3: '{"reply":true,"intent":"简短答应周六见"}' if self.speak else '{"reply":false}',
            }[turn]
            from tests.planner_fixtures import plan_response

            choice = json.loads(plan)
            if choice["reply"]:
                if self.allow_final is not None:
                    [reply] = [tool for tool in request.tools if tool.name == "reply"]
                    assert "allow_sticker_followup" in reply.parameters["properties"]
                    choice["allow_sticker_followup"] = (
                        self.allow_final if turn == 3 else not self.allow_final
                    )
                target = request.context["in_reply_to_inbox_ids"][0 if turn == 2 else -1]
                source = (
                    request.context["in_reply_to_inbox_ids"][0] if self.stale_source else target
                )
                choice["target_record_id"] = target
                choice["judgment"] = {
                    "others": [
                        {
                            "subject": "sender",
                            "emotion": "joy",
                            "source_record_id": source,
                            "intensity": 0.4,
                            "confidence": 0.8,
                        }
                    ],
                    "toward_me": [],
                }
            return plan_response(request, choice)
        assert task == "reply" and not request.stream
        self.replies.append(request)
        marker = re.search(r"<(reply_review_[0-9a-f]{32})>", request.prompt)
        assert marker is not None
        sentinel = marker.group(1)
        text = (
            f"<{sentinel}>{_REVIEW_REASON}\\</{sentinel}>"
            if len(self.replies) == 1
            else _FINAL_REPLY
        )
        return OrganResponse(request.organ_id, text)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("speak", "stale_source", "allow_final"),
    [
        (True, False, None),
        (False, False, None),
        (True, True, None),
        (True, False, True),
        (True, False, False),
    ],
    ids=["rewrite", "silence", "wrong-source", "veto-then-allow", "allow-then-veto"],
)
async def test_interrupted_group_plan_keeps_review_route_and_global_summary(
    tmp_path: Path,
    speak: bool,
    stale_source: bool,
    allow_final: bool | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = ManualClock(datetime(2026, 11, 23, 10, tzinfo=UTC))
    database = tmp_path / "aureus.db"
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    store = InboxStore(database, clock)
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    organs = _StreamingOrgans(speak=speak, stale_source=stale_source, allow_final=allow_final)
    stickers = None
    if allow_final is not None:
        stickers = EmojiStore(tmp_path / "emoji.db", tmp_path, clock)
        stickers.open()
    config = HeartbeatConfig(
        planner_steering_max_interrupts=1,
        split_reply_enabled=False,
        working_memory_capacity=3,
        working_memory_retain=1,
    )
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        config=config,
        judge=JudgeConfig(),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
        emoji_store=stickers,
        working_memory=WorkingMemory(timeline, config),
        identity=Identity.model_validate(
            {
                "facts": {"name": "测试助手", "birthday": "2026-11-23"},
                "user": {"name": "维护者", "accounts": [{"platform": "qq", "id": "owner"}]},
                "persona": {"immutable": "温和。"},
            }
        ),
    )
    sent: list[OutgoingMessage] = []
    heart.attach_channel("qq", sent.append)
    heart.update_available_organs(frozenset({"utils", "planner", "replyer"}))
    register = Mock(wraps=heart._sticker_followups.add)
    monkeypatch.setattr(heart._sticker_followups, "add", register)
    if allow_final is not None:
        heart._conversation.has_text_embedding = True
    heart.wake_up()

    async def receive(number: str, sender: str, name: str, text: str) -> None:
        saved = store.add(
            Perception(
                "qq",
                sender,
                text,
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "home-group", number),
                sender_nickname=name,
            ),
            sender_name=f"{name}本群",
        )
        assert saved is not None
        heart.on_inbox_message(saved)
        await heart.beat()

    async def start_plan(number: int) -> None:
        # steady：安静开批 4 秒、活跃开批 7 秒；多拨一点，保证已过截止时间（D142）。
        clock.advance(timedelta(seconds=7))
        await heart.beat()
        assert await asyncio.wait_for(organs.started.get(), timeout=2) == number

    async def finish_thought() -> None:
        await asyncio.wait_for(heart.wait_for_thought(), timeout=2)
        await heart.beat()

    try:
        for group, text in (("home-group", "约过周末碰面"), ("other-group", "别群的私事")):
            timeline.append(
                EVENT_MESSAGE,
                text,
                ActorType.PERSON,
                visibility=VisibilityScope.GROUP,
                metadata={
                    "channel": "qq",
                    "account_id": "bot",
                    "message_type": "group",
                    "recipient_id": group,
                },
            )
        timeline.append(
            EVENT_MESSAGE, "维护者的私事", ActorType.USER, visibility=VisibilityScope.USER_ONLY
        )
        timeline.append(
            EVENT_MESSAGE, "尚未压缩的私事", ActorType.USER, visibility=VisibilityScope.USER_ONLY
        )
        selected = [
            record
            for record in timeline.query(TimelineQuery(event_type=EVENT_MESSAGE))
            if record.content != "维护者的私事"
        ]
        await heart._focus_memory.record_rule_items(
            selected, reason="test", scope_label="room", now=clock.now()
        )
        await heart.beat()
        assert heart._focus_compaction_task is not None
        await heart._focus_compaction_task
        await finish_thought()
        assert await heart.working_memory_summaries() == {
            "all": "滚动小结：约过周末碰面、别群的私事"
        }

        await heart._focus_memory.record_activity(
            "monologue", "记得先确认地点", scope_label=None, now=clock.now()
        )
        await receive("101", "owner", "阿明", "周末还是老地方吗")
        await start_plan(1)
        await receive("102", "visitor", "小雨", "我说的是周六下午")
        assert await asyncio.wait_for(organs.cancelled.get(), timeout=2) == 1
        organs.old_result.set()
        await finish_thought()
        assert sent == organs.replies == []
        register.assert_not_called()

        await start_plan(2)
        await heart._focus_memory.record_activity(
            "monologue", "选定对象后才有的新想法", scope_label=None, now=clock.now()
        )
        await receive("103", "visitor", "小雨", "已经用完一次打断")
        organs.current_result.set()
        assert await asyncio.wait_for(organs.started.get(), timeout=2) == 3
        await receive("104", "visitor", "小雨", "再审中的后来消息")
        organs.review_result.set()
        await finish_thought()

        assert len(organs.plans) == 3 and organs.cancelled.empty()
        if allow_final:
            register.assert_called_once()
            _, item = register.call_args.args
            assert item.start is not None and item.selection is None
        else:
            register.assert_not_called()
        assert len(organs.replies) == (2 if speak else 1)
        first, retried, review = organs.plans
        assert "小雨" not in first.prompt
        assert len(first.context["in_reply_to_inbox_ids"]) == 1
        source_ids = retried.context["in_reply_to_inbox_ids"]
        assert len(source_ids) == 2
        assert review.context["in_reply_to_inbox_ids"] == source_ids
        for request in (retried, review):
            assert f"本轮来信记录序号：{'、'.join(map(str, source_ids))}。" in dialogue_text(
                request
            )
        assert organs.replies[0].context["in_reply_to_inbox_ids"] == [source_ids[0]]
        assert all("toward_me" in request.system_context for request in (retried, review))
        assert all(
            "toward_me" not in request.system_context + request.prompt for request in organs.replies
        )
        reports = timeline.query(TimelineQuery(event_type=EVENT_JUDGMENT))
        if speak:
            assert organs.replies[1].context["in_reply_to_inbox_ids"] == [source_ids[-1]]
            [report] = reports
            assert report.metadata["in_reply_to_inbox_ids"] == [source_ids[-1]]
            if stale_source:
                assert "failure" in report.metadata and "judgment" not in report.metadata
            else:
                assert (
                    report.metadata["judgment"]["others"][0]["source_record_id"] == source_ids[-1]
                )
        else:
            assert not reports
        for request in (retried, review, *organs.replies):
            text = dialogue_text(request)
            assert "记得先确认地点" in text
            assert "选定对象后才有的新想法" not in text
            assert "请勿将私聊或其他会话中的隐私内容泄露到当前会话" in request.system_context
            assert "滚动小结：约过周末碰面、别群的私事" in text
            assert "发言者 阿明（群名片：阿明本群）（账号 owner）" in text
            assert "发言者 小雨（群名片：小雨本群）（账号 visitor）" in text
            assert "我说的是周六下午" in text
            assert "已经用完一次打断" not in text
            assert "再审中的后来消息" not in text
            assert "维护者的私事" not in text + request.system_context
            assert "尚未压缩的私事" in text
            assert ("请重新判断本批应回应哪句。" in text) is (request is review)
            assert _REVIEW_REASON not in text
        assert _REVIEW_REASON not in first.prompt

        [reference] = timeline.query(TimelineQuery(event_type=EVENT_REPLY_REFERENCE))
        assert reference.visibility is VisibilityScope.GROUP
        assert reference.metadata["recipient_id"] == "home-group"
        assert reference.metadata["in_reply_to_inbox_ids"] == source_ids
        assert reference.content == ("建议回复" if speak else "建议不回复")
        assert _REVIEW_REASON not in reference.content

        recorded = [
            row.content
            for row in timeline.query(TimelineQuery(event_type=EVENT_MESSAGE))
            if row.actor_type is ActorType.ME
        ]
        if speak:
            [reply] = sent
            assert reply.content == _FINAL_REPLY
            assert reply.route == MessageRoute("bot", "group", "home-group", "102")
            assert recorded == [_FINAL_REPLY]
        else:
            assert sent == recorded == []
    finally:
        organs.old_result.set()
        organs.current_result.set()
        organs.review_result.set()
        await heart.shut_down()
        timeline.close()


def test_review_window_default_is_sixty_seconds() -> None:
    assert HeartbeatConfig().reply_review_window_seconds == 60
    assert HeartbeatConfig(reply_review_window_seconds=300).reply_review_window_seconds == 300


@pytest.mark.asyncio
@pytest.mark.parametrize(("scroll_again", "accepted"), [(False, True), (True, False)])
async def test_cl14_cl16_lifecycle(
    database: Path, tmp_path: Path, scroll_again: bool, accepted: bool
) -> None:
    from tests.heartbeat.test_main_loop import make_identity

    clock = ManualClock(datetime(2026, 11, 23, 10, tzinfo=UTC))
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    store = InboxStore(database, clock)
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    key = ConversationKey("qq", "bot", "group", "home")
    scope = key.language_scope_key()
    loops = ThoughtStore(database, clock)
    intent = loops.add_thought(
        ThoughtDraft(
            "问问键盘修好了吗",
            "follow_up",
            "reflection",
            target_scope=scope,
        )
    )
    other = loops.add_thought(
        ThoughtDraft(
            "别群专属意图",
            "share",
            "reflection",
            target_scope=replace(key, recipient_id="other").language_scope_key(),
        )
    )
    assert intent and other
    plans: list[OrganRequest] = []
    replies: list[OrganRequest] = []
    pages: list[tuple[int, str]] = []

    class ReviewPages:
        async def call(self, request: OrganRequest) -> OrganResponse:
            screen = heart.pseudo_cli_snapshot()
            assert screen is not None
            pages.append((heart._navigation.pages.page_index, screen.body_text))
            if request.organ_id == "planner":
                plans.append(request)
                direction = {1: "older"}
                if scroll_again:
                    direction.update({3: "older", 4: "newer", 5: "latest"})
                if len(plans) in direction:
                    action = ToolCall(
                        "scroll_page", f"page{len(plans)}", {"direction": direction[len(plans)]}
                    )
                else:
                    targets = request.context["in_reply_to_inbox_ids"]
                    assert len(targets) == 2
                    action = ToolCall(
                        "reply",
                        f"reply{len(plans)}",
                        {
                            "target_record_id": targets[int(bool(replies))],
                            "thought_id": intent.id,
                            "monologue": "问一下进度。",
                        },
                    )
                return OrganResponse("planner", "", tool_calls=(action,))
            assert request.organ_id == "replyer"
            replies.append(request)
            if len(replies) == 1:
                tag = re.search(r"<(reply_review_[0-9a-f]{32})>", request.prompt)
                assert tag
                return OrganResponse("replyer", f"<{tag[1]}>换个人问</{tag[1]}>")
            return OrganResponse("replyer", "对了///键盘修好了吗？")

    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=ReviewPages(),
        identity=make_identity(),
        config=HeartbeatConfig(
            message_debounce_mode="off",
            viewport_page_size=10,
            viewport_max_page_hops=4,
            typing_delay_enabled=False,
            split_reply_enabled=True,
            short_reply_skip_split_max_chars=0,
        ),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    heart._thought_runtime.store = loops
    sent: list[OutgoingMessage] = []
    heart.attach_channel("qq", sent.append, confirms_delivery=True)
    heart.wake_up()
    base = Perception("qq", "bot", "旧页", VisibilityScope.GROUP, TrustLevel.VERIFIED_CONTACT)
    try:
        for i in range(28):
            store.add_delivered(
                replace(
                    base,
                    content=f"历史样本{i:02}",
                    route=MessageRoute("bot", "group", "home", str(i)),
                ),
                sender_name="bot",
            )
        for name in ("alpha", "beta"):
            row = store.add(
                replace(
                    base,
                    sender_id=name,
                    content=f"{name}的提问",
                    route=MessageRoute("bot", "group", "home", name),
                )
            )
            assert row
            heart._submit_inbox([row])
        await heart.beat()
        await heart.wait_for_thought()
        assert len(plans) == (6 if scroll_again else 3) and len(replies) == 2
        assert "历史样本13" in dialogue_text(plans[2])
        assert "本轮来信记录序号：29、30。" in dialogue_text(plans[2])
        for request in (*plans, *replies):
            assert "问问键盘修好了吗" in dialogue_text(request)
            assert "问问键盘修好了吗" in dialogue_text(request)
        for request, name in zip(replies, ("alpha", "beta"), strict=True):
            assert f"qq:{name}" in request.system_suffix
            assert f"{name}的提问" in request.prompt.split("[本轮锁定回复的目标消息]")[-1]
        assert [index for index, _ in pages] == [0, 1, 1, 1] + (
            [2, 1, 0, 0] if scroll_again else [1]
        )
        for index, text in pages:
            assert f"历史样本{(23, 13, 3)[index]:02}" in text
        assert "历史样本13" in replies[0].prompt
        assert ("历史样本13" in replies[1].prompt) != scroll_again
        await heart.beat()
        [first] = sent
        assert first.route and first.route.message_id == "beta" and first.confirm_delivery
        first.confirm_delivery()
        await heart.beat()
        await heart.flush_channel_records()
        _, second = sent
        assert loops.list_active(scope=scope) == (intent,)
        if accepted:
            assert second.confirm_delivery
            second.confirm_delivery()
            second.confirm_delivery()
        else:
            assert second.report_delivery_failure
            second.report_delivery_failure("未送达")
        await heart.flush_channel_records()
        assert bool(loops.list_active(scope=scope)) != accepted
        assert other in loops.list_active(all_scopes=True)
    finally:
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("reaction", [True, False])
@pytest.mark.parametrize("choose_notice", [True, False])
async def test_cl03_lifecycle(tmp_path: Path, reaction: bool, choose_notice: bool) -> None:
    from tests.heartbeat.test_inbox_attention import Organs
    from tests.heartbeat.test_main_loop import make_identity

    clock = ManualClock(datetime(2026, 11, 23, 10, tzinfo=UTC))
    database = tmp_path / "aureus.db"
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    store = InboxStore(database, clock)
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    organs = Organs()
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=make_identity(),
        config=HeartbeatConfig(message_debounce_mode="off", split_reply_enabled=False),
        judge=JudgeConfig(),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    sent: list[OutgoingMessage] = []
    heart.attach_channel("qq", sent.append, can_quote=lambda _: True)
    heart.wake_up()
    base = Perception(
        "qq",
        "alpha",
        "正文问题",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "group", "home", "text"),
    )
    try:
        if reaction:
            store.add_delivered(
                replace(
                    base,
                    sender_id="bot",
                    content="之前的发言",
                    route=MessageRoute("bot", "group", "home", "previous"),
                ),
                sender_name="bot",
            )
        kind = "reaction" if reaction else "poke"
        notice = replace(
            base,
            sender_id="beta",
            content="群友的通知",
            route=MessageRoute("bot", "group", "home", f"{kind}:notice"),
            components=(MessageComponent(kind, 0, target_account_id="bot"),),
            quoted_message_id="previous" if reaction else None,
        )
        heart.submit(notice)
        await heart._take_in_perceptions()
        [first] = heart._unanswered
        identifier = first.record.id
        for n in range(int(reaction) + 1, identifier):
            store.add_delivered(
                replace(
                    base,
                    sender_id="bot",
                    content="历史行",
                    route=MessageRoute("bot", "group", "home", f"old-{n}"),
                ),
                sender_name="bot",
            )
        text = store.add(base)
        assert text is not None and text.id == identifier
        heart._submit_inbox([text])
        await heart._take_in_perceptions()
        batch = heart._peek_reply_batch()
        assert [item.handle for item in batch] == [-identifier, identifier]
        # Create a later notice whose source ID is smaller than the earlier text.
        earlier = replace(
            batch[-1], record=batch[-1].record.model_copy(update={"id": identifier + 8})
        )
        later = type(first)(first.perception, first.record, first.is_user)
        heart._unanswered.remove(batch)
        heart._enqueue_reply(later, later.priority)
        heart._enqueue_reply(earlier, earlier.priority)
        assert heart._peek_reply_batch() == [earlier, later]
        heart._unanswered.remove([earlier, later])
        for item in reversed(batch):
            heart._enqueue_reply(item, item.priority)
        assert heart._peek_reply_batch() == batch
        handle = -identifier if choose_notice else identifier
        organs.plan = json.dumps(
            {
                "reply": True,
                "intent": "回应",
                "target_record_id": handle,
                "quote_source": "always",
                "judgment": {
                    "others": [
                        {
                            "subject": "sender",
                            "emotion": "joy",
                            "source_record_id": handle,
                            "intensity": 0.4,
                            "confidence": 0.8,
                        }
                    ],
                    "toward_me": [],
                },
            }
        )
        await heart._maybe_start_thought()
        await heart.wait_for_thought()
        await heart.beat()
        planner, replyer = organs.requests
        prompt = dialogue_text(planner)
        assert f"本轮来信记录序号：-{identifier}、{identifier}。" in prompt
        assert f"候选记录 -{identifier}" in prompt and "群友的通知" in prompt
        assert "正文问题" in prompt
        source = "in_reply_to" if choose_notice else "in_reply_to_inbox_ids"
        assert replyer.context == {"task": "reply", source: [identifier]}
        assert ("qq:beta" if choose_notice else "qq:alpha") in replyer.system_suffix
        [reply] = sent
        assert reply.route == (notice.route if choose_notice else base.route)
        assert reply.quote_source is not choose_notice
        assert reply.timeline_id is not None
        delivered = timeline.get(reply.timeline_id)
        assert delivered is not None and delivered.metadata[source] == [identifier]
        [judged] = timeline.query(TimelineQuery(event_type=EVENT_JUDGMENT))
        assert judged.metadata[source] == [identifier]
        [item] = judged.metadata["judgment"]["others"]
        assert item["source_record_id"] == identifier
        assert item["source_kind"] == ("timeline" if choose_notice else "inbox")
    finally:
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("low_energy", [False, True])
async def test_cl15_lifecycle(
    tmp_path: Path, low_energy: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aureus.heartbeat.reply_strategy import choose_strategy
    from tests.heartbeat.test_inbox_attention import Organs
    from tests.heartbeat.test_main_loop import make_identity

    clock = ManualClock(datetime(2026, 11, 23, 10, tzinfo=UTC))
    database = tmp_path / "aureus.db"
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    store = InboxStore(database, clock)
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    organs = Organs()
    config = HeartbeatConfig(message_debounce_mode="off", split_reply_enabled=False)
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=make_identity(),
        config=config,
        judge=JudgeConfig(enabled=low_energy),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    if low_energy:
        monkeypatch.setattr(
            heart, "_current_strategy", lambda: choose_strategy(EnergyTier.LOW, config)
        )
    sent: list[OutgoingMessage] = []
    heart.attach_channel("qq", sent.append)
    heart.wake_up()
    try:
        rows = []
        for actor in ("former", "alpha", "beta"):
            row = store.add(
                Perception(
                    "qq",
                    actor,
                    f"{actor}-question",
                    VisibilityScope.GROUP,
                    TrustLevel.VERIFIED_CONTACT,
                    route=MessageRoute("bot", "group", "home", actor),
                )
            )
            assert row is not None
            rows.append(row)
        old, a, b = rows
        heart._submit_inbox([a, b])
        await heart._take_in_perceptions()
        organs.plan = json.dumps({"reply": True, "intent": "回答", "target_record_id": old.id})
        await heart._maybe_start_thought()
        await heart.wait_for_thought()
        await heart.beat()
        assert not sent
        planner = organs.requests[0]
        prompt = dialogue_text(planner)
        assert "former-question" in prompt and "plan_judgment" not in planner.system_context
        assert f"本轮来信记录序号：{a.id}、{b.id}。" in prompt
        tool = next(item for item in planner.tools if item.name == "reply")
        assert "judgment" not in tool.parameters["properties"]
        assert "enum" not in tool.parameters["properties"]["target_record_id"]
    finally:
        await heart.shut_down()
        timeline.close()
