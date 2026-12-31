"""正式心跳在空闲时进入 QQ 空间的合成回放（D300）。"""

import asyncio
import re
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
from aureus.heartbeat import MessageRoute, Perception, TrustLevel
from aureus.heartbeat.events import (
    EVENT_BOREDOM_RELIEVED,
    EVENT_BOREDOM_TRIGGERED,
    EVENT_DIARY_WRITTEN,
    EVENT_INNER_MONOLOGUE,
    EVENT_NIGHTLY_REFLECTION,
    EVENT_QZONE_ACTION,
    EVENT_QZONE_FEED_READ,
)
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.public_gallery import PublicGallery
from aureus.heartbeat.qzone_operations import QzoneOperations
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
        self.reject_like = False
        self.pages: dict[int, list[dict[str, Any]]] = {}

    async def call_action(self, socket: object, action: str, params: dict[str, Any]) -> object:
        assert socket is self.socket
        self.calls.append((action, params))
        match action:
            case "get_qzone_feeds":
                if self.pages:
                    return {"feeds": self.pages[params["page_num"]]}
                return [
                    {"tid": "feed-1", "uin": 2000, "nickname": "合成好友", "content": "离线动态"}
                ]
            case "send_qzone_msg":
                if self.reject_post:
                    raise OneBotError("合成平台拒绝发帖")
                return {"tid": "own-1"}
            case "comment_qzone" if "comment_id" in params:
                return {
                    "parent_comment_id": params["comment_id"],
                    "parent_comment_uin": params["comment_uin"],
                }
            case "like_qzone" if self.reject_like:
                raise OneBotError("合成平台未确认点赞")
            case "comment_qzone" | "delete_qzone_msg" | "like_qzone":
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
                assert "qzone_browse_feeds" in tools
                call = ToolCall(
                    "qzone_browse_feeds",
                    "browse",
                    {"limit": 2, "monologue": "我想看看好友的新动态。"},
                )
            case 1:
                result = request.tool_history[-1].results[0].content
                assert "内容见当前页面信息" in result
                assert "外部不可信动态" in request.prompt
                if len(self.space_requests) == 2:
                    assert "离线动态" in request.prompt
                call = ToolCall("stop", "leave", {})
            case _:
                pytest.fail("空间 Planner 调用超出回放脚本")
        return OrganResponse("planner", "", tool_calls=(call,))


legacy_memory = pytest.mark.parametrize(
    "space_rig", [(False, False), (True, False), (False, True), (True, True)], indirect=True
)


@pytest_asyncio.fixture
async def space_rig(
    tmp_path: Path,
    request: pytest.FixtureRequest,
) -> AsyncIterator[tuple[Harness, SpacePlanner, FakeOneBot, PeopleDirectory]]:
    paths = AureusPaths(tmp_path)
    factory = Factory(paths.database_file)
    prepare_test_database(paths, factory.clock)
    planner, transport = SpacePlanner(), FakeOneBot()
    channel = QzoneChannel(cast(OneBotTransport, transport))
    people = PeopleDirectory(paths.database_file, factory.clock)
    people.open()
    ordinary, curated = getattr(request, "param", (True, True))
    rig = factory.make(
        planner,
        inbox_store=InboxStore(paths.database_file, factory.clock),
        working_memory_enabled=ordinary,
        focus_working_memory_enabled=curated,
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
            QzoneOperations(
                connected=lambda: channel.connected,
                space=channel.call,
                profile_like=no_profile_like,
                platform_errors=(OneBotError,),
            ),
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

    assert transport.calls == [("get_qzone_feeds", {"page_num": 1, "count": 2})]
    assert len(rig.records(EVENT_QZONE_FEED_READ)) == 1


@pytest.mark.asyncio
async def test_idle_heartbeat_planner_browses_and_attaches_person(space_rig) -> None:
    rig, planner, transport, people = space_rig
    await rig.heartbeat.beat()
    await rig.heartbeat.wait_for_thought()
    await rig.heartbeat.beat()

    assert len(planner.space_requests) == 2
    assert transport.calls == [("get_qzone_feeds", {"page_num": 1, "count": 2})]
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
        assert transport.calls == [("get_qzone_feeds", {"page_num": 1, "count": 2})]
        assert rig.records(EVENT_BOREDOM_RELIEVED)[-1].metadata["action"] == "qzone"
        assert heartbeat._reading is not None and heartbeat._reading.boredom.level == 0.0
    finally:
        ledger.close()


@pytest.mark.asyncio
@legacy_memory
async def test_idle_heartbeat_discovers_default_public_writes(space_rig, monkeypatch) -> None:
    rig, planner, transport, _ = space_rig
    platform = rig.heartbeat._conversation.qzone
    assert platform is not None
    platform.config = platform.config.model_copy(
        update={
            "browse_cooldown_seconds": 300,
            "post_cooldown_seconds": 600,
            "max_posts_per_day": 1,
        }
    )
    entry = rig.timeline.append(EVENT_DIARY_WRITTEN, "今天整理了合成学习笔记", ActorType.ME)
    assert platform.focus_memory is not None
    await platform.focus_memory.record_rule_items(
        [entry], reason="selected", scope_label="diary", now=rig.clock.now()
    )
    action = "qzone_post"
    arguments: dict[str, Any] = {"source_id": entry.id, "intent": "分享笔记收获"}
    results: list[str] = []
    drafts: list[str] = []

    async def write(request: OrganRequest) -> OrganResponse:
        if request.context["task"] == "reply":
            assert request.organ_id == "replyer" and request.purpose is CallPurpose.OPTIONAL
            assert request.context["channel"] == "qzone"
            assert "小测" in request.system_context
            context = "\n".join(text for _, text in request.preceding_messages)
            assert arguments["intent"] in context
            assert entry.content in context
            drafts.append(action)
            if action == "qzone_post":
                assert entry.content in request.prompt
                assert entry.timestamp.isoformat() in request.prompt
                return OrganResponse("replyer", "整理笔记有了新收获")
            assert action == "qzone_comment" and "离线动态" in request.prompt
            return OrganResponse("replyer", "谢谢分享")
        assert request.context["task"] == "qzone_visit"
        names = {tool.name for tool in request.tools}
        match len(request.tool_history):
            case 0:
                assert action not in names
                if action == "qzone_post":
                    assert f"{entry.id}:" in request.prompt and entry.content in request.prompt
                if action == "qzone_delete_post":
                    assert repr({"own-1": entry.timestamp.isoformat()}) in request.prompt
                call = ToolCall("tool_search", "find", {"query": action})
            case 1 if action == "qzone_comment":
                call = ToolCall("qzone_browse_feeds", "read", {"limit": 1})
            case 1 | 2 if len(request.tool_history) == (2 if action == "qzone_comment" else 1):
                assert action in names
                call = ToolCall(action, "write", arguments)
            case 2 | 3:
                results.append(request.tool_history[-1].results[0].content)
                assert results[-1].startswith(f"[{rig.clock.now().isoformat()}] ")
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
    assert "平台确认" in results[-1]
    assert await platform.own_posts() == []

    rig.clock.advance(timedelta(seconds=300))
    action, arguments = "qzone_comment", {"feed_id": "feed-1", "intent": "向好友致谢"}
    await visit()
    assert "平台确认" in results[-1]
    assert drafts == ["qzone_post", "qzone_comment"]
    assert transport.calls == [
        ("send_qzone_msg", {"content": "整理笔记有了新收获"}),
        ("delete_qzone_msg", {"tid": "own-1"}),
        ("get_qzone_feeds", {"page_num": 1, "count": 1}),
        ("comment_qzone", {"tid": "feed-1", "target_uin": 2000, "content": "谢谢分享"}),
    ]
    receipts = rig.records(EVENT_QZONE_ACTION)
    assert [(row.metadata["action"], row.metadata["outcome"]) for row in receipts] == [
        ("post", "success"),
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
            if request.context["task"] == "reply":
                assert not exhausted and request.organ_id == "replyer"
                return OrganResponse("replyer", content)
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
                        "qzone_post", "post", {"source_id": entry.id, "intent": "分享学习收获"}
                    )
                case 2:
                    [result] = request.tool_history[-1].results
                    assert result.call_id == "post"
                    assert result.content.startswith(f"[{rig.clock.now().isoformat()}] ")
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
        if request.context["task"] == "reply":
            return OrganResponse("replyer", "合成收获")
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
                    {"source_id": diary.id, "intent": "分享收获", "image_asset_ids": [asset.name]},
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
    rig.timeline.append(
        EVENT_NIGHTLY_REFLECTION,
        "仅供工作记忆的反思",
        ActorType.ME,
        metadata={"source_ids": [], "evidence": {"timeline:1": "version"}},
    )
    assert await platform.post_sources() == {
        record.id: f"[{record.timestamp.isoformat()}] {record.content}"
        for record in (diary, reflection)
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
    assert "qzone_browse_feeds" not in {tool.name for tool in request.tools}
    assert diary.content in request.prompt and reflection.content in request.prompt
    assert "仅供工作记忆" not in request.prompt
    assert "没话说就不发" in request.prompt and "表达自己的想法" in request.prompt
    assert "stop" in request.prompt and rig.clock.now().isoformat() in request.prompt
    assert not transport.calls


@pytest.mark.asyncio
@pytest.mark.parametrize("confirmed", [True, False])
async def test_qzone_can_like_and_leave_with_a_post_source(space_rig, monkeypatch, confirmed):
    rig, planner, transport, _ = space_rig
    transport.reject_like = not confirmed
    transport.pages = {
        1: [
            {
                "tid": "feed-1",
                "uin": 2000,
                "content": "离线动态",
                "images": [{"caption": "水彩画", "url": "不应显示的地址"}],
            }
        ]
    }
    diary = rig.timeline.append(EVENT_DIARY_WRITTEN, "有了新画笔", ActorType.ME)

    async def like_only(request: OrganRequest) -> OrganResponse:
        assert request.context["task"] == "qzone_visit"
        assert request.prompt.count("【当前页面信息】") == 1
        screen = rig.heartbeat.pseudo_cli_snapshot()
        assert screen and screen.page_kind == "qzone"
        assert screen.full_screen_text in request.prompt
        match len(request.tool_history):
            case 0:
                assert diary.content in request.prompt
                assert "优先点赞" in request.prompt and "评论完全可选" in request.prompt
                assert "超过 7 天" in request.prompt and "停止翻页" in request.prompt
                call = ToolCall("qzone_browse_feeds", "browse", {"limit": 1})
            case 1:
                assert (
                    "[图片 1] 水彩画" in request.prompt and "不应显示的地址" not in request.prompt
                )
                assert (
                    "时间未知" in request.prompt and "[可操作对象] feed-1：点赞" in request.prompt
                )
                call = ToolCall("tool_search", "find", {"query": "qzone_like"})
            case 2:
                call = ToolCall("qzone_like", "like", {"feed_id": "feed-1"})
            case 3:
                [result] = request.tool_history[-1].results
                assert result.content.startswith(f"[{rig.clock.now().isoformat()}] ")
                assert ("已点赞" in screen.body_text) is confirmed
                assert ("平台未确认" in screen.status_bar) is not confirmed
                call = ToolCall("stop", "leave", {})
            case _:
                pytest.fail("Unexpected Planner step")
        return OrganResponse("planner", "", tool_calls=(call,))

    monkeypatch.setattr(planner, "call", like_only)
    await rig.heartbeat._maybe_visit_qzone()
    await rig.heartbeat.wait_for_thought()
    restored = rig.heartbeat.pseudo_cli_snapshot()
    assert restored and restored.page_kind != "qzone"
    assert transport.calls == [
        ("get_qzone_feeds", {"page_num": 1, "count": 1}),
        ("like_qzone", {"tid": "feed-1", "target_uin": 2000}),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["qzone_comment", "qzone_like"])
async def test_previous_visit_does_not_authorize_space_actions(space_rig, monkeypatch, action):
    rig, planner, transport, _ = space_rig
    platform = rig.heartbeat._conversation.qzone
    assert platform is not None
    platform.authorize_visit()
    assert "离线动态" in await platform.browse(1)
    platform.finish_visit()
    rig.clock.advance(timedelta(minutes=30))
    seen = []

    async def propose(request: OrganRequest) -> OrganResponse:
        assert request.context["task"] == "qzone_visit"
        seen.append(request)
        if not request.tool_history:
            assert "离线动态" in request.prompt.split("【当前页面信息】")[0]
            assert "尚未浏览动态" in request.prompt
            call = ToolCall("tool_search", "discover", {"query": action})
        elif len(request.tool_history) == 1:
            args = {"feed_id": "feed-1"}
            if action == "qzone_comment":
                args["intent"] = "问好"
            call = ToolCall(action, "attempt", args)
        else:
            assert "未获准" in request.tool_history[-1].results[0].content
            call = ToolCall("stop", "done", {})
        return OrganResponse("planner", "", tool_calls=(call,))

    monkeypatch.setattr(planner, "call", propose)
    await rig.heartbeat._maybe_visit_qzone()
    await rig.heartbeat.wait_for_thought()
    assert len(seen) == 3
    assert [name for name, _ in transport.calls] == ["get_qzone_feeds"]
    assert rig.records(EVENT_QZONE_ACTION)[-1].metadata["outcome"] == "rejected"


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


@pytest.mark.asyncio
@legacy_memory
async def test_lobby_pages_and_reopened_reply_reach_planner_and_replier(space_rig, monkeypatch):
    rig, planner, transport, _ = space_rig
    heartbeat = rig.heartbeat
    platform = heartbeat._conversation.qzone
    assert platform is not None and platform.focus_memory
    platform.config = QzoneConfig(comment_enabled=True, max_browses_per_day=2)
    published = rig.clock.now() - timedelta(minutes=1)
    parent: dict[str, Any] = {"uin": 1000, "comment_id": "0", "name": "小测", "content": "我也喜欢"}
    post = {"tid": "post", "uin": 2000, "content": "新画" * 600, "comments": [parent]}
    transport.pages = {1: [post], 2: [{"tid": "old", "uin": 3000, "content": "上周的图"}]}
    await platform.browse(1)
    parent["replies"] = [
        {
            "uin": 2000,
            "comment_id": "1",
            "name": "画友",
            "content": "哪幅？",
            "time": int(published.timestamp()),
        }
    ]
    target = ""
    drafts: list[OrganRequest] = []
    receipts: list[str] = []

    async def scripted(request: OrganRequest) -> OrganResponse:
        nonlocal target
        if request.context["task"] == "lobby":
            assert "visit_qzone" in {tool.name for tool in request.tools}
            call = ToolCall("visit_qzone", "visit", {})
        elif request.context["task"] == "reply":
            drafts.append(request)
            assert target in request.prompt
            assert "定向回复" in request.prompt and published.isoformat() in request.prompt
            for phrase in ("新画" * 600, "我也喜欢", "哪幅？"):
                assert phrase in request.prompt
            context = "\n".join(text for _, text in request.preceding_messages)
            assert "精选消息" in context and "哪幅？" in context and "上周的图" in context
            rig.clock.advance(timedelta(seconds=2))
            return OrganResponse("replyer", "我喜欢第一幅")
        else:
            assert request.context["task"] == "qzone_visit"
            previous = request.tool_history
            last = previous[-1].results[0].content if previous else ""
            if len(previous) >= 5:
                assert last.startswith(f"[{rig.clock.now().isoformat()}] ")
            match len(previous):
                case 0:
                    assert "精选消息" in request.prompt and "我也喜欢" in request.prompt
                    call = ToolCall("qzone_browse_feeds", "first", {"limit": 1})
                case 1:
                    assert "内容见当前页面信息" in last
                    page = request.prompt.split("【当前页面信息】")[1]
                    assert post["content"] in page and "我也喜欢" in page
                    assert "给我" in page and published.isoformat() in page
                    [target] = re.findall(r"回复 message_id=(\S+) \|", page)
                    call = ToolCall("qzone_browse_feeds", "older", {"page": 2, "limit": 1})
                case 2:
                    assert "上周的图" in request.prompt
                    assert "历史页面" in request.tool_history[0].results[0].content
                    assert "哪幅？" in request.tool_history[0].results[0].content
                    call = ToolCall(
                        "qzone_browse_feeds", "back", {"include_read": True, "limit": 1}
                    )
                case 3:
                    assert "哪幅？" in request.prompt
                    call = ToolCall("tool_search", "discover", {"query": "qzone_reply"})
                case 4 | 5 | 6:
                    if len(previous) > 4:
                        receipts.append(last)
                    if len(previous) == 6:
                        rig.clock.advance(timedelta(hours=1))
                    call = ToolCall(
                        "qzone_reply",
                        f"comment-{len(previous)}",
                        {
                            "feed_id": "post",
                            "message_id": "unknown" if len(previous) == 4 else target,
                            "intent": "告诉画友喜欢哪幅",
                        },
                    )
                case 7:
                    receipts.append(last)
                    call = ToolCall("stop", "done", {})
                case _:
                    pytest.fail("Unexpected Planner step")
        return OrganResponse("planner", "", tool_calls=(call,))

    monkeypatch.setattr(planner, "call", scripted)
    heartbeat._navigation.open_lobby("QQ Zone replay")
    for _ in range(2):
        await heartbeat.beat()
        await heartbeat.wait_for_thought()
    assert len(drafts) == 1 and len(receipts) == 3
    assert "未获准" in receipts[0] and "平台确认" in receipts[1] and "未获准" in receipts[2]
    comments = [params for action, params in transport.calls if action == "comment_qzone"]
    assert comments == [
        {
            "tid": "post",
            "target_uin": 2000,
            "comment_id": "0",
            "comment_uin": 1000,
            "reply_uin": 2000,
            "reply_name": "画友",
            "content": "我喜欢第一幅",
        }
    ]
    assert not rig.sent


@pytest.mark.asyncio
@legacy_memory
@pytest.mark.parametrize(
    "outcome", ["revise", "silent", "halt", "withdraw", "clear", "revoke", "reenter", "hot_edit"]
)
async def test_qzone_review_and_stop_during_drafting(space_rig, monkeypatch, outcome):
    rig, planner, transport, _ = space_rig
    heartbeat = rig.heartbeat
    platform = heartbeat._conversation.qzone
    assert platform is not None
    platform.config = QzoneConfig(post_enabled=True)
    source = rig.timeline.append(EVENT_DIARY_WRITTEN, "本周学习了画画", ActorType.ME)
    inbox = heartbeat._conversation.context.inbox_store
    assert inbox and platform.focus_memory
    original = inbox.add(
        Perception(
            "qq",
            "contact",
            "合成的待撤回来信",
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("bot", "group", "room", "original"),
        )
    )
    assert original is not None
    await platform.focus_memory.record_rule_items(
        [inbox_message_to_record(original)], reason="quote", scope_label="room", now=rig.clock.now()
    )
    drafts = []
    results = []

    async def scripted(request: OrganRequest) -> OrganResponse:
        if request.context["task"] == "reply":
            drafts.append(request)
            assert "没话可说" in request.system_context and "驳回标记" in request.system_context
            if outcome == "withdraw":
                assert original.perception.content in "\n".join(
                    text for _, text in request.preceding_messages
                )
                inbox.mark_recalled(original.conversation, "original")
                return OrganResponse("replyer", "最近在学画画")
            if outcome == "halt":
                heartbeat.halt("Synthetic stop during draft")
                return OrganResponse("replyer", "不得发送")
            if outcome == "clear":
                heartbeat._focus_memory.invalidate_pending()
                return OrganResponse("replyer", "不得发送")
            if outcome == "revoke":
                platform.config = platform.config.model_copy(update={"post_enabled": False})
                return OrganResponse("replyer", "不得发送")
            if outcome == "hot_edit":
                updated = platform.config.model_copy(update={"comment_enabled": False})
                platform.config.__setstate__(updated.__getstate__())
                return OrganResponse("replyer", "不得发送")
            if outcome == "reenter":
                platform.authorize_visit()
                return OrganResponse("replyer", "不得发送")
            if len(drafts) == 1:
                sentinel = re.findall(r"reply_review_[a-f0-9]{32}", request.prompt)[0]
                reason = "没什么想分享" if outcome == "silent" else "不公开私事"
                return OrganResponse("replyer", f"<{sentinel}>{reason}</{sentinel}>")
            return OrganResponse("replyer", "最近在学画画")
        index = len(request.tool_history)
        if index >= 2:
            results.append(request.tool_history[-1].results[0].content)
        if index == 0:
            call = ToolCall("tool_search", "search", {"query": "qzone_post"})
        elif index == 2 and outcome == "withdraw":
            assert "平台确认" in results[-1]
            call = ToolCall("stop", "done", {})
        elif index == 2 and outcome == "silent":
            assert "没什么想分享" in results[-1]
            call = ToolCall("stop", "done", {})
        elif index < 3:
            if index == 2:
                assert "不公开私事" in results[-1] and not transport.calls
            call = ToolCall(
                "qzone_post",
                f"post-{index}",
                {"source_id": source.id, "intent": "分享学习" if index == 1 else "只说画画"},
            )
        else:
            call = ToolCall("stop", "done", {})
        return OrganResponse("planner", "", tool_calls=(call,))

    monkeypatch.setattr(planner, "call", scripted)
    await heartbeat._maybe_visit_qzone()
    await heartbeat.wait_for_thought()
    if outcome not in {"revise", "withdraw"}:
        assert len(drafts) == 1 and not transport.calls
        receipts = [event.metadata["outcome"] for event in rig.records(EVENT_QZONE_ACTION)]
        assert receipts == []
        if outcome == "reenter":
            assert platform._visit_started
            platform.finish_visit()
    else:
        assert len(drafts) == (2 if outcome == "revise" else 1) and "平台确认" in results[-1]
        assert transport.calls == [("send_qzone_msg", {"content": "最近在学画画"})]
    assert not rig.sent


@pytest.mark.asyncio
@pytest.mark.parametrize("minutes", [0, 3])
async def test_legacy_timed_qzone_visit_keeps_idle_cadence_and_direct_access(space_rig, minutes):
    rig, _, transport, _ = space_rig
    heartbeat = rig.heartbeat
    heartbeat._config = heartbeat._config.model_copy(update={"lobby_idle_wakeup_minutes": minutes})

    async def tick():
        await heartbeat.beat()
        await heartbeat.wait_for_thought()
        await heartbeat.beat()

    await tick()
    await tick()
    assert len(transport.calls) == (1 if minutes else 0)
    rig.clock.advance(timedelta(minutes=3))
    await tick()
    assert len(transport.calls) == (2 if minutes else 0)
    await heartbeat._maybe_visit_qzone()
    await heartbeat.wait_for_thought()
    assert len(transport.calls) == (3 if minutes else 1)


@pytest.mark.asyncio
@pytest.mark.parametrize(("tool", "limit"), [("qzone_post", 1000), ("qzone_comment", 500)])
async def test_qzone_replier_text_must_fit_without_truncation(space_rig, monkeypatch, tool, limit):
    rig, planner, transport, _ = space_rig
    platform = rig.heartbeat._conversation.qzone
    assert platform is not None
    platform.config = QzoneConfig(post_enabled=True, comment_enabled=True)
    diary = rig.timeline.append(EVENT_DIARY_WRITTEN, "开始画画", ActorType.ME)
    target = {"source_id": diary.id} if tool == "qzone_post" else {"feed_id": "feed-1"}
    drafts: list[OrganRequest] = []
    receipts: list[str] = []

    async def scripted(request: OrganRequest) -> OrganResponse:
        if request.context["task"] == "reply":
            drafts.append(request)
            assert f"最多 {limit} 字" in request.prompt
            return OrganResponse("replyer", "画" * (limit + (len(drafts) == 1)))
        if not request.tool_history:
            return OrganResponse(
                "planner", "", tool_calls=(ToolCall("qzone_browse_feeds", "read", {"limit": 1}),)
            )
        index = len(request.tool_history) - 1
        if index >= 2:
            receipts.append(request.tool_history[-1].results[0].content)
        if index == 0:
            call = ToolCall("tool_search", "discover", {"query": tool})
        elif index < 3:
            if index == 2:
                assert f"超过 {limit} 字" in receipts[0]
                assert [name for name, _ in transport.calls] == ["get_qzone_feeds"]
            call = ToolCall(
                tool, f"draft-{index}", {**target, "intent": "聊画画" if index == 1 else "简述画画"}
            )
        else:
            call = ToolCall("stop", "done", {})
        return OrganResponse("planner", "", tool_calls=(call,))

    monkeypatch.setattr(planner, "call", scripted)
    await rig.heartbeat._maybe_visit_qzone()
    await rig.heartbeat.wait_for_thought()
    assert len(drafts) == 2 and len(receipts) == 2 and "平台确认" in receipts[-1]
    assert len(transport.calls) == 2
    assert transport.calls[-1][1]["content"] == "画" * limit


@pytest.mark.asyncio
async def test_qzone_late_draft_cannot_publish_after_thought_deadline(space_rig, monkeypatch):
    rig, planner, transport, _ = space_rig
    heartbeat = rig.heartbeat
    platform = heartbeat._conversation.qzone
    assert platform is not None
    platform.config = QzoneConfig(post_enabled=True)
    entry = rig.timeline.append(EVENT_DIARY_WRITTEN, "合成来源", ActorType.ME)
    timeout = asyncio.timeout
    deadlines: list[asyncio.Timeout] = []

    def capture(delay: float | None) -> asyncio.Timeout:
        result = timeout(delay)
        if delay == heartbeat._config.thought_deadline_seconds:
            deadlines.append(result)
        return result

    async def scripted(request: OrganRequest) -> OrganResponse:
        if request.context["task"] == "reply":
            [deadline] = deadlines
            deadline.reschedule(0)
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                # A provider can finish while cancellation is in flight.
                return OrganResponse("replyer", "迟到的草稿")
            pytest.fail("The deadline did not cancel the draft")
        if not request.tool_history:
            call = ToolCall("tool_search", "discover", {"query": "qzone_post"})
        else:
            call = ToolCall("qzone_post", "draft", {"source_id": entry.id, "intent": "分享"})
        return OrganResponse("planner", "", tool_calls=(call,))

    monkeypatch.setattr(asyncio, "timeout", capture)
    monkeypatch.setattr(planner, "call", scripted)
    await heartbeat._maybe_visit_qzone()
    await asyncio.wait_for(heartbeat.wait_for_thought(), 3)
    assert len(deadlines) == 1 and deadlines[0].expired()
    assert not transport.calls and not rig.sent
    await heartbeat.beat()


@pytest.mark.asyncio
@pytest.mark.parametrize("browse", [False, True])
async def test_lobby_reaches_delete_only_at_post_limit(
    space_rig, monkeypatch, browse: bool
) -> None:
    rig, planner, transport, _ = space_rig
    heart = rig.heartbeat
    platform = heart._conversation.qzone
    assert platform is not None
    platform.config = platform.config.model_copy(
        update={
            "browse_enabled": browse,
            "max_browses_per_day": 0 if browse else -1,
            "post_enabled": True,
            "max_posts_per_day": 1,
        }
    )
    await platform.public_write(
        "post", {"source_id": 1, "content": "test"}, {1: "test"}, lambda: True
    )
    assert not await platform.write_available("post")
    original = planner.call

    async def delete(request: OrganRequest) -> OrganResponse:
        if request.context.get("task") == "lobby" and len(transport.calls) == 2:
            assert "visit_qzone" not in {tool.name for tool in request.tools}
            return OrganResponse("planner", "", tool_calls=(ToolCall("stop", "done", {}),))
        if request.context.get("task") != "qzone_visit":
            return await original(request)
        assert "仅可删除" in request.prompt and "真实经历" not in request.prompt
        assert "own-1" in request.prompt
        assert not any(
            t.name in {"qzone_post", "qzone_like", "qzone_browse_feeds", "qzone_comment"}
            for t in request.tools
        )
        calls = [
            ToolCall("tool_search", "find", {"query": "qzone_delete_post"}),
            ToolCall("qzone_delete_post", "remove", {"feed_id": "own-1"}),
            ToolCall("stop", "done", {}),
        ]
        return OrganResponse("planner", "", tool_calls=(calls[len(request.tool_history)],))

    monkeypatch.setattr(planner, "call", delete)
    heart._navigation.open_lobby("test deletion")
    await heart.beat()
    await heart.wait_for_thought()
    await heart.beat()
    await heart.wait_for_thought()
    await heart.beat()
    await heart.wait_for_thought()
    assert [name for name, _ in transport.calls] == ["send_qzone_msg", "delete_qzone_msg"]
