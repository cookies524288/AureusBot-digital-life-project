"""D442 exercises real storage and the heartbeat using fabricated experience."""

import asyncio
from datetime import timedelta

import pytest
from alembic import command

from aureus.agenda.open_loops import OpenLoopStore
from aureus.agenda.store import AgendaStore, ItemStatus
from aureus.attention.working_memory import WorkingMemory
from aureus.common import AgendaConfig, HeartbeatConfig, MemoryConfig, SafetyConfig
from aureus.core.migrations import _alembic_config
from aureus.heartbeat import Heartbeat, Perception, TrustLevel, events
from aureus.heartbeat.heartbeat_idle_tasks import _reflection_to_share
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.perception import MessageRoute
from aureus.heartbeat.reply_records import INTERNAL_REPLY_RECORD
from aureus.memory import HistoricalMemory, MemorySource
from aureus.organs import OrganBus, OrganRequest, OrganResponse
from aureus.safety import Ledger, SafetyGateway
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_chat_window_clear import _clear
from tests.heartbeat.test_daytime_consolidation import cycle
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.prompt_assertions import dialogue_text
from tests.safety.test_gateway import ScriptedOrgan, all_models_failed, make_attempt

pytestmark = pytest.mark.asyncio
NOTE = events.EVENT_NIGHTLY_REFLECTION
CALL = events.EVENT_REFLECTION_ATTEMPT
INCOMING = Perception(
    "terminal", "local", "还在吗", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER
)


def wake(env: MemoryEnv, *, observe: bool = True, **values: float | bool) -> Heartbeat:
    config = HeartbeatConfig.model_validate(
        dict(lobby_idle_wakeup_minutes=0, associative_thoughts_enabled=False, **values)
    )
    heart = env.build(MemoryConfig(consolidation_enabled=False), config)
    heart.update_available_organs(frozenset({"summarizer"}))
    if observe:
        env.clock.advance(timedelta(minutes=1))
    return heart


def message(env: MemoryEnv, text: str) -> int:
    return env.timeline.append(
        "message",
        text,
        ActorType.USER,
        actor_id="local",
        visibility=VisibilityScope.USER_ONLY,
        metadata={"channel": "terminal", "trust": "verified_user"},
    ).id


async def test_daytime_without_diary_only_new_material_and_fourth_call_after_restart(
    env: MemoryEnv,
) -> None:
    env.clock.advance(timedelta(hours=13, minutes=59))
    first = message(env, "第一次练习")
    heart = wake(env, observe=False)
    await cycle(heart)
    env.clock.advance(timedelta(seconds=59))
    await cycle(heart)
    assert not env.records(CALL) and heart._thought is None
    env.clock.advance(timedelta(seconds=1))
    for _ in range(20):
        env.timeline.append(
            "message",
            "内部草稿",
            ActorType.ME,
            metadata={"channel": "terminal", INTERNAL_REPLY_RECORD: True},
        )
    await cycle(heart)
    [note] = env.records(NOTE)
    assert list(note.metadata["evidence"]) == [f"timeline:{first}"]
    assert (
        "第一次练习" in env.organs.requests[0].prompt
        and "内部草稿" not in env.organs.requests[0].prompt
    )
    rendered = await heart._focus_memory.summary()
    assert "记得。" in rendered and "T10:00+08:00" in rendered
    assert "冷却中" in await heart.async_describe_state()
    await heart.shut_down()

    for i in range(2, 5):
        env.clock.advance(timedelta(hours=3, minutes=59))
        current = message(env, f"第{i}次练习")
        heart = wake(env)
        await cycle(heart)
        if i < 4:
            assert list(env.records(NOTE)[-1].metadata["evidence"]) == [f"timeline:{current}"]
        else:
            assert "今日已调用 3/3" in heart.describe_state()
        await heart.shut_down()
    assert len(env.organs.requests) == len(env.records(CALL)) == len(env.records(NOTE)) == 3


async def test_0330_attempt_survives_budget_day_reset_and_reboot(env: MemoryEnv) -> None:
    env.clock.advance(timedelta(hours=7, minutes=29))
    heart = wake(env, reflection_daily_limit=1)
    message(env, "凌晨")
    await cycle(heart)
    assert "今日已调用 1/1" in heart.describe_state()
    await heart.shut_down()
    env.clock.advance(timedelta(minutes=30))
    message(env, "天亮了")
    heart = wake(env, observe=False, reflection_daily_limit=1)
    await cycle(heart)
    assert "今日已调用 0/1" in heart.describe_state()
    env.clock.advance(timedelta(hours=3, minutes=29, seconds=59))
    await cycle(heart)
    assert len(env.records(CALL)) == 1
    env.clock.advance(timedelta(seconds=1))
    await cycle(heart)
    assert len(env.records(CALL)) == 2
    assert "凌晨" not in env.organs.requests[-1].prompt


async def test_empty_scan_disabled_stale_synthetic_and_no_self_trigger(env: MemoryEnv) -> None:
    message(env, "窗口外")
    env.clock.advance(timedelta(seconds=1))
    message(env, "边界")
    env.clock.advance(timedelta(minutes=59))
    off = wake(env, observe=False, nightly_reflection_enabled=False)
    await cycle(off)
    assert "自主反思：已关闭" in off.describe_state()
    assert not env.records(CALL)
    await off.shut_down()
    heart = wake(env, reflection_lookback_hours=1, reflection_cooldown_hours=0.25)
    await cycle(heart)
    assert (
        "边界" in env.organs.requests[-1].prompt and "窗口外" not in env.organs.requests[-1].prompt
    )
    env.clock.advance(timedelta(minutes=15))
    for kind in (
        "cognitive_state",
        "boredom_relieved",
        "proactive_shared",
        "message",
        "reflection_failed",
    ):
        env.timeline.append(kind, "内部状态", ActorType.ME)
    await heart.beat()
    assert heart._thought is None and len(env.records(CALL)) == 1
    await heart.shut_down()
    await cycle(wake(env))
    assert len(env.records(NOTE)) == 1


async def test_eligible_outcomes_exclude_failure(env: MemoryEnv) -> None:
    heart = wake(env)
    for kind, text, result in [
        (events.EVENT_AGENDA_CLOSED, "完成约定", ""),
        (events.EVENT_EXPLORATION_RESULT, "探索未找到资料", "no_results"),
        (events.EVENT_EXPLORATION_RESULT, "调用失败", "failed"),
        (events.EVENT_INITIATIVE_RESULT, "得到回应", ""),
    ]:
        env.timeline.append(kind, text, ActorType.ME, metadata={"outcome": result})
    await cycle(heart)
    [request] = env.organs.requests
    assert all(item in request.prompt for item in ("完成约定", "探索未找到资料", "得到回应"))
    assert "调用失败" not in request.prompt


async def test_gateway_denial_leaves_material_and_allowance_failed_call_consumes_both(
    env: MemoryEnv,
) -> None:
    ledger = Ledger(env.database, env.clock, calendar=env.calendar)
    ledger.open()
    try:
        ledger.record("other", [make_attempt()])
        heart = wake(env)
        message(env, "一次")
        organ = ScriptedOrgan(
            "summarizer", [all_models_failed(make_attempt(), organ_id="summarizer")]
        )
        bus = OrganBus()
        bus.register(organ)
        heart._organs = SafetyGateway(
            bus,
            ledger,
            env.timeline,
            env.clock,
            SafetyConfig(monthly_token_limit=150),
            heart._permissions,
        )
        await cycle(heart)
        assert not env.records(CALL) and not organ.calls
        heart._organs = SafetyGateway(
            bus, ledger, env.timeline, env.clock, SafetyConfig(), heart._permissions
        )
        env.clock.advance(timedelta(minutes=1))
        await cycle(heart)
        assert organ.calls == len(env.records(CALL)) == 1
        assert not env.records(NOTE)
        await heart.shut_down()
        env.clock.advance(timedelta(hours=5))
        await cycle(wake(env))
        assert len(env.records(CALL)) == 1
    finally:
        ledger.close()


async def test_interrupt_discards_suppressed_cancellation_and_records_invocation(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered = asyncio.Event()

    async def suspended(request: OrganRequest) -> OrganResponse:
        entered.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            return OrganResponse(request.organ_id, "过时的回应")
        raise AssertionError

    monkeypatch.setattr(env.organs, "call", suspended)
    heart = wake(env)
    message(env, "实际经历")
    await heart.beat()
    await asyncio.wait_for(entered.wait(), 5)
    heart.submit(INCOMING)
    await heart.wait_for_thought()
    await heart._collect_finished_thought()
    assert len(env.records(CALL)) == 1 and not env.records(NOTE)
    await heart._reflection.maybe_start()
    assert heart._thought is None


@pytest.mark.parametrize("before_publication", [True, False])
async def test_clear_stops_publication_or_later_context_loop_and_shared_note(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, before_publication: bool
) -> None:
    path = env.path / "loops.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(path))
    command.upgrade(_alembic_config(), "head")
    store = OpenLoopStore(path, env.clock)

    async def followup(request: OrganRequest) -> OrganResponse:
        return OrganResponse(request.organ_id, "整理收获\n跟进线索：读下一章")

    monkeypatch.setattr(env.organs, "call", followup)
    heart = wake(env)
    heart._open_loop_runtime.store = store
    source = message(env, "读完第一章")
    await heart.beat()
    await heart.wait_for_thought()
    if before_publication:
        assert await _clear(env.timeline, INCOMING, 1) == {source}
        await heart._collect_finished_thought()
        assert not store.list_active() and not env.records(NOTE)
        assert len(env.records(CALL)) == 1
        return

    await heart._collect_finished_thought()
    [record] = env.records(NOTE)
    [loop] = await heart._open_loop_runtime.scoped(None)
    assert loop.title == "读下一章" and loop.thought_record_id == record.id
    assert "整理收获" in await heart._focus_memory.summary()
    assert await _reflection_to_share(heart, env.clock.now()) == record
    await heart.shut_down()
    heart = wake(env)
    heart._open_loop_runtime.store = store
    await cycle(heart)
    assert len(store.list_active()) == 1 and len(env.records(NOTE)) == 1
    assert await _clear(env.timeline, INCOMING, 1) == {source}
    assert not await heart._open_loop_runtime.scoped(None)
    assert not await heart._open_loop_runtime.overview(lambda _: True)
    assert await _reflection_to_share(heart, env.clock.now()) is None
    assert "整理收获" not in await heart._focus_memory.summary()
    assert env.records(NOTE) == [record]


async def test_single_share_and_independent_switch(env: MemoryEnv) -> None:
    heart = wake(env)
    message(env, "近期收获")
    await cycle(heart)
    [note] = env.records(NOTE)
    config = heart._initiative.config
    heart._initiative.config = config.model_copy(update={"share_reflection_independently": False})
    assert not await _reflection_to_share(heart, env.clock.now())
    heart._initiative.config = config
    assert await _reflection_to_share(heart, env.clock.now()) == note
    env.timeline.append(
        events.EVENT_PROACTIVE_SHARED,
        "已分享",
        ActorType.ME,
        metadata={"reflection_id": note.id, "message_id": 123},
    )
    assert not await _reflection_to_share(heart, env.clock.now())
    env.clock.advance(timedelta(hours=4))
    env.timeline.append(
        events.EVENT_INITIATIVE_RESULT,
        "分享后无人回应",
        ActorType.ME,
        metadata={"message_id": 123, "answered": False},
    )
    await cycle(heart)
    assert len(env.records(CALL)) == 1


@pytest.mark.parametrize("length", [0, 160, 161])
async def test_invalid_body_still_counts_the_actual_call(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, length: int
) -> None:
    async def respond(request: OrganRequest) -> OrganResponse:
        return OrganResponse(request.organ_id, "字" * length)

    monkeypatch.setattr(env.organs, "call", respond)
    heart = wake(env)
    message(env, "一段经历")
    await cycle(heart)
    assert len(env.records(CALL)) == 1
    assert len(env.records(NOTE)) == int(length == 160)


@pytest.mark.parametrize("extract", [False, True])
async def test_web_experience_requires_a_live_bound_channel_independent_of_sorting(
    env: MemoryEnv, extract: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    heart = env.build(
        MemoryConfig(consolidation_enabled=not extract, consolidation_extract_enabled=extract),
        HeartbeatConfig(lobby_idle_wakeup_minutes=0, associative_thoughts_enabled=False),
    )
    heart.update_available_organs(frozenset({"summarizer"}))
    for actor, trust, body in [
        ("local", "verified_user", "真实来信"),
        ("other", "verified_user", "伪造账号"),
        ("local", "unverified", "未认证来信"),
    ]:
        env.timeline.append(
            "message",
            body,
            ActorType.USER,
            actor_id=actor,
            visibility=VisibilityScope.USER_ONLY,
            metadata={"channel": "web", "trust": trust},
        )
    env.clock.advance(timedelta(minutes=1))
    await cycle(heart)
    assert not env.organs.requests
    heart.attach_channel("web", env.sent.append)
    env.clock.advance(timedelta(minutes=1))
    await cycle(heart)
    assert not env.organs.requests
    env.people.ensure_user("阿明", [("terminal", "local"), ("web", "local")])
    env.clock.advance(timedelta(minutes=1))
    await cycle(heart)
    [request] = env.organs.requests
    assert request.context["task"] == NOTE and "真实来信" in request.prompt
    assert all(text not in request.prompt for text in ("伪造账号", "未认证来信"))
    [record] = env.records(NOTE)
    assert await _reflection_to_share(heart, env.clock.now()) == record
    heart.detach_channel("web")
    assert not await _reflection_to_share(heart, env.clock.now())
    assert record.content not in await heart._focus_memory.summary()
    heart.attach_channel("web", env.sent.append)
    assert record.content in await heart._focus_memory.summary()
    monkeypatch.setattr(heart, "_session_enabled", lambda key: key.platform != "web")
    assert await _reflection_to_share(heart, env.clock.now()) == record
    assert record.content in await heart._focus_memory.summary()


async def test_pending_lobby_takes_priority_but_an_idle_window_does_not_block_reflection(
    env: MemoryEnv,
) -> None:
    heart = wake(env)
    row = env.timeline.get(message(env, "继续交流"))
    assert row is not None
    navigation = heart._navigation
    navigation.open_lobby("先处理大厅")
    await heart._reflection.maybe_start()
    assert not heart.is_thinking and not env.records(CALL)
    navigation.rest()
    navigation.observe(INCOMING, row)
    env.clock.advance(timedelta(minutes=2))
    await cycle(heart)
    assert navigation.current is not None and len(env.records(NOTE)) == 1


async def test_web_detachment_before_publication_withdraws_pending_result(env: MemoryEnv) -> None:
    heart = wake(env)
    heart.attach_channel("web", env.sent.append)
    env.people.ensure_user("阿明", [("terminal", "local"), ("web", "local")])
    env.timeline.append(
        "message",
        "网页经历",
        ActorType.USER,
        actor_id="local",
        visibility=VisibilityScope.USER_ONLY,
        metadata={"channel": "web", "trust": "verified_user"},
    )
    await heart.beat()
    await heart.wait_for_thought()
    heart.detach_channel("web")
    await heart._collect_finished_thought()
    assert len(env.records(CALL)) == 1
    assert not env.records(NOTE)


@pytest.mark.parametrize("focus", [True, False])
@pytest.mark.parametrize("stage", ["planner", "replyer", "adoption"])
@pytest.mark.parametrize("source", ["inbox", "fact", "agenda", "unrelated"])
async def test_reflection_note_revision(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, focus: bool, stage: str, source: str
) -> None:
    inbox = InboxStore(env.database, env.clock)
    env.people.ensure_user("阿明", [("terminal", "local"), ("qq", "201")])
    original = inbox.add(
        Perception(
            "qq",
            "201",
            "真实经历",
            VisibilityScope.USER_ONLY,
            TrustLevel.VERIFIED_USER,
            route=MessageRoute("100", "private", "201", "1"),
            source_message_id="1",
        )
    )
    assert original is not None
    inbox.read_latest_and_clear(original.conversation, limit=1, through=original.id)
    inbox.note_heard([original.id])
    heart = env.build(
        heartbeat=HeartbeatConfig(focus_working_memory_enabled=focus, shutdown_grace_seconds=0),
        inbox_store=inbox,
    )
    heart.attach_channel("qq", env.sent.append)
    heart.set_inbox_route_filter(lambda _: True)
    if not focus:
        rolling = WorkingMemory(env.timeline, heart._config)
        rolling.restore()
        rolling.note_nightly_reflection(heart._reflection.context)
        heart._conversation.context._working_memory = rolling
    agenda = AgendaStore(env.database, env.clock, AgendaConfig())
    agenda.open()
    monkeypatch.setattr(heart, "_agenda", agenda)
    item = agenda.add(1, "下周看书", due_at=None, source_record_id=None, feedback_id=None)
    assert item
    fact = MemorySource("aureus", "memory", "summary_facts", (7,))
    facts = [HistoricalMemory(fact, "喜欢读诗")]
    monkeypatch.setattr(env.index, "recent_reflection_material", lambda **kwargs: tuple(facts))
    material = heart._reflection._material()
    evidence = {
        i.key: i.version
        for i in material.select(env.clock.now(), 24)
        if source != "unrelated" or i.key.startswith("inbox:")
    }
    assert len(evidence) == (1 if source == "unrelated" else 3)
    note = "反思标记：认真倾听"
    heart._reflection._latest = env.timeline.append(
        NOTE,
        note,
        ActorType.ME,
        visibility=VisibilityScope.PRIVATE,
        metadata={"evidence": evidence},
    )

    def change() -> None:
        if source == "inbox":
            inbox.mark_recalled(original.conversation, "1")
        elif source == "agenda":
            assert agenda.finish(item.id, ItemStatus.DONE)
        else:
            facts[0] = HistoricalMemory(fact, "喜欢画画")
            if source == "unrelated":
                monkeypatch.setattr(heart, "_session_learning_enabled", lambda _: False)
                monkeypatch.setattr(heart, "_session_enabled", lambda key: key.platform != "qq")

    env.organs.keywords = None
    call = env.organs.call

    async def after_call(request: OrganRequest) -> OrganResponse:
        response = await call(request)
        if request.organ_id == stage:
            change()
        return response

    monkeypatch.setattr(env.organs, "call", after_call)
    try:
        heart.submit(INCOMING)
        await heart.beat()
        await heart.wait_for_thought()
        assert note in dialogue_text(env.organs.requests[0])
        assert not env.index.searches
        if stage == "adoption":
            change()
        await heart.beat()
        assert bool(env.sent) == (source == "unrelated")
        replies = [r for r in env.organs.requests if r.organ_id == "replyer"]
        assert len(replies) == int(stage != "planner" or source == "unrelated")
        if replies:
            assert note in dialogue_text(replies[0])
    finally:
        agenda.close()
