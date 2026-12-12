"""正式心跳在空闲时进入 QQ 空间的合成回放（D300）。"""

import asyncio
from base64 import b64decode
from collections.abc import AsyncIterator
from datetime import UTC, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
import pytest_asyncio
from PIL import Image

from aureus.body import (
    Body,
    BodyReading,
    EnergyReading,
    EnergyTier,
    FatigueReading,
    SleepReading,
    StressReading,
)
from aureus.channels.onebot_transport import OneBotError, OneBotTransport
from aureus.channels.qzone import QzoneChannel
from aureus.common import AureusPaths, BodyConfig, BudgetCalendar, QQConfig
from aureus.common.config import QzoneConfig
from aureus.heartbeat.events import (
    EVENT_BOREDOM_RELIEVED,
    EVENT_BOREDOM_TRIGGERED,
    EVENT_DIARY_WRITTEN,
    EVENT_INNER_MONOLOGUE,
    EVENT_NIGHTLY_REFLECTION,
    EVENT_QZONE_ACTION,
    EVENT_QZONE_FEED_READ,
)
from aureus.heartbeat.public_gallery import PublicGallery
from aureus.heartbeat.qzone_platform import PublicWrite, QzonePlatform
from aureus.organs import CallAttempt, CallPurpose, OrganRequest, OrganResponse, ToolCall
from aureus.people import PeopleDirectory
from aureus.safety import Ledger, PermissionChecker
from aureus.timeline import ActorType, VisibilityScope
from tests.database_fixtures import prepare_test_database
from tests.heartbeat.test_main_loop import Factory, Harness, ScriptedOrgans, said


class FakeOneBot:
    def __init__(self) -> None:
        self.socket = object()
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.reject_post = False

    async def call_action(self, socket: object, action: str, params: dict[str, Any]) -> object:
        assert socket is self.socket
        self.calls.append((action, params))
        match action:
            case "get_qzone_feeds":
                return [
                    {"tid": "feed-1", "uin": 2000, "nickname": "合成好友", "content": "离线动态"}
                ]
            case "send_qzone_msg":
                if self.reject_post:
                    raise OneBotError("合成平台拒绝发帖")
                return {"tid": "own-1"}
            case "comment_qzone" | "delete_qzone_msg":
                return None
            case _:
                pytest.fail(f"意外空间动作 {action}")


class SpacePlanner(ScriptedOrgans):
    def __init__(self) -> None:
        super().__init__("收到来信。")
        self.entered = asyncio.Event()
        self.waiting: asyncio.Event | None = None
        self.space_requests: list[OrganRequest] = []

    async def call(self, request: OrganRequest) -> OrganResponse:
        if request.context.get("task") == "lobby":
            assert "visit_qzone" in {tool.name for tool in request.tools}
            return OrganResponse(
                "planner",
                "",
                tool_calls=(ToolCall("visit_qzone", "visit", {}),),
            )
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
    rig = factory.make(
        planner,
        people=people,
        impulse_arbiter_enabled=False,
        unified_lobby_wakeup_enabled=False,
    )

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
async def test_idle_qzone_cancel_before_work_starts(
    space_rig, recwarn: pytest.WarningsRecorder
) -> None:
    rig, planner, transport, _ = space_rig
    await rig.heartbeat._maybe_visit_qzone()
    thought = rig.heartbeat._thought
    assert thought is not None
    thought.task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await thought.task
    await rig.heartbeat.wait_for_thought()
    assert planner.space_requests == []
    assert transport.calls == []
    assert not [warning for warning in recwarn if "was never awaited" in str(warning.message)]


@pytest.mark.asyncio
async def test_lobby_visit_qzone_runs_existing_read_flow(space_rig) -> None:
    rig, planner, transport, _ = space_rig
    heartbeat = rig.heartbeat
    heartbeat._navigation.open_lobby("测试大厅访问空间")
    await heartbeat.beat()
    await heartbeat.wait_for_thought()
    assert not planner.space_requests
    await heartbeat.beat()
    await heartbeat.wait_for_thought()
    await heartbeat.beat()

    assert transport.calls == [("get_qzone_feeds", {"limit": 2})]
    assert len(rig.records(EVENT_QZONE_FEED_READ)) == 1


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
@pytest.mark.parametrize("unified", [True, False])
async def test_boredom_qzone_clears_after_confirmed_browse(
    space_rig,
    tmp_path: Path,
    unified: bool,
) -> None:
    rig, _, transport, _ = space_rig
    calendar = BudgetCalendar(UTC)
    ledger = Ledger(AureusPaths(tmp_path).database_file, rig.clock, calendar=calendar)
    ledger.open()
    try:
        heartbeat = rig.heartbeat
        heartbeat._body = Body(
            BodyConfig(
                sleep_enabled=False,
                boredom_time_constant_hours=0.1,
                boredom_allow_at_night=True,
            ),
            None,
            ledger,
            rig.clock,
            calendar,
            timeline=heartbeat._timeline,
        )
        heartbeat._boredom_stimulation.enabled = True
        if unified:
            heartbeat._config = heartbeat._config.model_copy(
                update={
                    "unified_lobby_wakeup_enabled": True,
                    "lobby_idle_wakeup_minutes": 60,
                }
            )
            await heartbeat.beat()
        rig.clock.advance(timedelta(minutes=20))
        await heartbeat.beat()
        if unified:
            assert heartbeat._navigation.pending_lobby
            await heartbeat.beat()
            await heartbeat.wait_for_thought()
            await heartbeat.beat()
        else:
            assert rig.records(EVENT_BOREDOM_TRIGGERED)[0].metadata["action"] == "qzone"
        assert not rig.records(EVENT_BOREDOM_RELIEVED)
        await heartbeat.wait_for_thought()
        await heartbeat.beat()
        assert transport.calls == [("get_qzone_feeds", {"limit": 2})]
        assert rig.records(EVENT_BOREDOM_RELIEVED)[-1].metadata["action"] == "qzone"
        assert heartbeat._reading is not None and heartbeat._reading.boredom.level == 0.0
    finally:
        ledger.close()


@pytest.mark.asyncio
async def test_idle_heartbeat_discovers_preapproved_public_writes(space_rig, monkeypatch) -> None:
    rig, planner, transport, _ = space_rig
    platform = rig.heartbeat._conversation.qzone
    assert platform is not None
    platform.config = platform.config.model_copy(
        update={
            "post_enabled": True,
            "comment_enabled": True,
            "browse_cooldown_seconds": 300,
            "post_cooldown_seconds": 600,
            "max_posts_per_day": 2,
        }
    )
    entry = rig.timeline.append(EVENT_DIARY_WRITTEN, "今天整理了合成学习笔记", ActorType.ME)
    action = "qzone_post"
    arguments: dict[str, Any] = {"source_id": entry.id, "content": "整理笔记有了新收获"}
    results: list[str] = []

    async def write(request: OrganRequest) -> OrganResponse:
        assert request.context["task"] == "qzone_visit"
        names = {tool.name for tool in request.tools}
        match len(request.tool_history):
            case 0:
                assert action not in names
                if action == "qzone_post":
                    assert f"{entry.id}:" in request.prompt and entry.content in request.prompt
                if action == "qzone_delete_post":
                    assert "own-1" in request.prompt
                call = ToolCall("tool_search", "find", {"query": action})
            case 1:
                assert action in names
                call = ToolCall(action, "write", arguments)
            case 2:
                results.append(request.tool_history[-1].results[0].content)
                call = ToolCall("stop", "done", {})
            case _:
                pytest.fail("空间 Planner 调用超出回放脚本")
        return OrganResponse("planner", "", tool_calls=(call,))

    async def visit() -> None:
        await rig.heartbeat.beat()
        await rig.heartbeat.wait_for_thought()
        await rig.heartbeat.beat()

    monkeypatch.setattr(planner, "call", write)
    await visit()
    assert "己方帖号：own-1" in results[-1]
    assert await platform.own_posts() == ["own-1"]

    action, arguments = "qzone_delete_post", {"feed_id": "own-1"}
    rig.clock.advance(timedelta(seconds=300))
    await visit()
    assert "冷却" in results[-1]
    assert [name for name, _ in transport.calls] == ["send_qzone_msg"]

    rig.clock.advance(timedelta(seconds=300))
    await visit()
    assert "平台确认" in results[-1]
    assert await platform.own_posts() == []

    await platform.browse(1)
    rig.clock.advance(timedelta(seconds=300))
    action, arguments = "qzone_comment", {"feed_id": "feed-1", "content": "谢谢分享"}
    await visit()
    assert "平台确认" in results[-1]
    assert transport.calls == [
        ("send_qzone_msg", {"content": "整理笔记有了新收获"}),
        ("delete_qzone_msg", {"tid": "own-1"}),
        ("get_qzone_feeds", {"limit": 1}),
        ("comment_qzone", {"tid": "feed-1", "uin": 2000, "content": "谢谢分享"}),
    ]
    receipts = rig.records(EVENT_QZONE_ACTION)
    assert [(row.metadata["action"], row.metadata["outcome"]) for row in receipts] == [
        ("post", "success"),
        ("delete", "rejected"),
        ("delete", "success"),
        ("browse", "success"),
        ("comment", "success"),
    ]
    assert receipts[0].metadata["source_id"] == entry.id
    assert all(row.visibility is VisibilityScope.PRIVATE for row in receipts)

    sources = await platform.post_sources()
    assert entry.id in sources
    cases: tuple[tuple[PublicWrite, dict[str, Any]], ...] = (
        ("post", {"source_id": entry.id + 100, "content": "虚构来源"}),
        ("post", {"source_id": entry.id, "content": "重复发帖"}),
        ("comment", {"feed_id": "unknown", "content": "评论未知动态"}),
        ("comment", {"feed_id": "feed-1", "content": "冷却内再次评论"}),
        ("delete", {"feed_id": "feed-1"}),
    )
    rig.clock.advance(timedelta(seconds=300))
    for kind, proposed in cases:
        assert "未获准" in await platform.public_write(kind, proposed, sources, lambda: True)
    rig.clock.advance(timedelta(seconds=platform.config.comment_cooldown_seconds))
    rig.heartbeat.halt("合成急停")
    assert "未获准" in await platform.public_write("comment", arguments, sources, lambda: True)
    assert len(transport.calls) == 4
    assert all(
        event.metadata["outcome"] == "rejected"
        for event in rig.records(EVENT_QZONE_ACTION)[len(receipts) :]
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("exhausted", [True, False], ids=["budget", "platform-rejection"])
async def test_idle_qzone_post_audits_budget_block_or_platform_rejection(
    space_rig: tuple[Harness, SpacePlanner, FakeOneBot, PeopleDirectory],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    exhausted: bool,
) -> None:
    rig, planner, transport, _ = space_rig
    platform = rig.heartbeat._conversation.qzone
    assert platform is not None
    platform.config = platform.config.model_copy(update={"post_enabled": True})
    transport.reject_post = True
    entry = rig.timeline.append(EVENT_DIARY_WRITTEN, "整理了学习笔记", ActorType.ME)
    content = "整理笔记有了新收获"
    results: list[str] = []
    calendar = BudgetCalendar(UTC)
    ledger = Ledger(AureusPaths(tmp_path).database_file, rig.clock, calendar=calendar)
    ledger.open()
    try:
        body = Body(
            BodyConfig(sleep_enabled=False, user_reserve_fraction=0.5),
            10_000,
            ledger,
            rig.clock,
            calendar,
            timeline=rig.heartbeat._timeline,
        )
        monkeypatch.setattr(rig.heartbeat, "_body", body)

        async def propose(request: OrganRequest) -> OrganResponse:
            assert request.context["task"] == "qzone_visit"
            names = {tool.name for tool in request.tools}
            match len(request.tool_history):
                case 0:
                    assert "qzone_post" not in names
                    assert body.refusal_reason(CallPurpose.OPTIONAL) is None
                    call = ToolCall("tool_search", "find", {"query": "qzone_post"})
                case 1:
                    assert "qzone_post" in names
                    if exhausted:
                        # 当轮规划已经获准，计入合成用量后才耗尽可选额度。
                        ceiling = body.read_energy().optional_ceiling
                        assert ceiling is not None and ceiling > 0
                        ledger.record("planner", [CallAttempt("fake", "fake", ceiling, 0)])
                        assert body.refusal_reason(CallPurpose.OPTIONAL)
                        assert body.read_energy().tier not in (EnergyTier.LOW, EnergyTier.OVERDRAFT)
                    call = ToolCall(
                        "qzone_post", "post", {"source_id": entry.id, "content": content}
                    )
                case 2:
                    [result] = request.tool_history[-1].results
                    assert result.call_id == "post"
                    results.append(result.content)
                    call = ToolCall("stop", "done", {})
                case _:
                    pytest.fail("空间 Planner 调用超出回放脚本")
            return OrganResponse("planner", "", tool_calls=(call,))

        monkeypatch.setattr(planner, "call", propose)
        await rig.heartbeat.beat()
        await rig.heartbeat.wait_for_thought()
        await rig.heartbeat.beat()

        [result] = results
        assert ("未获准" if exhausted else "平台未确认") in result
        assert transport.calls == ([] if exhausted else [("send_qzone_msg", {"content": content})])
        outcome = "rejected" if exhausted else "failed"
        [receipt] = rig.records(EVENT_QZONE_ACTION)
        assert receipt.metadata["outcome"] == outcome
        assert receipt.metadata["action"] == "post" and receipt.metadata["target_id"] == ""
        assert receipt.metadata["source_id"] == entry.id
        assert receipt.visibility is VisibilityScope.PRIVATE
        [action] = platform.snapshot()["actions"]
        assert (action["action_kind"], action["outcome"]) == ("post", outcome)
        assert await platform.own_posts() == []
    finally:
        ledger.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("removed", [False, True])
async def test_gallery_post_reads_only_current_public_image(
    space_rig, tmp_path, monkeypatch, removed
):
    rig, planner, transport, _ = space_rig
    platform = rig.heartbeat._conversation.qzone
    assert platform is not None
    work = tmp_path / "个人工作目录"
    gallery = PublicGallery(str(work))
    asset = work / "Gallery" / "观测图.png"
    Image.new("RGB", (3, 4), "blue").save(asset)
    expected = asset.read_bytes()
    chat_image = tmp_path / "聊天图片.png"
    chat_image.write_bytes(expected)
    (asset.parent / "伪图.png").write_bytes(b"invalid")
    (asset.parent / "链接.png").hardlink_to(chat_image)
    assert gallery.names() == [asset.name]
    for invalid in ("../聊天图片.png", str(chat_image), "伪图.png", "链接.png"):
        with pytest.raises(ValueError):
            gallery.read(invalid)
    platform.gallery = gallery
    platform.config = platform.config.model_copy(update={"post_enabled": True})
    diary = rig.timeline.append(EVENT_DIARY_WRITTEN, "合成观测收获", ActorType.ME)

    async def propose(request: OrganRequest) -> OrganResponse:
        match len(request.tool_history):
            case 0:
                assert asset.name in request.prompt and str(work) not in request.prompt
                assert chat_image.name not in request.prompt
                call = ToolCall("tool_search", "find", {"query": "qzone_post"})
            case 1:
                if removed:
                    asset.unlink()
                call = ToolCall(
                    "qzone_post",
                    "post",
                    {"source_id": diary.id, "content": "合成收获", "image_asset_ids": [asset.name]},
                )
            case 2:
                call = ToolCall("stop", "done", {})
            case _:
                pytest.fail("意外空间轮次")
        return OrganResponse("planner", "", tool_calls=(call,))

    monkeypatch.setattr(planner, "call", propose)
    await rig.heartbeat.beat()
    await rig.heartbeat.wait_for_thought()
    await rig.heartbeat.beat()
    [receipt] = rig.records(EVENT_QZONE_ACTION)
    if removed:
        assert not transport.calls and receipt.metadata["outcome"] == "rejected"
    else:
        [(action, params)] = transport.calls
        assert action == "send_qzone_msg" and params["content"] == "合成收获"
        [encoded] = params["images"]
        assert encoded.startswith("base64://") and b64decode(encoded[9:]) == expected
        assert receipt.metadata["image_asset_ids"] == [asset.name]
        assert receipt.metadata["outcome"] == "success"


@pytest.mark.asyncio
@pytest.mark.parametrize("browse_enabled", [False, True])
async def test_public_write_visit_does_not_depend_on_browsing(
    space_rig, monkeypatch: pytest.MonkeyPatch, browse_enabled: bool
) -> None:
    rig, planner, transport, _ = space_rig
    platform = rig.heartbeat._conversation.qzone
    assert platform is not None
    platform.config = platform.config.model_copy(
        update={"browse_enabled": browse_enabled, "max_browses_per_day": 0, "post_enabled": True}
    )
    diary = rig.timeline.append(EVENT_DIARY_WRITTEN, "普通日记", ActorType.ME)
    reflection = rig.timeline.append(
        EVENT_NIGHTLY_REFLECTION, "普通沉淀", ActorType.ME, metadata={"source_ids": []}
    )
    for number in range(3):
        rig.timeline.append(
            EVENT_NIGHTLY_REFLECTION,
            "仅供工作记忆",
            ActorType.ME,
            metadata={"source_ids": [number + 1]},
        )
    assert await platform.post_sources() == {
        diary.id: diary.content,
        reflection.id: reflection.content,
    }
    requests: list[OrganRequest] = []

    async def leave(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse("planner", "", tool_calls=(ToolCall("stop", "leave", {}),))

    monkeypatch.setattr(planner, "call", leave)
    await rig.heartbeat.beat()
    await rig.heartbeat.wait_for_thought()
    [request] = requests
    assert request.context["task"] == "qzone_visit"
    assert "qzone_post" in request.system_context
    assert ("qzone_browse_feeds" in request.system_context) is browse_enabled
    assert diary.content in request.prompt and reflection.content in request.prompt
    assert "仅供工作记忆" not in request.prompt
    assert not transport.calls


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
    assert [sent.content for sent in rig.sent] == ["收到来信。"]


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
