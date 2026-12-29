"""T6. Drive the real Planner catalogue, strict argument validation and bound searches."""

import json
import re
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from aureus.channels.qq_inbound import apply_forward_data
from aureus.common import HeartbeatConfig, MemoryConfig
from aureus.heartbeat.conversation_recall import ConversationRecall
from aureus.heartbeat.conversation_recall_status import RecallStatus
from aureus.heartbeat.conversation_round import _ReplyJob
from aureus.heartbeat.image_memory_source import ImageMemorySource
from aureus.heartbeat.image_memory_tool import ImageMemoryTool
from aureus.heartbeat.image_memory_work import ImageMemoryWork
from aureus.heartbeat.image_recall import ImageRecall
from aureus.heartbeat.image_tool_handles import ImageHandles, MessageBinding
from aureus.heartbeat.inbox_store import SentMedia
from aureus.heartbeat.perception import FORWARD_UNAVAILABLE, MessageComponent
from aureus.heartbeat.planner_continuation import QueryBudget
from aureus.heartbeat.planner_tool_activity import make_record_tool
from aureus.heartbeat.planner_tool_arguments import ImageLookup
from aureus.heartbeat.planner_tool_catalog import PlannerToolOptions, planner_tools
from aureus.heartbeat.platform_history import ForwardRead, HistoryQuery, PlatformHistory
from aureus.heartbeat.tool_result_store import (
    HistoryToolText,
    ImageToolText,
    ReadToolResult,
    ToolResultStore,
)
from aureus.memory.emoji import EmojiStore
from aureus.memory.image_search import ImageQuery, ImageSearchResult
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.organs.interface import ToolExchange, ToolResult
from tests.heartbeat.image_memory_cases import ASKED, CASES, OBSERVED, Case
from tests.heartbeat.image_memory_parent import (
    Media,
    dispatch,
    pad_page,
    publish_target,
    visible_text,
)
from tests.heartbeat.test_image_memory_source import _DATA, _DIGEST, _GROUP, _PHOTO, message, save
from tests.heartbeat.test_image_memory_work import archive_for
from tests.heartbeat.test_memory_summary import Rig
from tests.heartbeat.test_memory_summary import rig as rig
from tests.heartbeat.test_memory_v2_replay import assembly
from tests.heartbeat.test_planner_arguments import _validated
from tests.heartbeat.test_recall_continuation import _check_background_result
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.memory.test_conversation_episodes import _segment, _worker
from tests.memory.test_fact_supports import _versioned
from tests.memory.test_image_links import _TEXT, _VALUE, _drain
from tests.memory.test_image_links import worker as worker

_TOOL = "query_image_memory"
_ENABLED = PlannerToolOptions(recall=True, image_recall=True)
_CASES = [case for case in CASES if case.tool]


@pytest.mark.asyncio
@pytest.mark.parametrize("case", _CASES, ids=lambda c: c.key)
async def test_three_bound_query_modes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: Case
) -> None:
    async with assembly(tmp_path, monkeypatch, OBSERVED) as chat:
        env = chat.env
        env.people.meet("qq", case.actor, "小林")
        catalog = EmojiStore(env.database, tmp_path / "memory", env.clock)
        catalog.open()
        media = Media(chat, case, catalog)
        summary = chat.runner.source
        assert summary
        source = ImageMemorySource(
            chat.store,
            lambda _: True,
            lambda _: True,
            files=media.archive._files,
            emoji_store=catalog,
            assets=media.assets,
        )
        worker = ImageMemoryWork(source, chat.runner.config, env.clock, summary)
        worker.attach(media.archive)
        service = ImageRecall(source, chat.runner.config, env.index, env.clock)
        chat.heart._conversation.recall.images = service
        history = await media.add(history=True)
        chat.store.mark_read([history.id])
        await worker.run_slice()
        pad_page(chat, case)
        if case.assertion:
            await publish_target(chat, case)
        env.clock.advance(ASKED - env.clock.now())
        current = await media.add(history=False)
        answer = env.organs.call

        async def plan(request: OrganRequest) -> OrganResponse:
            if request.context.get("task") != "plan":
                return await answer(request)
            if request.tool_history and request.tool_history[-1].calls[0].name == _TOOL:
                return await answer(request)
            env.organs.requests.append(request)
            assert _TOOL in {t.name for t in request.tools}
            if case.tool == "by_memory" and not request.tool_history:
                args = {"keywords": case.topic}
                if case.episode:
                    args["kind"] = "episode"
                action = ToolCall("query_memory", "first", args)
            else:
                if case.tool == "by_memory":
                    kind = "episode" if case.episode else "fact"
                    text = request.tool_history[-1].results[0].content
                    target = re.search(kind + r" memory_id=(t[a-f0-9]+)", text)
                    assert target, text
                    args = {"mode": "by_memory", "memory_id": target[1]}
                elif case.tool == "by_text":
                    args = {"mode": "by_text", "query": case.topic}
                else:
                    path = f"attachment.{case.query_position}"
                    assert f"图片记忆 m{current.id}" in request.prompt and path in request.prompt
                    args = {"message_id": f"m{current.id}", "component_path": path}
                action = ToolCall(_TOOL, "lookup", args)
            return OrganResponse("planner", "", tool_calls=(action,))

        env.organs.call = plan
        requests = await dispatch(chat, current)
        assert [r.context["task"] for r in requests] == ["plan"] * (
            2 + int(case.tool == "by_memory")
        ) + ["reply"]
        body = requests[-2].tool_history[-1].results[0].content
        result = json.loads(body)
        assert result["status"] == "ok", body
        [first] = result["hits"]
        assert first["match_kind"] == case.match and first["source_status"] == "active"
        assert first["image_ref"] and first["observations"]
        assert first["source"] in visible_text(requests[-1])
        if case.tool == "by_memory":
            assert ("关联事件" if case.episode else "关联事实") in visible_text(requests[-1])
        assert case.history[case.historical_position].scene in body
        assert all(p.digest not in body for p in case.history)
        assert history.perception.attachments[0].file_id not in body
        assert not any(w in visible_text(requests[-2]) for w in case.forbidden_text)
        assert not any(r.vision_images or r.media_bytes for r in requests)


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"query": "无模式"},
        {"mode": "by_text", "query": " "},
        {"mode": "by_text", "query": "甲" * 257},
        {"mode": "by_text", "query": "请查" + "a" * 64 + "图片"},
        {"mode": "by_text", "query": "https://example.invalid/test"},
        {"mode": "by_text", "query": "C:\\tmp\\photo.png"},
        {"mode": "by_text", "query": "画册", "message_id": None},
        {"mode": "by_text", "query": "画册", "unknown": True},
        {"mode": "by_text", "query": "画册", "interest": {"text": "错误"}},
        {"message_id": "m1", "component_path": "./test"},
        {"message_id": "m1", "component_path": "", "limit": 1},
        {"message_id": "m1", "component_path": "1", "include_similar": None},
        {"mode": "by_memory", "memory_id": "a" * 64},
        *(
            {"mode": "by_text", "query": "画册", "limit": value}
            for value in ("3", True, 0, 21, 1.0)
        ),
        *(
            {"mode": "by_text", "query": "画册", "include_similar": value}
            for value in (1, "true", None)
        ),
    ],
)
def test_invalid_arguments_never_broaden_search(fields: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _validated(_TOOL, fields, _ENABLED)


def test_registration_requires_both_grants() -> None:
    for options in (
        PlannerToolOptions(),
        PlannerToolOptions(recall=True),
        PlannerToolOptions(image_recall=True),
        _ENABLED,
    ):
        names = {t.name for t in planner_tools(options, slimming=True)}
        assert (_TOOL in names) == (options == _ENABLED)


def request_for(body: str) -> OrganRequest:
    call = ToolCall("read_tool_result", "view", {})
    return OrganRequest(
        "planner", "", tool_history=(ToolExchange((call,), (ToolResult("view", body),)),)
    )


def lookup_service(rig: Rig, worker: ImageMemoryWork) -> tuple[ImageRecall, ImageMemoryTool]:
    images = ImageRecall(worker.source, worker.config, rig.index, rig.clock)
    service = Mock(spec=ConversationRecall)
    service.images = images
    service.status = RecallStatus()
    service._can_recall.return_value = True
    job = Mock(spec=_ReplyJob)
    job.summary_scope = rig.scope
    job.session_scope = rig.scope[0]
    job.messages = job.media_sources = job.target_candidates = ()
    return images, ImageMemoryTool(service, job, worker.config, None, QueryBudget())


@pytest.mark.asyncio
async def test_all_supported_targets_expire_and_recheck(rig: Rig, worker: ImageMemoryWork) -> None:
    episodes = _worker(rig)
    archive = archive_for(worker)
    rig.add("photo", _TEXT, image=True)
    photo = rig.inbox.get_messages_by_ids((1,))[1]
    archive.save(photo, photo.perception.attachments[0], _DATA, "image/png")
    rig.add("context", "其他话题")
    _drain(rig, worker)
    window, delta = _versioned(rig.window(), "photo", _VALUE, _TEXT)
    assert rig.index.commit_summary(window, delta, rig.source.check_window)
    batch = await episodes.prepare()
    assert batch and await _segment(episodes, batch)
    images, tool = lookup_service(rig, worker)
    linked = images.search(tool.job, ImageQuery("by_text", text=_VALUE))
    assert linked.hits[0].match_kind == "linked"
    current = save(rig.inbox, message(_PHOTO))
    archive.save(current, _PHOTO, _DATA, "image/png")
    result = images.for_message(tool.job, current.id, 0, False, 8)
    [hit] = result.hits
    assert hit.match_kind == "exact"
    content = tool.render(result, 8)
    handles = tool.budget.image_handles
    assert not handles.displayed
    reader = ToolResultStore(100)
    preview = reader.preview("test", content)
    assert isinstance(preview, ImageToolText) and not preview.spans
    handles.issued((), request_for(preview))
    assert not handles.displayed and _VALUE not in preview
    page = reader.read(ReadToolResult("result-1", 0, 4000))
    handles.issued((), request_for(page))
    assert handles.displayed
    kinds = set()
    for key in handles.displayed:
        kind = handles.targets[key][0].kind
        kinds.add(kind)
        query = ImageLookup(mode="by_memory", memory_id=key)
        fresh = replace(tool, budget=QueryBudget())
        assert json.loads(await fresh(query))["status"] == "unavailable"
        matches = await tool._lookup(images, query)
        assert matches.status == "ok" and matches.hits[0].match_kind == "linked"
        assert any(link.target.kind == kind for link in matches.hits[0].encounters[0].targets)
    assert kinds == {"episode", "summary", "fact", "entity", "relation"}
    query = ImageLookup(mode="by_memory", memory_id=next(iter(handles.displayed)))
    rig.inbox.mark_recalled(rig.key, "photo")
    assert json.loads(await tool(query))["status"] == "unavailable"
    assert not images.current(tool.job, (hit,))
    assert (
        json.loads(await replace(tool, config=MemoryConfig(image_query_tool_enabled=False))(query))[
            "status"
        ]
        == "disabled"
    )


@pytest.mark.asyncio
async def test_confirmed_send_and_history_pages(rig: Rig, worker: ImageMemoryWork) -> None:
    outgoing = replace(
        message(),
        sender_id="100",
        content="收到。[图片]",
        components=(MessageComponent("text", 0, text="收到。"), MessageComponent("image", 1)),
    )
    row = rig.inbox.add_delivered(
        outgoing,
        sender_name="助手",
        sent_media=(SentMedia(1, "asset", _DIGEST, asset_name="card.png"),),
    )
    assert row
    _drain(rig, worker)
    images, tool = lookup_service(rig, worker)
    history = PlatformHistory(rig.inbox, rig.timeline.platform_history, rig.clock)
    history.allows = rig.key.__eq__
    handles = tool.budget.image_handles
    page = HistoryToolText(
        history.read(
            rig.key, outgoing.visibility, HistoryQuery(1, None, None), image_handles=handles
        )
    )
    match = re.search(r"(h\d+) · segment\.1", page)
    assert match and not handles.messages
    reader = ToolResultStore(match.end() - 1)
    preview = reader.preview("history", page)
    handles.issued((), request_for(preview))
    assert not handles.messages
    handles.issued((), request_for(reader.read(ReadToolResult("result-1", 0, len(page)))))
    item = handles.messages[match[1], "segment.1"]
    assert item.identifier == row.id and item.position.kind == "segment"
    query = ImageLookup(message_id=match[1], component_path="segment.1")
    assert (await tool._lookup(images, query)).status == "empty"
    source = images.source.capture(row, 1, "segment", purpose="recall")
    assert source
    from aureus.memory.image_links import targets_for_occurrences
    from tests.memory.test_image_links import _access

    with rig.inbox.read_connection() as conn:
        [action] = targets_for_occurrences(conn, [1], _access(rig, worker))
    assert action.target.kind == "action"
    found = images.search(tool.job, ImageQuery("by_memory", target=action.target))
    assert found.status == "ok"
    content = tool.render(found, 1)
    handles.issued((), request_for(content))
    [target] = handles.displayed
    reverse = ImageLookup(mode="by_memory", memory_id=target)
    assert (await tool._lookup(images, reverse)).status == "ok"
    rig.inbox.mark_recalled(rig.key, _GROUP.message_id)
    assert (await tool._lookup(images, query)).status == "unavailable"
    assert (await tool._lookup(images, reverse)).status == "unavailable"


@pytest.mark.asyncio
async def test_nested_forward_only_grants_complete_visible_layer(rig: Rig) -> None:
    source = replace(
        message(),
        content=FORWARD_UNAVAILABLE,
        components=(MessageComponent("forward", 0, text=FORWARD_UNAVAILABLE, forward_id="outer"),),
    )
    row = save(rig.inbox, source)
    picture = {"type": "image", "data": {"file": _PHOTO.file_id}}
    outer = [{"name": "甲", "content": [{"type": "forward", "data": {"id": "child"}}]}]
    inner = [
        {
            "name": "乙",
            "content": [picture, {"type": "text", "data": {"text": "中" * 350}}, picture],
        }
    ]
    apply_forward_data(rig.inbox, row, {"outer": outer}, lambda: True)
    expanded = rig.inbox.get_messages_by_ids([row.id])[row.id]
    apply_forward_data(rig.inbox, expanded, {"child": inner}, lambda: True, (0, (1,)))
    rig.inbox.mark_read([row.id])
    history = PlatformHistory(rig.inbox, rig.timeline.platform_history, rig.clock)
    history.allows = rig.key.__eq__
    handles = ImageHandles()

    async def read(offset: int) -> str:
        page = await history.read_forward(
            rig.key,
            source.visibility,
            ForwardRead(row.id, 1, offset, (1,)),
            set(),
            frozenset(),
            300,
            image_handles=handles,
        )
        assert len(page) <= 300
        handles.issued((), request_for(HistoryToolText(page)))
        return page

    first = await read(0)
    assert "forward.0.0.0" in first and "forward.0.0.1" not in first
    assert {slot.position.position for slot in handles.messages.values()} == {0}
    page = first
    while more := re.search("offset=([0-9]+)", page):
        page = await read(int(more[1]))
    assert "forward.0.0.1" in page
    assert {slot.position.position for slot in handles.messages.values()} == {0, 1}
    prior = next(iter(handles.messages.values()))
    handles.bind("m1", prior)
    handles.bind("m1", MessageBinding(row.id, source, replace(prior.position, position=6)))
    assert ("m1", prior.position.component_path) not in handles.messages


@pytest.mark.asyncio
@pytest.mark.parametrize("background", [False, True])
async def test_explicit_child_recall_is_tracked(env: MemoryEnv, background: bool) -> None:
    from tests.heartbeat.test_image_memory_dispatch import _fixture

    heart = env.build(
        heartbeat=HeartbeatConfig(planner_subagent_async_enabled=background), subagent=True
    )
    images = Mock(spec=ImageRecall)
    images.search.return_value = ImageSearchResult("ok", (_fixture("text"),), queries=1)
    images.current.return_value = images.current_scope.return_value = True
    images.ready.return_value = None
    images.remembered.return_value = set()
    heart._conversation.recall.images = images
    parent = []
    child = []

    async def call(request: OrganRequest) -> OrganResponse:
        if request.context.get("task") == "subagent":
            child.append(request)
            if request.tool_history:
                return OrganResponse(request.organ_id, "合成结论")
            action = ToolCall(_TOOL, "lookup", {"mode": "by_text", "query": "合成资料"})
        else:
            parent.append(request)
            action = (
                ToolCall("stop", "end", {})
                if len(parent) > 1
                else ToolCall("subagent", "delegate", {"task": "查找合成资料"})
            )
        return OrganResponse(request.organ_id, "", tool_calls=(action,))

    env.organs.call = call
    await env.exchange(heart, content="请查资料")
    await _check_background_result(
        heart, parent, background=background, withdraw=False, conclusion="合成结论"
    )
    assert len(child) == 2 and _TOOL in {t.name for t in child[0].tools}
    assert "苍鹭" in child[-1].tool_history[-1].results[0].content
    assert images.current_scope.called and not heart._conversation.recall.status.image_queries


@pytest.mark.asyncio
async def test_shared_budget_and_no_unseen_handles(rig: Rig, worker: ImageMemoryWork) -> None:
    from aureus.memory.image_links import ImageLink
    from aureus.memory.image_targets import ImageTarget
    from tests.heartbeat.test_image_memory_dispatch import _fixture

    _, tool = lookup_service(rig, worker)
    hit = _fixture("unsafe")
    entry = hit.encounters[0]
    other = replace(entry, ref=replace(entry.ref, id=99), available=True)
    link = ImageLink(
        1, 1, 99, 1, 1, 1, ImageTarget("fact", "9"), "evidence", "revision", 9, "reporter", ASKED
    )
    other = replace(other, targets=(link,))
    result = ImageSearchResult("ok", (replace(hit, encounters=(entry, other)),))
    limited = tool.render(result, 1)
    assert json.loads(limited)["truncated"] and len(limited.spans) == 1
    assert not tool.budget.image_handles.targets
    fresh = replace(tool, budget=QueryBudget(used=200))
    full = fresh.render(result, 2)
    body = json.loads(full)
    assert not body["truncated"] and len(full.spans) == 2
    first, second = body["hits"]
    assert first["image_ref"] == second["image_ref"] and first["source"] != second["source"]
    assert first["original_available"] is False and second["original_available"] is True
    assert "<|im_start|>" not in full and "sensitive-platform" not in full
    assert fresh.budget.used == len(full) + 202
    assert len(fresh.budget.visible(request_for(full))) == 2
    assert not fresh.budget.image_handles.displayed
    fresh.budget.image_handles.issued((), request_for(full))
    assert len(fresh.budget.image_handles.displayed) == 1
    tiny = replace(tool, budget=QueryBudget(used=3900))
    assert json.loads(tiny.render(result, 8))["status"] == "budget"
    assert (
        tiny.budget.used <= 4000
        and not tiny.budget.sources
        and not tiny.budget.image_handles.targets
    )
    visual = replace(hit, match_kind="visual_similar", encounters=(other,), similarity=0.8)
    response = replace(tool, budget=QueryBudget()).render(ImageSearchResult("ok", (visual,)), 8)
    item = json.loads(response)["hits"][0]
    assert not item["targets"] and "不能据此" in item["summary"]
    assert item["similarity"] == 0.8


@pytest.mark.asyncio
async def test_query_controls_hide_arguments_and_unavailable_source(
    rig: Rig, worker: ImageMemoryWork
) -> None:
    images, tool = lookup_service(rig, worker)
    audit = []

    async def record(*parts: str) -> None:
        audit.append(parts)

    args = ImageLookup(mode="by_text", query="临时查图内容", limit=20, include_similar=True)
    await make_record_tool(record, _TOOL, args.model_dump(), args)("completed")
    assert args.query and args.query not in str(audit) and "limit=20" in str(audit)
    assert not json.loads(await tool(args))["hits"]
    assert tool.service.status.image_queries == 1
    assert (
        json.loads(await tool(ImageLookup(message_id="m1", component_path="0")))["status"]
        == "unavailable"
    )
    tool.service.images = None
    assert json.loads(await tool(args))["status"] == "disabled"
    assert tool.service.status.image_queries == 1 and images.config.image_query_tool_enabled
