"""D142：消息防抖按 steady 档等待，整批最多 8 秒，@或提及最多 1 秒。"""

import asyncio
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from sqlite3 import connect
from typing import Literal

import pytest

from aureus.attention import WorkingMemory
from aureus.common import HeartbeatConfig, ManualClock, MemoryConfig
from aureus.heartbeat import (
    Heartbeat,
    MediaReference,
    MessageComponent,
    OutgoingMessage,
    Perception,
    TrustLevel,
)
from aureus.heartbeat.conversation import _Heard
from aureus.heartbeat.heuristic_recall import HeuristicRecallPayload
from aureus.heartbeat.image_recognition import RecognitionTicket
from aureus.heartbeat.image_tool_handles import ImageHandles
from aureus.heartbeat.inbox_attention import InboxResidence
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore
from aureus.heartbeat.main_loop import _debounce_shape
from aureus.heartbeat.media_context import MediaWitness
from aureus.heartbeat.media_wait import MediaWaitBudget
from aureus.heartbeat.perception import MessageRoute
from aureus.heartbeat.platform_history import HistoryQuery, PlatformHistory
from aureus.identity import Identity
from aureus.memory import MemoryHit, MemoryIndex, MemorySource
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.people import (
    LINK_COMMAND,
    AccountLink,
    HistoricalKind,
    HistoricalRecord,
    PeopleDirectory,
)
from aureus.safety import EmergencyStop, PermissionChecker
from aureus.timeline import ActorType, TimelineDatabase, TimelineRecord, VisibilityScope
from tests.heartbeat.test_inbox_attention import Organs
from tests.planner_fixtures import plan_response
from tests.prompt_assertions import dialogue_text

_IDENTITY = {
    "facts": {"name": "测试助手", "birthday": "2026-11-23"},
    "user": {"name": "维护员", "accounts": [{"platform": "qq", "id": "owner"}]},
    "persona": {"immutable": "温和。"},
}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("arrival", "limit", "should_cancel"),
    [
        ("image", 4, False),
        ("emoji", 4, False),
        ("text", 4, True),
        ("mention", 4, True),
        ("owner", 4, True),
        ("special", 4, True),
        ("mention", 1, False),
    ],
)
async def test_only_nonpriority_bare_media_avoids_restart(
    tmp_path: Path,
    arrival: Literal["image", "emoji", "text", "mention", "owner", "special"],
    limit: int,
    should_cancel: bool,
) -> None:
    clock = ManualClock(datetime(2026, 11, 28, 10, tzinfo=UTC))
    database = tmp_path / "synthetic.db"
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    store = InboxStore(database, clock)
    stop = EmergencyStop(tmp_path / "stop.json", clock)
    people = PeopleDirectory(database, clock)
    people.open()
    people.ensure_user("绑定用户", [("qq", "owner")])
    started, cancelled, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
    batches: list[list[int]] = []

    class WaitingPlanner(Organs):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") == "plan":
                batches.append(request.context["in_reply_to_inbox_ids"])
                started.set()
                try:
                    await release.wait()
                except asyncio.CancelledError:
                    cancelled.set()
                    raise
                return plan_response(request, {"reply": True, "intent": "回应"})
            return await super().call(request)

    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=WaitingPlanner(),
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(
            message_debounce_mode="off",
            planner_message_steering=True,
            planner_steering_max_interrupts=limit,
            split_reply_enabled=False,
        ),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
        people=people,
    )
    heart.attach_channel("qq", lambda _message: None)
    heart.set_inbox_route_filter(lambda _key: True)
    heart.wake_up()

    def receive(sender: str, kind: str, number: int) -> InboxMessage:
        content = "讨论一下" if kind == "text" else "[图片]"
        components = [MessageComponent("image", 0, attachment_index=0)]
        mentioned = kind == "mention"
        if kind == "text":
            components.append(MessageComponent("text", 1, text=content))
        elif mentioned:
            components.append(MessageComponent("at", 1, target_account_id="bot"))
        message = store.add(
            Perception(
                "qq",
                sender,
                content,
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "busy", str(number)),
                mentioned=mentioned,
                attachments=(MediaReference("image", f"synthetic-{number}", kind == "emoji"),),
                components=tuple(components),
            )
        )
        assert message
        return message

    try:
        if arrival == "special":
            special_person = people.meet("qq", "special")
            assert heart._platform_inbox is not None
            assert await heart._platform_inbox.set_special(
                special_person.id, True, by="maintainer", reason="测试"
            )
        first = receive("owner", "text", 1)
        heart.on_inbox_message(first)
        await heart.beat()
        await asyncio.wait_for(started.wait(), timeout=1)
        if limit == 1:
            route = ConversationKey("qq", "bot", "group", "busy")
            heart._planner_restarts[route] = 1
        sender = "owner" if arrival == "owner" else "special" if arrival == "special" else "visitor"
        followup = receive(sender, arrival, 2)
        heart.on_inbox_message(followup)
        await heart.beat()
        await asyncio.sleep(0)
        assert cancelled.is_set() is should_cancel
        if not should_cancel:
            assert any(
                item.record.metadata.get("inbox_message_id") == followup.id
                for item in heart._unanswered
            )
        if arrival == "mention" and limit == 4:
            assert heart._planner_restarts[ConversationKey("qq", "bot", "group", "busy")] == 1
        if arrival in ("image", "emoji"):
            for number in range(3, 13):
                heart.on_inbox_message(
                    receive("visitor", "image" if number % 2 else "emoji", number)
                )
            await heart.beat()
            pending = sorted(item.record.id for item in heart._unanswered)
            assert len(pending) == 11 and len(batches) == 1 and not cancelled.is_set()
            release.set()
            await heart.wait_for_thought()
            await heart.beat()
            await heart.wait_for_thought()
            await heart.beat()
            assert len(batches) == 2 and batches[-1] == pending
    finally:
        release.set()
        await heart.shut_down()
        people.close()
        timeline.close()


@pytest.mark.asyncio
async def test_enqueue_prefetch_is_ready_before_debounce(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ManualClock(datetime(2026, 11, 26, 10, tzinfo=UTC))
    database = tmp_path / "synthetic.db"
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    store = InboxStore(database, clock)
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    organs = Organs()
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(split_reply_enabled=False),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    heart.attach_channel("qq", lambda _message: None)
    heart.wake_up()
    started, adopted = asyncio.Event(), asyncio.Event()
    calls: list[tuple[int, ...]] = []

    async def load(
        words: tuple[str, ...],
        records: tuple[TimelineRecord, ...],
        *scope: object,
        **options: object,
    ) -> HeuristicRecallPayload:
        assert words == ("木卫二",)
        calls.append(tuple(record.id for record in records))
        started.set()
        return HeuristicRecallPayload()

    prefetch = heart._conversation.heuristic_prefetch
    take_ready = prefetch.take_ready

    def observe_take_ready(*args):
        result = take_ready(*args)
        if result is not None:
            adopted.set()
        return result

    monkeypatch.setattr(heart._conversation.recall, "_can_recall", lambda: True)
    monkeypatch.setattr(heart._conversation.recall, "_load_heuristic", load)
    monkeypatch.setattr(prefetch, "take_ready", observe_take_ready)
    try:
        message = store.add(
            Perception(
                "qq",
                "owner",
                "还记得木卫二吗？",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_USER,
                route=MessageRoute("bot", "group", "busy", "first"),
            )
        )
        assert message is not None
        heart.on_inbox_message(message)
        await heart.beat()
        await asyncio.wait_for(started.wait(), timeout=2)
        assert not heart.is_thinking
        assert not organs.requests
        await asyncio.sleep(0)

        clock.advance(timedelta(seconds=8))
        await heart.beat()
        await asyncio.wait_for(adopted.wait(), timeout=2)
        assert heart.is_thinking
        await asyncio.wait_for(heart.wait_for_thought(), timeout=2)
        [planner] = [
            request for request in organs.requests if request.context.get("task") == "plan"
        ]
        assert len(calls) == 1 and list(calls[0]) == planner.context["in_reply_to_inbox_ids"]
    finally:
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("bind_before_consumption", [False, True])
async def test_ready_prefetch_only_uses_profiles_of_current_contacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bind_before_consumption: bool
) -> None:
    clock = ManualClock(datetime(2026, 11, 26, 10, tzinfo=UTC))
    database = tmp_path / "synthetic.db"
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    people = PeopleDirectory(database, clock)
    people.open()
    store = InboxStore(database, clock)
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    organs = Organs()
    organs.plan = '{"reply":false}'
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(split_reply_enabled=False),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        memory_config=MemoryConfig(),
        inbox_store=store,
        people=people,
    )
    heart.attach_channel("qq", lambda _message: None)
    heart.wake_up()
    rebinding_profile = "转归账号原联系人画像"
    stable_profile = "同批另一位联系人画像"
    stable_memory = "木卫二独立记忆材料"
    stable_fact = "木卫二独立事实材料"
    ready = asyncio.Event()
    load = heart._conversation.recall._load_heuristic
    loaded_batches: list[tuple[str, ...]] = []

    async def observe_load(words, records, *scope, **options):
        result = await load(words, records, *scope, **options)
        if len(records) == 2:
            loaded_batches.append(tuple(profile.text for profile in result.profiles))
            ready.set()
        return result

    async def search_memory(*args: object, **kwargs: object) -> list[MemoryHit]:
        source = MemorySource("fixture", "memory", "extracted_facts", ("stable",))
        return [
            MemoryHit(1000, None, "合成来源", stable_memory),
            MemoryHit(None, None, "合成来源", stable_fact, source=source),
        ]

    monkeypatch.setattr(heart._conversation.recall, "_load_heuristic", observe_load)
    monkeypatch.setattr(heart._conversation.recall, "_can_recall", lambda: True)
    monkeypatch.setattr(heart._conversation.recall, "_search_memory", search_memory)
    try:
        web = ("web", "local")
        user = people.ensure_user("维护员", [web])
        heart.set_inbox_route_filter(lambda _key: True)
        messages = []
        for account, summary in (("2000", rebinding_profile), ("2001", stable_profile)):
            people.publish_history(
                [
                    HistoricalRecord(
                        instance="fixture",
                        kind=HistoricalKind.PROFILE,
                        source_key=account,
                        subject_key=account,
                        account=("qq", account),
                    ),
                    HistoricalRecord(
                        instance="fixture",
                        kind=HistoricalKind.PROFILE_SNAPSHOT,
                        source_key=f"profile-{account}",
                        subject_key=account,
                        summary=summary,
                        occurred_at=clock.now().timestamp(),
                    ),
                ]
            )
            message = store.add(
                Perception(
                    "qq",
                    account,
                    "还记得木卫二吗？",
                    VisibilityScope.GROUP,
                    TrustLevel.VERIFIED_CONTACT,
                    route=MessageRoute("bot", "group", "busy", f"message-{account}"),
                )
            )
            assert message is not None
            heart.on_inbox_message(message)
            messages.append(message)

        heart._submit_inbox(messages)
        await heart.beat()
        await asyncio.wait_for(ready.wait(), timeout=3)
        assert loaded_batches == [(rebinding_profile, stable_profile)]
        assert not organs.requests
        if bind_before_consumption:
            binding = AccountLink(people, clock, web, "qq", "bot")
            code = binding.issue("synthetic-session", "2000")
            assert binding.receive("2000", f"{LINK_COMMAND} {code}", is_direct=True)
            consume = heart._conversation.recall._heuristic_for_plan

            async def confirm_then_consume(job, originals):
                assert await binding.confirm("synthetic-session") == "2000"
                assert people.find("qq", "2000") == user
                return await consume(job, originals)

            monkeypatch.setattr(
                heart._conversation.recall, "_heuristic_for_plan", confirm_then_consume
            )

        clock.advance(timedelta(seconds=8))
        await heart.beat()
        await asyncio.wait_for(heart.wait_for_thought(), timeout=3)
        [planner] = [
            request for request in organs.requests if request.context.get("task") == "plan"
        ]
        text = dialogue_text(planner)
        assert stable_profile in text and stable_memory in text and stable_fact in text
        assert (rebinding_profile in text) is not bind_before_consumption
        assert loaded_batches == [(rebinding_profile, stable_profile)]
    finally:
        await heart.shut_down()
        people.close()
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change", ["none", "unlink", "disable", "relationship", "budget", "large_context"]
)
async def test_linked_profile_prefetch_reaches_planner_without_stale_material(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    clock = ManualClock(datetime(2026, 11, 26, 10, tzinfo=UTC))
    database = tmp_path / "synthetic.db"
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    people = PeopleDirectory(database, clock)
    people.open()
    store = InboxStore(database, clock)
    stop = EmergencyStop(tmp_path / "halt.json", clock)

    class ReplyOrgans(Organs):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context["task"] != "plan":
                return await super().call(request)
            self.requests.append(request)
            return plan_response(
                request,
                {
                    "reply": True,
                    "target_record_id": request.context["in_reply_to_inbox_ids"][0],
                    "monologue": "我想回应实际消息",
                },
            )

    organs = ReplyOrgans()
    sent = []
    config = HeartbeatConfig(split_reply_enabled=False)
    memory = MemoryConfig(heuristic_profile_max_results=5)
    if change == "budget":
        memory = memory.model_copy(update={"max_recall_chars": 100})
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(_IDENTITY),
        config=config,
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        memory_config=memory,
        inbox_store=store,
        people=people,
        working_memory=WorkingMemory(timeline, config),
    )
    heart.attach_channel("qq", sent.append)
    heart.set_inbox_route_filter(lambda _key: True)
    heart.wake_up()
    focus_text = "用于合成预算回放的近期经历，仍保留原件。" * 18
    focus_records = []
    if change in {"budget", "large_context"}:
        for number in range(3):
            focus_records.append(
                timeline.append("message", f"{number} {focus_text}", ActorType.USER)
            )
        await heart._focus_memory.record_rule_items(
            focus_records, reason="test", scope_label="room", now=clock.now()
        )
    # The linked brief, including its heading, must exceed the 100-character minimum.
    own = "当前平台最新画像保留完整正文" * 3
    linked = "关联平台当前画像保留完整正文" * 2
    stable = "同批第二人只有关系状态"
    previous = "当前平台较旧的版本"
    unrelated = "同名但未关联的其他平台画像"
    third = "同批第三人超过名额"
    owner = "维护员不能占用画像名额"
    accounts = (
        ("qq", "2000", own),
        ("qq", "2001", previous),
        ("wechat", "3000", linked),
        ("matrix", "4000", unrelated),
        ("qq", "2003", third),
        ("qq", "owner", owner),
    )
    people.ensure_user("维护员", [("qq", "owner")])
    for platform, account, summary in accounts:
        people.meet(platform, account, "合成同名")
        people.publish_history(
            [
                HistoricalRecord(
                    instance="fixture",
                    kind=HistoricalKind.PROFILE,
                    source_key=account,
                    subject_key=account,
                    account=(platform, account),
                    name="合成同名",
                ),
                HistoricalRecord(
                    instance="fixture",
                    kind=HistoricalKind.PROFILE_SNAPSHOT,
                    source_key=f"profile-{account}",
                    subject_key=account,
                    summary=summary,
                    profile_version=1 if account == "2001" else 2,
                    occurred_at=clock.now().timestamp(),
                ),
            ]
        )
    people.publish_history(
        [
            HistoricalRecord(
                instance="fixture",
                kind=HistoricalKind.PROFILE,
                source_key="2002",
                subject_key="2002",
                account=("qq", "2002"),
                relationship_state=stable,
            )
        ]
    )
    person = people.find("qq", "2000")
    assert person is not None
    assert people.link_person_account(person.id, "qq", "2001")
    assert people.link_person_account(person.id, "wechat", "3000")
    ready = asyncio.Event()
    loaded_batches: list[tuple[str, ...]] = []
    load = heart._conversation.recall._load_heuristic

    async def observe_load(words, records, *scope, **options):
        result = await load(words, records, *scope, **options)
        if len(records) == 4:
            loaded_batches.append(tuple(profile.text for profile in result.profiles))
            ready.set()
        return result

    monkeypatch.setattr(heart._conversation.recall, "_load_heuristic", observe_load)
    try:
        messages = []
        for account in ("2000", "2001", "2002", "2003"):
            message = store.add(
                Perception(
                    "qq",
                    account,
                    "讨论合成话题",
                    VisibilityScope.GROUP,
                    TrustLevel.VERIFIED_CONTACT,
                    route=MessageRoute("bot", "group", "busy", f"message-{account}"),
                )
            )
            assert message is not None
            heart.on_inbox_message(message)
            messages.append(message)

        heart._submit_inbox(messages)
        await heart.beat()
        await asyncio.wait_for(ready.wait(), timeout=3)
        assert loaded_batches == [(f"{own}；{linked}", stable)]
        assert not organs.requests

        consume = heart._conversation.recall._heuristic_for_plan

        async def change_then_consume(job, originals):
            if change == "unlink":
                assert people.unlink_person_account(person.id, "wechat", "3000")
            elif change in {"disable", "relationship"}:
                source_key = "profile-3000" if change == "disable" else "2002"
                with closing(connect(database, autocommit=True)) as connection:
                    connection.execute(
                        "UPDATE people_history SET bundle_disabled=1 WHERE source_key=?",
                        (source_key,),
                    )
            return await consume(job, originals)

        monkeypatch.setattr(heart._conversation.recall, "_heuristic_for_plan", change_then_consume)
        clock.advance(timedelta(seconds=8))
        await heart.beat()
        await asyncio.wait_for(heart.wait_for_thought(), timeout=3)
        await heart.beat()
        [planner] = [request for request in organs.requests if request.context["task"] == "plan"]
        text = dialogue_text(planner)
        assert (own in text) is (change != "budget")
        assert (linked in text) is (change in {"none", "relationship", "large_context"})
        assert (stable in text) is (change not in {"budget", "relationship"})
        if change in {"none", "large_context"}:
            assert text.index(own) < text.index(linked)
        assert all(marker not in text for marker in (previous, unrelated, third, owner))
        assert loaded_batches == [(f"{own}；{linked}", stable)]
        [reply] = [request for request in organs.requests if request.context["task"] == "reply"]
        reply_text = dialogue_text(reply)
        assert "我想回应实际消息" in reply_text
        assert "人物画像（简略）" not in reply_text
        assert unrelated not in reply_text and owner not in reply_text
        assert (linked in reply_text) is (change not in {"unlink", "disable"})
        assert own in reply_text and previous not in reply_text
        if change in {"budget", "large_context"}:
            focus = text.split("[精选消息]", 1)[1].split("\n\n", 1)[0]
            assert len(focus) >= 900
            for source in focus_records:
                assert source.content in focus and f":{source.id}]" in focus
            assert all(timeline.get(record.id) == record for record in focus_records)
            assert ("人物画像（简略）" in text) is (change == "large_context")
        assert sent
        for account in ("2000", "2001", "3000", "4000"):
            original = people.historical_record(
                "fixture", HistoricalKind.PROFILE_SNAPSHOT, f"profile-{account}"
            )
            assert original is not None and original.record.summary
        relationship = people.historical_record("fixture", HistoricalKind.PROFILE, "2002")
        assert relationship is not None and relationship.record.relationship_state == stable
    finally:
        await heart.shut_down()
        people.close()
        timeline.close()


async def _confirm_warmup_and_wait(heart: Heartbeat, sent: list[OutgoingMessage]) -> None:
    """暖场正文送达后由独立的 wait 建立驻留，再测试大群的后续收件。"""
    [message] = sent
    assert message.confirm_delivery
    message.confirm_delivery()
    await heart.beat()
    await heart.wait_for_thought()
    await heart.beat()
    assert heart._platform_inbox and heart._platform_inbox.active_conversation == ConversationKey(
        "qq", "bot", "group", "busy"
    )
    sent.clear()


@pytest.mark.asyncio
async def test_busy_group_starts_planning_at_the_eight_second_batch_limit(tmp_path: Path) -> None:
    clock = ManualClock(datetime(2026, 11, 26, 10, tzinfo=UTC))
    database = tmp_path / "aureus.db"
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    store = InboxStore(database, clock)
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    organs = Organs()
    organs.plan = '{"reply":true,"intent":"回应","stay_in_conversation":true}'
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(split_reply_enabled=False),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    sent: list[OutgoingMessage] = []
    heart.attach_channel("qq", sent.append, confirms_delivery=True)
    heart.wake_up()

    async def receive(text: str, *, sender: str = "visitor") -> None:
        result = store.add(
            Perception(
                "qq",
                sender,
                text,
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_USER if sender == "owner" else TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "busy", text),
            )
        )
        assert result is not None
        heart.on_inbox_message(result)
        await heart.beat()

    try:
        await receive("暖场", sender="owner")
        clock.advance(timedelta(seconds=4))
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        await _confirm_warmup_and_wait(heart, sent)

        # 每 2 秒续发一条：活跃开批 7 秒会被不断续长，但整批最多 8 秒。
        await receive("第 1 条")
        clock.advance(timedelta(seconds=2))
        await receive("第 2 条")
        clock.advance(timedelta(seconds=2))
        await receive("第 3 条")
        clock.advance(timedelta(seconds=2))
        await receive("第 4 条")
        clock.advance(timedelta(seconds=1.9))
        await heart.beat()
        assert not heart.is_thinking
        clock.advance(timedelta(seconds=0.1))
        await heart.beat()
        assert heart.is_thinking

        await heart.wait_for_thought()
        await heart.beat()
        assert sent and sent[-1].route is not None
        assert sent[-1].route.recipient_id == "busy"
    finally:
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
async def test_busy_group_replies_to_the_latest_batch_without_chasing_the_backlog(
    tmp_path: Path,
) -> None:
    """D145：大群连发时一轮只回复最新一批，不逐条追最老，也不留下积压。"""
    clock = ManualClock(datetime(2026, 11, 26, 10, tzinfo=UTC))
    database = tmp_path / "aureus.db"
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    store = InboxStore(database, clock)
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    organs = Organs()
    organs.plan = '{"reply":true,"intent":"回应","stay_in_conversation":true}'
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(split_reply_enabled=False),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    sent: list[OutgoingMessage] = []
    heart.attach_channel("qq", sent.append, confirms_delivery=True)
    heart.wake_up()

    async def receive(
        text: str, *, sender: str = "visitor", message_id: str | None = None, beat: bool = True
    ) -> None:
        result = store.add(
            Perception(
                "qq",
                sender,
                text,
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_USER if sender == "owner" else TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "busy", message_id or text),
            )
        )
        assert result is not None
        heart.on_inbox_message(result)
        if beat:
            await heart.beat()

    try:
        await receive("暖场", sender="owner")
        clock.advance(timedelta(seconds=4))
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        await _confirm_warmup_and_wait(heart, sent)

        key = ConversationKey("qq", "bot", "group", "busy")
        for number in range(100):
            await receive(f"第{number}条", message_id=f"busy-{number}", beat=False)
        clock.advance(timedelta(seconds=10))
        await heart.beat()
        # 只读最新 15 条；更早的未读在读取时一并标已读，不逐条追最老。
        assert store.list_unread(key) == []

        await heart.wait_for_thought()
        await heart.beat()
        plans = [request for request in organs.requests if request.context.get("task") == "plan"]
        sources = plans[-1].context["in_reply_to_inbox_ids"]
        originals = store.get_messages_by_ids(sources)
        assert [originals[i].perception.content for i in sources] == [
            f"第{number}条" for number in range(85, 100)
        ]
        assert all(f"第{number}条" in plans[-1].prompt for number in range(75, 100))
        assert all(f"第{number}条" not in plans[-1].prompt for number in range(75))
        assert sent and sent[-1].route is not None
        assert sent[-1].route.recipient_id == "busy"
        assert len(sent) == 1
        assert store.list_unread(key) == []
    finally:
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
async def test_a_mention_starts_within_one_second(tmp_path: Path) -> None:
    clock = ManualClock(datetime(2026, 11, 26, 10, tzinfo=UTC))
    database = tmp_path / "aureus.db"
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    store = InboxStore(database, clock)
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    organs = Organs()
    organs.plan = '{"reply":true,"intent":"回应","stay_in_conversation":true}'
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(split_reply_enabled=False),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    sent = []
    heart.attach_channel("qq", sent.append)
    heart.wake_up()
    try:
        message = store.add(
            Perception(
                "qq",
                "visitor",
                "测试助手在吗",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "busy", "mention"),
                mentioned=True,
            )
        )
        assert message is not None
        heart.on_inbox_message(message)
        await heart.beat()
        assert not heart.is_thinking

        clock.advance(timedelta(seconds=0.9))
        await heart.beat()
        assert not heart.is_thinking
        clock.advance(timedelta(seconds=0.1))
        await heart.beat()
        assert heart.is_thinking

        await heart.wait_for_thought()
        await heart.beat()
        assert sent and sent[-1].route is not None
        assert sent[-1].route.recipient_id == "busy"
    finally:
        await heart.shut_down()
        timeline.close()


def test_interrupt_keeps_the_restart_budget(tmp_path: Path) -> None:
    """D140：中断当前会话不能把重开计数清零，否则优先来信会反复重置上限。"""
    database = tmp_path / "aureus.db"
    clock = ManualClock(datetime(2026, 11, 26, 10, tzinfo=UTC))
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    store = InboxStore(database, clock)
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=Organs(),
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(split_reply_enabled=False),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    try:
        inbox = heart._platform_inbox
        assert inbox is not None
        key = ConversationKey("qq", "bot", "group", "busy")
        inbox.residence = InboxResidence(key, 35)
        heart._planner_restarts[key] = 3
        heart._interrupt_inbox(inbox, "测试抢占")
        assert inbox.residence is None
        assert heart._planner_restarts[key] == 3
    finally:
        timeline.close()


def test_group_and_private_share_the_same_debounce_mode(tmp_path: Path) -> None:
    """D142：本机 MaiBot 没有私聊独立档，群聊和私聊用同一个等待档位。"""
    clock = ManualClock(datetime(2026, 11, 26, 10, tzinfo=UTC))
    database = tmp_path / "aureus.db"
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    store = InboxStore(database, clock)
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=Organs(),
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(split_reply_enabled=False),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    try:
        for kind, recipient in (("group", "busy"), ("private", "friend")):
            message = store.add(
                Perception(
                    "qq",
                    "visitor",
                    f"{kind} 第一条",
                    VisibilityScope.GROUP if kind == "group" else VisibilityScope.PRIVATE,
                    TrustLevel.VERIFIED_CONTACT,
                    route=MessageRoute("bot", kind, recipient, f"{kind}-one"),
                )
            )
            assert message is not None
            heart.on_inbox_message(message)
        group = heart._debouncers[ConversationKey("qq", "bot", "group", "busy")]
        private = heart._debouncers[ConversationKey("qq", "bot", "private", "friend")]
        # 两边都是新批次的安静开批，steady 等 4 秒。
        expected = clock.now().timestamp() + 4
        assert group.deadline == pytest.approx(expected)
        assert private.deadline == pytest.approx(expected)
    finally:
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", [1, 2])
async def test_steering_interrupt_limit_completes_and_delivers(tmp_path: Path, limit: int) -> None:
    """Each restart skips debounce. A message beyond the limit starts a fresh batch."""
    clock = ManualClock(datetime(2026, 11, 26, 10, tzinfo=UTC))
    database = tmp_path / "aureus.db"
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    store = InboxStore(database, clock)
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    started = asyncio.Event()
    release = asyncio.Event()
    cancelled = asyncio.Event()
    plans: list[OrganRequest] = []
    budgets: list[MediaWaitBudget] = []
    ticket = RecognitionTicket(1)
    ticket.track((1, 0))
    ticket.admit((1, 0))
    elapsed = 0.0

    async def blocked(changed: asyncio.Event, remaining: float) -> bool:
        nonlocal elapsed
        assert remaining == 2
        elapsed = 0.4
        await changed.wait()
        return True

    class InterruptibleOrgans(Organs):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") == "plan":
                plans.append(request)
                assert heart._thought is not None
                budget = heart._thought.replying_to[0].media_wait
                assert budget is not None
                budgets.append(budget)
                started.set()
                try:
                    if len(plans) == 1 and limit == 2:
                        # Interrupt during an admitted wait, or before claiming it for limit=1.
                        budget.clock = lambda: elapsed
                        budget.wait_for_change = blocked
                        await budget.wait(ticket, ((1, 0),), visual=False)
                    await release.wait()
                except asyncio.CancelledError:
                    cancelled.set()
                    raise
                return plan_response(
                    request, {"reply": True, "intent": "回应", "stay_in_conversation": True}
                )
            return await super().call(request)

    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=InterruptibleOrgans(),
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(
            split_reply_enabled=False,
            planner_steering_max_interrupts=limit,
        ),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    sent = []
    heart.attach_channel("qq", sent.append)
    heart.update_available_organs(frozenset({"vlm", "planner", "replyer"}))
    heart.wake_up()

    async def receive(text: str, *, sender: str = "owner") -> None:
        result = store.add(
            Perception(
                "qq",
                sender,
                text,
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_USER,
                route=MessageRoute("bot", "group", "busy", text),
            )
        )
        assert result is not None
        heart.on_inbox_message(result)
        await heart.beat()

    async def finish_interrupt() -> None:
        await asyncio.wait_for(cancelled.wait(), timeout=1)
        cancelled.clear()
        await heart.wait_for_thought()
        await heart.beat()
        # The replacement must start without advancing the manual clock.
        assert heart.is_thinking
        await asyncio.wait_for(started.wait(), timeout=1)
        started.clear()
        assert heart._thought is not None
        trace = heart._thought.round_trace
        assert trace is not None and trace.timing is not None
        assert trace.timing.metadata()["debounce_ms"] == 0

    try:
        await receive("第一条")
        assert not heart.is_thinking
        clock.advance(timedelta(seconds=4))
        await heart.beat()
        await asyncio.wait_for(started.wait(), timeout=1)
        started.clear()

        first = budgets[-1]
        assert first.claimed == (limit == 2)
        assert elapsed == (0.4 if limit == 2 else 0)
        for number in range(1, limit + 1):
            await receive(f"打断{number}")
            await finish_interrupt()
            assert budgets[-1] is first
            assert (await first.wait(ticket, ((1, 0),), visual=False)).reason == "restart"
            assert len(plans) == number + 1
            assert len(plans[-1].context["in_reply_to_inbox_ids"]) == number + 1
            assert f"打断{number}" in plans[-1].prompt

        await receive("下一轮")
        await asyncio.sleep(0)
        assert not cancelled.is_set()
        assert heart.is_thinking
        assert "下一轮" not in plans[-1].prompt

        release.set()
        await heart.wait_for_thought()
        await heart.beat()
        release.clear()
        assert sent and sent[-1].route is not None
        assert sent[-1].route.recipient_id == "busy"

        # The over-limit arrival still opens an ordinary active window.
        clock.advance(timedelta(seconds=6))
        await heart.beat()
        assert not heart.is_thinking
        clock.advance(timedelta(seconds=1))
        await heart.beat()
        await asyncio.wait_for(started.wait(), timeout=1)
        started.clear()
        assert len(plans[-1].context["in_reply_to_inbox_ids"]) == 1
        assert "下一轮" in plans[-1].prompt
        fresh = budgets[-1]
        assert fresh is not first and not fresh.claimed and not fresh.restarted
        await receive("再次打断")
        await finish_interrupt()
        assert len(plans[-1].context["in_reply_to_inbox_ids"]) == 2
        assert "再次打断" in plans[-1].prompt
        assert budgets[-1] is fresh and fresh.restarted
    finally:
        release.set()
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("steering", "max_interrupts", "expected_stream"),
    [(True, 0, True), (False, 4, False)],
    ids=["zero-limit", "steering-off"],
)
async def test_planner_is_not_interrupted_when_zero_limit_or_steering_off(
    tmp_path: Path, steering: bool, max_interrupts: int, expected_stream: bool
) -> None:
    """D142：上限 0 表示从不打断；关闭快速反应时规划器非流式、也不打断。"""
    clock = ManualClock(datetime(2026, 11, 26, 10, tzinfo=UTC))
    database = tmp_path / "aureus.db"
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    store = InboxStore(database, clock)
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    started = asyncio.Event()
    release = asyncio.Event()
    cancelled = asyncio.Event()
    plans: list[OrganRequest] = []

    class InterruptibleOrgans(Organs):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") == "plan":
                assert request.stream is expected_stream
                plans.append(request)
                started.set()
                try:
                    await release.wait()
                except asyncio.CancelledError:
                    cancelled.set()
                    raise
                return plan_response(
                    request, {"reply": True, "intent": "回应", "stay_in_conversation": True}
                )
            return await super().call(request)

    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=InterruptibleOrgans(),
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(
            split_reply_enabled=False,
            planner_message_steering=steering,
            planner_steering_max_interrupts=max_interrupts,
        ),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    sent = []
    heart.attach_channel("qq", sent.append)
    heart.wake_up()
    try:
        for number, text in ((1, "第一条"), (2, "后来消息")):
            message = store.add(
                Perception(
                    "qq",
                    "owner",
                    text,
                    VisibilityScope.GROUP,
                    TrustLevel.VERIFIED_USER,
                    route=MessageRoute("bot", "group", "busy", str(number)),
                )
            )
            assert message is not None
            heart.on_inbox_message(message)
            await heart.beat()
            if number == 1:
                clock.advance(timedelta(seconds=4))
                await heart.beat()
                await asyncio.wait_for(started.wait(), timeout=1)
                started.clear()
        await asyncio.sleep(0.05)
        assert not cancelled.is_set()
        assert heart.is_thinking
        assert len(plans) == 1

        release.set()
        await heart.wait_for_thought()
        await heart.beat()
        assert sent and sent[-1].route is not None
        assert sent[-1].route.recipient_id == "busy"
    finally:
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["cancel", "late_history", "late_memory"])
async def test_off_mode_still_interrupts_with_quick_reaction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """D142：关闭防抖时不等待，但快速反应仍可打断规划并带上新消息重来。"""
    clock = ManualClock(datetime(2026, 11, 26, 10, tzinfo=UTC))
    database = tmp_path / "aureus.db"
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    store = InboxStore(database, clock)
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    started = asyncio.Event()
    release = asyncio.Event()
    cancelled = asyncio.Event()
    plans: list[OrganRequest] = []
    queries: list[str | None] = []
    read = PlatformHistory.read
    memory_config = MemoryConfig(heuristic_recall_enabled=False)
    memory = (
        MemoryIndex(database, timeline, clock, config=memory_config)
        if mode == "late_memory"
        else None
    )
    if memory is not None:
        memory.open()
        search = memory.search

        def observe_search(words, *args, **kwargs):
            queries.extend(words)
            return search(words, *args, **kwargs)

        monkeypatch.setattr(memory, "search", observe_search)

    def observe_read(
        history: PlatformHistory,
        key: ConversationKey,
        visibility: VisibilityScope,
        query: HistoryQuery,
        *,
        inbox_ids: set[int] | None = None,
        media_witnesses: set[MediaWitness] | None = None,
        image_handles: ImageHandles | None = None,
    ) -> str:
        queries.append(query.keyword)
        return read(
            history,
            key,
            visibility,
            query,
            inbox_ids=inbox_ids,
            media_witnesses=media_witnesses,
            image_handles=image_handles,
        )

    monkeypatch.setattr(PlatformHistory, "read", observe_read)

    def lookup(call_id: str, keyword: str) -> ToolCall:
        if mode == "late_memory":
            return ToolCall("query_memory", call_id, {"keywords": [keyword]})
        return ToolCall("read_platform_history", call_id, {"keyword": keyword})

    class InterruptibleOrgans(Organs):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") == "plan":
                plans.append(request)
                if mode != "cancel" and len(plans) == 1:
                    return OrganResponse("planner", "", tool_calls=(lookup("first", "已完成查询"),))
                started.set()
                try:
                    await release.wait()
                except asyncio.CancelledError:
                    cancelled.set()
                    if mode != "cancel":
                        return OrganResponse(
                            "planner",
                            "",
                            tool_calls=(
                                lookup("stale", "已作废查询"),
                                ToolCall(
                                    "reply",
                                    "stale-reply",
                                    {"monologue": "我想说已作废回复"},
                                ),
                            ),
                        )
                    raise
                return plan_response(
                    request, {"reply": True, "intent": "回应", "stay_in_conversation": True}
                )
            return await super().call(request)

    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=InterruptibleOrgans(),
        memory=memory,
        memory_config=memory_config,
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(
            message_debounce_mode="off",
            planner_steering_max_interrupts=4,
            split_reply_enabled=False,
            planner_subagent_enabled=False,
        ),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    sent = []
    heart.attach_channel("qq", sent.append)
    if mode == "late_history":
        heart.set_inbox_route_filter(lambda key: key.recipient_id == "busy")
    heart.wake_up()

    async def receive(number: int, text: str) -> None:
        message = store.add(
            Perception(
                "qq",
                "owner",
                text,
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_USER,
                route=MessageRoute("bot", "group", "busy", str(number)),
            )
        )
        assert message is not None
        heart.on_inbox_message(message)
        await heart.beat()

    try:
        await receive(1, "第一条")
        await asyncio.wait_for(started.wait(), timeout=1)
        started.clear()
        assert heart._debouncers == {}

        await receive(2, "打断")
        await asyncio.wait_for(cancelled.wait(), timeout=1)
        await heart.wait_for_thought()
        await heart.beat()
        await asyncio.wait_for(started.wait(), timeout=1)
        started.clear()
        assert len(plans) == (2 if mode == "cancel" else 3)
        if mode != "cancel":
            assert queries == ["已完成查询"]
            assert plans[1].tool_history[0].results[0].call_id == "first"
            assert not plans[-1].tool_history
        assert not sent
        assert plans[-1].stream is True
        assert len(plans[-1].context["in_reply_to_inbox_ids"]) == 2
        assert "打断" in plans[-1].prompt

        release.set()
        await heart.wait_for_thought()
        await heart.beat()
        assert len(sent) == 1 and sent[-1].route is not None
        assert sent[-1].route.recipient_id == "busy"
    finally:
        release.set()
        await heart.shut_down()
        if memory is not None:
            memory.close()
        timeline.close()


@pytest.mark.asyncio
async def test_emergency_stop_cancel_keeps_the_restart_budget(tmp_path: Path) -> None:
    """D140：急停取消进行中的规划不重置重开上限。"""
    clock = ManualClock(datetime(2026, 11, 26, 10, tzinfo=UTC))
    database = tmp_path / "aureus.db"
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    store = InboxStore(database, clock)
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    started = asyncio.Event()

    class HangingOrgans(Organs):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") == "plan":
                self.requests.append(request)
                started.set()
                await asyncio.Future()
            return await super().call(request)

    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=HangingOrgans(),
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(split_reply_enabled=False),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    heart.attach_channel("qq", lambda _message: None)
    heart.wake_up()
    key = ConversationKey("qq", "bot", "group", "busy")
    try:
        message = store.add(
            Perception(
                "qq",
                "owner",
                "暖场",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_USER,
                route=MessageRoute("bot", "group", "busy", "one"),
            )
        )
        assert message is not None
        heart.on_inbox_message(message)
        await heart.beat()
        heart._planner_restarts[key] = 2
        # A retained count does not turn a fresh batch into a restart.
        assert heart._debounce_remaining(heart._peek_reply_batch(key)) == 4.0
        clock.advance(timedelta(seconds=4))
        await heart.beat()
        await asyncio.wait_for(started.wait(), timeout=2)

        heart.halt("测试急停")
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        assert heart._planner_restarts[key] == 2
    finally:
        await heart.shut_down()
        timeline.close()


@pytest.mark.parametrize(
    ("perception", "expected"),
    [
        (
            Perception(
                "qq",
                "visitor",
                "你好",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                components=(MessageComponent("text", 0, text="你好"),),
            ),
            (False, False),
        ),
        (
            Perception(
                "qq",
                "visitor",
                "[图片]",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                attachments=(MediaReference("image", "photo"),),
                components=(MessageComponent("image", 0, attachment_index=0),),
            ),
            (True, False),
        ),
        (
            Perception(
                "qq",
                "visitor",
                "[表情]",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                attachments=(MediaReference("image", "emoji", True),),
                components=(MessageComponent("image", 0, attachment_index=0),),
            ),
            (False, True),
        ),
        (
            Perception(
                "qq",
                "visitor",
                "[图片] [表情]",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                attachments=(
                    MediaReference("image", "photo"),
                    MediaReference("image", "emoji", True),
                ),
                components=(
                    MessageComponent("image", 0, attachment_index=0),
                    MessageComponent("image", 1, attachment_index=1),
                ),
            ),
            (True, False),
        ),
        (
            Perception(
                "qq",
                "visitor",
                "看看 [图片]",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                attachments=(MediaReference("image", "photo"),),
                components=(
                    MessageComponent("text", 0, text="看看 "),
                    MessageComponent("image", 1, attachment_index=0),
                ),
            ),
            (False, False),
        ),
    ],
)
def test_message_shape_detects_bare_images_and_pure_emoji(
    perception: Perception, expected: tuple[bool, bool]
) -> None:
    assert _debounce_shape(perception) == expected


def test_off_mode_never_records_a_deadline(tmp_path: Path) -> None:
    clock = ManualClock(datetime(2026, 11, 26, 10, tzinfo=UTC))
    database = tmp_path / "aureus.db"
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=Organs(),
        identity=Identity.model_validate(
            {
                "facts": {"name": "测试助手", "birthday": "2026-11-23"},
                "user": {"name": "维护员"},
                "persona": {"immutable": "温和。"},
            }
        ),
        config=HeartbeatConfig(message_debounce_mode="off"),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
    )
    perception = Perception(
        "qq",
        "visitor",
        "在吗",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "group", "busy", "one"),
    )
    message = InboxMessage(
        id=1,
        conversation=ConversationKey("qq", "bot", "group", "busy"),
        perception=perception,
        sender_name="",
        conversation_name="",
        timestamp=clock.now(),
        status="unread",
    )
    try:
        heart._observe_debounce(message)
        assert heart._debouncers == {}
        record = timeline.append(
            "message",
            "在吗",
            ActorType.PERSON,
            metadata={"inbox_message_id": message.id},
        )
        assert heart._debounce_remaining([_Heard(perception, record, False)]) == 0.0
    finally:
        timeline.close()
