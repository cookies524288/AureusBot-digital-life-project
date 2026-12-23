"""D360 精选工作记忆按来源回查消息原件。"""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest

from aureus.attention.focus_memory import FocusMemory
from aureus.common import HeartbeatConfig, ManualClock
from aureus.common.sqlite import write_transaction
from aureus.heartbeat import Heartbeat, MessageRoute, Perception, TrustLevel
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.memory_clear import clear_working_memory
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from aureus.safety import EmergencyStop, PermissionChecker
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope
from aureus.timeline.focus_memory import FocusItemKey, FocusMemoryStore, focus_item_key
from tests.heartbeat.test_context import make_identity
from tests.heartbeat.test_inbox_attention import Organs
from tests.heartbeat.test_working_memory import NOW, _heartbeat, _Organs, cleanup_history


@pytest.mark.asyncio
async def test_focus_keeps_delivered_original_before_display_and_compaction(
    tmp_path: Path,
) -> None:
    clock = ManualClock(datetime(2026, 12, 11, tzinfo=UTC))
    path = tmp_path / "focus.db"
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    inbox = InboxStore(path, clock)
    stop = EmergencyStop(tmp_path / "stop.json", clock)
    try:
        heartbeat = Heartbeat(
            config=HeartbeatConfig(),
            clock=clock,
            timeline=timeline,
            organs=Organs(),
            identity=make_identity(),
            emergency_stop=stop,
            permissions=PermissionChecker(stop),
            inbox_store=inbox,
        )
        focus = heartbeat._focus_memory
        original = inbox.add_delivered(
            Perception(
                "qq",
                "bot",
                "撤回前的约定",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "room", "p1"),
            ),
            sender_name="自己",
        )
        assert original is not None
        delivered = timeline.append(
            "reply_delivered",
            original.perception.content,
            ActorType.ME,
            visibility=VisibilityScope.GROUP,
            metadata={
                "channel": "qq",
                "account_id": "bot",
                "message_type": "group",
                "recipient_id": "room",
                "message_id": "p1",
            },
        )
        local = timeline.append("message", "终端约定", ActorType.USER)
        latest = timeline.append("message", "保留这条", ActorType.USER)
        await focus.record_rule_items(
            (delivered, local, latest), reason="约定", scope_label="会话", now=clock.now()
        )
        legacy = timeline.append(
            "working_memory_summary",
            "旧版约定摘要",
            ActorType.ME,
            metadata={
                "source": "focus",
                "through": delivered.id,
                "activity_projection": "tool_v1",
                "revision": 0,
            },
        )
        assert await focus.summary() == legacy.content
        assert delivered.content in (await focus.context())[1]
        assert delivered.content in str((await heartbeat.pseudo_cli_memory_snapshot())["items"])
        source = await heartbeat.selected_timeline_record(delivered.id)
        assert source is not None and source.event_type == "reply_delivered"
        assert source.metadata == {"channel": "qq", "message_type": "group"}
        assert source.content == delivered.content
        inbox.mark_recalled(original.conversation, "p1")
        summary, context = await focus.context()
        snapshot = await heartbeat.pseudo_cli_memory_snapshot()
        assert await heartbeat.selected_timeline_record(delivered.id) is None
        short = cast(dict[str, Any], snapshot["short_term"])
        members = [member for group in short["groups"] for member in group["members"]]
        assert members[0]["text"] == delivered.content and members[0]["timeline_id"] is None
        assert members[1]["timeline_id"] == local.id
        assert summary == snapshot["summary"] == legacy.content
        for material in (context, str(snapshot["items"])):
            assert delivered.content in material
            assert local.content in material
        assert await heartbeat._conversation.chat_history.project(delivered) is None
        public_summary, public_context = await focus.context(public=True)
        assert not public_summary and delivered.content not in public_context
        duplicate = timeline.append(
            "reply_delivered",
            delivered.content,
            ActorType.ME,
            visibility=delivered.visibility,
            metadata=delivered.metadata,
        )
        await focus.record_rule_items(
            (duplicate,), reason="late", scope_label="group", now=clock.now()
        )
        assert duplicate.id not in [item["record_id"] for item in focus.store.items()]

        async def summarize(request: OrganRequest) -> OrganResponse:
            assert json.loads(request.prompt)["旧摘要"] == legacy.content
            experiences = json.loads(request.prompt)["经历"]
            assert [item["content"] for item in experiences] == [delivered.content, local.content]
            assert experiences[0]["speaker"] == "me"
            return OrganResponse(request.organ_id, "有效约定")

        packed = await focus.compact(2, 1, clock.now(), summarize, ModelPreference.PREFERRED)
        assert [item.id for item in packed] == [delivered.id, local.id]
        assert await focus.summary(public=True) == ""
        assert (await heartbeat.pseudo_cli_memory_snapshot())["summary"] == "有效约定"
        assert timeline.get(legacy.id) == legacy
        assert timeline.get(delivered.id) == delivered
    finally:
        timeline.close()


@pytest.mark.asyncio
async def test_clear_then_recall_keeps_archived_originals_out_of_recovery(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    path = tmp_path / "focus.db"
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    inbox = InboxStore(path, clock)
    heart = _heartbeat(tmp_path, clock, timeline, HeartbeatConfig(), _Organs(), inbox)
    focus = heart._focus_memory
    try:
        source = Perception(
            "qq",
            "sender",
            "incoming",
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("bot", "group", "room", "in"),
        )
        incoming = inbox.add(source)
        delivered = timeline.append(
            "reply_delivered",
            "outgoing",
            ActorType.ME,
            visibility=VisibilityScope.GROUP,
            metadata={
                "channel": "qq",
                "account_id": "bot",
                "message_type": "group",
                "recipient_id": "room",
                "message_id": "out",
            },
        )
        assert incoming is not None
        inbox.mark_recalled(incoming.conversation, "withdrawn-before-archive")
        withdrawn = timeline.append(
            "reply_delivered",
            "withdrawn",
            ActorType.ME,
            visibility=VisibilityScope.GROUP,
            metadata={**delivered.metadata, "message_id": "withdrawn-before-archive"},
        )
        # A confirmed send can reach the timeline before the channel stores the outgoing row.
        await focus.record_rule_items(
            (delivered, withdrawn), reason="receipt", scope_label="room", now=NOW
        )
        assert [focus_item_key(item) for item in focus.store.items()] == [
            ("timeline", delivered.id)
        ]
        assert not (await focus.context())[1].rows
        outgoing = inbox.add_delivered(
            Perception(
                "qq",
                "bot",
                delivered.content,
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "room", "out"),
            ),
            sender_name="bot",
        )
        assert outgoing is not None
        independent = timeline.append("message", "independent", ActorType.USER)
        latest = timeline.append("message", "latest", ActorType.USER)
        await focus.record_rule_items(
            (inbox_message_to_record(incoming), independent, latest),
            reason="rule",
            scope_label="mixed",
            now=NOW + timedelta(seconds=1),
        )
        batches = []

        async def summarize(request: OrganRequest) -> OrganResponse:
            batches.append([item["content"] for item in json.loads(request.prompt)["经历"]])
            return OrganResponse(request.organ_id, "summary")

        await focus.compact(4, 1, NOW, summarize, ModelPreference.PREFERRED)
        assert batches == [["outgoing", "incoming", "independent"]]
        ids = await clear_working_memory(heart, source, before_id=outgoing.id + 1, hard=False)
        assert ids == {incoming.id, outgoing.id}
        for identifier in ("in", "out"):
            inbox.mark_recalled(incoming.conversation, identifier)
        assert (
            inbox.list_conversations(visible_to_user=True)[0].last_message_preview == "[消息已撤回]"
        )
        assert await focus.summary() == "summary"
        cleanup_history(inbox, clock)
        await focus.compact(4, 1, NOW, summarize, ModelPreference.PREFERRED)
        assert batches[-1] == ["independent"]
    finally:
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
async def test_focus_keeps_recall_during_compaction_and_after_reopen(
    tmp_path: Path,
) -> None:
    clock = ManualClock(datetime(2026, 12, 13, tzinfo=UTC))
    path = tmp_path / "focus.db"
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    inbox = InboxStore(path, clock)
    store = FocusMemoryStore(path)
    store.open()
    focus = FocusMemory(store, timeline, inbox)
    try:
        messages = []
        for index in range(5):
            message = inbox.add(
                Perception(
                    "qq",
                    "sender",
                    f"约定 {index}",
                    VisibilityScope.GROUP,
                    TrustLevel.VERIFIED_CONTACT,
                    route=MessageRoute("bot", "group", "room", f"p{index}"),
                )
            )
            assert message is not None
            messages.append(inbox_message_to_record(message))
        await focus.record_rule_items(
            messages[:3], reason="约定", scope_label="群", now=clock.now()
        )
        conversation = ConversationKey("qq", "bot", "group", "room")

        async def recall(request: OrganRequest) -> OrganResponse:
            assert json.loads(request.prompt)["经历"][0]["content"] == messages[0].content
            inbox.mark_recalled(conversation, "p0")
            return OrganResponse(request.organ_id, "已撤回的约定")

        packed = await focus.compact(2, 1, clock.now(), recall, ModelPreference.PREFERRED)
        assert packed == tuple(messages[:2])
        assert await focus.summary() == "已撤回的约定"
        assert await focus.summary(public=True) == ""
        assert [item["record_id"] for item in store.items()] == [messages[2].id]

        prompts = []

        async def summarize(request: OrganRequest) -> OrganResponse:
            prompts.append(json.loads(request.prompt))
            return OrganResponse(request.organ_id, f"滚动摘要 {len(prompts)}")

        await focus.record_rule_items(
            [messages[3]], reason="约定", scope_label="群", now=clock.now()
        )
        assert await focus.compact(2, 1, clock.now(), summarize, ModelPreference.PREFERRED) == (
            messages[2],
        )
        assert prompts[0]["旧摘要"] == "已撤回的约定"
        revision = inbox.working_memory_revision()
        assert revision == 0 < inbox.global_history_revision()
        summaries = store.summaries()
        assert [json.loads(row["metadata"])["revision"] for row in summaries] == [revision] * 2
        assert await focus.summary() == "滚动摘要 1"
        inbox.mark_recalled(conversation, "p3")
        assert await focus.summary(public=True) == ""
        await focus.record_rule_items(
            [messages[4]], reason="约定", scope_label="群", now=clock.now()
        )
        await focus.record_activity("tool_v1", "保留轨迹", scope_label=None, now=clock.now())
        # D432 stopped writing state entries, but an older database can still contain them.
        with write_transaction(path, operation="test.legacy_state") as conn:
            conn.execute(
                "INSERT INTO working_memory_activity_log(timestamp, kind, summary) "
                "VALUES (?, 'state', '历史状态')",
                (clock.now().isoformat(),),
            )
        timeline.close()
        timeline.open()
        focus = FocusMemory(FocusMemoryStore(path), timeline, InboxStore(path, clock))
        focus.set_nightly_reflection("保留沉淀")
        summary, context = await focus.context()
        assert summary == "【自主反思】\n保留沉淀\n\n滚动摘要 1"
        assert [row["content"] for row in context.rows] == [item.content for item in messages[3:]]
        [activity] = json.loads(context)["自我轨迹"]
        assert (activity["kind"], activity["summary"]) == ("tool", "保留轨迹")
        assert store.summaries() == summaries
        packed = await focus.compact(2, 1, clock.now(), summarize, ModelPreference.PREFERRED)
        assert packed == (messages[3],)
        assert prompts[-1]["旧摘要"] == "滚动摘要 1"
        assert [item["content"] for item in prompts[-1]["经历"]] == [messages[3].content]
        assert "保留轨迹" in prompts[-1]["自我轨迹"]
        assert "历史状态" not in prompts[-1]["自我轨迹"]
        assert await focus.summary() == "【自主反思】\n保留沉淀\n\n滚动摘要 2"
    finally:
        timeline.close()


@pytest.mark.asyncio
async def test_withdrawal_during_selection_does_not_create_new_memory(tmp_path: Path) -> None:
    clock = ManualClock(datetime(2026, 12, 21, tzinfo=UTC))
    path = tmp_path / "focus.db"
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    inbox = InboxStore(path, clock)
    store = FocusMemoryStore(path)
    store.open()
    focus = FocusMemory(store, timeline, inbox)
    try:
        messages = []
        for number in ("first", "second"):
            message = inbox.add(
                Perception(
                    "qq",
                    "sender",
                    number,
                    VisibilityScope.GROUP,
                    TrustLevel.VERIFIED_CONTACT,
                    route=MessageRoute("bot", "group", "room", number),
                )
            )
            assert message is not None
            messages.append(inbox_message_to_record(message))

        async def select(request: OrganRequest) -> OrganResponse:
            inbox.mark_recalled(ConversationKey("qq", "bot", "group", "room"), "first")
            items = [{"id": row.id, "source_kind": "inbox", "why": "selected"} for row in messages]
            return OrganResponse(request.organ_id, json.dumps({"items": items}))

        await focus.select_page(
            messages,
            scope_label="room",
            user_name="owner",
            timezone=UTC,
            preference=ModelPreference.PREFERRED,
            now=clock.now(),
            call=select,
        )
        assert [focus_item_key(item) for item in store.items()] == [("inbox", messages[1].id)]
        await focus.record_rule_items(messages, reason="late", scope_label="room", now=clock.now())
        assert [row["content"] for row in (await focus.context())[1].rows] == ["second"]
    finally:
        timeline.close()


@pytest.mark.asyncio
async def test_focus_reads_and_archives_both_sources_with_the_same_id(tmp_path: Path) -> None:
    now = datetime(2026, 12, 10, tzinfo=UTC)
    path = tmp_path / "focus.db"
    clock = ManualClock(now)
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    inbox = InboxStore(path, clock)
    store = FocusMemoryStore(path)
    store.open()
    focus = FocusMemory(store, timeline, inbox_store=inbox)
    try:
        local = timeline.append("message", "终端约定", ActorType.USER)
        sent = now - timedelta(hours=2)
        message = inbox.add(
            Perception(
                "qq",
                "sender",
                "群聊约定",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "room", "p1"),
                source_timestamp=int(sent.timestamp()),
            ),
            sender_name="联系人",
        )
        assert message is not None and message.id == local.id == 1
        projected = inbox_message_to_record(message)
        await focus.record_rule_items(
            (local, projected), reason="约定", scope_label="会话", now=now
        )
        assert {focus_item_key(item) for item in store.items()} == {("inbox", 1), ("timeline", 1)}
        _, context = await focus.context()
        items = json.loads(context)["精选消息"]
        assert {item["source_kind"]: item["content"] for item in items} == {
            "inbox": "群聊约定",
            "timeline": "终端约定",
        }
        assert {item["source_kind"]: item["time"] for item in items} == {
            "inbox": sent.isoformat(),
            "timeline": local.timestamp.isoformat(),
        }
        assert json.loads((await focus.tiered_context())[1])["精选消息"] == items

        latest = timeline.append("message", "留下这条", ActorType.USER)
        await focus.record_rule_items(
            (latest,), reason="新约定", scope_label="会话", now=now + timedelta(seconds=1)
        )

        async def summarize(request: OrganRequest) -> OrganResponse:
            assert {item["content"] for item in json.loads(request.prompt)["经历"]} == {
                "群聊约定",
                "终端约定",
            }
            return OrganResponse(request.organ_id, "已记下两个约定")

        packed = await focus.compact(3, 1, now, summarize, ModelPreference.PREFERRED)
        assert {record.content for record in packed} == {"终端约定", "群聊约定"}
        assert [focus_item_key(item) for item in store.items()] == [("timeline", latest.id)]
        assert inbox.get_message_by_id(message.id) == message
        assert timeline.get(local.id) == local
    finally:
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("recalled", [(0, 1), (1,)])
async def test_compaction_keeps_already_selected_recalled_items(
    tmp_path: Path,
    recalled: tuple[int, ...],
) -> None:
    clock = ManualClock(datetime(2026, 12, 11, tzinfo=UTC))
    path = tmp_path / "focus.db"
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    inbox = InboxStore(path, clock)
    store = FocusMemoryStore(path)
    store.open()
    focus = FocusMemory(store, timeline, inbox_store=inbox)
    try:
        latest = []
        for index in range(6):
            route = MessageRoute("bot", "group", "room", f"p{index}")
            message = inbox.add(
                Perception(
                    "qq",
                    "sender",
                    f"消息 {index}",
                    VisibilityScope.GROUP,
                    TrustLevel.VERIFIED_CONTACT,
                    route=route,
                )
            )
            assert message is not None
            record = inbox_message_to_record(message)
            await focus.record_rule_items(
                (record,), reason="约定", scope_label="群", now=clock.now()
            )
            if index in recalled:
                inbox.mark_recalled(message.conversation, route.message_id)
            latest.append(record)

        assert inbox.get_focus_records([index + 1 for index in recalled]) == {}
        public = (await focus.context(public=True))[1]
        assert [row["content"] for row in public.rows] == [
            item.content for index, item in enumerate(latest) if index not in recalled
        ]

        async def summarize(request: OrganRequest) -> OrganResponse:
            assert [item["content"] for item in json.loads(request.prompt)["经历"]] == [
                item.content for item in latest[:-1]
            ]
            return OrganResponse(request.organ_id, "有效约定")

        packed = await focus.compact(3, 1, clock.now(), summarize, ModelPreference.PREFERRED)
        assert list(packed) == latest[:-1]
        assert [item["record_id"] for item in store.items()] == [latest[-1].id]
        assert [row["content"] for row in store.summaries()] == ["有效约定"]
        recalled_keys: list[FocusItemKey] = [("inbox", index + 1) for index in recalled]
        assert store.unseen(recalled_keys) == []
    finally:
        timeline.close()
