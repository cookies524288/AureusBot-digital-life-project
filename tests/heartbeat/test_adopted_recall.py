"""D443: distinguish selected evidence from the original message and route at delivery."""

from dataclasses import replace
from datetime import timedelta

import pytest

from aureus.common import HeartbeatConfig
from aureus.heartbeat import Heartbeat, Perception, TrustLevel
from aureus.heartbeat.events import (
    EVENT_NIGHTLY_REFLECTION,
    EVENT_PLANNING_INTERRUPTED,
    EVENT_REPLY_DELIVERED,
    EVENT_REPLY_DELIVERY_FAILED,
    EVENT_REPLY_REFERENCE,
)
from aureus.heartbeat.inbox_store import InboxMessage, InboxStore
from aureus.heartbeat.memory_clear import clear_working_memory
from aureus.heartbeat.perception import MessageRoute
from aureus.memory import HistoricalMemory, MemorySource
from aureus.organs import OrganRequest, OrganResponse
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_recall_flow import MemoryEnv, RecallOrgans
from tests.heartbeat.test_recall_flow import env as env
from tests.prompt_assertions import dialogue_text

pytestmark = pytest.mark.asyncio
_NOTE = "Cobalt notebook"
_PARTS = ["记得那本笔记。", "它叫 Cobalt notebook。"]


class _SplitReply(RecallOrgans):
    async def call(self, request: OrganRequest) -> OrganResponse:
        response = await super().call(request)
        if request.organ_id == "replyer":
            assert _NOTE in dialogue_text(request)
            return OrganResponse(request.organ_id, "///".join(_PARTS))
        return response


async def _draft(
    env: MemoryEnv, *, reflection: bool = False
) -> tuple[Heartbeat, InboxStore, InboxMessage]:
    if not reflection:
        env.timeline.append("diary_written", _NOTE, ActorType.ME)
        env.index_more()
    env.organs = _SplitReply()
    env.organs.keywords = None if reflection else ["Cobalt"]
    store = InboxStore(env.database, env.clock)
    rig = env.build(
        heartbeat=HeartbeatConfig(
            message_debounce_mode="off",
            typing_delay_enabled=True,
            typing_jitter_min_seconds=0,
            typing_jitter_max_seconds=0,
        ),
        inbox_store=store,
    )
    rig.attach_channel("qq", env.sent.append, confirms_delivery=True)
    rig.set_inbox_route_filter(lambda key: key.recipient_id == "room")
    if reflection:
        [item] = rig._reflection._material().select(env.clock.now(), 24)
        rig._reflection._latest = env.timeline.append(
            EVENT_NIGHTLY_REFLECTION,
            _NOTE,
            ActorType.ME,
            visibility=VisibilityScope.PRIVATE,
            metadata={"evidence": {item.key: item.version}},
        )
    incoming = store.add(
        Perception(
            "qq",
            "alice",
            "还记得 Cobalt 吗？",
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("bot", "group", "room", "incoming"),
            mentioned=True,
        )
    )
    assert incoming is not None
    rig.on_inbox_message(incoming)
    await rig.beat()
    await rig.wait_for_thought()
    assert rig._thought is not None and rig._thought.task.done()
    assert _NOTE in dialogue_text(env.organs.requests[-1])
    assert not env.sent and not rig._reply_outbox.pending
    return rig, store, incoming


def _change_memory(env: MemoryEnv, change: str) -> None:
    if change == "remove":
        assert env.index.set_resources_removed([("live", 1)], True)
        assert not env.index.search(["Cobalt"], (), 1)
    else:
        assert env.index.update_resource("live", 1, "Cobalt revision", None)
        assert env.index.search(["Cobalt"], (), 1)[0].text == "Cobalt revision"


@pytest.mark.parametrize("change", ["edit", "remove"])
async def test_original_draft_depends_on_selected_memory(env: MemoryEnv, change: str) -> None:
    rig, _, _ = await _draft(env)
    _change_memory(env, change)
    await rig.beat()
    assert not env.sent and not rig._reply_outbox.pending
    assert not env.records(EVENT_REPLY_REFERENCE) and not env.records(EVENT_REPLY_DELIVERED)
    [interrupted] = env.records(EVENT_PLANNING_INTERRUPTED)
    assert "来源已变化" in interrupted.content


async def _confirm(env: MemoryEnv, rig: Heartbeat, segment: int) -> None:
    message = env.sent[segment - 1]
    assert message.reply_segment == segment and message.content == _PARTS[segment - 1]
    assert message.confirm_platform_delivery is not None
    message.confirm_platform_delivery(f"sent-{segment}")
    await rig.flush_channel_records()
    assert [r.metadata["segment"] for r in env.records(EVENT_REPLY_DELIVERED)] == list(
        range(1, segment + 1)
    )


@pytest.mark.parametrize("confirmed", [0, 1])
@pytest.mark.parametrize(
    "change",
    [
        "none",
        "edit",
        "remove",
        "recall_original",
        "permission",
        "session_disabled",
        "halt",
        "clear_soft",
        "clear_hard",
        "reflection",
        "reflection_clear",
    ],
)
async def test_only_independent_delivery_guards_survive_adoption(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, confirmed: int, change: str
) -> None:
    fact = MemorySource("aureus", "memory", "summary_facts", (19,))
    facts = [HistoricalMemory(fact, "喜欢读书")]
    if change.startswith("reflection"):
        monkeypatch.setattr(env.index, "recent_reflection_material", lambda **_: tuple(facts))
    rig, store, incoming = await _draft(env, reflection=change.startswith("reflection"))
    outbox = rig._reply_outbox
    # The first part is normally due immediately. Hold only the drain, not adoption or its checks.
    with monkeypatch.context() as patch:
        patch.setattr(outbox, "_deliver_due", lambda *_: None)
        await rig.beat()
        assert outbox.pending and not env.sent
        assert len(env.records(EVENT_REPLY_REFERENCE)) == 1
    if confirmed:
        outbox.deliver_due()
        await _confirm(env, rig, 1)
        assert outbox.pending
    receipts = env.records(EVENT_REPLY_DELIVERED)
    assert len(receipts) == len(env.sent) == confirmed
    if change.startswith("reflection"):
        facts[0] = HistoricalMemory(fact, "喜欢运动")
        assert not await rig._reflection.context()
        if change == "reflection_clear":
            change = "clear_hard"
    if change in {"edit", "remove"}:
        _change_memory(env, change)
    elif change == "recall_original":
        store.mark_recalled(incoming.conversation, "incoming")
    elif change == "permission":
        rig.set_inbox_route_filter(lambda _: False)
    elif change == "session_disabled":
        monkeypatch.setattr(rig, "_session_enabled", lambda key: key != incoming.conversation)
    elif change == "halt":
        assert rig.halt("Synthetic stop between adoption and delivery")
    elif change.startswith("clear_"):
        command = replace(
            incoming.perception,
            content=f"/{change}",
            route=MessageRoute("bot", "group", "room", "command"),
        )
        row = store.archive(command, sender_name="", conversation_name="", notice=False)
        assert row is not None
        hidden = await clear_working_memory(
            rig, command, before_id=row.id, hard=change == "clear_hard"
        )
        assert incoming.id in hidden
    allowed = change in {"none", "edit", "remove", "reflection"}
    for segment in range(confirmed + 1, 3):
        env.clock.advance(timedelta(minutes=1))
        outbox.deliver_due()
        if allowed:
            await _confirm(env, rig, segment)
    await rig.flush_channel_records()
    assert not outbox.pending
    assert [message.content for message in env.sent] == (_PARTS if allowed else _PARTS[:confirmed])
    assert env.records(EVENT_REPLY_DELIVERED)[:confirmed] == receipts
    assert [r.metadata["segment"] for r in env.records(EVENT_REPLY_DELIVERY_FAILED)] == (
        [] if allowed else list(range(confirmed + 1, 3))
    )
