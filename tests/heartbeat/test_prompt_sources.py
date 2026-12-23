"""D499 evidence is resolved against complete, actually fitted sources."""

import json
from dataclasses import replace
from datetime import timedelta
from unittest.mock import AsyncMock

import pytest

from aureus.attention.experience import experience
from aureus.attention.focus_memory import FocusContext, focus_record_key
from aureus.common import MemoryConfig
from aureus.common.prompt_text import join_prompt
from aureus.heartbeat.conversation_round import _RoundRecall
from aureus.heartbeat.dialogue_format import DialogueText, _dialogue_lines
from aureus.heartbeat.heuristic_recall import HeuristicRecallPayload, format_heuristic_recall
from aureus.heartbeat.packed_recall import PlannerMaterial
from aureus.heartbeat.planner_budget import PlannerBudget
from aureus.heartbeat.planner_continuation import QueryBudget, visible_memory_keys
from aureus.heartbeat.planner_tool_catalog import result_reader
from aureus.heartbeat.prompt_sources import distinct_request
from aureus.heartbeat.tool_result_store import MemoryToolText, ReadToolResult, ToolResultStore
from aureus.memory import MemoryEvidence, MemoryHit
from aureus.organs import OrganRequest, ToolCall, ToolExchange, ToolResult
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope
from tests.heartbeat.test_judging_flow import NOW
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.prompt_assertions import dialogue_text

_TEXT = "合成的星图观测计划"
_HIT = MemoryHit(7, NOW, "小叶", _TEXT)
_ROW = TimelineRecord(
    id=7,
    timestamp=NOW,
    actor_type=ActorType.PERSON,
    actor_id="leaf",
    event_type="message",
    content=_TEXT,
    visibility=VisibilityScope.PRIVATE,
    metadata={"channel": "qq", "sender_name": "小叶"},
)


def _focus(*records: TimelineRecord) -> FocusContext:
    rows = [
        experience(
            {
                "source_kind": focus_record_key(record)[0],
                "record_id": record.id,
                "why": "关注",
                "source": "rule",
                "scope_label": "合成",
                "created_at": NOW.isoformat(),
            },
            record,
        ).as_row()
        for record in records
    ]
    return FocusContext(
        json.dumps({"精选消息": rows}, ensure_ascii=False), rows, retain=len(rows)
    ).with_prefix("前缀", separator="\n")


def _automatic(*hits: MemoryHit) -> PlannerMaterial:
    text, memories, _ = format_heuristic_recall(("星图",), HeuristicRecallPayload(hits), None, 900)
    return PlannerMaterial(_RoundRecall(), text, memories, "", "")


def _query(*hits: MemoryHit) -> tuple[QueryBudget, MemoryToolText]:
    budget = QueryBudget()
    text, _ = budget.render(("星图",), hits, None, 4000, "room", None, invalidated=False)
    assert isinstance(text, MemoryToolText)
    return budget, text


def _request(prompt: str, tool: str) -> OrganRequest:
    exchange = ToolExchange((ToolCall("query_memory", "q", {}),), (ToolResult("q", tool),))
    return OrganRequest("planner", prompt, tool_history=(exchange,))


@pytest.mark.parametrize("verified", [True, False])
@pytest.mark.parametrize("order", ["live", "inbox-first", "timeline-first"])
def test_only_verified_links_merge_timeline_and_inbox_sources(order: str, verified: bool) -> None:
    row = _ROW.model_copy(
        update={"metadata": {**_ROW.metadata, "verified_inbox_id": _ROW.id if verified else None}}
    )
    inbox = _ROW.model_copy(update={"metadata": {**_ROW.metadata, "source_kind": "inbox"}})
    if order == "live":
        prefix = _focus(row)
        prompt = join_prompt([prefix, _dialogue_lines([inbox], "用户", None)])
    else:
        pair = [row, inbox] if order == "timeline-first" else [inbox, row]
        prompt = _focus(*pair)
    actual = distinct_request(OrganRequest("planner", prompt)).prompt
    assert actual.count(_TEXT) == (1 if verified else 2)
    assert "verified_inbox_id" not in actual and "前缀" in actual
    assert prompt.count(_TEXT) == 2


@pytest.mark.parametrize(
    "other",
    [
        _ROW.model_copy(update={"id": 8}),
        _ROW.model_copy(update={"actor_id": "different"}),
        _ROW.model_copy(update={"timestamp": NOW + timedelta(days=1)}),
        _ROW.model_copy(update={"metadata": {**_ROW.metadata, "sender_name": "小树"}}),
    ],
)
def test_equal_text_is_never_an_identity(other: TimelineRecord) -> None:
    prompt = join_prompt([_focus(_ROW), _dialogue_lines([other], "用户", None)])
    assert distinct_request(OrganRequest("planner", prompt)).prompt.count(_TEXT) == 2


@pytest.mark.parametrize(
    "other",
    [
        replace(_HIT, actor_label="另一个人"),
        replace(_HIT, text="订正后的独立证据"),
        replace(_HIT, original_text="旧版本"),
        replace(_HIT, _source_fingerprint=b"other"),
        replace(_HIT, evidence=(MemoryEvidence("timeline", "timeline:8"),)),
        replace(_HIT, candidate_speaker=("speaker", (13,))),
    ],
)
def test_edited_or_additional_evidence_keeps_its_own_body(other: MemoryHit) -> None:
    material = _automatic(other)
    query, tool = _query(_HIT)
    request = _request(join_prompt([_focus(_ROW), material.natural]), tool)
    fitted = distinct_request(request, material.hits, query)
    assert material.select(fitted.prompt, _RoundRecall()).hits == (other,)
    assert other.text in fitted.prompt
    assert not query.visible(fitted)


def test_only_a_complete_explicit_body_can_replace_automatic_recall() -> None:
    material = _automatic(_HIT)
    query, tool = _query(replace(_HIT, relevance=0.25))
    store = ToolResultStore(tool.spans[0].start + 3)
    preview = store.preview("q", tool)
    budget = PlannerBudget()
    budget.queries, budget.natural = query, (_HIT,)
    full = budget.fit(_request(material.natural, tool), store)
    assert not material.select(full.prompt, _RoundRecall()).hits
    assert _TEXT not in full.prompt and _TEXT in full.tool_history[0].results[0].content
    assert visible_memory_keys(full) == ("timeline:7",)
    partial = budget.fit(_request(material.natural, preview), store)
    assert material.select(partial.prompt, _RoundRecall()).hits == (_HIT,)
    assert _TEXT in partial.prompt and _TEXT[:3] not in partial.tool_history[0].results[0].content
    assert not query.visible(partial)
    assert json.loads(partial.tool_history[0].results[0].content)["result_id"] == "result-1"


def test_short_automatic_body_cannot_hide_a_longer_explicit_version() -> None:
    query, tool = _query(_HIT)
    material = _automatic(replace(_HIT, text=_TEXT[:5]))
    for selected in (material.hits, (_HIT,)):
        fitted = distinct_request(_request(material.natural, tool), selected, query)
        assert _TEXT in fitted.tool_history[0].results[0].content
        assert query.visible(fitted)[0].hits == (_HIT,)


def test_partial_page_references_shift_only_the_remaining_spans() -> None:
    other = replace(_HIT, record_id=9, text="独立证据来自第二条")
    query, tool = _query(_HIT, other)
    store = ToolResultStore(1)
    handle = store.retain(tool)
    start = tool.spans[0].start + 2
    page = store.read(ReadToolResult(handle, start, 500))
    fitted = distinct_request(_request(_focus(_ROW), page), (), query)
    actual = fitted.tool_history[0].results[0].content
    assert isinstance(actual, MemoryToolText) and actual.page_offset == start
    [span] = actual.spans
    payload = json.loads(actual)
    assert payload["offset"] == start and payload["total_chars"] == len(tool)
    assert _TEXT[2:] not in payload["content"]
    assert payload["content"][span.start - start : span.end - start] == other.text
    assert query.visible(fitted)[0].hits == (other,)
    assert store.read(ReadToolResult(handle, start, 500)) == page


def test_fitting_recomputes_complete_originals_after_a_screen_shrinks() -> None:
    focus = _focus(_ROW)
    screen = DialogueText(_TEXT + "旧页" * 1200, [_ROW])
    material = _automatic(_HIT)
    request = OrganRequest("planner", join_prompt([focus, screen, material.natural]))
    budget = PlannerBudget(500, background=(focus,), screen=screen, compact_screen=lambda: "新页")
    budget.natural = (_HIT,)
    first = distinct_request(request, material.hits)
    assert first.prompt.count(_TEXT) == 1 and "见当前对话" in first.prompt
    second = budget.fit(request, None)
    assert second.prompt.count(_TEXT) == 1 and "新页" in second.prompt
    assert (
        "见当前对话" not in second.prompt
        and not material.select(second.prompt, _RoundRecall()).hits
    )
    assert request.prompt.count(_TEXT) == 3


def test_protected_fragment_never_suppresses_a_complete_recall() -> None:
    original = _ROW.model_copy(update={"content": "星图" * 360})
    longer = _ROW.model_copy(update={"id": 9, "content": "另一条长消息" * 600})
    hit = replace(_HIT, text=original.content)
    material = _automatic(hit)
    focus = _focus(original, longer)
    request = OrganRequest("planner", join_prompt([focus, material.natural]))
    store = ToolResultStore(100)
    budget = PlannerBudget(1750, 1750, background=(focus,))
    budget.natural = (hit,)
    fitted = budget.fit(request, store, lambda: (result_reader().definition(),))
    assert fitted.prompt.count(original.content) == 1
    assert material.select(fitted.prompt, _RoundRecall()).hits == (hit,)
    packed, _ = json.JSONDecoder().raw_decode(fitted.prompt)
    row, second = packed["精选消息"]
    assert row["result_id"] != second["result_id"]
    assert json.loads(store.read(ReadToolResult(row["result_id"], 0, 900)))["content"] == hit.text
    assert budget.estimate(fitted) <= budget.target < budget.estimate(request)


@pytest.mark.asyncio
async def test_no_inbox_still_checks_the_initial_visibility_generation(env: MemoryEnv) -> None:
    heart = env.build()
    context = heart._conversation.context
    assert context.inbox_store is None
    revision = await context.working_revision()
    assert revision == 0 and context.working_current(revision)
    heart._focus_memory.invalidate_observations()
    assert not context.working_current(revision)


@pytest.mark.asyncio
async def test_complete_short_term_body_prevents_reinforcement_in_actual_requests(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    record = env.timeline.append("agenda_added", _TEXT, ActorType.ME)
    env.index_more()
    heart = env.build(MemoryConfig())
    env.organs.keywords = ["星图"]
    await heart._focus_memory.record_rule_items([record], reason="选入", scope_label="", now=NOW)
    reinforce = AsyncMock(wraps=env.index.reinforce_recall)
    monkeypatch.setattr(env.index, "reinforce_recall", reinforce)
    await env.exchange(heart, content="还记得星图吗？")
    first, second, reply = env.organs.requests
    for request in (first, second, reply):
        assert dialogue_text(request).count(_TEXT) == 1
        assert "见原件" in dialogue_text(request)
    assert "见原件" in second.tool_history[0].results[0].content
    assert not visible_memory_keys(second)
    assert not env.records("message")[-1].metadata.get("recall_record_ids")
    reinforce.assert_not_awaited()
