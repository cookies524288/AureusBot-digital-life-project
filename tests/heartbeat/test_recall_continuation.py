"""D401 checks across screen changes and delegated queries."""

import asyncio
from collections.abc import Sequence
from contextlib import closing

import pytest

from aureus.common import HeartbeatConfig
from aureus.common.sqlite import open_connection
from aureus.heartbeat import Heartbeat
from aureus.heartbeat.events import EVENT_TOOL_CALLED
from aureus.heartbeat.heartbeat_navigation import WEB_KEY
from aureus.heartbeat.memory_summary_source import WEB_PRIVATE_SCOPE
from aureus.memory import MemoryHit, MemorySource, SummaryScope
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.heartbeat.test_recall_integrity import _enable_vectors

pytestmark = pytest.mark.asyncio

_PROFILE = MemoryHit(
    None,
    None,
    "Person",
    "SyntheticBlueSalt",
    MemorySource("aureus", "people", "profile_summary", (2,)),
)
_SUMMARY = MemoryHit(
    None,
    None,
    "Summary",
    "SyntheticAmberSalt",
    MemorySource("aureus", "memory", "summary_deltas", (8,)),
)
_ENTER = {
    "platform": "web",
    "kind": "private",
    "recipient_id": WEB_KEY.recipient_id,
}
_QUERY = ToolCall("query_memory", "query", {"keywords": ["Salt"]})
_LEAVE = ToolCall("leave_conversation", "leave", {})
_STOP = ToolCall("stop", "end", {})


def _provide(
    env: MemoryEnv, heart: Heartbeat, monkeypatch: pytest.MonkeyPatch, hits: list[MemoryHit]
) -> None:
    async def retrieve(*args: object, **kwargs: object) -> list[MemoryHit]:
        return list(hits)

    def profiles(ids: Sequence[int] | None) -> list[tuple[int, str, str]]:
        return [(2, _PROFILE.actor_label, _PROFILE.text)] if _PROFILE in hits else []

    def summaries(current: Sequence[MemoryHit], scope: SummaryScope | None) -> list[MemoryHit]:
        assert scope == WEB_PRIVATE_SCOPE
        return [hit for hit in current if hit != _SUMMARY or hit in hits]

    monkeypatch.setattr(env.index, "_profile_summaries", profiles)
    monkeypatch.setattr(env.index, "recheck_summary_hits", summaries)
    monkeypatch.setattr(heart._conversation.recall, "_retrieve", retrieve)


def _history(request: OrganRequest) -> str:
    return "\n".join(result.content for step in request.tool_history for result in step.results)


@pytest.mark.parametrize("withdraw", ["none", "lobby", "conversation", "same_batch", "summary"])
async def test_navigation_revalidates_query_results(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, withdraw: str
) -> None:
    _enable_vectors(env, monkeypatch)
    heart = env.build(heartbeat=HeartbeatConfig(planner_max_rounds=8))
    heart.attach_channel("web", env.sent.append)
    hit = _SUMMARY if withdraw == "summary" else _PROFILE
    current = [hit]
    _provide(env, heart, monkeypatch, current)
    sequence: list[tuple[ToolCall, ...]] = [
        (ToolCall("enter_conversation", "first", _ENTER),),
        (_QUERY,),
        (_LEAVE,),
    ]
    if withdraw == "same_batch":
        sequence[1:] = [(_QUERY, _LEAVE)]
    sequence.extend([(ToolCall("enter_conversation", "second", _ENTER),), (_STOP,)])

    async def call(request: OrganRequest) -> OrganResponse:
        env.organs.requests.append(request)
        return OrganResponse(
            request.organ_id, "", tool_calls=sequence[len(env.organs.requests) - 1]
        )

    monkeypatch.setattr(env.organs, "call", call)
    heart._navigation.open_lobby("Synthetic navigation")
    for step in range(4):
        if (step == 2 and withdraw in ("lobby", "same_batch", "summary")) or (
            step == 3 and withdraw == "conversation"
        ):
            current.clear()
        await heart.beat()
        await heart.wait_for_thought()
        if not current:
            break
    requests = env.organs.requests
    expected = {
        "none": 5,
        "lobby": 3,
        "conversation": 4,
        "same_batch": 2,
        "summary": 3,
    }
    assert len(requests) == expected[withdraw]
    assert all(hit.text in _history(request) for request in requests[2:])
    with closing(open_connection(env.database)) as conn:
        counts = dict(conn.execute("SELECT item_key, reinforce_count FROM memory_reinforcement"))
        assert counts == ({} if withdraw == "same_batch" else {hit.recall_key: 1})


@pytest.mark.parametrize("withdraw", [False, True])
async def test_navigation_revalidates_paged_memory_before_read(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, withdraw: bool
) -> None:
    _enable_vectors(env, monkeypatch)
    heart = env.build(
        heartbeat=HeartbeatConfig(planner_max_rounds=8, tool_result_preview_chars=300)
    )
    heart.attach_channel("web", env.sent.append)
    first = MemoryHit(
        None,
        None,
        "Synthetic paragraph author",
        "A" * 180,
        MemorySource("sample", "memory", "paragraphs", (1,)),
    )
    hits = [first, _PROFILE]
    _provide(env, heart, monkeypatch, hits)
    calls = iter(
        [
            ToolCall("enter_conversation", "first", _ENTER),
            _QUERY,
            _LEAVE,
            ToolCall("enter_conversation", "second", _ENTER),
            ToolCall(
                "read_tool_result", "page", {"result_id": "result-1", "offset": 300, "limit": 500}
            ),
            _STOP,
        ]
    )

    async def call(request: OrganRequest) -> OrganResponse:
        env.organs.requests.append(request)
        action = next(calls)
        if withdraw and action.name == "read_tool_result":
            hits.remove(_PROFILE)
        return OrganResponse(request.organ_id, "", tool_calls=(action,))

    monkeypatch.setattr(env.organs, "call", call)
    heart._navigation.open_lobby("Synthetic page")
    for _ in range(4):
        await heart.beat()
        await heart.wait_for_thought()
    requests = env.organs.requests
    assert len(requests) == (5 if withdraw else 6)
    assert _PROFILE.text not in _history(requests[4])
    assert (_PROFILE.text in _history(requests[-1])) is not withdraw
    with closing(open_connection(env.database)) as conn:
        counts = dict(conn.execute("SELECT item_key, reinforce_count FROM memory_reinforcement"))
        expected = {first.recall_key: 1}
        if not withdraw:
            expected[_PROFILE.recall_key] = 1
        assert counts == expected


async def _check_background_result(
    heart: Heartbeat,
    requests: list[OrganRequest],
    *,
    background: bool,
    withdraw: bool,
    conclusion: str,
) -> None:
    manager = heart._subagent_manager
    assert (manager is not None) is background
    if manager is None:
        return
    async with asyncio.timeout(3):
        await asyncio.gather(*manager._tasks.values())
        # A fast child may already have triggered its callback on the last exchange beat.
        if heart._subagent_callbacks:
            await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
    [finished] = manager.snapshot()["recent"]
    assert finished["status"] == ("cancelled" if withdraw else "completed")
    assert not heart._subagent_callbacks
    # Revoking inherited jargon may also cancel the original Planner continuation.
    callbacks = [request for request in requests[1:] if not request.tool_history]
    assert len(callbacks) == int(not withdraw)
    if not withdraw:
        assert conclusion in callbacks[0].prompt


@pytest.mark.parametrize("background", [False, True])
@pytest.mark.parametrize("withdraw", [False, True])
async def test_delegated_queries_revalidate_before_repeating_results(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, background: bool, withdraw: bool
) -> None:
    heart = env.build(
        heartbeat=HeartbeatConfig(planner_subagent_async_enabled=background), subagent=True
    )
    profiles = [_PROFILE]
    _provide(env, heart, monkeypatch, profiles)
    child_calls: list[OrganRequest] = []
    parent_calls: list[OrganRequest] = []
    conclusion = "合成结论"

    async def call(request: OrganRequest) -> OrganResponse:
        if request.context.get("task") == "subagent":
            child_calls.append(request)
            if len(child_calls) == 1:
                action = _QUERY
            elif len(child_calls) == 2:
                if withdraw:
                    profiles.clear()
                action = ToolCall("tool_search", "search", {"query": "memory"})
            else:
                return OrganResponse(request.organ_id, conclusion)
        else:
            parent_calls.append(request)
            action = (
                ToolCall("subagent", "delegate", {"task": "检索记忆"})
                if len(parent_calls) == 1
                else _STOP
            )
        return OrganResponse(request.organ_id, "", tool_calls=(action,))

    monkeypatch.setattr(env.organs, "call", call)
    await env.exchange(heart, content="请查询资料")
    await _check_background_result(
        heart, parent_calls, background=background, withdraw=withdraw, conclusion=conclusion
    )
    assert len(child_calls) == (2 if withdraw else 3)
    assert _PROFILE.text in _history(child_calls[1])
    if not withdraw:
        assert _PROFILE.text in _history(child_calls[2])
    if not background:
        [event] = [
            row for row in env.records(EVENT_TOOL_CALLED) if row.metadata["tool"] == "subagent"
        ]
        assert event.metadata["status"] == ("cancelled" if withdraw else "completed")
