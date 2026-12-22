"""Synthetic OneBot reads through the live Planner tool loop and monitor."""

import asyncio
import json
from base64 import b64encode
from pathlib import Path
from typing import Any

import pytest

from aureus.common import ManualClock
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.tool_result_store import HistoryToolText
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from tests.channels.test_native_chat_actions import KEY, SENDER, ActionPeer
from tests.channels.test_native_chat_actions import peer as peer
from tests.channels.test_qq_behavior_replay import START, open_replay
from tests.channels.test_qq_runtime import ACCOUNT, GROUP, event
from tests.prompt_assertions import dialogue_text

pytestmark = [pytest.mark.asyncio, pytest.mark.qq_integration]
_TOOL = "read_merged_forward"
_SELECTED = b64encode(b"QQ-\xff\xfe\xfa" + bytes(range(32))).decode()


def _reference(ticket: str, form: str) -> dict[str, Any]:
    if form == "forward":
        return {"type": form, "data": {"id": ticket}}
    card = {"app": "com.tencent.multimsg", "meta": {"detail": {"resid": ticket}}}
    return {"type": form, "data": {"data": json.dumps(card)}}


def _outer(form: str) -> dict[str, Any]:
    children = [
        {"type": "text", "data": {"text": "第一层内容，仅打开第二项"}},
        _reference("unselected", form),
        _reference(_SELECTED, form),
    ]
    return {"type": "forward", "data": {"content": [{"nickname": "甲", "message": children}]}}


@pytest.mark.parametrize("form", ["forward", "json"])
async def test_nested_planner_exchange(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer, form: str
) -> None:
    group = GROUP if form == "forward" else None
    key = KEY if group else ConversationKey("qq", str(ACCOUNT), "private", str(SENDER))
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        if group:
            card = _outer(form)
            ordinal = 2
        else:
            card = _reference("root", "forward")
            peer.forward_nodes = [{"nickname": "甲", "message": [_reference(_SELECTED, form)]}]
            ordinal = 1
        await replay.receive(event(9901, SENDER, [card], group=group))
        inbox_id = replay.incoming("9901", key).id
        pages: list[str] = []
        reads = [([], 0), ([ordinal], 0), ([ordinal, 1], 0), ([ordinal, 1], 800)]
        admission = [] if group else [{"id": "root"}]

        async def plan(request: OrganRequest) -> OrganResponse:
            prompt = dialogue_text(request)
            if group:
                assert "[合并转发] 第一层内容…" in prompt and "仅打开第二项" not in prompt
            assert "第三层" not in prompt and _SELECTED not in prompt
            if request.tool_history:
                pages.append(request.tool_history[-1].results[0].content)
            step = len(pages)
            if step == 1:
                assert [p for a, p in peer.requests if a == "get_forward_msg"] == admission
                peer.forward_nodes = [{"nickname": "乙", "message": [_reference("last", form)]}]
            elif step == 2:
                peer.forward_nodes = [{"nickname": "丙", "message": "第三层" + "长" * 810 + "结尾"}]
            if step == 0:
                call = ToolCall(_TOOL, "read-root", {"inbox_id": inbox_id})
            elif step < len(reads):
                path, offset = reads[step]
                call = ToolCall(
                    _TOOL, f"read-{step}", {"inbox_id": inbox_id, "path": path, "offset": offset}
                )
            else:
                call = ToolCall("stop", "done", {})
            return OrganResponse("planner", "", tool_calls=(call,))

        monkeypatch.setattr(replay.planner, "process", plan)
        await replay.step()
        assert [p for a, p in peer.requests if a == "get_forward_msg"] == [
            *admission,
            {"id": _SELECTED},
            {"id": "last"},
        ]
        outer, child, first, second = pages
        assert "甲：" in outer and f"追加 {ordinal}" in outer and "乙" not in outer
        assert "乙：" in child and "追加 1" in child and "丙" not in child
        assert "丙：第三层" in first and "offset=800" in first and "结尾" not in first
        assert "结尾" in second and "offset=" not in second
        for page, (path, _) in zip(pages, reads, strict=True):
            assert isinstance(page, HistoryToolText)
            assert f"path={path}" in page and len(page) <= 900
            assert "合并转发开始" in page and "合并转发结束" in page
            assert ("非本群聊消息" if group else "非本私聊消息") in page
            assert not any(secret in page for secret in ("unselected", _SELECTED, "last"))
        activities = [r for r in replay.records("tool_called") if r.metadata["tool"] == _TOOL]
        assert len(activities) == 4 and all(r.metadata["status"] == "completed" for r in activities)
        assert all("第三层" not in r.content and _SELECTED not in r.content for r in activities)
        assert not peer.writes


@pytest.mark.parametrize(
    ("path", "reason"),
    [([], "未返回"), ([2], "未返回"), ([1], "不支持"), ([3], "子卡"), ([2, 1], "上一级")],
)
async def test_failed_read_reaches_planner_activity_and_monitor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer, path: list[int], reason: str
) -> None:
    peer.forward_nodes = (
        [{"nickname": "隐藏姓名", "message": [{"type": "unknown", "data": {"raw": "隐藏原文"}}]}]
        if path == [1]
        else []
    )
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        card = _outer("forward") if path else _reference(_SELECTED, "forward")
        await replay.receive(event(9902, SENDER, [card], group=GROUP))
        if not path:
            # Reproduce a second deliberate lookup after an empty background response.
            assert replay.core.qq
            await asyncio.gather(*replay.core.qq._fetching.values())
        inbox_id = replay.incoming("9902").id
        results: list[str] = []

        async def plan(request: OrganRequest) -> OrganResponse:
            if request.tool_history:
                results.append(request.tool_history[-1].results[0].content)
                call = ToolCall("stop", "done", {})
            else:
                args = {"inbox_id": inbox_id, "path": path} if path else {"inbox_id": inbox_id}
                call = ToolCall(_TOOL, "read", args)
            return OrganResponse("planner", "", tool_calls=(call,))

        monkeypatch.setattr(replay.planner, "process", plan)
        await replay.step()
        [detail] = results
        assert reason in detail and not isinstance(detail, HistoryToolText)
        [record] = [r for r in replay.records("tool_called") if r.metadata["tool"] == _TOOL]
        assert record.metadata["status"] == "failed" and detail in record.content
        [trace] = replay.records("reply_reference")
        actions = [a for a in trace.metadata["actions"] if a["action"] == _TOOL]
        assert [a["status"] for a in actions] == ["requested", "failed"]
        [monitored] = [t for t in trace.metadata["planner_tools"] if t["action"] == _TOOL]
        assert monitored["status"] == "failed"
        assert monitored["reason"] == actions[-1]["reason"] == detail
        assert not any(s in str((record, monitored)) for s in (_SELECTED, "隐藏姓名", "隐藏原文"))
        lookups = [p for a, p in peer.requests if a == "get_forward_msg"]
        if not path:
            assert lookups == [{"id": _SELECTED}] * 2
        else:
            assert len(lookups) == (1 if path in ([1], [2]) else 0)
        assert not peer.writes
