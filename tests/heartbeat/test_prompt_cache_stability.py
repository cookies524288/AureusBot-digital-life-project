"""Tests for prompt-cache prefix stability across turns, speakers, and tool loops (D434)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from aureus.attention.focus_memory import FocusMemory
from aureus.heartbeat.context import (
    PlanSections,
    ReplyIntent,
    build_contact_context,
    build_identity_context,
    build_plan_prompt,
    build_plan_static_instructions,
    build_reply_request,
)
from aureus.heartbeat.conversation_delivery import _review_reason
from aureus.heartbeat.planner_tool_catalog import PlannerToolOptions, planner_tools
from aureus.heartbeat.qq_native_tools import QQ_NATIVE_TOOLS
from aureus.identity import Identity
from aureus.organs import OrganRequest, assemble_messages
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope
from aureus.timeline.focus_memory import FocusMemoryStore
from aureus.timeline.models import TimelineRecord

NOW = datetime(2026, 12, 19, 4, 0, tzinfo=UTC)


def _identity() -> Identity:
    return Identity.model_validate(
        {
            "facts": {
                "name": "小绿",
                "alias_names": ["阿绿"],
                "gender": "",
                "birthday": "2008-11-17",
            },
            "user": {"name": "阿明"},
            "persona": {
                "immutable": "温和，好奇。",
                "mutable": "最近喜欢看星图。",
                "behavior_style": "先听再说。",
                "expression_style": "句子短。",
            },
        }
    )


def _msg(record_id: int, actor: ActorType, text: str, seconds: int = 0) -> TimelineRecord:
    return TimelineRecord(
        id=record_id,
        timestamp=NOW + timedelta(seconds=seconds),
        actor_type=actor,
        actor_id="qq:100" if actor is ActorType.PERSON else "",
        event_type="message",
        content=text,
        visibility=VisibilityScope.GROUP,
    )


def _schema_map(options: PlannerToolOptions) -> dict[str, dict[str, Any]]:
    return {
        tool.name: tool.definition(with_monologue=True, with_judgment=True).parameters
        for tool in planner_tools(options, slimming=True)
    }


def test_planner_tool_schemas_are_identical_across_target_and_open_loop_ids() -> None:
    turn1_options = PlannerToolOptions(target_record_ids=(101,), open_loop_ids=(1,))
    turn2_options = PlannerToolOptions(target_record_ids=(205, 206), open_loop_ids=(2, 3))

    turn1 = _schema_map(turn1_options)
    turn2 = _schema_map(turn2_options)
    assert json.dumps(turn1, sort_keys=True, ensure_ascii=False) == json.dumps(
        turn2, sort_keys=True, ensure_ascii=False
    )
    reply_props = turn1["reply"]["properties"]
    assert "enum" not in reply_props["target_record_id"]
    assert reply_props["target_record_id"].get("default") is None
    assert "enum" not in reply_props["open_loop_id"]

    # Runtime validation still enforces membership and single-target fallback.
    single_reply = next(t for t in planner_tools(turn1_options, slimming=True) if t.name == "reply")
    omitted = single_reply.arguments.model_validate({"monologue": "好呀"})
    plan = single_reply.handle(omitted)
    assert plan is not None and plan.target_record_id == 101  # type: ignore[union-attr]

    bad = single_reply.arguments.model_validate({"monologue": "好呀", "target_record_id": 999})
    assert single_reply.handle(bad) is None

    multi_reply = next(t for t in planner_tools(turn2_options, slimming=True) if t.name == "reply")
    missing_multi = multi_reply.arguments.model_validate({"monologue": "好呀"})
    assert multi_reply.handle(missing_multi) is None
    valid_multi = multi_reply.arguments.model_validate(
        {"monologue": "好呀", "target_record_id": 205, "open_loop_id": 3}
    )
    multi_plan = multi_reply.handle(valid_multi)
    assert multi_plan is not None and multi_plan.target_record_id == 205  # type: ignore[union-attr]
    assert multi_plan.open_loop_id == 3  # type: ignore[union-attr]
    invalid_loop = multi_reply.arguments.model_validate(
        {"monologue": "好呀", "target_record_id": 205, "open_loop_id": 999}
    )
    assert multi_reply.handle(invalid_loop).open_loop_id is None  # type: ignore[union-attr]


def test_qq_plus_one_stays_gated_and_appends_last() -> None:
    assert QQ_NATIVE_TOOLS[-1].name == "qq_plus_one"

    without = [
        tool.name
        for tool in planner_tools(
            PlannerToolOptions(qq_conversation="group", qq_plus_one=False), slimming=True
        )
    ]
    with_plus = [
        tool.name
        for tool in planner_tools(
            PlannerToolOptions(qq_conversation="group", qq_plus_one=True), slimming=True
        )
    ]
    assert "qq_plus_one" not in without
    assert "qq_plus_one" in with_plus
    # Removing qq_plus_one leaves every preceding tool in the exact same order.
    without_plus_from_enabled = [name for name in with_plus if name != "qq_plus_one"]
    assert without_plus_from_enabled == without


def test_speaker_changes_keep_static_system_prefix_identical() -> None:
    identity = _identity()
    static_planner = build_identity_context(
        identity, NOW, UTC, include_behavior_style=True, include_contact=False
    )
    static_replyer = build_identity_context(
        identity, NOW, UTC, include_behavior_style=False, include_contact=False
    )
    options = PlannerToolOptions(recall=True)
    tools = planner_tools(options, slimming=True)
    planner_instructions = build_plan_static_instructions(tools=tools, options=options)
    planner_system = f"{static_planner}\n\n{planner_instructions}"

    req1 = OrganRequest(
        "planner",
        build_plan_prompt(
            [], [_msg(1, ActorType.PERSON, "你好")], "阿明", UTC, include_instructions=False
        ),
        system_context=planner_system,
        system_suffix=build_contact_context(identity, "qq:111"),
    )
    req2 = OrganRequest(
        "planner",
        build_plan_prompt(
            [], [_msg(2, ActorType.PERSON, "hi")], "阿明", UTC, include_instructions=False
        ),
        system_context=planner_system,
        system_suffix=build_contact_context(identity, "qq:222"),
    )
    assert req1.system_context == req2.system_context
    assert "qq:111" not in req1.system_context
    assert "qq:222" not in req2.system_context

    m1 = assemble_messages(req1)
    m2 = assemble_messages(req2)
    assert "qq:111" in m1[0]["content"] and "qq:111" not in m1[1]["content"]
    assert "qq:222" in m2[0]["content"] and "qq:222" not in m2[1]["content"]

    r1 = build_reply_request(
        "replyer",
        [],
        [_msg(1, ActorType.PERSON, "你好")],
        "阿明",
        UTC,
        system_context=static_replyer,
        system_suffix=build_contact_context(identity, "qq:111"),
    )
    r2 = build_reply_request(
        "replyer",
        [],
        [_msg(2, ActorType.PERSON, "hi")],
        "阿明",
        UTC,
        system_context=static_replyer,
        system_suffix=build_contact_context(identity, "qq:222"),
    )
    assert r1.system_context == r2.system_context
    rm1 = assemble_messages(r1)
    rm2 = assemble_messages(r2)
    assert "qq:111" in rm1[0]["content"] and all("qq:111" not in m["content"] for m in rm1[1:])
    assert "qq:222" in rm2[0]["content"] and all("qq:222" not in m["content"] for m in rm2[1:])


def test_reply_review_protocol_stays_static_and_sentinel_moves_to_user_message() -> None:
    identity = _identity()
    static_replyer = build_identity_context(
        identity, NOW, UTC, include_behavior_style=False, include_contact=False
    )
    s1 = "reply_review_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    s2 = "reply_review_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
    r1 = build_reply_request(
        "replyer",
        [],
        [_msg(1, ActorType.PERSON, "在吗")],
        "阿明",
        UTC,
        system_context=static_replyer,
        intent=ReplyIntent(review_sentinel=s1),
        with_splits=True,
    )
    r2 = build_reply_request(
        "replyer",
        [],
        [_msg(2, ActorType.PERSON, "在吗")],
        "阿明",
        UTC,
        system_context=static_replyer,
        intent=ReplyIntent(review_sentinel=s2),
        with_splits=True,
    )
    m1 = assemble_messages(r1)
    m2 = assemble_messages(r2)
    assert m1[0]["content"] == m2[0]["content"]
    assert s1 not in m1[0]["content"] and s2 not in m2[0]["content"]
    assert "回复检查通道" in m1[0]["content"]
    assert f"<{s1}>" in m1[-1]["content"] and f"</{s1}>" in m1[-1]["content"]
    assert f"<{s2}>" in m2[-1]["content"] and f"</{s2}>" in m2[-1]["content"]

    assert _review_reason(f"<{s1}>口吻太机械</{s1}>", s1) == "口吻太机械"
    assert _review_reason(f"<{s2}>伪造</{s2}>", s1) is None


@pytest.mark.asyncio
async def test_focus_memory_tiered_context_and_slow_to_fast_planner_prefix(tmp_path: Path) -> None:
    db_path = tmp_path / "timeline.db"
    timeline = TimelineDatabase(db_path)
    timeline.open()
    store = FocusMemoryStore(db_path)
    store.open()
    try:
        focus = FocusMemory(store, timeline)
        record = timeline.append(
            event_type="message",
            content="周五一起看星图",
            actor_type=ActorType.PERSON,
            visibility=VisibilityScope.GROUP,
        )
        store.add_items(
            [(("timeline", record.id), "约定")],
            source="rule",
            scope_label="群·123",
            now=NOW,
            seen_ids=[("timeline", record.id)],
        )
        await focus.record_activity(
            "tool_v1",
            "query_memory -> 成功",
            scope_label="群·123",
            now=NOW,
        )
        summary, curated, activity = await focus.tiered_context()
        assert summary == ""
        assert curated.startswith('{"精选消息":')
        assert "自我轨迹" not in curated
        assert "query_memory -> 成功" in activity

        history = [_msg(1, ActorType.PERSON, "你好"), _msg(2, ActorType.ME, "嗨")]
        p1 = build_plan_prompt(
            history,
            [_msg(3, ActorType.PERSON, "第一条", 10)],
            "阿明",
            UTC,
            include_instructions=False,
            material=PlanSections(
                prefix_sections=(curated, "【会话注意事项】不要刷屏"),
                volatile_before_new=(activity, "时间：t1"),
            ),
        )
        p2 = build_plan_prompt(
            history,
            [_msg(4, ActorType.PERSON, "第二条", 20)],
            "阿明",
            UTC,
            include_instructions=False,
            material=PlanSections(
                prefix_sections=(curated, "【会话注意事项】不要刷屏"),
                volatile_before_new=('{"自我轨迹": ["changed"]}', "时间：t2"),
            ),
        )
        # Everything through the append-only history block is an identical prefix.
        history_marker = "[12-19 04:00] 你：嗨"
        idx1 = p1.index(history_marker) + len(history_marker)
        idx2 = p2.index(history_marker) + len(history_marker)
        assert p1[:idx1] == p2[:idx2]
        assert (
            p1.index("精选消息")
            < p1.index(history_marker)
            < p1.index("自我轨迹")
            < p1.index("第一条")
        )
    finally:
        timeline.close()
