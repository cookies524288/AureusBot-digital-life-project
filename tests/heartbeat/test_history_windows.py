"""T8. Selection through the real source filters, immutable previews and idle admission."""

from collections.abc import Iterator
from contextlib import closing
from datetime import timedelta
from sqlite3 import Connection
from typing import Literal

import pytest

from aureus.common.sqlite import open_connection
from aureus.heartbeat.memory_summary_source import WEB_PRIVATE_SCOPE, PlatformSummarySource
from aureus.memory.history_jobs import (
    MAX_HISTORY_WINDOWS,
    HistoryBatch,
    HistoryJob,
    HistoryRequest,
    HistoryWindow,
)
from aureus.memory.summary_work import Partition, StaleWorkError, progress
from aureus.organs import OrganRequest, OrganResponse
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_memory_summary import _PREFERENCE, Rig, _proposal
from tests.heartbeat.test_memory_summary import rig as rig
from tests.heartbeat.test_summary_work import _empty, _originals


@pytest.fixture
def db(rig: Rig) -> Iterator[Connection]:
    rig.index.summary_person_for_claim = lambda _conn, _scope, account: {"200": 1, "201": 2}.get(
        account
    )
    rig.index.summary_scope_allowed = rig.source.allows_scope
    with closing(open_connection(rig.path)) as conn:
        yield conn


def _freeze(db: Connection) -> None:
    with db:
        db.execute(
            """UPDATE memory_summary_cutover SET sequence=coalesce(
                (SELECT max(id) FROM inbox_messages),0) WHERE family='inbox'"""
        )
        db.execute(
            """UPDATE memory_summary_cutover SET sequence=coalesce(
                (SELECT max(id) FROM timeline),0) WHERE family='timeline'"""
        )


def _selected(
    source: PlatformSummarySource, db: Connection, request: HistoryRequest
) -> list[HistoryWindow]:
    return [
        window
        for page in source.history.select(db, request, lambda _: True, 3)
        for window in page.windows
    ]


def _batch(window: HistoryWindow, request: HistoryRequest) -> HistoryBatch:
    return HistoryBatch(
        window.partition,
        window.start,
        window.refs,
        window.earlier,
        window.through,
        key="test",
        revision=1,
        position=1,
        work=None,
        mode=request.mode,
        person_id=request.person_id,
    )


@pytest.mark.asyncio
async def test_scope_person_date_intersection_and_holes(rig: Rig, db: Connection) -> None:
    start = rig.clock.now()
    rig.add("a", "初次记录")
    rig.add("b", "另一位成员的发言", sender="201")
    rig.add("c", "第二次记录")
    rig.clock.advance(timedelta(days=1))
    rig.add("d", "边界之外")
    rig.add("other", "无权访问的记录", recipient="301")
    _freeze(db)
    rig.add("new", "切换后的新来信")
    source = rig.source
    assert source.history.scopes(db, lambda _: True) == (rig.scope,)
    assert source.history.scopes(db, lambda _: False) == ()
    assert source.history.eligible_count(db, lambda _: True) == 5
    request = HistoryRequest(
        "selected", person_id=1, scope=rig.scope, since=start, before=rig.clock.now()
    )
    first, last = _selected(source, db, request)
    assert (first.start, first.until, first.through) == (0, 1, None)
    assert (last.start, last.until, last.through) == (2, 3, None)
    assert not _selected(source, db, HistoryRequest("selected", person_id=3))
    await _start(rig, request, 2)
    remaining = _selected(source, db, HistoryRequest("all"))
    assert [(w.start, w.until) for w in remaining] == [(1, 2), (3, 4)]
    assert remaining[-1].through == 5
    assert source.history.eligible_count(db, lambda _: True) == 3
    batch = _batch(first, request)
    assert source.history.restore(db, batch)
    rig.index.summary_person_for_claim = lambda *_: 2
    assert source.history.restore(db, batch) is None


def test_priority_and_verified_web_context(rig: Rig, db: Connection) -> None:
    source = PlatformSummarySource(rig.inbox, rig.index, rig.timeline, clock=rig.clock)
    source.web_enabled = lambda: True
    source.allows = lambda _: True
    rig.add("a", "听说要改成山地车。")
    rig.add("b", "我的车换成公路车了。")
    rig.add("c", "名字里有机器人")
    rig.add(
        "d", "直接发给你", kind="private", recipient="200", visibility=VisibilityScope.USER_ONLY
    )
    rig.add("e", "你今天去了哪里？", sender="100", outgoing=True)
    rig.add("f", "远山镇", quote="e")
    event = rig.timeline.append(
        "message",
        "合成网页来信",
        ActorType.USER,
        actor_id="local",
        visibility=VisibilityScope.USER_ONLY,
        metadata={"channel": "web", "trust": "verified_user"},
    )
    _freeze(db)
    correction, direct, private, web = _selected(source, db, HistoryRequest("priority"))
    assert [row.sequence for row in correction.refs] == [2]
    assert [row.sequence for row in direct.refs] == [6]
    assert [row.sequence for row in direct.earlier] == [5]
    assert [row.sequence for row in private.refs] == [4]
    assert web.partition.scope == WEB_PRIVATE_SCOPE and web.until == event.id
    assert source.history.eligible_count(db, lambda _: True) == 7
    source.web_enabled = lambda: False
    assert source.history.restore(db, _batch(web, HistoryRequest("priority"))) is None
    rig.inbox.mark_recalled(rig.key, "b")
    assert source.history.restore(db, _batch(correction, HistoryRequest("priority"))) is None


@pytest.mark.asyncio
async def test_selected_history_never_refreshes_context_without_confirmation(
    rig: Rig, db: Connection
) -> None:
    rig.add("q", "去哪里骑行？", sender="201")
    rig.add("a", "远山镇")
    _freeze(db)
    allows = rig.source.allows_scope
    request = HistoryRequest("selected", person_id=1)
    preview = rig.index.preview_history(request, allows)
    assert preview.eligible == 1
    rig.inbox.mark_recalled(rig.key, "q")
    with pytest.raises(StaleWorkError):
        await rig.index.start_history(preview.reference, 1, allows)
    assert await rig.index.ready_history(allows) is None
    await _start(rig, request, 1)
    rig.index.summary_person_for_claim = lambda *_: 2
    assert (await rig.runner.run(_empty, _PREFERENCE)).reason == "source_changed"
    assert rig.source.history.eligible_count(db, allows) == 1


def test_paged_history_never_grows_a_snapshot(rig: Rig, db: Connection) -> None:
    for i in range(MAX_HISTORY_WINDOWS + 3):
        rig.add(f"message{i}", "长期练习双拼。")
    _freeze(db)
    pages = rig.source.history.select(db, HistoryRequest("all"), lambda _: True, 1)
    db.execute("BEGIN")
    first = next(pages)
    assert len(first.windows) == MAX_HISTORY_WINDOWS and first.input_chars > 0
    rig.add("future", "不得补入已确认范围")
    [second] = pages
    assert len(second.windows) == 3 and second.windows[-1].through == MAX_HISTORY_WINDOWS + 3
    db.rollback()


async def _start(rig: Rig, request: HistoryRequest, expected: int) -> HistoryJob:
    allows = rig.source.allows_scope
    preview = rig.index.preview_history(request, allows)
    assert preview.eligible == expected
    return await rig.index.start_history(preview.reference, expected, allows)


@pytest.mark.asyncio
async def test_confirmed_holes_do_not_block_fresh_work(rig: Rig, db: Connection) -> None:
    rig.add("a", "原件甲")
    rig.add("b", "原件乙", sender="201")
    rig.add("c", "原件丙")
    _freeze(db)
    await _start(rig, HistoryRequest("selected", person_id=1), 2)
    partition = Partition("inbox", rig.scope, "historical")
    rig.add("new", "新来信")
    rig.add("new2", "另一条新来信")
    seen = []

    async def answer(request: OrganRequest) -> OrganResponse:
        seen.append(_originals(request))
        return await _empty(request)

    for _ in range(3):
        assert (await rig.runner.run(answer, _PREFERENCE)).completed
    assert seen == [["新来信", "另一条新来信"], ["原件甲"], ["原件丙"]]
    assert progress(db, partition).resolved == 1
    assert rig.index.history_jobs(rig.source.allows_scope)[0].state == "completed"
    assert rig.source.history.eligible_count(db, rig.source.allows_scope) == 1
    await _start(rig, HistoryRequest("all"), 1)
    assert (await rig.runner.run(answer, _PREFERENCE)).completed
    assert seen[-1] == ["原件乙"] and progress(db, partition).resolved == 3
    assert progress(db, Partition("inbox", rig.scope)).resolved == 5
    assert rig.source.history.eligible_count(db, rig.source.allows_scope) == 0
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["pause", "cancel"])
async def test_manual_change_owns_the_inflight_result(
    rig: Rig, db: Connection, action: Literal["pause", "cancel"]
) -> None:
    rig.add("before", "我住在湖边路。")
    _freeze(db)
    job = await _start(rig, HistoryRequest("all"), 1)
    allows = rig.source.allows_scope
    calls = 0

    async def response(request: OrganRequest) -> OrganResponse:
        nonlocal calls
        calls += 1
        if calls == 1:
            updated = await rig.index.control_history(job.key, job.revision, action, allows)
            if action == "pause":
                await rig.index.control_history(job.key, updated.revision, "resume", allows)
        return OrganResponse(request.organ_id, _proposal("湖边路"))

    result = await rig.runner.run(response, _PREFERENCE)
    assert result.reason == "source_changed"
    assert not rig.index.summary_reference(rig.scope)[2]
    if action == "cancel":
        assert await rig.index.ready_history(allows) is None
        await _start(rig, HistoryRequest("all"), 1)
    rig.clock.advance(timedelta(minutes=3))
    assert (await rig.runner.run(response, _PREFERENCE)).facts_written == 1
    assert calls == 2 and rig.index.summary_reference(rig.scope)[2]
    assert [
        tuple(row)
        for row in db.execute(
            "SELECT state,attempts FROM memory_summary_work WHERE lane='historical'"
        )
    ] == [("committed", 2)]


@pytest.mark.asyncio
async def test_no_automatic_authority_or_replacement(rig: Rig, db: Connection) -> None:
    rig.add("before", "我住在湖边路。")
    _freeze(db)
    allows = rig.source.allows_scope
    rig.index.preview_history(HistoryRequest("all"), allows)
    assert await rig.index.ready_history(allows) is None
    await _start(rig, HistoryRequest("all"), 1)
    rig.source.allows = lambda _: False
    assert await rig.index.ready_history(allows) is None
    rig.source.allows = lambda key: key == rig.key
    rig.inbox.mark_recalled(rig.key, "before")
    rig.add("after", "不在原先确认的范围内")
    result = await rig.runner.run(_empty, _PREFERENCE)
    assert result.reason == "source_changed"
    assert await rig.index.ready_history(allows) is None
    assert rig.source.history.eligible_count(db, allows) == 1
    assert not db.execute("SELECT 1 FROM memory_summary_work").fetchall()
