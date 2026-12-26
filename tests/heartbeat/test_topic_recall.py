"""Exercise D517 topic association against real retrieval and isolated fake organs."""

import asyncio
import json
from contextlib import suppress
from datetime import UTC, datetime, timedelta

import pytest

from aureus.common import HeartbeatConfig, ManualClock, MemoryConfig
from aureus.heartbeat import recall_impressions
from aureus.heartbeat.heuristic_recall import HeuristicRecallPrefetch
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.perception import MessageComponent, MessageRoute, Perception, TrustLevel
from aureus.heartbeat.recall_topics import topic_keywords
from aureus.memory import HistoricalMemory, MemorySource
from aureus.organs import OrganRequest, OrganResponse
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope
from tests.heartbeat.test_heuristic_recall import _prefetch_key, _record
from tests.heartbeat.test_recall_flow import MemoryEnv, _wait_for_prefetch
from tests.heartbeat.test_recall_flow import env as env
from tests.prompt_assertions import dialogue_text


def _clock() -> ManualClock:
    return ManualClock(datetime(2026, 12, 12, tzinfo=UTC))


@pytest.mark.asyncio
async def test_three_single_turns() -> None:
    clock = _clock()
    prefetch = HeuristicRecallPrefetch(clock)
    key = _prefetch_key("synthetic")
    config = MemoryConfig()
    calls: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        calls.append(request)
        return OrganResponse("fast_model", "合成话题")

    async def one(identifier: int) -> str | None:
        message = _record(identifier, f"商量行程 {identifier}")
        message.metadata.update(
            message_id=str(identifier),
            sender_name="小林",
            quoted_message_id="1" if identifier == 2 else None,
        )
        return await prefetch.impression(key, [message], config, lambda: True, call)

    for i in (1, 1, 2, 1, 2):
        assert await one(i) is None
    assert not calls
    assert await one(3) == "合成话题"
    [first] = calls
    material = json.loads(first.prompt.split("\n")[-1])
    rows = material["messages"]
    assert [row["id"] for row in rows] == ["M1", "M2", "M3"]
    assert rows[1]["quote"] == "M1"
    assert rows[0]["name"] == "小林" and rows[0]["time"]
    assert rows[1]["speaker"] == rows[0]["speaker"]
    clock.advance(timedelta(seconds=119))
    assert await one(4) == "合成话题"
    clock.advance(timedelta(seconds=1))
    assert await one(4) is None
    assert await one(5) is None
    assert await one(6) == "合成话题"
    assert len(calls) == 2
    window = prefetch.observe_messages(
        key, [_record(i, "继续规划行程") for i in range(7, 33)], clock.now()
    )
    assert (window.admitted, window.through, len(window.history)) == (32, 6, 20)
    window.observe_messages([_record(1, "翻页看到的第一条"), _record(4, "前三轮")], clock.now())
    assert window.admitted == 32


@pytest.mark.asyncio
async def test_timeout_obeys_attempt_boundary(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = _clock()
    prefetch = HeuristicRecallPrefetch(clock)
    config = MemoryConfig()
    key = _prefetch_key("synthetic")
    messages = tuple(_record(i, "行程规划") for i in range(1, 4))
    calls: list[OrganRequest] = []
    monkeypatch.setattr(recall_impressions, "DEFAULT_TIMEOUT_SECONDS", 0.1)

    async def call(request: OrganRequest) -> OrganResponse:
        calls.append(request)
        if len(calls) == 1:
            await asyncio.Event().wait()
        return OrganResponse("fast_model", "行程")

    async def attempt() -> str | None:
        return await prefetch.impression(key, messages, config, lambda: True, call)

    assert await attempt() is None
    window = prefetch.observe_messages(key, (), clock.now())
    assert window.through == 0 and window.started == clock.now()
    clock.advance(timedelta(seconds=29))
    assert await attempt() is None
    assert len(calls) == 1
    clock.advance(timedelta(seconds=1))
    assert await attempt() == "行程"
    assert len(calls) == 2 and window.through == 3


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change",
    (
        "compatible",
        "topic",
        "participant",
        "account",
        "edit",
        "withdraw",
        "permission",
        "navigation",
        "eviction",
        "clear",
    ),
)
async def test_cache_epoch(change: str) -> None:
    clock = _clock()
    prefetch = HeuristicRecallPrefetch(clock, max_conversations=1)
    key = _prefetch_key("synthetic")
    config = MemoryConfig()
    messages = tuple(_record(i, "行程规划") for i in range(1, 4))
    started = asyncio.Event()
    release = asyncio.Event()
    allowed = True
    valid = True
    calls = 0

    async def call(request: OrganRequest) -> OrganResponse:
        nonlocal calls
        calls += 1
        started.set()
        # Simulate a transport delivering a final answer after cancellation.
        with suppress(asyncio.CancelledError):
            await release.wait()
        return OrganResponse("fast_model", "行程")

    async def request(
        records: tuple[TimelineRecord, ...],
        *,
        terms: tuple[str, ...] = ("行程",),
        wait: bool = False,
    ) -> str | None:
        return await prefetch.impression(
            key,
            records,
            config,
            lambda: allowed,
            call,
            words=terms,
            current=lambda _: valid,
            wait=wait,
        )

    foreground = asyncio.create_task(request(messages, wait=True))
    await asyncio.wait_for(started.wait(), timeout=2)
    window = prefetch.observe_messages(key, (), clock.now())
    task = window.pending
    assert task and not task.done()
    foreground.cancel()
    with pytest.raises(asyncio.CancelledError):
        await foreground
    clock.advance(timedelta(seconds=4))
    last = _record(4, "行程还没定")
    if change == "topic":
        assert await request((_record(4, "想去观星"),), terms=("观星",)) is None
    elif change == "participant":
        await request((last.model_copy(update={"actor_id": "other"}),))
    elif change == "account":
        await request((last.model_copy(update={"metadata": {"person_id": 33}}),))
    elif change == "edit":
        await request((_record(2, "新的内容"),))
    elif change == "withdraw":
        valid = False
    elif change == "permission":
        allowed = False
    elif change == "navigation":
        prefetch.cancel_route(key[0])
    elif change == "eviction":
        prefetch.observe_messages(_prefetch_key("elsewhere"), (last,), clock.now())
    elif change == "clear":
        prefetch.cancel_all()
    else:
        assert await request((last,)) is None
        assert window.pending is task
    release.set()
    assert await task == ("行程" if change == "compatible" else None)
    assert calls == 1
    if change == "compatible":
        assert (window.through, window.admitted) == (3, 4)
        assert await request((last,)) == "行程"
        valid = False
        assert await request((last,)) is None
    else:
        assert window.successful is None


@pytest.mark.parametrize("ready", (True, False))
@pytest.mark.parametrize(
    ("content", "term"),
    (("又想烘焙了", "烘焙"), ("聊聊照片", "照片"), ("3D打印", "打印"), ("嗯嗯！", "")),
)
@pytest.mark.asyncio
async def test_direct_and_ready_association(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, ready: bool, content: str, term: str
) -> None:
    env.organs.keywords = None
    memory = f"谈过的{term}材料是青瓷片。"
    env.timeline.append("diary_written", memory, ActorType.ME)
    env.index_more()
    rig = env.build(MemoryConfig(heuristic_impression_enabled=False))
    if ready:
        _wait_for_prefetch(rig, monkeypatch)
    else:
        monkeypatch.setattr(rig._conversation.heuristic_prefetch, "start", lambda *_a, **_k: None)
    await env.exchange(rig, content=content)
    plan, reply = env.organs.requests
    assert plan.organ_id == "planner" and reply.organ_id == "replyer"
    assert (memory in dialogue_text(plan)) == bool(term)
    assert bool(env.index.searches) == bool(term)
    if term:
        assert any(term in word for word in env.index.searches[-1][0])


@pytest.mark.asyncio
async def test_current_actor_and_absent_named_person(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    env.organs.keywords = None
    user = env.people.find("terminal", "local")
    assert user
    records = [
        HistoricalMemory(
            MemorySource("test", "memory", "fact_claims", (i,)),
            f"小林骑车偏好{i}号山地车",
            person_key=f"aureus:{env.people.meet('qq', str(i), '小林').id}",
        )
        for i in range(1, 9)
    ]
    own = "我骑车主要用公路车。"
    records.append(
        HistoricalMemory(
            MemorySource("test", "memory", "fact_claims", (9,)), own, person_key=f"aureus:{user.id}"
        )
    )
    env.index.publish(records)
    rig = env.build(MemoryConfig(heuristic_impression_enabled=False))
    _wait_for_prefetch(rig, monkeypatch)
    await env.exchange(rig, content="骑车")
    plan = dialogue_text(env.organs.requests[0])
    assert own in plan and "山地车" in plan
    env.organs.requests.clear()
    await env.exchange(rig, content="我说过骑车吗？")
    plan = dialogue_text(env.organs.requests[0])
    assert own in plan and "山地车" not in plan


@pytest.mark.asyncio
async def test_topic_off_preserves_explicit_cue(env: MemoryEnv) -> None:
    env.organs.keywords = None
    text = "木卫二的冰层约定。"
    env.timeline.append("diary_written", text, ActorType.ME)
    env.index_more()
    rig = env.build(MemoryConfig(heuristic_topic_enabled=False, heuristic_impression_enabled=False))
    await env.exchange(rig, content="聊聊木卫二")
    assert not env.index.searches
    env.organs.requests.clear()
    await env.exchange(rig, content="还记得木卫二吗？")
    assert env.index.searches and text in dialogue_text(env.organs.requests[0])


def test_recent_quote_and_participants() -> None:
    earlier = _record(1, "青瓷")
    earlier.metadata.update(message_id="A", sender_name="卓依")
    newest = _record(2, "碗碟")
    newest.metadata.update(quoted_message_id="A", recall_mentions=("卓依",))
    terms = topic_keywords((earlier, newest))
    assert terms == ("碗碟", "卓依", "青瓷")


@pytest.mark.asyncio
async def test_late_generation_does_not_block_a_real_planning_turn(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    env.organs.keywords = None
    env.timeline.append("diary_written", "照片用黑白胶片", ActorType.ME)
    env.index_more()
    started = asyncio.Event()
    release = asyncio.Event()
    actual = env.organs.call
    requests: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        if request.context.get("task") == "memory_recall_impression":
            requests.append(request)
            started.set()
            await release.wait()
            return OrganResponse("fast_model", "黑白胶片")
        return await actual(request)

    monkeypatch.setattr(env.organs, "call", call)
    rig = env.build(MemoryConfig())
    rig._conversation.impression_allowed = lambda: True
    rig._conversation.has_fast_model = True
    for content in ("整理照片", "照片冲洗", "聊聊照片"):
        await asyncio.wait_for(env.exchange(rig, content=content), timeout=5)
    assert "黑白胶片" in dialogue_text(env.organs.requests[-2])
    await asyncio.wait_for(started.wait(), timeout=2)
    [query] = requests
    assert "整理照片" in query.prompt and "聊聊照片" in query.prompt
    key = ConversationKey("terminal", "", "local", "local"), VisibilityScope.USER_ONLY
    entry = rig._conversation.heuristic_prefetch.observe_messages(key, (), env.clock.now())
    task = entry.pending
    assert task and not task.done()
    env.clock.advance(timedelta(seconds=5))
    release.set()
    assert await task == "黑白胶片"
    assert entry.admitted == entry.through == 3


@pytest.mark.asyncio
async def test_natural_first_person_question_follows_each_qq_author(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    env.organs.keywords = None
    store = InboxStore(env.database, env.clock)
    rig = env.build(
        MemoryConfig(heuristic_impression_enabled=False),
        HeartbeatConfig(message_debounce_mode="off", split_reply_enabled=False),
        inbox_store=store,
    )
    rig.attach_channel("qq", env.sent.append)
    rig.set_inbox_route_filter(lambda _: True)
    _wait_for_prefetch(rig, monkeypatch)
    for i, (account, value) in enumerate(
        (("alice", "长笛"), ("bob", "大提琴"), ("other", "长号")), 1
    ):
        person = env.people.meet("qq", account, "小林")
        env.index.publish(
            [
                HistoricalMemory(
                    MemorySource("test", "memory", "fact_claims", (i,)),
                    f"小林的乐器是{value}",
                    person_key=f"aureus:{person.id}",
                )
            ]
        )
        if account == "other":
            continue
        message = store.add(
            Perception(
                "qq",
                account,
                "我的乐器是什么？",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "room", account),
                mentioned=True,
            )
        )
        assert message
        rig.on_inbox_message(message)
    await rig.beat()
    await rig.wait_for_thought()
    text = dialogue_text(env.organs.requests[0])
    assert "长笛" in text and "大提琴" in text and "长号" not in text


@pytest.mark.asyncio
async def test_forwarded_cue_never_becomes_authored_topic(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    env.organs.keywords = None
    rig = env.build(MemoryConfig())
    rig.attach_channel("qq", env.sent.append)
    _wait_for_prefetch(rig, monkeypatch)
    forwarded = "还记得我的旅途吗？"
    rig.submit(
        Perception(
            "qq",
            "alice",
            forwarded,
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("bot", "group", "room", "forward"),
            components=(MessageComponent("forward", 0, text=forwarded, forward_id="f"),),
            mentioned=True,
        )
    )
    await rig.beat()
    await rig.wait_for_thought()
    assert env.organs.requests and not env.index.searches
