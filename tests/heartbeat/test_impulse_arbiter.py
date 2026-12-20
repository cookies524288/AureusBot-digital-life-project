"""冲动打分、竞争与冷却使用注入时钟和随机数。"""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from random import Random
from types import SimpleNamespace

import pytest
from alembic import command

from aureus.agenda.open_loops import OpenLoopDraft, OpenLoopStore
from aureus.common import HeartbeatConfig, InitiativeConfig, ManualClock
from aureus.core.migrations import _alembic_config
from aureus.heartbeat.heartbeat_navigation import WEB_KEY
from aureus.heartbeat.impulse_arbiter import ImpulseArbiter, ImpulseKind, ImpulseSignals
from aureus.heartbeat.impulse_runtime import EVENT_IMPULSE_DECIDED, start_idle_impulse
from aureus.heartbeat.open_loop_runtime import OpenLoopOperation, OpenLoopRuntime
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.timeline import TimelineQuery, VisibilityScope
from tests.heartbeat.test_judging_flow import ScriptedOrgans, make_rig

NOW = datetime(2026, 12, 8, tzinfo=UTC)


@pytest.mark.parametrize(
    ("signals", "winner"),
    [
        (ImpulseSignals(boredom=0.95, energy=0.0), ImpulseKind.REMINISCE),
        (ImpulseSignals(boredom=0.9, energy=0.9, open_loop_passion=0.95), ImpulseKind.OPEN_LOOP),
        (ImpulseSignals(energy=0.0), ImpulseKind.SOCIAL_OUTREACH),
    ],
)
def test_internal_signals_change_the_winner(signals: ImpulseSignals, winner: ImpulseKind) -> None:
    arbiter = ImpulseArbiter(random=Random(5))
    chosen = arbiter.decide(NOW, signals, set(ImpulseKind))
    assert chosen is not None and chosen.kind is winner
    assert chosen.runner_up_kind is not winner and chosen.score >= 0.35


def test_repeat_and_refusal_change_next_choice() -> None:
    state = ImpulseSignals(boredom=0.9, open_loop_passion=0.8)
    choices = {ImpulseKind.OPEN_LOOP, ImpulseKind.SOCIAL_OUTREACH}
    arbiter = ImpulseArbiter(jitter=0)
    first = arbiter.decide(NOW, state, choices)
    assert first is not None and first.kind is ImpulseKind.OPEN_LOOP
    arbiter.record_start(first, started=True)
    arbiter.record_completion(first.kind, NOW)
    next_choice = arbiter.decide(NOW, state, choices)
    assert next_choice is not None and next_choice.kind is ImpulseKind.SOCIAL_OUTREACH
    arbiter.record_start(next_choice, started=False)
    assert arbiter.last == first
    cooled = arbiter.decide(NOW, state, choices)
    assert cooled is not None and cooled.kind is ImpulseKind.OPEN_LOOP
    assert first.score - cooled.score == pytest.approx(0.25)


def test_below_threshold_does_not_force_activity() -> None:
    arbiter = ImpulseArbiter(jitter=0)
    assert arbiter.decide(NOW, ImpulseSignals(), {ImpulseKind.BOREDOM_LOBBY}) is None
    assert arbiter.last is None


@pytest.mark.asyncio
@pytest.mark.parametrize("public_share", [False, True])
async def test_selected_open_loop_closes_only_after_delivered(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    public_share: bool,
) -> None:
    title = "接着聊看星星"
    path = tmp_path / "loop.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(path))
    command.upgrade(_alembic_config(), "head")
    stages = []

    class Organs(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") == "lobby":
                assert title in request.prompt
                stages.append("lobby")
                tool = ToolCall(
                    "enter_conversation",
                    "enter",
                    {
                        "platform": "web",
                        "kind": "private",
                        "recipient_id": WEB_KEY.recipient_id,
                    },
                )
            elif request.organ_id == "planner":
                assert "接着聊看星星" in request.prompt
                assert "manage_open_loops" not in {tool.name for tool in request.tools}
                stages.append("chat")
                tool = ToolCall(
                    "reply",
                    "reply",
                    {
                        "monologue": "我想接着聊看星星",
                        "open_loop_id": 1,
                    },
                )
            else:
                return OrganResponse("replyer", "你后来去看星星了吗？")
            return OrganResponse("planner", "", tool_calls=(tool,))

    rig = make_rig(
        [],
        tmp_path,
        None,
        enabled=False,
        organs=Organs(None),
        config=HeartbeatConfig(
            impulse_jitter=0,
            inner_monologue_enabled=False,
            typing_delay_enabled=False,
            unified_lobby_wakeup_enabled=False,
        ),
    )
    heart = rig.heartbeat
    heart._initiative.config = InitiativeConfig(enabled=True)
    heart.update_available_organs(frozenset({"planner", "replyer"}))
    store = OpenLoopStore(path, heart._clock)
    heart._open_loop_runtime = OpenLoopRuntime(store)
    scope = WEB_KEY.language_scope_key()
    entry = store.add(
        OpenLoopDraft(title, "share", "exploration")
        if public_share
        else OpenLoopDraft(title, "follow_up", "subagent", target_scope=scope)
    )
    assert entry is not None
    heart.attach_channel("web", rig.sent.append, confirms_delivery=True)
    try:
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        assert stages == ["lobby", "chat"]
        assert store.list_active(scope=scope) == (entry,)
        summaries, last = await heart.idle_choices_snapshot()
        assert summaries[0]["title"] == title
        assert last is not None
        assert last.kind is ImpulseKind.OPEN_LOOP
        records = rig.timeline.query(TimelineQuery(event_type=EVENT_IMPULSE_DECIDED))
        assert records[0].visibility is VisibilityScope.PRIVATE and records[0].metadata["started"]
        [outgoing] = rig.sent
        assert outgoing.confirm_platform_delivery is not None
        outgoing.confirm_platform_delivery("delivered")
        await heart.beat()
        assert store.list_active(scope=scope) == ()
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("result", ["stop", "unrelated", "failure", "delivered"])
async def test_association_only_completes_matching_confirmed_message(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    result: str,
) -> None:
    path = tmp_path / "loop.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(path))
    command.upgrade(_alembic_config(), "head")
    scope = WEB_KEY.language_scope_key()
    remote = '["qq","bot","group","other",""]'
    title = "问问键盘修好了吗"
    stages = []

    class Organs(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") == "lobby":
                assert title not in request.prompt and "另一群的细节" not in request.prompt
                stages.append("lobby")
                tool = ToolCall(
                    "enter_conversation",
                    "enter",
                    {
                        "platform": "web",
                        "kind": "private",
                        "recipient_id": WEB_KEY.recipient_id,
                    },
                )
            elif request.organ_id == "planner":
                assert title in request.prompt and "另一群的细节" not in request.prompt
                assert "打扰" in request.prompt and "当地时间" in request.prompt
                stages.append("chat")
                tool = (
                    ToolCall("stop", "stop", {})
                    if result == "stop"
                    else ToolCall(
                        "reply",
                        "reply",
                        {
                            "monologue": "想聊一句",
                            "open_loop_id": "编号写错了" if result == "unrelated" else 2,
                        },
                    )
                )
            else:
                return OrganResponse("replyer", "今天天气不错" if result == "unrelated" else title)
            return OrganResponse("planner", "", tool_calls=(tool,))

    rig = make_rig(
        [],
        tmp_path,
        None,
        enabled=False,
        organs=Organs(None),
        config=HeartbeatConfig(
            unified_lobby_wakeup_enabled=False,
            inner_monologue_enabled=False,
            typing_delay_enabled=False,
        ),
    )
    heart = rig.heartbeat
    heart._initiative.config = InitiativeConfig(enabled=True)
    heart.update_available_organs(frozenset({"planner", "replyer"}))
    store = OpenLoopStore(path, heart._clock)
    runtime = heart._open_loop_runtime = OpenLoopRuntime(store)
    store.add(
        OpenLoopDraft(
            "另一群的细节",
            "share",
            "reflection",
            target_scope=remote,
            intent="say",
            thought_record_id=1,
        )
    )
    entry = store.add(
        OpenLoopDraft(
            title,
            "follow_up",
            "reflection",
            target_scope=scope,
            intent="ask",
            importance=5,
            thought_record_id=2,
        )
    )
    assert entry
    heart.attach_channel("web", rig.sent.append, confirms_delivery=True)
    try:
        assert await runtime.candidate(heart) is None
        notice = await runtime.operate(
            OpenLoopOperation(action="complete", item_id=entry.id), scope, lambda: True
        )
        assert "送达" in notice
        heart._navigation.open_lobby("无聊翻阅聊天", boredom=True)
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        assert stages == ["lobby", "chat"]
        assert store.list_active(scope=scope) == (entry,)
        if result != "stop":
            [sent] = rig.sent
            if result == "failure":
                assert sent.report_delivery_failure
                sent.report_delivery_failure("合成失败")
            else:
                assert sent.confirm_platform_delivery
                sent.confirm_platform_delivery("delivered")
            await heart.beat()
        assert bool(store.list_active(scope=scope)) == (result != "delivered")
        assert store.list_active(scope=remote)
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
async def test_disabled_dispatch_preserves_fixed_order() -> None:
    from typing import cast

    from aureus.heartbeat.main_loop import Heartbeat

    called = []

    async def initiative():
        called.append("initiative")

    async def boredom(_heart):
        called.append("boredom")

    async def explore():
        called.append("explore")

    async def qzone(*, timed: bool):
        assert timed
        called.append("qzone")

    fake = SimpleNamespace(
        _config=HeartbeatConfig(impulse_arbiter_enabled=False),
        _maybe_start_initiative=initiative,
        _boredom_drive=SimpleNamespace(maybe_start=boredom),
        _maybe_start_exploration=explore,
        _maybe_visit_qzone=qzone,
    )
    await start_idle_impulse(cast(Heartbeat, fake))
    assert called == ["initiative", "boredom", "explore", "qzone"]


@pytest.mark.asyncio
async def test_unfinished_lobby_open_loop_cools_down(tmp_path: Path, monkeypatch):
    path = tmp_path / "loop.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(path))
    command.upgrade(_alembic_config(), "head")
    calls: list[str] = []

    class Stops(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            calls.append(request.context["task"])
            return OrganResponse("planner", "", tool_calls=(ToolCall("stop", "stop", {}),))

    rig = make_rig(
        [],
        tmp_path,
        None,
        enabled=False,
        organs=Stops(None),
        config=HeartbeatConfig(
            impulse_jitter=0,
            inner_monologue_enabled=False,
            unified_lobby_wakeup_enabled=False,
        ),
    )
    heart = rig.heartbeat
    clock = heart._clock
    assert isinstance(clock, ManualClock)
    heart.update_available_organs(frozenset({"planner"}))
    heart.attach_channel("web", rig.sent.append)
    store = OpenLoopStore(path, clock)
    heart._open_loop_runtime = OpenLoopRuntime(store)
    item = store.add(OpenLoopDraft("还想继续", "personal", "subagent"))
    try:
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        await heart.beat()
        assert calls == ["lobby"] and item
        assert [row.id for row in store.list_active()] == [item.id]
        clock.advance(timedelta(minutes=4))
        await heart.beat()
        assert not heart.is_thinking
        clock.advance(timedelta(minutes=1))
        await heart.beat()
        await heart.wait_for_thought()
        assert calls == ["lobby", "lobby"]
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()
