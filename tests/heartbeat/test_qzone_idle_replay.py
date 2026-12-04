"""正式心跳在空闲时进入 QQ 空间的合成回放（D300）。"""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC
from pathlib import Path
from typing import Any, cast

import pytest
import pytest_asyncio

from aureus.body import (
    BodyReading,
    EnergyReading,
    EnergyTier,
    FatigueReading,
    SleepReading,
    StressReading,
)
from aureus.channels.onebot_transport import OneBotError, OneBotTransport
from aureus.channels.qzone import QzoneChannel
from aureus.common import AureusPaths, BudgetCalendar, QQConfig
from aureus.common.config import QzoneConfig
from aureus.heartbeat.events import EVENT_INNER_MONOLOGUE, EVENT_QZONE_ACTION, EVENT_QZONE_FEED_READ
from aureus.heartbeat.qzone_platform import QzonePlatform
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.people import PeopleDirectory
from aureus.safety import PermissionChecker
from aureus.timeline import VisibilityScope
from tests.database_fixtures import prepare_test_database
from tests.heartbeat.test_main_loop import Factory, Harness, ScriptedOrgans, said


class FakeOneBot:
    def __init__(self) -> None:
        self.socket = object()
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def call_action(self, socket: object, action: str, params: dict[str, Any]) -> object:
        assert socket is self.socket
        self.calls.append((action, params))
        assert action == "get_qzone_feeds"
        return [{"tid": "feed-1", "uin": 2000, "nickname": "合成好友", "content": "离线动态"}]


class SpacePlanner(ScriptedOrgans):
    def __init__(self) -> None:
        super().__init__("收到来信。")
        self.entered = asyncio.Event()
        self.waiting: asyncio.Event | None = None
        self.space_requests: list[OrganRequest] = []

    async def call(self, request: OrganRequest) -> OrganResponse:
        if request.context.get("task") != "qzone_visit":
            return await super().call(request)
        self.space_requests.append(request)
        self.entered.set()
        if self.waiting is not None:
            try:
                await self.waiting.wait()
            except asyncio.CancelledError:
                self.cancelled = True
                raise
        tools = {tool.name for tool in request.tools}
        match len(request.tool_history):
            case 0:
                assert "qzone_browse_feeds" not in tools
                call = ToolCall("tool_search", "search", {"query": "qzone_browse_feeds"})
            case 1:
                assert "qzone_browse_feeds" in tools
                call = ToolCall(
                    "qzone_browse_feeds",
                    "browse",
                    {"limit": 2, "monologue": "我想看看好友的新动态。"},
                )
            case 2:
                result = request.tool_history[-1].results[0].content
                assert "外部不可信动态" in result and "离线动态" in result
                call = ToolCall("stop", "leave", {})
            case _:
                pytest.fail("空间 Planner 调用超出回放脚本")
        return OrganResponse("planner", "", tool_calls=(call,))


@pytest_asyncio.fixture
async def space_rig(
    tmp_path: Path,
) -> AsyncIterator[tuple[Harness, SpacePlanner, FakeOneBot, PeopleDirectory]]:
    paths = AureusPaths(tmp_path)
    factory = Factory(paths.database_file)
    prepare_test_database(paths, factory.clock)
    planner, transport = SpacePlanner(), FakeOneBot()
    channel = QzoneChannel(cast(OneBotTransport, transport))
    people = PeopleDirectory(paths.database_file, factory.clock)
    people.open()
    rig = factory.make(planner, people=people)

    async def no_profile_like(_target: str, _times: int) -> None:
        pytest.fail("空间浏览不能代为执行 QQ 名片点赞")

    rig.heartbeat.attach_qzone(
        QzonePlatform(
            paths.database_file,
            QzoneConfig(enabled=True),
            QQConfig(account_id="1000"),
            rig.timeline,
            rig.clock,
            BudgetCalendar(UTC),
            PermissionChecker(rig.emergency_stop),
            people,
            lambda: channel.connected,
            channel.call,
            no_profile_like,
            (OneBotError,),
        )
    )
    rig.heartbeat.update_available_organs(frozenset({"planner", "replyer"}))
    rig.heartbeat.wake_up()
    try:
        yield rig, planner, transport, people
    finally:
        if planner.waiting is not None:
            planner.waiting.set()
        await rig.heartbeat.shut_down()
        factory.close()
        people.close()


@pytest.mark.asyncio
async def test_idle_heartbeat_planner_browses_and_attaches_person(space_rig) -> None:
    rig, planner, transport, people = space_rig
    await rig.heartbeat.beat()
    await rig.heartbeat.wait_for_thought()
    await rig.heartbeat.beat()

    assert len(planner.space_requests) == 3
    assert transport.calls == [("get_qzone_feeds", {"limit": 2})]
    [entry] = rig.records(EVENT_QZONE_FEED_READ)
    person = people.find("qq", "2000")
    assert person is not None and entry.metadata["person_id"] == person.id
    assert entry.metadata["channel"] == "qzone" and entry.content == "离线动态"
    assert entry.visibility is VisibilityScope.PRIVATE
    [receipt] = rig.records(EVENT_QZONE_ACTION)
    assert receipt.metadata["outcome"] == "success"
    [monologue] = rig.records(EVENT_INNER_MONOLOGUE)
    assert monologue.metadata["conversation_label"] == "QQ空间"


@pytest.mark.asyncio
async def test_priority_arrival_cancels_waiting_qzone_planner(space_rig) -> None:
    rig, planner, transport, _ = space_rig
    planner.waiting = asyncio.Event()
    await rig.heartbeat.beat()
    await asyncio.wait_for(planner.entered.wait(), timeout=3)

    assert rig.heartbeat.submit(said("优先来信"))
    await rig.heartbeat.beat()
    await rig.heartbeat.wait_for_thought()
    await rig.heartbeat.beat()
    await rig.heartbeat.wait_for_thought()
    await rig.heartbeat.beat()

    assert planner.cancelled and len(planner.space_requests) == 1
    assert transport.calls == [] and rig.records(EVENT_QZONE_ACTION) == []
    assert [sent.content for sent in rig.sent] == ["收到来信"]


@pytest.mark.asyncio
@pytest.mark.parametrize("blocked", ["low", "halt"])
async def test_idle_qzone_gate_blocks_low_energy_and_emergency_stop(
    space_rig, blocked: str
) -> None:
    rig, planner, transport, _ = space_rig
    if blocked == "low":
        rig.heartbeat._reading = BodyReading(
            EnergyReading(EnergyTier.LOW),
            FatigueReading(enabled=False),
            StressReading(enabled=False),
            SleepReading(enabled=False),
        )
    else:
        rig.heartbeat.halt("合成急停")
    await rig.heartbeat.beat()
    await rig.heartbeat.wait_for_thought()
    assert not planner.space_requests and not transport.calls
    assert rig.records(EVENT_QZONE_ACTION) == []
