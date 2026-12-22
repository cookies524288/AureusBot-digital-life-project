"""D440 keeps the current tool exchange, its private audit and later model inputs distinct."""

import json
from contextlib import closing
from functools import partial
from typing import Any

import pytest

from aureus.attention.focus_memory import FocusMemory
from aureus.common.sqlite import open_connection, write_transaction
from aureus.heartbeat.events import EVENT_TOOL_CALLED
from aureus.heartbeat.planner_tool_activity import make_record_tool
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from aureus.timeline import ActorType, VisibilityScope
from aureus.timeline.focus_memory import FocusMemoryStore
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.prompt_assertions import dialogue_text

pytestmark = pytest.mark.asyncio
_PRIVATE = "unverified-copy-7239"
_ORIGINAL = "unchanged shared experience"


@pytest.mark.parametrize(
    "name,arguments,status,expected",
    [
        (_PRIVATE, {}, "failed", "unknown_tool -> 失败"),
        ("subagent", {"task": _PRIVATE, "context_hint": _PRIVATE}, "completed", "subagent -> 成功"),
        (
            "subagent_status",
            {"task_id": "sa-27"},
            "completed",
            "subagent_status(task_id=sa-27) -> 成功",
        ),
        ("subagent_cancel", {"task_id": "sa-1" + _PRIVATE}, "failed", "subagent_cancel -> 失败"),
        (
            "query_memory",
            {"keywords": [_PRIVATE], "limit": 3},
            "completed",
            "query_memory(limit=3) -> 成功",
        ),
        (
            "reply",
            {"intent": _PRIVATE, "expression_intent": {"avoid": [_PRIVATE]}, "target_record_id": 9},
            "cancelled",
            "reply(target_record_id=9) -> 已取消",
        ),
        (
            "qq_list_conversations",
            {"kind": "group", "only_unread": True},
            "completed",
            "qq_list_conversations(kind=group, only_unread=true) -> 成功",
        ),
        (
            "scroll_page",
            {"direction": [_PRIVATE], _PRIVATE: 5, "limit": True, "only_unread": 4},
            "rejected",
            "scroll_page -> 已拒绝",
        ),
    ],
)
async def test_tool_audit_and_projection(
    env: MemoryEnv, name: str, arguments: dict[str, Any], status: str, expected: str
) -> None:
    heart = env.build()
    recorder = make_record_tool(
        partial(heart._conversation.planning._record_tool_activity, "scope"), name, arguments
    )
    await recorder(status, _PRIVATE)
    await recorder("completed", "duplicate")
    [event] = env.records(EVENT_TOOL_CALLED)
    assert event.visibility is VisibilityScope.PRIVATE
    assert _PRIVATE in event.content and event.metadata["status"] == status
    for key in arguments:
        assert f"{key}=" in event.content
    [activity] = heart.focus_memory_store.activities()
    assert activity["kind"] == "tool" and activity["summary"] == expected
    assert _PRIVATE not in str(await heart._focus_memory.tiered_context())


async def test_reopen_legacy_rows_and_compact_twice(env: MemoryEnv) -> None:
    timeline, now = env.timeline, env.clock.now()
    store = FocusMemoryStore(env.database)
    store.open()
    original = timeline.append("message", _ORIGINAL, ActorType.USER)
    audit = timeline.append(
        EVENT_TOOL_CALLED, _PRIVATE, ActorType.ME, visibility=VisibilityScope.PRIVATE
    )
    legacy = timeline.append(
        "working_memory_summary",
        _PRIVATE,
        ActorType.ME,
        metadata={"source": "focus", "revision": None},
    )
    store.archive_items([original.id, audit.id], legacy.id)
    store.add_activity("monologue", "ordinary thought", scope_label="other", now=now)
    with write_transaction(env.database, operation="test.legacy_activity") as conn:
        conn.executemany(
            "INSERT INTO working_memory_activity_log(timestamp, kind, summary) VALUES (?, ?, ?)",
            [(now.isoformat(), kind, _PRIVATE) for kind in ("tool", "tool_v0", "state")],
        )

    def reopen() -> FocusMemory:
        timeline.close()
        timeline.open()
        return FocusMemory(FocusMemoryStore(env.database), timeline)

    memory = reopen()
    summary, combined = await memory.context(1)
    assert summary == "" and _PRIVATE not in combined
    assert "ordinary thought" in combined and "请勿将私聊" in combined
    assert _PRIVATE not in str(await memory.tiered_context())
    prompts: list[dict[str, Any]] = []

    async def summarize(request: OrganRequest) -> OrganResponse:
        assert _PRIVATE not in request.prompt
        prompts.append(json.loads(request.prompt))
        return OrganResponse(request.organ_id, f"verified-{len(prompts)}")

    # No inbox exists. Its None revision still needs a first archive check on startup.
    assert await memory.compact(3, 1, now, summarize, ModelPreference.PREFERRED) == ()
    assert [row["content"] for row in prompts[0]["经历"]] == [_ORIGINAL]
    assert prompts[0]["旧摘要"] == "" and await memory.summary() == "verified-1"
    current = [timeline.append("message", f"later {i}", ActorType.USER) for i in range(3)]
    await memory.record_rule_items(current, reason="current", scope_label="local", now=now)
    memory = reopen()
    assert await memory.compact(3, 1, now, summarize, ModelPreference.PREFERRED) == tuple(
        current[:2]
    )
    assert len(prompts) == 2 and prompts[1]["旧摘要"] == "verified-1"
    assert "ordinary thought" in prompts[1]["自我轨迹"]
    assert await reopen().summary() == "verified-2"
    assert timeline.get(audit.id) == audit and timeline.get(legacy.id) == legacy
    with closing(open_connection(env.database)) as conn:
        assert (
            conn.execute(
                "SELECT summary FROM working_memory_activity_log WHERE kind='tool'"
            ).fetchone()[0]
            == _PRIVATE
        )


async def test_query_arguments_do_not_return_in_next_exchange(env: MemoryEnv) -> None:
    heart = env.build()
    env.organs.keywords = [_PRIVATE]
    env.organs.limit = 3
    await env.exchange(heart)
    assert any(_PRIVATE in words for words, _, _ in env.index.searches)
    assert any(_PRIVATE in row.content for row in env.records(EVENT_TOOL_CALLED))
    env.organs.keywords = None
    env.organs.requests.clear()
    await env.exchange(heart, content="unrelated")
    for request in env.organs.requests:
        assert _PRIVATE not in dialogue_text(request)
        assert "query_memory(limit=3) -> 成功" in dialogue_text(request)
