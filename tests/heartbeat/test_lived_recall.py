"""D499 civil-day recall and evidence carried through the real Planner loop."""

from contextlib import closing
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from aureus.common import BudgetCalendar, HeartbeatConfig, MemoryConfig
from aureus.common.sqlite import open_connection
from aureus.heartbeat.events import EVENT_PLANNING_INTERRUPTED
from aureus.heartbeat.planner_tools import PlannerToolOptions
from aureus.memory import HistoricalMemory, MemorySource
from aureus.memory.consolidation import reinforced_retention_weight
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from tests.heartbeat.test_planner_arguments import _validated
from tests.heartbeat.test_recall_continuation import _check_background_result, _history
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.heartbeat.test_recall_integrity import _enable_vectors
from tests.memory.test_lived_episodes import LivedRig

_STOP = ToolCall("stop", "end", {})


def _rig(env: MemoryEnv) -> LivedRig:
    return LivedRig(env.database, env.timeline, env.index, env.clock, env.findings)


def _query(**arguments: Any) -> ToolCall:
    return ToolCall("query_memory", "ask", {"kind": "lived", **arguments})


def _reinforced(env: MemoryEnv) -> dict[str, int]:
    with closing(open_connection(env.database)) as conn:
        return dict(conn.execute("SELECT item_key, reinforce_count FROM memory_reinforcement"))


@pytest.mark.parametrize(
    "arguments",
    [
        {},
        {"kind": "lived"},
        {"kind": "event", "keywords": ["小车"]},
        {"local_date": "2026-12-01", "keywords": ["小车"]},
        {"kind": "lived", "local_date": "2026-02-29"},
        {"kind": "lived", "local_date": "20261201"},
        {"kind": "lived", "local_date": "2026-2-1"},
        {"kind": "lived", "local_date": "2026-12-01", "keywords": []},
        {"kind": "lived", "local_date": "2026-12-01", "keywords": ["车"]},
        {"kind": "lived", "local_date": "2026-12-01", "limit": 21},
    ],
)
def test_invalid_lived_cues(arguments: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        _validated("query_memory", arguments, PlannerToolOptions(recall=True))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "zone,day,hours",
    [
        ("Asia/Shanghai", "2027-03-14", 24),
        ("America/New_York", "2027-03-14", 23),
        ("America/New_York", "2027-11-07", 25),
    ],
)
async def test_local_day_at_midnight(env: MemoryEnv, zone: str, day: str, hours: int) -> None:
    env.calendar = BudgetCalendar(ZoneInfo(zone))
    start = datetime.fromisoformat(day).replace(tzinfo=env.calendar.timezone).astimezone(UTC)
    end = start + timedelta(hours=hours)
    rig = _rig(env)
    for stamp, text in [
        (start - timedelta(microseconds=1), "上一天"),
        (start, "零点整"),
        (start + timedelta(hours=1), "四点之前"),
        (end - timedelta(microseconds=1), "末尾"),
        (end, "第二天"),
    ]:
        env.clock.advance(stamp - env.clock.now())
        rig.act("like", rig.observe(text, published_at="2025-01-01"))
    env.index_more()
    env.index.close()
    env.index.open()
    requests: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        action = _STOP if request.tool_history else _query(local_date=day)
        return OrganResponse(request.organ_id, "", tool_calls=(action,))

    env.organs.call = call
    await env.exchange(env.build(), content="你昨天做了什么？")
    initial, continued = requests
    [query] = [tool for tool in initial.tools if tool.name == "query_memory"]
    assert "lived" in query.description and day not in str(query.parameters)
    assert end.astimezone(env.calendar.timezone).date().isoformat() in initial.prompt
    text = _history(continued)
    assert day in text and "上一天" not in text and "第二天" not in text
    assert text.index("末尾") < text.index("四点之前") < text.index("零点整")
    [(terms, excluded, limit)] = env.index.searches
    assert terms == () and limit == 8 and excluded == (env.records("message")[-1].id,)


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [False, True])
async def test_lived_cues_through_adoption(env: MemoryEnv, change: bool) -> None:
    rig = _rig(env)
    rig.act("like", rig.observe("小车旧帖"))
    env.clock.advance(timedelta(days=1))
    like = rig.act("like", rig.observe("小车近况"))
    rig.act("comment", rig.observe("小车回复"), status="unconfirmed")
    rig.act("like", rig.observe("其他主题"))
    env.index_more()
    env.index.publish(
        [HistoricalMemory(MemorySource("fixture", "memory", "episodes", (1,)), "小车导入")]
    )
    requests: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        if request.context.get("task") != "plan":
            return OrganResponse(request.organ_id, "我点了赞。")
        if not request.tool_history:
            action = _query(local_date="2026-11-18", keywords="小车", limit=1)
        elif len(request.tool_history) == 1:
            action = ToolCall("query_memory", "mixed", {"keywords": ["小车"]})
        else:
            if change:
                rig.act("delete")
            action = ToolCall("reply", "done", {"monologue": "想起来了"})
        return OrganResponse(request.organ_id, "", tool_calls=(action,))

    env.organs.call = call
    await env.exchange(env.build(), content="你做了什么？")
    text = _history(requests[1])
    assert "小车近况" in text and "小车回复" not in text and "小车导入" not in text
    assert "其他主题" not in text and "小车旧帖" not in text
    combined = _history(requests[2])
    assert combined.count("小车近况") == 1 and "小车旧帖" in combined and "小车导入" in combined
    assert bool(env.sent) is not change
    assert bool(env.records(EVENT_PLANNING_INTERRUPTED)) is change
    assert bool(env.index.search(["小车近况"], (), 1)) is not change
    assert env.timeline.get(like.id) == like


@pytest.mark.asyncio
async def test_rehearsal_requires_dispatch(env: MemoryEnv, monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_vectors(env, monkeypatch)
    rig = _rig(env)
    a = rig.act("like", rig.observe("小车甲组"))
    b = rig.act("like", rig.observe("小车乙组"))
    env.index_more()
    keys = [f"timeline:{row.id}" for row in (a, b)]

    def weights() -> list[float]:
        hits = env.index.search(["小车"], (), 2, kind="lived")
        scores = env.index._recall_weights({hit.recall_key: hit for hit in hits if hit.recall_key})
        return [scores[key] for key in keys]

    assert weights() == [1, 1]
    env.clock.advance(timedelta(days=30))
    assert weights() == [0.5, 0.5]
    assert env.index.search(["小车"], (), 1, kind="lived")[0].record_id == b.id
    env.index.browse_text_resources("小车", "episodes", "", "", 0, 10)
    assert not _reinforced(env)

    async def call(request: OrganRequest) -> OrganResponse:
        action = _STOP if request.tool_history else _query(keywords=["甲组"])
        return OrganResponse(request.organ_id, "", tool_calls=(action,))

    env.organs.call = call
    await env.exchange(
        env.build(MemoryConfig(heuristic_recall_enabled=False, record_lived_episodes=False)),
        content="你做过什么？",
    )
    assert not env.sent and _reinforced(env) == {keys[0]: 1}
    assert weights() == [1, 0.5]
    env.clock.advance(timedelta(days=30))
    assert weights() == pytest.approx([2 ** (-30 / 45), 0.25])
    assert env.index.search(["小车"], (), 1, kind="lived")[0].record_id == a.id
    assert reinforced_retention_weight(86400 * 180, 0, 30, 180, 100) == 0.5


@pytest.mark.asyncio
@pytest.mark.parametrize("background", [False, True])
async def test_delegated_lived_query(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, background: bool
) -> None:
    _enable_vectors(env, monkeypatch)
    rig = _rig(env)
    rig.act("like", rig.observe("亲历过的小车"))
    env.index_more()
    heart = env.build(
        heartbeat=HeartbeatConfig(planner_subagent_async_enabled=background), subagent=True
    )
    child: list[OrganRequest] = []
    parent: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        if request.context.get("task") == "subagent":
            child.append(request)
            if request.tool_history:
                return OrganResponse(request.organ_id, "合成结论")
            action = _query(local_date="2026-11-17")
        else:
            parent.append(request)
            action = (
                ToolCall("subagent", "delegate", {"task": "检索记忆"})
                if len(parent) == 1
                else _STOP
            )
        return OrganResponse(request.organ_id, "", tool_calls=(action,))

    env.organs.call = call
    await env.exchange(heart, content="请查询资料")
    await _check_background_result(
        heart, parent, background=background, withdraw=False, conclusion="合成结论"
    )
    assert "亲历过的小车" in _history(child[1])
    assert not _reinforced(env)
