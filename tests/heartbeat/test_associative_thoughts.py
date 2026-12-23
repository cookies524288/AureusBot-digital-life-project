"""D375 假时钟、临时词库与真实独白写入路径。"""

import asyncio
import inspect
from datetime import timedelta
from pathlib import Path
from random import Random
from unittest.mock import Mock

import pytest

from aureus.agenda.open_loops import OpenLoopDraft, OpenLoopStore
from aureus.common import HeartbeatConfig
from aureus.heartbeat import association_material as material
from aureus.heartbeat import thought_slot
from aureus.heartbeat.associative_thoughts import TASK, suggestion
from aureus.heartbeat.conversation_round import _Thought, _ThoughtOutcome
from aureus.heartbeat.events import EVENT_INNER_MONOLOGUE
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.monologue import GlobalMonologueBuffer
from aureus.heartbeat.navigation_context import lobby_context
from aureus.heartbeat.open_loop_runtime import OpenLoopRuntime
from aureus.memory import LanguageKind, LanguageStore, parse_delta
from aureus.memory.language_store import LanguageContent
from aureus.organs import ModelPreference, OrganRequest, OrganResponse, ToolCall
from tests.agenda.test_open_loops import database as database
from tests.heartbeat.test_initiative_flow import Env
from tests.heartbeat.test_initiative_flow import env as env
from tests.heartbeat.test_judging_flow import Rig as HeartbeatRig
from tests.heartbeat.test_memory_summary import Rig, _answer
from tests.heartbeat.test_memory_summary import rig as rig


def test_pairs_respect_origin_and_prefer_different_topics() -> None:
    group = ConversationKey("qq", "100", "group", "300")
    private = ConversationKey("qq", "100", "private", "301")
    first = material.Material("a", "刚买的新键盘", group, frozenset({"1"}))
    overlap = material.Material("b", "同源消息", group, frozenset({"1"}))
    alike = material.Material("c", "那个新键盘如何？", group)
    other = material.Material("d", "坐船游湖", None)
    secret = material.Material("e", "私聊消息", private)
    assert material.choose_pair([first, secret, overlap], (), Random(7)) is None
    result = material.choose_pair([first, alike, other], (), Random(7))
    assert result and other in result
    assert (
        material.choose_pair([first, other], [material.pair_key(first, other)], Random(7)) is None
    )


def test_suggestion_preserves_unstructured_text() -> None:
    text = "好巧，像我昨天读到的那句诗。\n再想想。"
    response = OrganResponse(
        "planner",
        text,
        tool_calls=(
            ToolCall("remember_conversation_wish", "wish", {"intent": [], "importance": "?"}),
        ),
    )
    assert suggestion(response).thought == text
    assert suggestion(response).intent is None
    assert suggestion(OrganResponse("planner", "  ")).thought == ""


@pytest.mark.asyncio
async def test_fact_selection_and_profile_lookup(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    rig.index.summary_scope_allowed = rig.source.allows_scope
    rig.index.summary_person_for_claim = lambda *_: 17
    rig.add("m1", "我住在晴桂巷。")
    rig.add("m2", "合成上下文")
    window = rig.window()
    delta = parse_delta(_answer("晴桂巷", "我住在晴桂巷。"), window)
    assert await rig.index.async_commit_summary(window, delta, rig.source.check_window)
    [fact] = rig.index.association_material(Random(1), 32)
    selected = material.memory_material(fact)
    assert selected and selected.person_id == 17 and selected.scope == rig.key
    host = Mock()
    host._memory.index = rig.index
    host._clock = rig.clock
    host._people.profile_recall.visible_profile_sections.return_value = ["喜欢园艺"]
    assert "喜欢园艺" in material.profile_context(host, (selected, selected), rig.key)
    host._people.profile_recall.visible_profile_sections.assert_called_once()
    assert material.pair_current(host, (selected, selected))
    rig.index.summary_scope_allowed = lambda _: False
    assert not material.pair_current(host, (selected, selected))


def _association_harness(
    env: Env, database: Path
) -> tuple[HeartbeatRig, LanguageStore, ConversationKey, str]:
    harness = env.build(heartbeat=HeartbeatConfig(lobby_idle_wakeup_minutes=0))
    host = harness.heartbeat
    language = LanguageStore(database, clock=env.clock)
    language.open()
    host._language = language
    route = ConversationKey("qq", "100", "group", "300")
    host.attach_channel("qq", harness.sent.append)
    host.update_available_organs(frozenset({"planner"}))
    key = language.add_entry(
        LanguageKind.JARGON,
        LanguageContent("钓星星", "看星图"),
        origin_scope=route.language_scope_key(),
        recorded_at=env.clock.now(),
    )
    language.add_entry(LanguageKind.JARGON, LanguageContent("扣帽子", "帽子收藏"))
    return harness, language, route, key


@pytest.mark.asyncio
async def test_beat_keeps_association_until_collection(
    env: Env, database: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness, _, _, _ = _association_harness(env, database)
    host = harness.heartbeat
    entered = asyncio.Event()
    release = asyncio.Event()

    async def planner(request: OrganRequest) -> OrganResponse:
        assert request.context["task"] == "associative_thought"
        entered.set()
        await release.wait()
        return OrganResponse("planner", "帽檐下也能看星星。")

    attempted = asyncio.Event()

    async def competing_work() -> _ThoughtOutcome:
        attempted.set()
        return _ThoughtOutcome()

    def assert_occupied(original: _Thought) -> None:
        rejected = competing_work()
        with pytest.raises(RuntimeError, match="思考槽已占用"):
            thought_slot.start(host, rejected, name="competing", strategy=original.strategy)
        assert inspect.getcoroutinestate(rejected) == inspect.CORO_CLOSED
        assert host._thought is original

    monkeypatch.setattr(env.organs, "call", planner)
    try:
        await host.beat()
        await asyncio.wait_for(entered.wait(), timeout=5)
        thought = host._thought
        assert thought is not None and thought.task.get_name() == TASK
        assert not thought.task.done()
        assert_occupied(thought)
        host._wake.clear()
        release.set()
        await asyncio.wait_for(host._wake.wait(), timeout=5)
        assert thought.task.done()
        assert_occupied(thought)
    finally:
        release.set()
        await asyncio.wait_for(host.wait_for_thought(), timeout=5)

    [idea] = harness.records(EVENT_INNER_MONOLOGUE)
    assert idea.content == "帽檐下也能看星星。"
    await host.beat()
    assert not host.is_thinking
    assert not attempted.is_set()
    assert harness.records(EVENT_INNER_MONOLOGUE) == [idea]


@pytest.mark.asyncio
async def test_beat_writes_scoped_monologue_and_wish(
    env: Env, database: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness, language, route, key = _association_harness(env, database)
    host = harness.heartbeat
    store = OpenLoopStore(database, env.clock)
    host._open_loop_runtime.store = store
    requests = []

    async def planner(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse(
            "planner",
            "帽檐下也能看星星。",
            tool_calls=(
                ToolCall(
                    "remember_conversation_wish",
                    "wish",
                    {"intent": "想问", "wish": "问星图画好了吗", "importance": 5},
                ),
            ),
        )

    monkeypatch.setattr(env.organs, "call", planner)
    await host.beat()
    await host.wait_for_thought()
    await host.beat()
    [request] = requests
    assert request.model_preference == ModelPreference.CHEAPEST
    assert "钓星星" in request.prompt and "扣帽子" in request.prompt
    [idea] = harness.records(EVENT_INNER_MONOLOGUE)
    [item] = store.list_active(all_scopes=True)
    assert item.thought_record_id == idea.id and item.importance == 5 and item.intent == "ask"
    assert item.target_scope == idea.metadata["target_scope"] == route.language_scope_key()
    recovered = GlobalMonologueBuffer()
    recovered.restore(harness.timeline, env.clock.now(), max_age_seconds=7200)
    assert idea.content in recovered.format_for_replyer(
        env.clock.now(), max_age_seconds=7200, scope=route.language_scope_key()
    )
    # D432: no cross-session memory isolation; monologues appear in buffer and lobby self-timeline.
    assert idea.content in recovered.format_for_replyer(env.clock.now(), max_age_seconds=7200)
    identity, lobby_text, _ = await lobby_context(host, env.clock.now())
    assert idea.content in lobby_text
    assert "请勿将私聊或其他会话中的隐私内容泄露到当前会话" in identity
    env.clock.advance(timedelta(minutes=1))
    host._associations.maybe_start(host)
    assert host._thought is None

    await host._associations.run(host)
    assert len(requests) == 1
    env.clock.advance(timedelta(hours=7))
    await host._associations.run(host)
    assert len(requests) == 2 and len(harness.records(EVENT_INNER_MONOLOGUE)) == 2
    assert len(store.list_active(all_scopes=True)) == 1

    async def revoke(request: OrganRequest) -> OrganResponse:
        assert language.update_entry(LanguageKind.JARGON, key, None, False)
        return OrganResponse("planner", "被撤回的素材")

    env.clock.advance(timedelta(hours=7))
    monkeypatch.setattr(env.organs, "call", revoke)
    await host._associations.run(host)
    assert len(harness.records(EVENT_INNER_MONOLOGUE)) == 2
    host._config = host._config.model_copy(update={"associative_thoughts_enabled": False})
    host._associations.maybe_start(host)
    assert host._thought is None


@pytest.mark.asyncio
@pytest.mark.parametrize("shared_scope", [False, True])
async def test_unknown_origin_thought_survives_as_internal_only(
    env: Env,
    database,
    monkeypatch: pytest.MonkeyPatch,
    shared_scope: bool,
) -> None:
    harness = env.build(heartbeat=HeartbeatConfig(lobby_idle_wakeup_minutes=0))
    host = harness.heartbeat
    store = OpenLoopStore(database, env.clock)
    host._open_loop_runtime.store = store
    group = ConversationKey("qq", "100", "group", "300")
    host.attach_channel("qq", harness.sent.append)
    scope = group if shared_scope else None
    pool = [
        material.Material("old", "合成旧素材", None, internal_only=True),
        material.Material("other", "合成望远镜", scope),
    ]
    monkeypatch.setattr(material, "materials", lambda *_: pool)
    monkeypatch.setattr(material, "pair_current", lambda *_: True)
    text = "我想起了合成旧素材。"

    async def planner(request: OrganRequest) -> OrganResponse:
        assert "合成旧素材" in request.prompt
        return OrganResponse(
            "planner",
            text,
            tool_calls=(
                ToolCall(
                    "remember_conversation_wish",
                    "wish",
                    {"intent": "想说", "wish": "聊聊望远镜"},
                ),
            ),
        )

    monkeypatch.setattr(env.organs, "call", planner)
    await host._associations.run(host)
    [idea] = harness.records(EVENT_INNER_MONOLOGUE)
    assert idea.content == text and idea.metadata["internal_only"]
    recent = GlobalMonologueBuffer()
    recent.restore(harness.timeline, env.clock.now(), max_age_seconds=7200)
    runtime = OpenLoopRuntime(OpenLoopStore(database, env.clock))
    [item] = store.list_active(all_scopes=True)
    assert item.internal_only and item.thought_record_id == idea.id
    public = store.add(
        OpenLoopDraft(
            item.title,
            item.kind,
            item.source,
            intent=item.intent,
            target_scope=item.target_scope,
            thought_record_id=48,
        )
    )
    assert public and public.id != item.id
    private = ConversationKey("qq", "100", "private", "400")
    for session in (None, group.language_scope_key(), private.language_scope_key()):
        assert not recent.format_for_replyer(env.clock.now(), max_age_seconds=7200, scope=session)
        assert item.id not in {row.id for row in await runtime.scoped(session, all_scopes=True)}
        assert not store.close(item.id, "done", scope=session)
    assert text not in (await lobby_context(host, env.clock.now()))[1]
    assert item.id not in {row.id for row in await runtime.scoped(None, lobby=True)}
    observed = await runtime.overview(lambda _: True)
    assert next(row for row in observed if row["id"] == item.id)["target"] == "仅供自己回想"
    if shared_scope:
        assert await runtime.overview(lambda _: False) == []
