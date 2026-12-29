"""T5: Planner and delegated filters use real People, Memory and local calendar bounds."""

from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from aureus.common import BudgetCalendar, HeartbeatConfig
from aureus.heartbeat.memory_query import MemoryQueryRejectedError, resolve_person
from aureus.heartbeat.perception import TrustLevel
from aureus.heartbeat.planner_tools import PlannerToolOptions
from aureus.memory import HistoricalMemory, MemoryGraphEvidence, MemoryGraphSource, MemorySource
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope
from tests.heartbeat.test_lived_recall import _rig
from tests.heartbeat.test_planner_arguments import _validated
from tests.heartbeat.test_recall_continuation import _check_background_result, _history
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.heartbeat.test_recall_integrity import _enable_vectors

_STOP = ToolCall("stop", "end", {})


@pytest.mark.parametrize(
    "filters",
    [
        {"person": " "},
        {"person": "甲" * 65},
        {"person": {"account": "fake"}},
        {"kind": "episode"},
        {"kind": "episode", "local_date": "2027-01-01", "keywords": "车展"},
        {"from_date": "2027-02-29"},
        {"from_date": "20261201"},
        {"before_date": "9999-12-31"},
        {"from_date": "0001-01-01"},
        {"from_date": "2027-01-01", "before_date": "2026-12-31"},
        {"from_date": "2027-01-01", "before_date": "2027-01-01"},
        {"kind": "lived", "local_date": "2027-01-01", "before_date": "2027-01-02"},
        {"kind": "lived", "local_date": "2027-01-01", "from_date": "2027-01-01"},
    ],
)
def test_invalid_constraints_do_not_broaden_the_query(filters: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        _validated("query_memory", filters, PlannerToolOptions(recall=True))


@pytest.mark.asyncio
@pytest.mark.parametrize("day,hours", [("2027-03-14", 23), ("2027-11-07", 25)])
@pytest.mark.parametrize("where", ["planner", "delegated", "background"])
@pytest.mark.parametrize("episode", [False, True])
async def test_filtered_query_memory(
    env: MemoryEnv, day: str, hours: int, where: str, episode: bool
) -> None:
    env.calendar = BudgetCalendar(ZoneInfo("America/New_York"))
    start = datetime.fromisoformat(day).replace(tzinfo=env.calendar.timezone).astimezone(UTC)
    end = start + timedelta(hours=hours)
    actor = env.people.meet("qq", "a", "合成青")
    other = env.people.meet("qq", "b", "合成蓝")
    key = f"aureus:{actor.id}"
    env.index.publish(
        [
            HistoricalMemory(
                MemorySource("sample", "memory", "episodes" if episode else "paragraphs", (index,)),
                "木卫二" + label,
                person_key=person,
                recorded_at=stamp,
            )
            for index, (stamp, label, person) in enumerate(
                [
                    (start - timedelta(seconds=1), "过早", key),
                    (start, "零点", key),
                    (end - timedelta(seconds=1), "末尾", key),
                    (end, "过晚", key),
                    (None, "无日期", key),
                    (start, "竞争者", f"aureus:{other.id}"),
                ],
                1,
            )
        ]
    )
    if episode:
        env.index.publish(
            [
                HistoricalMemory(
                    MemorySource("sample", "memory", "paragraphs", (7,)),
                    "木卫二同日其他段落",
                    person_key=key,
                    recorded_at=start,
                )
            ]
        )
    background = where == "background"
    heart = env.build(
        heartbeat=HeartbeatConfig(planner_subagent_async_enabled=background),
        subagent=where != "planner",
    )
    parent: list[OrganRequest] = []
    child: list[OrganRequest] = []
    query = ToolCall(
        "query_memory",
        "filter",
        {
            "person": "合成青",
            **({"kind": "episode"} if episode else {}),
            "keywords": "木卫二",
            "from_date": day,
            "before_date": end.astimezone(env.calendar.timezone).date().isoformat(),
        },
    )

    async def call(request: OrganRequest) -> OrganResponse:
        if request.context.get("task") == "subagent":
            child.append(request)
            if request.tool_history:
                return OrganResponse(request.organ_id, "合成结论")
            action = query
        else:
            parent.append(request)
            action = (
                _STOP
                if len(parent) > 1
                else query
                if where == "planner"
                else ToolCall("subagent", "delegation", {"task": "查找合成资料"})
            )
        return OrganResponse(request.organ_id, "", tool_calls=(action,))

    env.organs.call = call
    await env.exchange(heart, content="请查询资料")
    if where != "planner":
        await _check_background_result(
            heart, parent, background=background, withdraw=False, conclusion="合成结论"
        )
    first, continued = child if child else parent
    [tool] = [entry for entry in first.tools if entry.name == "query_memory"]
    assert {"person", "from_date", "before_date"} <= tool.parameters["properties"].keys()
    result = _history(continued)
    assert "零点" in result and "末尾" in result and day in result and "合成青" in result
    assert all(label not in result for label in ("过早", "过晚", "无日期", "竞争者"))
    if episode:
        assert "会话事件和导入经历" in result and "同日其他段落" not in result


@pytest.mark.asyncio
async def test_first_person_episode_query_uses_only_the_speaker(env: MemoryEnv) -> None:
    other = env.people.meet("qq", "friend", "同名")
    env.index.publish(
        [
            HistoricalMemory(
                MemorySource("sample", "memory", "episodes", (i,)),
                "木卫二" + label,
                person_key=f"aureus:{identifier}",
            )
            for i, (identifier, label) in enumerate(((1, "本人活动"), (other.id, "旁人活动")), 1)
        ]
    )
    requests: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        action = (
            _STOP
            if request.tool_history
            else ToolCall("query_memory", "scope", {"kind": "episode", "keywords": "木卫二"})
        )
        return OrganResponse(request.organ_id, "", tool_calls=(action,))

    env.organs.call = call
    await env.exchange(env.build(), content="还记得我说过的木卫二吗？")
    result = _history(requests[1])
    assert "本人活动" in result and "旁人活动" not in result


@pytest.mark.asyncio
@pytest.mark.parametrize("person", ["同名", "未知", "候选记录 555", "aureus:1"])
async def test_rejected_person_makes_no_search(env: MemoryEnv, person: str) -> None:
    env.people.meet("qq", "a", "同名")
    env.people.meet("qq", "b", "同名")
    requests: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        action = (
            _STOP if request.tool_history else ToolCall("query_memory", "scope", {"person": person})
        )
        return OrganResponse(request.organ_id, "", tool_calls=(action,))

    env.organs.call = call
    await env.exchange(env.build(), content="请查询资料")
    assert "无法唯一确认人物" in _history(requests[1]) and not env.index.searches


@pytest.mark.asyncio
async def test_lived_intersection_excludes_unattributed_event(env: MemoryEnv) -> None:
    lived = _rig(env)
    lived.act("like", lived.observe("小车已装好"))
    env.index_more()
    assert env.index.search(["小车"], (), 2, kind="lived")
    requests: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        action = (
            _STOP
            if request.tool_history
            else ToolCall(
                "query_memory", "scope", {"person": "阿明", "kind": "lived", "keywords": ["小车"]}
            )
        )
        return OrganResponse(request.organ_id, "", tool_calls=(action,))

    env.organs.call = call
    await env.exchange(env.build(), content="请查询资料")
    result = _history(requests[1])
    assert "小车已装好" not in result and "命中：0 条" in result


@pytest.mark.asyncio
async def test_person_reference_cannot_move_a_first_person_question(env: MemoryEnv) -> None:
    def incoming(identifier: int, content: str) -> TimelineRecord:
        person = env.people.meet("qq", str(identifier), "同名")
        return TimelineRecord(
            id=identifier,
            timestamp=env.clock.now(),
            actor_type=ActorType.PERSON,
            actor_id=str(identifier),
            event_type="message",
            content=content,
            visibility=VisibilityScope.GROUP,
            metadata={
                "channel": "qq",
                "trust": TrustLevel.VERIFIED_CONTACT,
                "person_id": person.id,
            },
        )

    questions = [incoming(1, "你记得我喜欢什么吗？"), incoming(2, "你好")]
    actual = resolve_person(env.people, "候选记录 1", questions)
    actual.check_questions(questions)
    assert actual.speaker == ("1", (1,))
    with pytest.raises(MemoryQueryRejectedError):
        resolve_person(env.people, "候选记录 2", questions).check_questions(questions)
    with pytest.raises(MemoryQueryRejectedError):
        resolve_person(env.people, "同名", questions)
    assert resolve_person(env.people, "阿明", ()).check_questions(()) is None


@pytest.mark.asyncio
async def test_query_graph_constrains_the_edge_and_its_evidence_before_clipping(
    env: MemoryEnv,
) -> None:
    actor = env.people.meet("qq", "owner", "合成青")
    key = f"aureus:{actor.id}"
    start = datetime(2027, 2, 15, tzinfo=UTC)
    end = start + timedelta(days=1)
    env.calendar = BudgetCalendar(UTC)
    left, right = (MemorySource("graph", "memory", "entities", (i,)) for i in (1, 2))
    records = [HistoricalMemory(left, "实体甲"), HistoricalMemory(right, "实体乙")]
    graph = [
        MemoryGraphSource(left, "entity", "active", name="月光岛"),
        MemoryGraphSource(right, "entity", "active", name="海港"),
    ]
    for number, (owner, when, proof_owner, proof_when) in enumerate(
        (
            (key, None, key, start),
            (key, end, key, start),
            (None, start, key, start),
            ("aureus:999", start, key, start),
            (key, start, None, start),
            (key, start, key, None),
            (key, start, key, end),
            (key, start, key, start),
        )
    ):
        edge = MemorySource("graph", "memory", "relations", (number,))
        proof = MemorySource("graph", "memory", "paragraphs", (number,))
        records.extend(
            (
                HistoricalMemory(edge, "原关系", person_key=owner, recorded_at=when),
                HistoricalMemory(
                    proof, f"合成原件{number}", person_key=proof_owner, recorded_at=proof_when
                ),
            )
        )
        graph.append(
            MemoryGraphSource(
                edge,
                "relation",
                "active",
                subject_source=left,
                object_source=right,
                predicate=f"行程{number}",
                evidence=(MemoryGraphEvidence("proof", proof),),
            )
        )
    env.index.publish(records, snapshot=("graph", "projected"), graph_sources=graph)
    assert env.index.search_graph_recall(["月光岛"], 1)[0].text.endswith("合成原件0")
    [match] = env.index.search_graph_recall(
        ["月光岛"], 1, person_keys=(key,), since=start, before=end
    )
    assert "行程7" in match.text and match.owner_key == key and match.recorded_at == start
    assert env.index.recheck_resource_hits([match]) == [match]
    bot = env.build()
    requests: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        action = (
            _STOP
            if request.tool_history
            else ToolCall(
                "query_memory",
                "graph",
                {
                    "person": "合成青",
                    "keywords": "月光岛",
                    "from_date": "2027-02-15",
                    "before_date": "2027-02-16",
                    "limit": 1,
                },
            )
        )
        return OrganResponse(request.organ_id, "", tool_calls=(action,))

    env.organs.call = call
    await env.exchange(bot, content="请查询资料")
    result = _history(requests[1])
    assert "行程7" in result and "合成原件7" in result and "行程0" not in result


@pytest.mark.asyncio
async def test_vector_only_query_honors_verified_person_and_time_before_limit(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_vectors(env, monkeypatch)
    env.calendar = BudgetCalendar(UTC)
    actor = env.people.meet("qq", "owner", "合成青")
    key = f"aureus:{actor.id}"
    start = datetime(2027, 2, 15, tzinfo=UTC)
    env.index.publish(
        [
            HistoricalMemory(
                MemorySource("vector", "memory", "paragraphs", (i,)),
                "向量资料" + str(i),
                person_key=owner,
                recorded_at=stamp,
            )
            for i, (owner, stamp) in enumerate(
                (
                    (None, start),
                    (key, None),
                    (key, start - timedelta(seconds=1)),
                    (key, start + timedelta(days=1)),
                    (key, start),
                )
            )
        ]
    )
    batch = env.index.knowledge_missing("synthetic")
    assert len(batch) == 5
    await env.index.publish_knowledge_vectors(
        "synthetic",
        batch,
        [(0.9, 0.1) if item.memory.text == "向量资料4" else (1.0, 0.0) for item in batch],
    )
    bot = env.build()
    bot.update_available_organs(
        frozenset({"planner", "replyer", "text_embedding"}), text_spaces=((0, "synthetic"),)
    )
    requests: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        if request.organ_id == "text_embedding":
            return OrganResponse(
                request.organ_id,
                "",
                metadata={"embedding_space": "synthetic"},
                embeddings=((1.0, 0.0),),
            )
        requests.append(request)
        action = (
            _STOP
            if request.tool_history
            else ToolCall(
                "query_memory",
                "vector",
                {
                    "person": "合成青",
                    "keywords": "同义词",
                    "from_date": "2027-02-15",
                    "before_date": "2027-02-16",
                    "limit": 1,
                },
            )
        )
        return OrganResponse(request.organ_id, "", tool_calls=(action,))

    env.organs.call = call
    await env.exchange(bot, content="请查询资料")
    result = _history(requests[1])
    assert "向量资料4" in result and all(f"向量资料{i}" not in result for i in range(4))
