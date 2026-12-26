"""The original and its unpublished checkpoint share a transaction (D433, D490)."""

import json
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from aureus.common.sqlite import open_connection
from aureus.common.summary_work_schema import open_summary_work
from aureus.heartbeat import Heartbeat
from aureus.heartbeat.memory_clear import clear_working_memory
from aureus.memory import parse_delta
from aureus.memory.summary_store import open_summaries
from aureus.memory.summary_work import (
    Partition,
    WorkItem,
    checkpoint_delta,
    get_work,
    prepare_checkpoint,
    record_dispatch,
    refs_for,
    reserve_window,
)
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_memory_clear import WEB
from tests.heartbeat.test_memory_clear import host as host
from tests.heartbeat.test_memory_summary import Rig, _pending_summary
from tests.heartbeat.test_memory_summary import rig as rig
from tests.heartbeat.test_working_memory import NOW, cleanup_history
from tests.memory.test_summary_protocol import _delta, _statement, _window


def _stage(path: Path, part: Partition, sequence: int) -> WorkItem:
    excerpt = "星舟项目演练定在海桐馆"
    window = replace(_window(_statement(sequence, excerpt)), scope=part.scope)
    delta = parse_delta(json.dumps(_delta("海桐馆", sequence, excerpt)), window)
    with closing(open_connection(path)) as conn, conn:
        open_summaries(conn)
        open_summary_work(conn)
        work = reserve_window(conn, part, 0, refs_for(window), NOW)
        call = record_dispatch(conn, work, NOW, 1)
        return checkpoint_delta(conn, call, prepare_checkpoint(call, window, delta), NOW)


@pytest.mark.parametrize("withdrawal", [True, False])
def test_inbox_cleanup_discards_only_affected_checkpoints(rig: Rig, withdrawal: bool) -> None:
    window, delta = _pending_summary(rig)
    with closing(open_connection(rig.path)) as conn, conn:
        work = reserve_window(conn, Partition("inbox", rig.scope), 0, refs_for(window), NOW)
        call = record_dispatch(conn, work, NOW, 1)
        saved = checkpoint_delta(conn, call, prepare_checkpoint(call, window, delta), NOW)
    web = _stage(rig.path, Partition("timeline", ("web", "user_only")), 1)
    other = _stage(rig.path, Partition("inbox", ("other", "group")), 3)
    if withdrawal:
        rig.inbox.mark_recalled(rig.key, "m1")
    else:
        message = rig.inbox.get_visible_message(rig.key, 1)
        assert message is not None
        cleanup_history(rig.inbox, rig.clock, message)
    with closing(open_connection(rig.path)) as conn:
        updated = get_work(conn, work.key)
        assert updated.checkpoint is None and updated.revision == saved.revision + 1
        assert updated.state == "paused" and updated.attempts == 1
        assert get_work(conn, web.key) == web and get_work(conn, other.key) == other


@pytest.mark.asyncio
@pytest.mark.parametrize("hard", [False, True])
async def test_clear_discards_pending_material_from_hidden_chat(
    host: Heartbeat, tmp_path: Path, hard: bool
) -> None:
    path = tmp_path / "memory.db"
    record = host._timeline.append(
        "message",
        "星舟项目演练定在海桐馆",
        ActorType.USER,
        visibility=VisibilityScope.USER_ONLY,
        metadata={"channel": "web"},
    )
    web = _stage(path, Partition("timeline", ("web", "user_only")), record.id)
    other = _stage(path, Partition("inbox", ("other", "group")), record.id)
    assert await clear_working_memory(host, WEB, before_id=None, hard=hard) == {record.id}
    with closing(open_connection(path)) as conn:
        assert get_work(conn, web.key).checkpoint is None
        assert get_work(conn, other.key) == other
