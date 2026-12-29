"""D499 frozen groups and dependencies across interrupted publication and recovery."""

import asyncio
import json
from datetime import timedelta
from pathlib import Path
from sqlite3 import Connection, OperationalError

import pytest

from aureus.attention.focus_memory import FocusMemory
from aureus.common import HeartbeatConfig
from aureus.common.sqlite import write_transaction
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.memory_clear import clear_working_memory
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from aureus.timeline.focus_memory import TOOL_PROJECTION, FocusItemKey
from tests.heartbeat.test_experience_groups import observe
from tests.heartbeat.test_experience_groups import rover as rover
from tests.heartbeat.test_memory_clear import WEB
from tests.heartbeat.test_memory_journey import Rover
from tests.heartbeat.test_qzone_threads import Row, comment
from tests.heartbeat.test_working_memory import _heartbeat, _Organs

pytestmark = pytest.mark.asyncio
_PREFERENCE = ModelPreference.PREFERRED


def _restart(zone: Rover) -> None:
    zone.close()
    zone.open()
    zone.memory = FocusMemory(
        zone.focus, zone.timeline, InboxStore(zone.database, zone.clock), capacity=5, retain=2
    )
    zone.platform.focus_memory = zone.memory


@pytest.mark.parametrize("failure", ["cancel", "writer"])
async def test_interrupted_rollup_is_atomic(
    rover: Rover, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    ids = await observe(rover, 5, "滚动前的长文" * 500)
    await rover.neutral(4)
    before = rover.focus.items()
    watermark = rover.timeline.get_latest_id()
    prompts: list[Row] = []

    async def summarize(request: OrganRequest) -> OrganResponse:
        prompts.append(json.loads(request.prompt))
        if failure == "cancel" and len(prompts) == 2:
            raise asyncio.CancelledError
        return OrganResponse("utils", f"草稿 {len(prompts)}")

    archive = rover.focus.archive_for_appended_summary

    def fail_after_archive(connection: Connection, keys: list[FocusItemKey]) -> None:
        archive(connection, keys)
        raise OperationalError("synthetic archive failure")

    with monkeypatch.context() as changes:
        if failure == "writer":
            changes.setattr(rover.focus, "archive_for_appended_summary", fail_after_archive)
        with pytest.raises(asyncio.CancelledError if failure == "cancel" else OperationalError):
            await rover.memory.compact(
                5, 2, rover.clock.now(), summarize, _PREFERENCE, input_limit=1024
            )
    assert len(prompts) >= 2 and prompts[1]["旧摘要"] == "草稿 1"
    assert rover.timeline.get_latest_id() == watermark
    assert rover.focus.items() == before and not rover.focus.summaries()
    _restart(rover)
    assert rover.focus.items() == before and not await rover.memory.summary()
    assert not rover.focus.archived_keys(watermark + 1)
    pages: list[Row] = []

    async def retry(request: OrganRequest) -> OrganResponse:
        pages.append(json.loads(request.prompt))
        return OrganResponse("utils", f"第 {len(pages)} 页")

    rolled = await rover.memory.compact(
        5, 2, rover.clock.now(), retry, _PREFERENCE, input_limit=1024
    )
    assert [r.id for r in rolled] == [r["record_id"] for r in before[:-2]]
    assert not pages[0]["旧摘要"] and len(pages) >= 2
    _restart(rover)
    [summary] = rover.focus.summaries()
    assert await rover.memory.summary() == f"第 {len(pages)} 页"
    assert json.loads(summary["metadata"])["group_sizes"] == [5, 1, 1]
    assert rover.focus.archived_keys(summary["id"]) == [("timeline", r.id) for r in rolled]
    assert rover.focus.items() == before[-2:]
    assert len(rover.timeline.get_many(ids)) == 5


async def test_frozen_batch_leaves_later_arrivals_pending(rover: Rover) -> None:
    await observe(rover, 5)
    await rover.neutral(4)
    before = rover.focus.items()

    async def later(request: OrganRequest) -> OrganResponse:
        await rover.neutral(1)
        await rover.memory.record_activity(
            "navigation", "刚打开大厅", scope_label=None, now=rover.clock.now()
        )
        return OrganResponse("utils", "仅初始批次")

    rolled = await rover.memory.compact(5, 2, rover.clock.now(), later, _PREFERENCE)
    assert [r.id for r in rolled] == [row["record_id"] for row in before[:-2]]
    _restart(rover)
    [summary] = rover.focus.summaries()
    assert json.loads(summary["metadata"])["activity_ids"] == []
    assert rover.focus.items()[:-1] == before[-2:]
    assert rover.focus.items()[-1]["record_id"] > before[-1]["record_id"]
    assert (await rover.memory.snapshot()).activities[-1].text == "刚打开大厅"


@pytest.mark.parametrize("hard", [False, True])
async def test_clear_during_group_rollup_retires_draft(
    rover: Rover, tmp_path: Path, hard: bool
) -> None:
    config = HeartbeatConfig(working_memory_capacity=5, working_memory_retain=2)
    heart = _heartbeat(
        tmp_path,
        rover.clock,
        rover.timeline,
        config,
        _Organs(),
        InboxStore(rover.database, rover.clock),
    )
    assert heart._working_memory is not None
    heart._working_memory.restore()
    rover.platform.focus_memory = rover.memory = heart._focus_memory
    await rover.neutral(5)

    async def prior(request: OrganRequest) -> OrganResponse:
        return OrganResponse("utils", "已提交的摘要")

    assert len(await rover.memory.compact(5, 2, rover.clock.now(), prior, _PREFERENCE)) == 3
    ids = await observe(rover, 5)
    await rover.neutral(2)

    async def clear(request: OrganRequest) -> OrganResponse:
        assert "车轮" in request.prompt
        await clear_working_memory(heart, WEB, before_id=None, hard=hard)
        return OrganResponse("utils", "过期草稿")

    assert not await rover.memory.compact(5, 2, rover.clock.now(), clear, _PREFERENCE)
    _restart(rover)
    assert not rover.focus.items() and not rover.focus.unseen(ids)
    assert await rover.memory.summary() == ("" if hard else "已提交的摘要")
    assert all(row["content"] != "过期草稿" for row in rover.focus.summaries())
    assert len(rover.timeline.get_many(ids)) == len(ids)


async def _read_own_post(rover: Rover) -> None:
    rover.own = [{"tid": "mine", "comment_num": 1, "is_private": False}]
    rover.details["mine", 0] = {
        "tid": "mine",
        "content": "隐藏前的车身",
        "comments": [comment(0, 2000, "遮挡")],
    }
    [post] = await rover.view()
    assert post["id"] == "mine"
    rover.clock.advance(timedelta(minutes=1))
    rover.own = []


async def _hide_post(rover: Rover) -> None:
    rover.own = [{"tid": "mine", "comment_num": 1, "is_private": True}]
    rover.pages.clear()
    await rover.view(history=True)


async def test_thread_becoming_private_before_publication_retires_draft(rover: Rover) -> None:
    await _read_own_post(rover)
    await rover.neutral(4)
    before = rover.focus.items()

    async def hide(request: OrganRequest) -> OrganResponse:
        assert "隐藏前的车身" in request.prompt
        await _hide_post(rover)
        return OrganResponse("utils", "过期草稿")

    assert not await rover.memory.compact(5, 2, rover.clock.now(), hide, _PREFERENCE)
    _restart(rover)
    assert rover.focus.items() == before and not rover.focus.summaries()
    assert [r["record_id"] for r in (await rover.memory.snapshot()).rows] == [
        row["record_id"] for row in before[2:]
    ]
    await rover.neutral(1)

    async def fresh(request: OrganRequest) -> OrganResponse:
        assert "过期草稿" not in request.prompt and "隐藏前的车身" not in request.prompt
        return OrganResponse("utils", "只剩天气")

    packed = await rover.memory.compact(5, 2, rover.clock.now(), fresh, _PREFERENCE)
    assert [r.id for r in packed] == [row["record_id"] for row in before[2:5]]
    assert await rover.memory.summary() == "只剩天气"


async def test_hidden_post_rebuilds_from_surviving_observations_and_original_activity(
    rover: Rover,
) -> None:
    await _read_own_post(rover)
    await observe(rover, 5)
    await rover.neutral(3)
    await rover.memory.record_activity(
        TOOL_PROJECTION, "工具状态", scope_label=None, now=rover.clock.now()
    )
    with write_transaction(rover.database, operation="test.legacy_activity") as connection:
        connection.execute(
            "INSERT INTO working_memory_activity_log(timestamp, kind, summary) "
            "VALUES (?, 'tool', ?)",
            (rover.clock.now().isoformat(), "旧版不安全参数"),
        )
    prompts: list[Row] = []

    async def summarize(request: OrganRequest) -> OrganResponse:
        assert "旧版不安全参数" not in request.prompt
        prompts.append(json.loads(request.prompt))
        return OrganResponse("utils", ("含车身", "仅车轮", "再次整理")[len(prompts) - 1])

    assert len(await rover.memory.compact(5, 2, rover.clock.now(), summarize, _PREFERENCE)) == 8
    [first] = rover.focus.summaries()
    original = rover.focus.archived_keys(first["id"])
    assert json.loads(first["metadata"])["group_sizes"] == [2, 5, 1]
    assert "隐藏前的车身" in str(prompts[0]) and "工具状态" in prompts[0]["自我轨迹"]
    pending = rover.focus.items()
    assert not await rover.memory.compact(5, 2, rover.clock.now(), summarize, _PREFERENCE)
    await _hide_post(rover)
    assert (await rover.memory.summary()).state == "stale"
    for i in range(11):
        rover.focus.add_activity(
            "navigation", f"后来的活动{i}", scope_label=None, now=rover.clock.now()
        )
    assert not await rover.memory.compact(5, 2, rover.clock.now(), summarize, _PREFERENCE)
    assert len(prompts) == 2
    recovery = prompts[1]
    assert recovery["旧摘要"] == "" and "隐藏前的车身" not in str(recovery)
    assert recovery["经历"] == prompts[0]["经历"][2:]
    assert recovery["自我轨迹"] == prompts[0]["自我轨迹"]
    assert rover.focus.items() == pending
    _restart(rover)
    assert await rover.memory.summary() == "仅车轮"
    _, rebuilt = rover.focus.summaries()
    metadata = json.loads(rebuilt["metadata"])
    assert metadata["archive_id"] == first["id"] and metadata["group_sizes"] == [2, 5, 1]
    assert rover.focus.archived_keys(first["id"]) == original
    await rover.neutral(3)
    assert len(await rover.memory.compact(5, 2, rover.clock.now(), summarize, _PREFERENCE)) == 3
    assert prompts[2]["旧摘要"] == "仅车轮"
    assert "隐藏前的车身" not in str(prompts[2])
    _restart(rover)
    assert await rover.memory.summary() == "再次整理"
