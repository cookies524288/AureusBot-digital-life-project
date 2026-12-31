"""大厅工具通过实际心跳打开零未读会话并返回。"""

import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from aureus.common import HeartbeatConfig, InitiativeConfig, ManualClock
from aureus.heartbeat import Heartbeat
from aureus.heartbeat.flow import ExpressionReading
from aureus.heartbeat.heartbeat_navigation import WEB_KEY
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel
from aureus.heartbeat.planner_navigation import (
    EnterConversation,
    EnterPlatformConversation,
    LeaveConversation,
    ListConversations,
    ListPlatformConversations,
)
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.platform_directory import PlatformConversationEntry
from aureus.heartbeat.pseudo_cli import ViewportPage, render_conversation_cli
from aureus.identity import Identity
from aureus.organs import (
    OrganCallCancelled,
    OrganRequest,
    OrganResponse,
    ToolCall,
    assemble_messages,
)
from aureus.safety import CallRejectedError, EmergencyStop, PermissionChecker
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope
from tests.heartbeat.test_judging_flow import ScriptedOrgans, make_rig
from tests.heartbeat.test_residence import (
    Organs,
    finish_round,
    immediate_config,
    running_heart,
    save,
)
from tests.planner_fixtures import is_reply_review


def _assert_dynamic_title(request: OrganRequest, title: str) -> None:
    """Keep current locations after the dynamic time, outside the cached prefix."""
    *prefix, user = assemble_messages(request)
    assert all("【当前界面】" not in message["content"] for message in prefix)
    assert all("【当前界面】" not in tool.description for tool in request.tools)
    assert user["role"] == "user"
    text = user["content"]
    assert text.index("【当前时间】") < text.index("【当前界面】") == text.index(title)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["group", "private"])
async def test_browse_another_qq_chat_from_returned_lobby(tmp_path: Path, kind: str) -> None:
    async def groups() -> list[tuple[str, str]]:
        return [("1", "甲群"), ("2", "乙群")]

    async def friends() -> list[tuple[str, str]]:
        return [("2", "乙友")]

    actions = iter(
        (
            ToolCall("qq_list_conversations", "list", {}),
            ToolCall(
                "enter_conversation",
                "first",
                {"platform": "qq", "kind": "group", "recipient_id": "1"},
            ),
            ToolCall("leave_conversation", "back", {}),
            ToolCall(
                "enter_conversation", "next", {"platform": "qq", "kind": kind, "recipient_id": "2"}
            ),
            ToolCall("stop", "done", {}),
        )
    )

    class BrowsingOrgans(Organs):
        async def call(self, request: OrganRequest) -> OrganResponse:
            self.plans.append(request)
            return OrganResponse(request.organ_id, "", tool_calls=(next(actions),))

    organs = BrowsingOrgans()
    async with running_heart(tmp_path, immediate_config(), organs) as (heart, _, _, sent):
        heart._navigation.register_qq("bot", groups, friends)
        heart._navigation.open_lobby("选择会话")
        for _ in range(4):
            await heart.beat()
            await heart.wait_for_thought()
        await heart.beat()
        assert not sent

    lobby, listed, first, returned, second = organs.plans
    for request in (lobby, returned):
        _assert_dynamic_title(request, "【当前界面】大厅（会话选择菜单）")
        tools = {tool.name: tool.description for tool in request.tools}
        assert "qq_list_conversations" in tools and "leave_conversation" not in tools
        assert "只看不发言" in tools["enter_conversation"]
    receipt = listed.tool_history[-1].results[0].content
    assert "内容见当前页面信息" in receipt
    _assert_dynamic_title(listed, r"【当前界面】大厅\QQ")
    assert "甲群 [group] (1)" in listed.prompt
    assert returned.tool_history[-1].calls[0].name == "leave_conversation"
    assert "【当前界面】大厅（会话选择菜单）" in returned.prompt
    target = "群聊「乙群」" if kind == "group" else "私聊「乙友」"
    for request, label in ((first, "群聊「甲群」(1)"), (second, f"{target}(2)")):
        title = rf"【当前界面】大厅\QQ\{label}"
        _assert_dynamic_title(request, title)
        assert title not in request.tool_history[-1].results[0].content
        tools = {tool.name: tool.description for tool in request.tools}
        assert "enter_conversation" not in tools
        leave = tools["leave_conversation"]
        assert "默认返回大厅" in leave and "另选会话" in leave and "open_lobby=false" in leave
        assert "不发消息" in leave and "不退群" in leave
    if kind == "group":
        # D434 keeps the changing contact account in the uncached system suffix.
        assert first.system_context == second.system_context
        assert first.tools == second.tools


@pytest.mark.asyncio
@pytest.mark.parametrize("older", [True, False])
async def test_compact_incoming_window_keeps_location(tmp_path: Path, older: bool) -> None:
    organs = Organs()
    organs.reply = False
    config = immediate_config(planner_context_max_tokens=1)
    async with running_heart(tmp_path, config, organs) as (heart, store, _, sent):
        if older:
            old = save(store, "123", "更早的消息")
            store.mark_read([old.id])
        heart.on_inbox_message(save(store, "123", "打招呼", mentioned=True))
        await finish_round(heart)
        [request] = organs.plans
        assert ("【仅保留本轮或最近消息】" in request.prompt) is older
        assert "打招呼" in request.prompt and "更早的消息" not in request.prompt
        _assert_dynamic_title(request, r"【当前界面】大厅\QQ\群聊「会话 123」(123)")
        assert not sent


@pytest.mark.asyncio
@pytest.mark.parametrize("review", [False, True])
@pytest.mark.parametrize("ending", ["stop", "wait", "leave", "lobby", "hop_limit", "terminal_wait"])
async def test_cl13_cl21_lifecycle(tmp_path: Path, ending: str, review: bool) -> None:
    """Run both paths through a real dispatch, continuation, adoption and next beat."""
    tasks: list[str] = []

    class ReviewingOrgans(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            task = request.context["task"]
            tasks.append(task)
            if task == "reply":
                tag = re.search(r"<(reply_review_[0-9a-f]{32})>", request.prompt)
                assert tag is not None
                return OrganResponse("replyer", f"<{tag[1]}>现在不合适</{tag[1]}>")
            if task == "lobby":
                assert request.tool_history[-1].calls[-1].name == "leave_conversation"
                return OrganResponse("planner", "", tool_calls=(ToolCall("stop", "end", {}),))
            assert task == "plan"
            if "定时回看，并非新来信" in request.prompt:
                assert "wait" not in {tool.name for tool in request.tools}
                actions = (ToolCall("stop", "end", {}),)
            elif review and len(tasks) == 1:
                actions = (ToolCall("reply", "veto", {"monologue": "先说句话。"}),)
            elif ending == "stop":
                actions = (ToolCall("stop", "stop", {}),)
            elif ending == "wait":
                actions = (ToolCall("wait", "wait", {"seconds": 7}),)
            else:
                actions = (
                    ToolCall("leave_conversation", "leave", {"open_lobby": ending != "leave"}),
                )
                if ending == "terminal_wait":
                    actions += (ToolCall("wait", "after", {"seconds": 8}),)
            return OrganResponse("planner", "", tool_calls=actions)

    rig = make_rig([], tmp_path, None, organs=ReviewingOrgans(None))
    heart = rig.heartbeat
    nav = heart._navigation
    clock = heart._clock
    assert isinstance(clock, ManualClock)
    heart.attach_channel("web", rig.sent.append)
    try:
        nav.pending_entry = EnterPlatformConversation(
            PlatformConversationEntry(WEB_KEY, "网页"), 12
        )
        if ending == "hop_limit":
            nav.hops = heart._config.planner_max_lobby_hops
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        initial = ["plan", "reply", "plan"] if review else ["plan"]
        if ending == "wait":
            assert nav.conversation_wait and nav.remaining() == 7
            clock.advance(timedelta(seconds=7))
            await heart.beat()
            initial.append("plan")
        if ending == "lobby":
            initial.append("lobby")
        if ending == "terminal_wait":
            assert nav.lobby_due and nav.remaining() == 8
        await heart.wait_for_thought()
        await heart.beat()
        assert tasks == initial and not rig.sent
        assert nav.current is nav.pending_lobby is nav.continuation is nav.conversation_wait is None
        assert (nav.lobby_due is not None) == (ending == "terminal_wait")
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid", [True, False])
async def test_failed_review_never_applies_abandoned_reply(tmp_path: Path, invalid: bool) -> None:
    class FailedReview(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.organ_id == "replyer":
                self.requests.append(request)
                tag = re.search(r"<(reply_review_[0-9a-f]{32})>", request.prompt)
                assert tag
                body = "" if invalid else "请重新考虑。"
                return OrganResponse("replyer", f"<{tag[1]}>{body}</{tag[1]}>")
            if self.requests:
                self.requests.append(request)
                raise CallRejectedError("planner", "模拟拒绝")
            return await super().call(request)

    rig = make_rig([], tmp_path, None, organs=FailedReview(None))
    try:
        await rig.exchange("需要回答吗？")
        assert len(rig.organs.requests) == (2 if invalid else 3)
        assert not rig.sent and not rig.heartbeat._navigation.conversation_wait
    finally:
        await rig.heartbeat.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
async def test_wait_enter_empty_web_and_leave(tmp_path: Path) -> None:
    stages: list[str] = []

    class NavigationOrgans(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            names = {tool.name for tool in request.tools}
            if request.context.get("task") == "lobby":
                assert {"wait", "enter_conversation", "web_list_conversations"} <= names
                assert "reply" not in names
                if not stages:
                    action = ToolCall("wait", "pause", {"seconds": 120})
                elif len(stages) == 1 and not request.tool_history:
                    action = ToolCall("web_list_conversations", "list", {})
                elif len(stages) == 1:
                    assert "[private] (local) 未读 0" in request.prompt
                    action = ToolCall(
                        "enter_conversation",
                        "open",
                        {
                            "platform": "web",
                            "kind": "private",
                            "recipient_id": WEB_KEY.recipient_id,
                        },
                    )
                else:
                    assert [c.name for e in request.tool_history for c in e.calls] == [
                        "web_list_conversations",
                        "enter_conversation",
                        "leave_conversation",
                    ]
                    assert "【收件箱】" in request.prompt
                    action = ToolCall("stop", "stop", {})
                if action.name != "web_list_conversations":
                    stages.append(action.name)
            else:
                assert "leave_conversation" in names
                assert "enter_conversation" not in names
                assert request.tool_history[-1].calls[0].call_id == "open"
                assert "scroll_page" in names
                assert "你刚打开了这个聊天窗口" in request.prompt
                action = ToolCall("leave_conversation", "leave", {})
                stages.append(action.name)
            return OrganResponse("planner", "", tool_calls=(action,))

    rig = make_rig(
        [],
        tmp_path,
        None,
        organs=NavigationOrgans(None),
        config=HeartbeatConfig(lobby_idle_wakeup_minutes=1),
    )
    heart = rig.heartbeat
    heart.attach_channel("web", rig.sent.append)
    try:
        heart._navigation.open_lobby("测试导航")
        await heart.beat()
        assert (await heart.planner_ui_snapshot())["mode"] == "lobby"
        await heart.wait_for_thought()
        await heart.beat()
        assert stages == ["wait"]
        assert heart._navigation.remaining() == 120
        clock = heart._clock
        assert isinstance(clock, ManualClock)
        clock.advance(timedelta(minutes=1))
        await heart.beat()
        assert heart._navigation.pending_lobby is None
        assert stages == ["wait"]
        clock.advance(timedelta(minutes=1))
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        state = await heart.planner_ui_snapshot()
        assert state["mode"] == "in_conversation" and state["unread_total"] == 0
        await heart.wait_for_thought()
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        assert stages == ["wait", "enter_conversation", "leave_conversation", "stop"]
        assert (await heart.planner_ui_snapshot())["mode"] == "idle"
        assert not rig.sent
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "ending",
    [
        "wait",
        "round_limit",
        "enter_at_limit",
        "duplicate_id",
        "batch_wait",
    ],
)
async def test_navigation_continues_with_one_budget_and_history(
    tmp_path: Path,
    ending: str,
) -> None:
    calls: list[str] = []

    class MultiRoundOrgans(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            history = [call.name for exchange in request.tool_history for call in exchange.calls]
            assert history == calls
            number = len(calls) + 1
            lists = 7 if ending == "enter_at_limit" else 6
            if number <= lists:
                action = ToolCall("web_list_conversations", f"list-{number}", {"limit": number})
            elif number == lists + 1:
                action = ToolCall(
                    "enter_conversation",
                    "enter",
                    {
                        "platform": "web",
                        "kind": "private",
                        "recipient_id": WEB_KEY.recipient_id,
                    },
                )
            else:
                assert number == 8
                assert "scroll_page" in {tool.name for tool in request.tools}
                if ending == "wait":
                    action = ToolCall("wait", "wait", {"seconds": 10})
                else:
                    action_id = "enter" if ending == "duplicate_id" else "exit"
                    action = ToolCall("leave_conversation", action_id, {})
            calls.append(action.name)
            if ending == "batch_wait" and action.name == "enter_conversation":
                return OrganResponse(
                    "planner",
                    "",
                    tool_calls=(
                        action,
                        ToolCall("wait", "wait-after-enter", {"seconds": 10}),
                    ),
                )
            return OrganResponse("planner", "", tool_calls=(action,))

    rig = make_rig(
        [],
        tmp_path,
        None,
        organs=MultiRoundOrgans(None),
        config=HeartbeatConfig(
            planner_max_rounds=8 if ending in {"round_limit", "enter_at_limit"} else 10,
        ),
    )
    heart = rig.heartbeat
    heart.attach_channel("web", rig.sent.append)
    try:
        heart._navigation.open_lobby("多轮工具回放")
        for _ in range(5):
            await heart.beat()
            await heart.wait_for_thought()
        assert len(calls) == (7 if ending == "batch_wait" else 8)
        assert heart._navigation.pending_lobby is None
        snapshot = heart.pseudo_cli_snapshot()
        assert snapshot is not None
        assert (snapshot.mode == "lobby") == (ending == "round_limit")
        waiting = heart._navigation.conversation_wait is not None
        assert waiting == (ending in {"wait", "batch_wait"})
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
async def test_navigation_limit_closes_lobby_and_rests(tmp_path: Path) -> None:
    rig = make_rig([], tmp_path, None, config=HeartbeatConfig(planner_max_lobby_hops=1))
    heart = rig.heartbeat
    heart.attach_channel("web", rig.sent.append)
    navigation = heart._navigation
    try:
        request = EnterConversation(
            platform="web",
            kind="private",
            recipient_id=WEB_KEY.recipient_id,
        )
        proposed = await navigation.tool(request)
        assert isinstance(proposed, Plan) and proposed.navigation is not None
        await navigation.apply(proposed.navigation)
        assert navigation.hops == 1
        blocked = await navigation.tool(request)
        assert isinstance(blocked, str) and "连续换房上限" in blocked
        leave = await navigation.tool(LeaveConversation(open_lobby=True))
        assert isinstance(leave, Plan) and isinstance(leave.navigation, LeaveConversation)
        assert not leave.navigation.open_lobby
        await navigation.apply(leave.navigation)
        assert navigation.hops == 0 and navigation.pending_lobby is None
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
async def test_rest_clears_current_window_and_paging_state(tmp_path: Path) -> None:
    rig = make_rig([], tmp_path, None)
    navigation = rig.heartbeat._navigation
    try:
        navigation.current = PlatformConversationEntry(WEB_KEY, "网页")
        navigation.pages.page_index = 2
        navigation.pages.page_hops = 3
        navigation.pages.pending_newer_count = 4
        navigation.pages.page_anchor = 20
        navigation.pages.last_scroll_note = "已翻页"

        navigation.rest()

        assert navigation.current is None
        assert navigation.pages.page_index == navigation.pages.page_hops == 0
        assert navigation.pages.pending_newer_count == 0
        assert navigation.pages.page_anchor is None and navigation.pages.last_scroll_note is None
    finally:
        await rig.heartbeat.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
async def test_platform_conversation_list_updates_shared_viewport_and_event(
    tmp_path: Path,
) -> None:
    rig = make_rig([], tmp_path, None)
    heart = rig.heartbeat
    heart.attach_channel("web", rig.sent.append)
    navigation = heart._navigation
    heart.live_events.resume()
    topics: list[str] = []
    unsubscribe = heart.live_events.subscribe(lambda event: topics.append(event.topic))
    try:
        result = await navigation.tool(ListPlatformConversations("web", ListConversations()))
        assert isinstance(result, str) and '"recipient_id": "local"' in result
        assert "conversation_affinity" not in result and "亲和度" not in result
        snapshot = heart.pseudo_cli_snapshot()
        assert snapshot is not None
        assert snapshot.mode == "lobby"
        assert "【web 收件箱 · 会话列表】" in snapshot.title_bar
        assert "[private] (local)" in snapshot.body_text and "未读 0" in snapshot.body_text
        assert topics == ["viewport"]
    finally:
        unsubscribe()
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["latest-page", "older-page", "lobby", "directory"])
async def test_arriving_inbox_message_refreshes_current_view_without_moving_page(
    tmp_path: Path,
    mode: str,
) -> None:
    page_index = int(mode == "older-page")
    clock = ManualClock(datetime(2026, 12, 8, tzinfo=UTC))
    timeline = TimelineDatabase(tmp_path / "inbox.db", clock)
    timeline.open()
    store = InboxStore(tmp_path / "inbox.db", clock)
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    identity = Identity.model_validate(
        {
            "facts": {"name": "小测", "birthday": "2000-01-01"},
            "user": {"name": "阿明", "accounts": [{"platform": "qq", "id": "bot"}]},
            "persona": {"immutable": "温和。"},
        }
    )
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=ScriptedOrgans(None),
        identity=identity,
        config=HeartbeatConfig(viewport_page_size=10),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    sent = []
    heart.attach_channel("qq", sent.append)
    key = ConversationKey("qq", "bot", "private", "friend")
    heart._platform_route_allowed = lambda _candidate: True
    navigation = heart._navigation
    navigation.current = PlatformConversationEntry(key, "好友")
    navigation.pages.page_index = page_index
    navigation.pages.pending_newer_count = 2
    initial_snapshot = replace(
        render_conversation_cli(
            "QQ 私聊：好友",
            ViewportPage("好友", page_index, None, True, page_index > 0, 2, None, ()),
            {},
            clock.now(),
        ),
        model_context_text="最近一次真实入模文本",
    )
    if mode in {"lobby", "directory"}:

        async def empty_roster() -> list[tuple[str, str]]:
            return []

        navigation.current = None
        navigation.register_qq("bot", empty_roster, empty_roster)
        await navigation.render_lobby()
        if mode == "directory":
            result = await navigation.tool(
                ListPlatformConversations(
                    "qq",
                    ListConversations(kind="private", only_unread=True),
                )
            )
            assert isinstance(result, str) and '"conversations": []' in result
        lobby = heart.pseudo_cli_snapshot()
        assert lobby is not None
        initial_snapshot = replace(lobby, model_context_text=initial_snapshot.model_context_text)
    heart.set_pseudo_cli_snapshot(initial_snapshot)
    heart.live_events.resume()
    topics: list[str] = []
    unsubscribe = heart.live_events.subscribe(lambda event: topics.append(event.topic))
    try:
        inbox = heart._platform_inbox
        assert inbox is not None
        heart.set_inbox_route_filter(lambda _candidate: True)
        inbox.allows = lambda _candidate: True
        heart.wake_up()
        perception = Perception(
            "qq",
            "friend",
            "新到的私聊消息",
            VisibilityScope.USER_ONLY,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("bot", "private", "friend", "m-1"),
        )
        message = store.add(perception)
        assert message is not None
        assert heart.on_inbox_message(message) is None
        if mode in {"directory", "lobby"}:
            second = store.add(
                replace(perception, route=MessageRoute("bot", "private", "friend", "m-2"))
            )
            assert second is not None and heart.on_inbox_message(second) is None
        if navigation._viewport_task is not None:
            await navigation._viewport_task
        snapshot = heart.pseudo_cli_snapshot()
        assert snapshot is not None
        assert snapshot.mode == initial_snapshot.mode
        assert snapshot.model_context_text == "最近一次真实入模文本"
        if mode == "directory":
            assert "qq 收件箱 · 会话列表" in snapshot.title_bar
            assert "[private] (friend) 未读 2" in snapshot.body_text
            assert "会话亲和度 0" in snapshot.body_text
        elif mode == "lobby":
            assert "qq 未读 2 条" in snapshot.body_text
        elif page_index:
            assert snapshot.page_index == 1 and snapshot.pending_newer_count == 3
            assert "新到的私聊消息" not in snapshot.body_text
        else:
            assert "新到的私聊消息" in snapshot.body_text
            assert snapshot.page_index == 0 and snapshot.pending_newer_count == 0
            assert snapshot.model_context_text == "最近一次真实入模文本"
            rows = store.list_conversations()
            assert rows[0].unread_count == 1
        assert topics == (
            ["inbox", "inbox", "viewport"]
            if mode in {"directory", "lobby"}
            else ["inbox", "viewport"]
        )
        if mode == "lobby":
            navigation.note_new_messages(key, 1)
            pending = navigation._viewport_task
            assert pending is not None
            await heart.shut_down()
            assert pending.done() and navigation._viewport_task is None
    finally:
        unsubscribe()
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
async def test_j12_dispatched_request_survives_denial_until_clear_or_revocation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = make_rig([], tmp_path, None, enabled=False)
    heart = rig.heartbeat
    heart.attach_channel("web", rig.sent.append)
    navigation = heart._navigation
    clock = heart._clock
    assert isinstance(clock, ManualClock)
    navigation.current = PlatformConversationEntry(WEB_KEY, "web")
    first_page = ViewportPage("room A", 0, 2, False, True, 0, None, ())
    navigation.pages.render_page(first_page, "A", ())

    async def run(prompt: str, failure: BaseException | None = None) -> None:
        async def call(_request: OrganRequest) -> OrganResponse:
            if failure:
                raise failure
            return OrganResponse("planner", "done")

        await heart._conversation.recall.call_with_recall(
            OrganRequest("planner", prompt),
            call,
            set(),
            set(),
            prepare_context=navigation.dispatch.prepare,
        )

    try:
        await run("first request")
        original = heart.pseudo_cli_snapshot()
        assert original and original.request and original.request.status == "completed"
        assert "room A" in original.request.source
        clock.advance(timedelta(minutes=2))
        navigation.pages.render_page(
            replace(first_page, scope_label="room B", page_index=1), "B", ()
        )
        with pytest.raises(CallRejectedError):
            await run("denied", CallRejectedError("planner", "denied"))
        with pytest.raises(OrganCallCancelled):
            await run("cancelled", OrganCallCancelled([]))
        current = heart.pseudo_cli_snapshot()
        assert current and current.title_bar == "B" and current.request == original.request
        system = assemble_messages(OrganRequest("planner", "first request"))[0]["content"]
        assert current.model_context_text == f"【system】\n{system}\n\n【user】\nfirst request"
        late = navigation.dispatch.prepare(OrganRequest("planner", "late"))
        assert late
        with pytest.raises(CallRejectedError):
            await run("sent failure", CallRejectedError("planner", "audit", sent=True))
        late("completed")
        current = heart.pseudo_cli_snapshot()
        assert current and current.request
        assert current.model_context_text == f"【system】\n{system}\n\n【user】\nsent failure"
        assert current.request.started_at == clock.now() and "room B" in current.request.source
        assert current.request.status == "failed"
        await run("new request")
        with monkeypatch.context() as patch:
            patch.setattr(navigation, "allows", lambda _key: False)
            current = heart.pseudo_cli_snapshot()
            assert current and not current.model_context_text and current.request is None
        late = navigation.dispatch.prepare(OrganRequest("planner", "cleared"))
        assert late
        await navigation.refresh_after_clear(WEB_KEY)
        late("completed")
        current = heart.pseudo_cli_snapshot()
        assert current and not current.model_context_text and current.request is None
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
async def test_reply_uses_last_planner_page_when_live_window_moves(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ExpressionReading, "replyer_hint", lambda self, maximum: "本轮表达提示")

    class ScrollingOrgans(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") == "plan":
                if not request.tool_history:
                    return OrganResponse(
                        "planner",
                        "",
                        tool_calls=(ToolCall("scroll_page", "back", {"direction": "older"}),),
                    )
                older = request.tool_history[-1].results[0].content
                assert "内容见当前页面信息" in older
                assert "旧页样本" in request.prompt
                assert r"【当前界面】大厅\网页\私聊「阿明」(local)" in request.prompt
                rig.timeline.append(
                    "message", "规划途中入箱", ActorType.USER, metadata={"channel": "web"}
                )
                moved = await heart._navigation.pages.navigate_page("latest")
                assert not isinstance(moved, str) and "规划途中入箱" in moved[1].body_text
            return await super().call(request)

    rig = make_rig(
        [],
        tmp_path,
        None,
        organs=ScrollingOrgans(None),
        enabled=False,
        config=HeartbeatConfig(viewport_page_size=10),
    )
    heart = rig.heartbeat
    heart.attach_channel("web", rig.sent.append)
    try:
        for index in range(10):
            rig.timeline.append(
                "message", f"旧页样本{index}", ActorType.USER, metadata={"channel": "web"}
            )
        assert heart.submit(
            Perception(
                "web", "local", "最新页的目标", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER
            )
        )
        await heart.beat()
        await heart.wait_for_thought()
        request = next(request for request in rig.organs.requests if request.organ_id == "replyer")
        assert "旧页样本0" in request.prompt
        assert "[11-17 12:00] 阿明" in request.prompt
        system, *dialogue = assemble_messages(request)
        assert system["role"] == "system" and "第一条消息///第二条消息" in system["content"]
        assert all("第一条消息///第二条消息" not in message["content"] for message in dialogue)
        assert "本轮表达提示" not in system["content"]
        assert dialogue[-1]["role"] == "user"
        prompt = "\n".join(message["content"] for message in dialogue)
        assert prompt.index("本轮表达提示") < prompt.index("旧页样本0")
        snapshot = heart.pseudo_cli_snapshot()
        assert snapshot is not None
        assert "【当前页面信息】" in snapshot.model_context_text
        assert "scroll_page" in snapshot.model_context_text
        page = request.prompt.split("【当前页面信息】")[1]
        assert "[页外原文]" in page and page.count("最新页的目标") == 1
        assert "规划途中入箱" not in request.prompt
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
async def test_viewport_latest_counts_toward_each_round_limit(tmp_path: Path) -> None:
    rig = make_rig([], tmp_path, None, config=HeartbeatConfig(viewport_max_page_hops=1))
    heart = rig.heartbeat
    heart.attach_channel("web", rig.sent.append)
    navigation = heart._navigation
    navigation.current = PlatformConversationEntry(WEB_KEY, "网页")
    try:
        moved = await navigation.pages.navigate_page("latest")
        assert not isinstance(moved, str)
        assert navigation.pages.page_hops == 1

        rejected = await navigation.pages.navigate_page("older")
        assert rejected == "本轮翻页次数已到上限。"
        assert navigation.pages.page_hops == 1

        navigation.pages.begin_round()
        assert navigation.pages.page_hops == 0
        moved_next_round = await navigation.pages.navigate_page("latest")
        assert not isinstance(moved_next_round, str)
        assert navigation.pages.page_hops == 1
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("delegation", [True, False])
async def test_lobby_exploration_hands_off_after_planner_task_releases_slot(
    delegation: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class LobbyOrgans(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            assert request.context["task"] == "lobby"
            names = {tool.name for tool in request.tools}
            assert "start_exploration" in names
            assert ("subagent" in names) is delegation
            return OrganResponse(
                request.organ_id,
                "",
                tool_calls=(ToolCall("start_exploration", "explore", {"topic": "天文"}),),
            )

    rig = make_rig(
        [],
        tmp_path,
        None,
        organs=LobbyOrgans(None),
        config=HeartbeatConfig(planner_subagent_enabled=delegation),
    )
    heart = rig.heartbeat
    heart.attach_channel("web", rig.sent.append)
    heart._conversation._capabilities.exploration_available = lambda: False
    assert "start_exploration" not in {
        tool.name for tool in heart._conversation.planning.lobby_tool_definitions(())
    }
    heart._conversation._capabilities.exploration_available = lambda: True
    started: list[str | None] = []

    async def existing_exploration(*, thought=None, topic: str | None = None) -> None:
        assert heart._thought is None
        assert thought is None
        started.append(topic)

    monkeypatch.setattr(heart, "_maybe_start_exploration", existing_exploration)
    try:
        heart._navigation.open_lobby("测试自主行动")
        await heart.beat()
        await heart.wait_for_thought()
        assert not started
        await heart.beat()
        assert started == ["天文"]
        await heart.beat()
        assert started == ["天文"]
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
async def test_same_qq_account_requires_exact_temporary_group(tmp_path: Path) -> None:
    rig = make_rig([], tmp_path, None)
    heart = rig.heartbeat
    heart.attach_channel("qq", rig.sent.append)
    navigation = heart._navigation
    store = InboxStore(tmp_path / "aureus.db", heart._clock)
    navigation.directory._inbox = store

    async def friends() -> list[tuple[str, str]]:
        return [("42", "好友")]

    async def no_groups() -> list[tuple[str, str]]:
        return []

    navigation.register_qq("bot", no_groups, friends)
    assert store.add(
        Perception(
            "qq",
            "42",
            "合成群临时私聊",
            VisibilityScope.PRIVATE,
            TrustLevel.VERIFIED_CONTACT,
            MessageRoute("bot", "private", "42", "1", temporary_group_id="99"),
        )
    )
    try:
        request = {"platform": "qq", "kind": "private", "recipient_id": "42"}
        ambiguous = await navigation.tool(EnterConversation.model_validate(request))
        assert isinstance(ambiguous, str) and '"99"' in ambiguous and "null" in ambiguous
        assert navigation.pending_entry is None
        for temporary_group in ("99", None):
            precise = await navigation.tool(
                EnterConversation.model_validate(
                    {
                        **request,
                        "temporary_group_id": temporary_group,
                    }
                )
            )
            assert isinstance(precise, Plan)
            assert isinstance(precise.navigation, EnterPlatformConversation)
            assert precise.navigation.entry.key == ConversationKey(
                "qq",
                "bot",
                "private",
                "42",
                temporary_group,
            )
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("with_reply", [False, True], ids=["wait", "reply-and-wait"])
async def test_empty_web_can_wait_inside_same_conversation(
    tmp_path: Path,
    with_reply: bool,
) -> None:
    planned: list[str] = []

    class WaitingOrgans(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.organ_id != "planner":
                return await super().call(request)
            tools = {tool.name for tool in request.tools}
            assert {"reply", "stop", "leave_conversation"} <= tools
            assert not any(name.startswith("qq_") for name in tools)
            if not planned:
                assert "wait" in tools
                assert "你刚打开了这个聊天窗口" in request.prompt
                action = ToolCall("wait", "pause", {"seconds": 5})
                if with_reply:
                    action = ToolCall(
                        "reply",
                        "reply",
                        {"monologue": "我先打个招呼。"},
                    )
            elif is_reply_review(request):
                assert planned == ["reply"] and "wait" in tools
                action = ToolCall("wait", "pause", {"seconds": 5})
            else:
                assert "wait" not in tools
                assert "定时回看，并非新来信" in request.prompt
                assert "不重复上次答复" in request.prompt
                assert "你刚打开了这个聊天窗口" not in request.prompt
                if not request.tool_history:
                    action = ToolCall("wait", "forbidden-rewait", {"seconds": 5})
                else:
                    assert "该工具当前未启用" in request.tool_history[-1].results[0].content
                    action = ToolCall("stop", "done", {})
            planned.append(action.name)
            return OrganResponse("planner", "", tool_calls=(action,))

    rig = make_rig([], tmp_path, None, organs=WaitingOrgans(None))
    heart = rig.heartbeat
    clock = heart._clock
    assert isinstance(clock, ManualClock)
    heart.attach_channel("web", rig.sent.append, confirms_delivery=True)
    rig.heartbeat._initiative.config = InitiativeConfig(enabled=True)
    try:
        heart._navigation.pending_entry = EnterPlatformConversation(
            PlatformConversationEntry(WEB_KEY, "网页"),
            12,
        )
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        if with_reply:
            assert heart._navigation.conversation_wait is None
            assert len(rig.sent) == 1 and rig.sent[0].confirm_delivery is not None
            rig.sent[0].confirm_delivery()
            await finish_round(heart)
        assert heart._navigation.current is not None
        assert heart._navigation.conversation_wait is not None
        assert await heart.seconds_until_next_beat() == 5
        clock.advance(timedelta(seconds=5))
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        expected = (["reply"] if with_reply else []) + ["wait", "wait", "stop"]
        assert planned == expected
        assert heart._navigation.conversation_wait is None
        clock.advance(timedelta(seconds=5))
        await heart.beat()
        assert planned == expected
        assert len(rig.sent) == int(with_reply)
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
async def test_natural_wakeup_resumes_after_idle_conversation_releases_window(
    tmp_path: Path,
) -> None:
    class StopLobbyOrgans(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            self.requests.append(request)
            return OrganResponse("planner", "", tool_calls=(ToolCall("stop", "done", {}),))

    organs = StopLobbyOrgans(None)
    rig = make_rig(
        [],
        tmp_path,
        None,
        enabled=False,
        organs=organs,
        config=HeartbeatConfig(lobby_idle_wakeup_minutes=1, unified_lobby_wakeup_enabled=True),
    )
    heart = rig.heartbeat
    heart.attach_channel("web", rig.sent.append)
    clock = heart._clock
    assert isinstance(clock, ManualClock)
    try:
        heart._navigation.current = PlatformConversationEntry(WEB_KEY, "网页")
        heart._navigation.activity_at = clock.now()
        heart._navigation.leave_idle_conversation()
        assert heart._navigation.current is None
        clock.advance(timedelta(minutes=1))
        await heart._navigation.natural_lobby_wakeup()
        assert heart._navigation.pending_lobby is not None
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()
