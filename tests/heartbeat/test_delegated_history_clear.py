"""Check the actual platform originals behind a delegate after D433 clears."""

import asyncio
import json
import re
import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from aureus.common import HeartbeatConfig, ManualClock
from aureus.heartbeat import Heartbeat
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.memory_clear import clear_working_memory
from aureus.identity import Identity
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.safety import EmergencyStop, PermissionChecker
from aureus.timeline import TimelineDatabase
from tests.heartbeat.test_platform_history_tools import KEY, NOW, perception, record_legacy
from tests.heartbeat.test_recall_continuation import _STOP, _history
from tests.prompt_assertions import dialogue_text

_ORIGINAL = "selected private source"
_SUMMARY = f"child conclusion about {_ORIGINAL}"
_DERIVED = "conclusion based on the earlier status"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("change", "queued", "working", "usable"),
    [
        ("soft", False, True, False),
        ("hard", False, True, False),
        ("soft", True, True, False),
        ("hard", True, True, False),
        ("soft", False, False, False),
        ("hard", True, False, False),
        ("page", False, False, False),
        ("page", True, True, False),
        ("fragment", False, True, False),
        ("fragment", True, False, False),
        ("outgoing", False, True, False),
        ("recall", False, True, False),
        ("none", False, True, True),
        ("other_chat", False, True, True),
        ("other_ids", True, True, True),
        ("newer", False, True, True),
        ("empty", True, True, True),
        ("rollback", False, True, True),
        ("legacy", False, True, True),
        ("reuse", False, True, True),
        ("reuse_clear", False, True, True),
    ],
)
async def test_delegated_history_checks_only_returned_inbox_originals(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
    queued: bool,
    working: bool,
    usable: bool,
) -> None:
    clock = ManualClock(NOW)
    path = tmp_path / "history.db"
    store = InboxStore(path, clock)
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    stop = EmergencyStop(tmp_path / "stop", clock)
    started, release = asyncio.Event(), asyncio.Event()
    parents: list[OrganRequest] = []
    phase = "dispatch"
    reuse = change in {"reuse", "reuse_clear"}

    class Organs:
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") == "subagent":
                if phase == "status":
                    assert reuse and not request.tool_history
                    assert _ORIGINAL not in dialogue_text(request)
                    started.set()
                    await release.wait()
                    return OrganResponse(request.organ_id, _DERIVED)
                if change in {"page", "fragment"}:
                    assert not request.tool_history and _ORIGINAL in request.prompt
                    started.set()
                    await release.wait()
                    return OrganResponse(request.organ_id, _SUMMARY)
                if not request.tool_history:
                    read = ToolCall("read_platform_history", "read", {"keyword": "selected"})
                    return OrganResponse(request.organ_id, "", tool_calls=(read,))
                [row] = json.loads(_history(request))["messages"]
                assert row["source"] == ("timeline" if change == "legacy" else "inbox")
                assert row["content"] == _ORIGINAL
                started.set()
                await release.wait()
                return OrganResponse(request.organ_id, _SUMMARY)
            parents.append(request)
            if phase == "dispatch" and change == "fragment" and len(parents) == 1:
                match = re.search(r"result_id=(result-\d+)", request.prompt)
                assert match
                action = ToolCall(
                    "read_tool_result",
                    "more",
                    {"result_id": match[1], "offset": 8000, "limit": 500},
                )
            elif (
                phase == "dispatch"
                and change in {"page", "fragment"}
                and len(parents) == (2 if change == "fragment" else 1)
            ):
                assert _ORIGINAL in (
                    dialogue_text(request) if change == "page" else _history(request)
                )
                action = ToolCall("subagent", "direct", {"task": _ORIGINAL})
            elif phase == "dispatch" and not request.tool_history:
                action = ToolCall("subagent", "delegate", {"task": "inspect the earlier exchange"})
            elif phase == "status" and not request.tool_history:
                action = ToolCall("subagent_status", "check", {"task_id": "sa-1"})
                if not usable:
                    later = ToolCall("subagent", "later", {"task": "must never start"})
                    return OrganResponse(request.organ_id, "", tool_calls=(action, later))
            elif phase == "status" and reuse and len(request.tool_history) == 1:
                assert _SUMMARY in _history(request)
                action = ToolCall("subagent", "again", {"task": "derive a follow-up"})
            else:
                action = _STOP
            return OrganResponse(request.organ_id, "", tool_calls=(action,))

    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=Organs(),
        identity=Identity.model_validate(
            {
                "facts": {"name": "test", "birthday": "2026-11-24"},
                "user": {"name": "test user", "accounts": [{"platform": "qq", "id": "owner"}]},
                "persona": {"immutable": "synthetic"},
            }
        ),
        config=HeartbeatConfig.model_validate(
            {
                "message_debounce_mode": "off",
                "planner_message_steering": False,
                "planner_subagent_enabled": True,
                "planner_subagent_async_enabled": True,
                "working_memory_enabled": working,
                "viewport_page_size": 10,
                "planner_input_limit_tokens": 12000 if change == "fragment" else None,
                "working_memory_capacity": 2,
                "working_memory_retain": 1,
            }
        ),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    heart.attach_channel("qq", lambda _message: None)
    heart.set_inbox_route_filter(lambda key: key == KEY)

    async def round_trip(stage: str, message: str | None = None) -> None:
        nonlocal phase
        phase = stage
        parents.clear()
        if message is not None:
            heart.submit(perception(KEY, stage, message))
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()

    try:
        key = replace(KEY, recipient_id="other") if change == "other_chat" else KEY

        def archive_command() -> int:
            command = store.archive(
                command_source, sender_name="", conversation_name="", notice=False
            )
            assert command is not None
            return command.id

        command_source = perception(
            key, "clear", "/clear_hard" if change == "hard" else "/clear_soft"
        )
        if change == "newer":
            old = store.add(perception(KEY, "before", "earlier"))
            assert old is not None
            store.mark_read([old.id])
        boundary = archive_command() if change in {"newer", "empty"} else None
        if change == "legacy":
            record_legacy(timeline, KEY, "legacy", _ORIGINAL)
        text = "unrelated inbox row" if change == "legacy" else _ORIGINAL
        if change == "fragment":
            text = "前" * 8100 + _ORIGINAL + "后" * 9900
        original = perception(KEY, "source", text)
        if change == "outgoing":
            item = store.add_delivered(replace(original, sender_id="bot"), sender_name="bot")
        else:
            item = store.add(original)
        assert item is not None
        store.mark_read([item.id])
        if change == "legacy":
            legacy = timeline.get(item.id)
            assert legacy is not None and legacy.content == _ORIGINAL
        if change == "other_ids":
            for i in range(2):
                extra = store.add(perception(KEY, f"later-{i}", "later"))
                assert extra is not None
                store.mark_read([extra.id])
        if key != KEY:
            assert store.add(perception(key, "other", "elsewhere")) is not None
        if boundary is None:
            boundary = archive_command()
        # Keep the control rows outside the visible page. Their only possible
        # dependency is the explicit history query, including a legacy ID collision.
        if change in {"other_ids", "newer", "legacy"}:
            for i in range(10):
                recent = store.add(perception(KEY, f"filler-{i}", f"latest {i}"))
                assert recent is not None
                store.mark_read([recent.id])
        heart.wake_up()
        await round_trip("dispatch", "look up the history")
        assert len(parents) == (3 if change == "fragment" else 2)
        if change == "fragment":
            assert _ORIGINAL not in parents[0].prompt
        if change in {"other_ids", "newer", "legacy"}:
            assert all(
                word not in dialogue_text(parents[0])
                for word in ("unrelated inbox row", "later", "earlier", _ORIGINAL)
            )
        await asyncio.wait_for(started.wait(), timeout=3)
        manager = heart._subagent_manager
        assert manager is not None
        [pending] = manager._tasks.values()
        if queued:
            release.set()
            await asyncio.wait_for(pending, timeout=3)
            assert len(heart._subagent_callbacks) == 1

        before = store.global_history_revision()
        if change == "recall":
            store.mark_recalled(KEY, "source")
        elif change == "rollback":

            def fail(_connection: sqlite3.Connection) -> None:
                raise sqlite3.OperationalError("synthetic rollback")

            monkeypatch.setattr(heart.focus_memory_store, "clear_active", fail)
            with pytest.raises(sqlite3.OperationalError, match="synthetic rollback"):
                await clear_working_memory(heart, command_source, before_id=boundary, hard=True)
            assert store.get_message_by_id(item.id) is not None
        elif change != "none" and not reuse:
            ids = await clear_working_memory(
                heart,
                command_source,
                before_id=boundary,
                hard=change == "hard",
            )
            assert (item.id in ids) == (not usable or change == "legacy")
            assert bool(ids) == (change != "empty")
            assert store.global_history_revision() == before
            assert (item.id in store.get_messages_by_ids([item.id])) == (item.id not in ids)
            assert item.id in {m.id for m in store.list_messages(KEY, visible_to_user=True)}

        release.set()
        await asyncio.wait_for(pending, timeout=3)
        await round_trip("callback")
        assert not heart._subagent_callbacks
        assert len(parents) == int(usable)
        if usable:
            assert _SUMMARY in dialogue_text(parents[0])
        snapshot = manager.snapshot()
        [record] = snapshot["recent"]
        assert record["status"] == ("completed" if queued or usable else "cancelled")
        assert _ORIGINAL not in str(snapshot)
        started.clear()
        release.clear()
        await round_trip("status", "check the task")
        assert len(parents) == (2 if usable else 1) + int(reuse)
        assert any(_SUMMARY in _history(request) for request in parents) == usable
        assert all(_SUMMARY not in dialogue_text(request) for request in parents)
        if not reuse:
            assert len(manager.snapshot()["recent"]) == 1
            return

        # This child never queried history itself. Its only source is the parent's status read.
        await asyncio.wait_for(started.wait(), timeout=3)
        [follow_up] = manager._tasks.values()
        if change == "reuse_clear":
            ids = await clear_working_memory(heart, command_source, before_id=boundary, hard=False)
            assert item.id in ids
        release.set()
        await asyncio.wait_for(follow_up, timeout=3)
        await round_trip("follow_up")
        statuses = {row["task_id"]: row["status"] for row in manager.snapshot()["recent"]}
        assert statuses["sa-1"] == "completed"
        if change == "reuse_clear":
            assert statuses["sa-2"] == "cancelled" and not parents
        else:
            assert statuses["sa-2"] == "completed" and len(parents) == 1
            assert _DERIVED in dialogue_text(parents[0])
    finally:
        release.set()
        await heart.shut_down()
        timeline.close()
