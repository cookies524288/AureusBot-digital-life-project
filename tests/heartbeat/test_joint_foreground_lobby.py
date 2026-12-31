"""Round six joint scenario 1. One foreground slot across an explicit lobby wait."""

import asyncio
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import cast

import pytest

from aureus.agenda.findings import Finding, FindingStore
from aureus.common import HeartbeatConfig, InitiativeConfig
from aureus.heartbeat import Heartbeat, OutgoingMessage, Perception, TrustLevel
from aureus.heartbeat.chat_plugins import ChatPluginTools, ChatRequest
from aureus.heartbeat.events import EVENT_INITIATIVE_CONSIDERED, EVENT_PROACTIVE_SHARED
from aureus.heartbeat.inbox_attention import InboxSelection
from aureus.heartbeat.inbox_store import InboxMessage
from aureus.heartbeat.perception import MessageRoute
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.timeline import TimelineQuery, VisibilityScope
from tests.heartbeat.test_inbox_attention import _no_names
from tests.heartbeat.test_proactive_entry_identity import (
    FRIEND_KEY,
    FRIEND_QQ,
    GROUP_KEY,
    OWNER_KEY,
    OWNER_QQ,
    ProactiveEnv,
    ProactiveOrgans,
    _append_inbox,
    _make_env,
    _request_text,
)
from tests.heartbeat.test_subagent_manager import SECRET, _finished

FINDING = "SYNTHETIC_JOINT_FINDING"
REMINDER = "SYNTHETIC_JOINT_REMINDER"


def _owner(env: ProactiveEnv, text: str) -> InboxMessage:
    return _append_inbox(
        env,
        OWNER_KEY,
        text,
        message_id=text,
        timestamp=env.clock.now(),
        trust=TrustLevel.VERIFIED_USER,
        visibility=VisibilityScope.USER_ONLY,
    )


class _JointOrgans(ProactiveOrgans):
    def __init__(self, *, share: bool) -> None:
        super().__init__()
        self.share = share
        self.decisions: list[str] = []
        self.started, self.release = asyncio.Event(), asyncio.Event()
        self.owner_id = self.mention_id = -1

    async def call(self, request: OrganRequest) -> OrganResponse:
        self.requests.append(request)
        task = request.context.get("task")
        action = ToolCall("stop", "decline", {})
        if task == "lobby":
            if not self.decisions:
                self.decisions.append("wait")
                action = ToolCall("wait", "pause", {"seconds": 180})
            else:
                self.decisions.append("lobby")
                action = ToolCall(
                    "enter_conversation",
                    "visit",
                    {
                        "platform": "qq",
                        "kind": "private",
                        "recipient_id": OWNER_QQ,
                    },
                )
        elif task == "plan":
            ids = request.context.get("in_reply_to_inbox_ids")
            if REMINDER in request.prompt:
                self.decisions.append("reminder")
            elif SECRET in request.prompt:
                self.decisions.append("callback")
            elif ids == [self.owner_id]:
                self.decisions.append("owner")
                self.started.set()
                await self.release.wait()
            elif ids == [self.mention_id]:
                self.decisions.append("mention")
            else:
                self.decisions.append("outreach")
                args: dict[str, object] = {"intent": "打个招呼", "reason": "主动看看"}
                if self.share:
                    args.update(intent="分享合成发现", motive="finding")
                action = ToolCall("reply", "say", args)
        elif task == "reply":
            return OrganResponse("replyer", "分享合成发现" if self.share else "你好")
        else:
            self.decisions.append(str(task))
        return OrganResponse("planner", "", tool_calls=(action,))


async def _step(heart: Heartbeat) -> None:
    await heart.beat()
    await heart.wait_for_thought()


async def _arrive_during_wait(
    env: ProactiveEnv, chat: ChatPluginTools, findings: FindingStore, control: str
) -> tuple[datetime, Finding]:
    heart, clock = env.heartbeat, env.clock
    navigation = heart._navigation
    organs = env.organs
    assert isinstance(organs, _JointOrgans)
    decisions = organs.decisions
    original = _owner(env, "original")
    env.inbox.mark_read([original.id])
    heart._last_user_contact = original.perception
    assert "已登记" in await chat.run(
        original.perception,
        ChatRequest("create_reminder", text=REMINDER, seconds=90),
        writable=True,
    )
    navigation.open_lobby("合成等待")
    await _step(heart)
    await _step(heart)
    due = clock.now() + timedelta(seconds=180)
    assert navigation.lobby_due == due
    assert decisions == ["wait"]
    inbox = heart._platform_inbox
    assert inbox is not None
    if control == "patrol":
        _append_inbox(
            env,
            FRIEND_KEY,
            "普通未读",
            message_id="routine",
            timestamp=clock.now(),
            trust=TrustLevel.VERIFIED_CONTACT,
            visibility=VisibilityScope.PRIVATE,
        )
    clock.advance(timedelta(seconds=60))
    await _step(heart)
    assert decisions == ["wait"]
    assert navigation.lobby_due == due and not env.sent
    _owner(env, "seed")
    await inbox.read_selection(InboxSelection(OWNER_KEY, 1), now=clock.now())
    clock.advance(timedelta(seconds=31))
    assert inbox.residence and inbox.residence.conversation == OWNER_KEY
    finding = findings.add(1, FINDING, "page", "https://example.com")
    assert heart._exploration.finding_to_share(clock.now()) == finding
    manager = heart._subagent_manager
    assert manager
    manager.spawn(OWNER_KEY.parameters(), OWNER_KEY, original.perception, "查询", _finished)
    await asyncio.sleep(0)
    assert len(heart._subagent_callbacks) == 1
    owner = _owner(env, "维护员提问")
    heart.on_inbox_message(owner)
    mention = env.inbox.add(
        Perception(
            "qq",
            FRIEND_QQ,
            "另一窗口点名",
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute(GROUP_KEY.account_id, "group", GROUP_KEY.recipient_id, "mention"),
            mentioned=True,
        )
    )
    assert mention
    heart.on_inbox_message(mention)
    organs.owner_id, organs.mention_id = owner.id, mention.id
    return due, finding


async def _drain_foreground(
    env: ProactiveEnv, chat: ChatPluginTools, due: datetime, control: str
) -> list[str]:
    heart, organs = env.heartbeat, env.organs
    assert isinstance(organs, _JointOrgans)
    navigation, decisions = heart._navigation, organs.decisions
    await heart.beat()
    await asyncio.wait_for(organs.started.wait(), timeout=3)
    slot = heart._thought
    assert slot is not None
    await heart.beat()
    assert heart._thought is slot
    assert decisions == ["wait", "owner"]
    assert navigation.lobby_due == due
    assert chat.remaining() == 0 and heart._subagent_callbacks and not env.sent
    organs.release.set()
    await heart.wait_for_thought()
    expected = ["wait", "owner"]
    for decision in ("mention", "reminder", "callback"):
        if decision == "mention" and control == "mention_recalled":
            env.inbox.mark_recalled(GROUP_KEY, "mention")
            # The queued mention keeps its turn only to revalidate the source.
            await _step(heart)
            assert decisions == expected and navigation.lobby_due == due and not env.sent
            assert chat.has_timed_items() and heart._subagent_callbacks
            continue
        if decision == "reminder" and control == "reminder_recalled":
            env.inbox.mark_recalled(OWNER_KEY, "original")
            continue
        if decision == "callback" and control == "owner_again":
            followup = _owner(env, "维护员补充")
            organs.owner_id = followup.id
            heart.on_inbox_message(followup)
            await _step(heart)
            expected.append("owner")
            assert decisions == expected and navigation.lobby_due == due
            assert heart._subagent_callbacks and not env.sent
        await _step(heart)
        expected.append(decision)
        assert decisions == expected
        assert navigation.lobby_due == due and not env.sent
        assert bool(heart._subagent_callbacks) == (decision != "callback")
    assert not chat.has_timed_items() and not heart._subagent_callbacks
    assert not any(
        "motive" in tool.parameters["properties"]
        for request in organs.requests
        for tool in request.tools
    )
    await _step(heart)
    assert navigation.lobby_due == due and decisions == expected
    return expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "control",
    ["patrol", "mention_recalled", "reminder_recalled", "owner_again", "quota", "greeting"],
)
async def test_foreground_during_lobby_wait(tmp_path: Path, control: str) -> None:
    config = HeartbeatConfig(
        unified_lobby_wakeup_enabled=True,
        lobby_idle_wakeup_minutes=15,
        inbox_idle_before_reading_seconds=60,
        inbox_residence_seconds=300,
        chat_rechecks_enabled=True,
        planner_subagent_enabled=True,
        planner_subagent_async_enabled=True,
        message_debounce_mode="off",
        associative_thoughts_enabled=False,
        impulse_arbiter_enabled=False,
        split_reply_enabled=False,
        typing_delay_enabled=False,
    )
    organs = _JointOrgans(share=control != "greeting")
    env = _make_env(
        tmp_path,
        config=config,
        organs=organs,
        initiative=InitiativeConfig(
            enabled=True,
            share_findings_independently=True,
        ),
    )
    heart, clock = env.heartbeat, env.clock
    navigation = heart._navigation
    navigation.register_qq(OWNER_KEY.account_id, _no_names, _no_names)
    chat = ChatPluginTools(env.inbox, clock, config)
    chat.allows = env.allow_route
    chat.is_owner = lambda account: account == OWNER_QQ
    heart._conversation.chat_plugins = heart._conversation.planning.chat_plugins = chat
    findings = FindingStore(env.db_path, clock)
    findings.open()
    heart._exploration.findings = heart._findings = findings
    decisions = organs.decisions
    try:
        due, finding = await _arrive_during_wait(env, chat, findings, control)
        expected = await _drain_foreground(env, chat, due, control)
        clock.advance(due - clock.now() - timedelta(microseconds=1))
        await _step(heart)
        assert navigation.lobby_due == due and decisions == expected and not env.sent
        clock.advance(timedelta(microseconds=1))
        await _step(heart)
        assert decisions == [*expected, "lobby"] and not env.sent
        offered = navigation.motives.offered
        assert offered and offered.target == OWNER_KEY and offered.finding_id == finding.id
        assert offered.hint() in _request_text(organs.requests[-1])
        await _step(heart)
        assert decisions == [*expected, "lobby", "outreach"] and not env.sent
        [reply] = [t for t in organs.requests[-2].tools if t.name == "reply"]
        assert reply.parameters["properties"]["motive"]["enum"] == ["finding"]
        if control == "quota":
            heart._initiative.state = replace(
                heart._initiative.state, contacts_today=heart._initiative.config.max_per_day
            )
        await _step(heart)
        assert decisions == [*expected, "lobby", "outreach"]
        shared = TimelineQuery(event_type=EVENT_PROACTIVE_SHARED)
        assert not env.timeline.query(shared) and findings.get(finding.id) == finding
        requests = organs.requests
        lobby = [r for r in requests if r.context.get("task") == "lobby"]
        assert len(lobby) == 2 and all(FINDING not in _request_text(r) for r in lobby)
        assert requests[-1].context["task"] == "reply"
        assert FINDING in _request_text(requests[-2])
        assert sum(r.context.get("task") == "reply" for r in requests) == 1
        if control == "quota":
            assert (
                not env.sent
                and heart._initiative.state.contacts_today == heart._initiative.config.max_per_day
            )
            return
        [message] = cast(list[OutgoingMessage], env.sent)
        assert message.route and message.route.recipient_id == OWNER_QQ
        assert message.confirm_delivery
        assert heart._initiative.state.contacts_today == 0
        clock.advance(timedelta(seconds=2))
        message.confirm_delivery()
        message.confirm_delivery()
        await heart.flush_channel_records()
        assert heart._initiative.state.contacts_today == 1
        [decision] = env.timeline.query(TimelineQuery(event_type=EVENT_INITIATIVE_CONSIDERED))
        assert decision.metadata["sent"] is True
        if control == "greeting":
            assert not env.timeline.query(shared) and findings.get(finding.id) == finding
            return
        stored = findings.get(finding.id)
        assert stored and stored.shared_at == clock.now()
        assert stored.shared_record_id == message.timeline_id
        [record] = env.timeline.query(shared)
        assert record.metadata["finding_id"] == finding.id
    finally:
        organs.release.set()
        await heart.shut_down()
        findings.close()
        env.close_sync()
