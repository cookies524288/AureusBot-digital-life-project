"""D478 integration through dispatch, entry, adoption and the real text receipt."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import cast

import pytest

from aureus.agenda.findings import FindingStore
from aureus.common import HeartbeatConfig, InitiativeConfig
from aureus.heartbeat import OutgoingMessage
from aureus.heartbeat.events import EVENT_NIGHTLY_REFLECTION, EVENT_PROACTIVE_SHARED
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.organs import OrganRequest, OrganResponse, ToolCall, assemble_messages
from aureus.safety import CallRejectedError
from aureus.timeline import ActorType, TimelineQuery, VisibilityScope
from tests.heartbeat.test_autonomous_inbox import _lobby_beats
from tests.heartbeat.test_inbox_attention import _no_names
from tests.heartbeat.test_lobby_motive_recovery import _history
from tests.heartbeat.test_proactive_entry_identity import (
    FRIEND_KEY,
    OWNER_KEY,
    WEB_KEY,
    ProactiveEnv,
    ProactiveOrgans,
    _make_env,
)

pytestmark = pytest.mark.asyncio


class _Visit(ProactiveOrgans):
    def __init__(self, key: ConversationKey, selection: str | None) -> None:
        super().__init__()
        self.key = key
        self.selection = selection
        self.offered: list[str] = []

    async def call(self, request: OrganRequest) -> OrganResponse:
        task = request.context.get("task")
        if task == "lobby":
            self.requests.append(request)
            enter = ToolCall(
                "enter_conversation",
                "visit",
                {
                    "platform": self.key.platform,
                    "kind": "private",
                    "recipient_id": self.key.recipient_id,
                },
            )
            return OrganResponse("planner", "", tool_calls=(enter,))
        if task == "plan" and not any(r.context.get("task") == task for r in self.requests):
            self.requests.append(request)
            [reply] = [tool for tool in request.tools if tool.name == "reply"]
            self.offered = reply.parameters["properties"].get("motive", {}).get("enum", [])
            args = {"intent": "分享见闻", "reason": "最近的事情"}
            if self.selection:
                args["motive"] = self.selection
            return OrganResponse("planner", "", tool_calls=(ToolCall("reply", "say", args),))
        return await super().call(request)


@asynccontextmanager
async def _scenario(
    tmp_path: Path, organs: ProactiveOrgans, *, web: bool = False
) -> AsyncIterator[tuple[ProactiveEnv, FindingStore]]:
    env = _make_env(
        tmp_path,
        organs=organs,
        config=HeartbeatConfig(
            unified_lobby_wakeup_enabled=True,
            planner_subagent_enabled=True,
            planner_subagent_async_enabled=False,
            lobby_idle_wakeup_minutes=0,
            typing_delay_enabled=False,
            message_debounce_mode="off",
            associative_thoughts_enabled=False,
            impulse_arbiter_enabled=False,
        ),
        initiative=InitiativeConfig(
            enabled=True,
            allow_friends=True,
            friend_min_affinity=0,
            share_findings_independently=True,
            share_reflection_independently=True,
        ),
    )
    heart = env.heartbeat
    findings = FindingStore(env.db_path, env.clock)
    findings.open()
    heart._exploration.findings = heart._findings = findings
    try:
        heart._navigation.register_qq(OWNER_KEY.account_id, _no_names, _no_names)
        if web:
            heart._last_user_contact = heart._navigation._destination(WEB_KEY)
        else:
            _history(env, OWNER_KEY)
        await heart.beat()
        assert not organs.requests
        findings.add(1, "PRIVATE_FINDING", "page", "https://example.org")
        yield env, findings
    finally:
        await heart.shut_down()
        findings.close()
        env.close_sync()


@pytest.mark.parametrize(
    "case",
    [
        "owner",
        "web",
        "ordinary",
        "reflection",
        "topic",
        "friend",
        "illegal",
        "elsewhere",
        "expired",
        "revoked",
        "switched",
        "renewed",
    ],
)
async def test_actual_reply_offer_and_selection(
    tmp_path: Path, case: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = WEB_KEY if case == "web" else FRIEND_KEY if case in ("friend", "elsewhere") else OWNER_KEY
    selected = {
        "ordinary": None,
        "reflection": "reflection",
        "topic": "topic",
        "friend": "topic",
        "illegal": "reflection",
    }.get(case, "finding")
    organs = _Visit(key, selected)
    newer = note = None
    async with _scenario(tmp_path, organs, web=key == WEB_KEY) as (env, findings):
        heart = env.heartbeat
        if key == FRIEND_KEY:
            _history(env, key)
            monkeypatch.setattr(env.affinity, "current", lambda _: 80)
        if case in ("topic", "friend"):
            await env.social.add_thread(
                env.friend_id if key == FRIEND_KEY else env.owner_id,
                "PRIVATE_TOPIC",
                "timeline:1",
                key.language_scope_key(),
                ttl_days=1,
            )
            if case == "friend":
                heart._last_user_contact = None
        if case == "reflection":
            note = env.timeline.append(
                EVENT_NIGHTLY_REFLECTION,
                "PRIVATE_REFLECTION",
                ActorType.ME,
                visibility=VisibilityScope.PRIVATE,
            )
            heart._reflection.restore()
            assert "PRIVATE_REFLECTION" in await heart._focus_memory.summary()
        await _lobby_beats(heart, 1)
        [lobby] = organs.requests
        assert lobby.context["task"] == "lobby"
        lobby_text = str(assemble_messages(lobby))
        assert "PRIVATE_FINDING" not in lobby_text and "PRIVATE_TOPIC" not in lobby_text
        assert ("PRIVATE_REFLECTION" in lobby_text) == (case == "reflection")
        [finding] = findings.recent(1)
        if case == "revoked":
            assert findings.mark_shared(finding.id, 999, env.clock.now())
            await _lobby_beats(heart, 3)
            assert len(organs.requests) == 1 and not env.sent
            return
        await _lobby_beats(heart, 1)
        plan = organs.requests[1]
        private = str(assemble_messages(plan))
        expected = ["finding"] if key != FRIEND_KEY else []
        if case == "reflection":
            expected.append("reflection")
        if case in ("friend", "topic"):
            expected.append("topic")
        assert organs.offered == expected
        if expected:
            snapshot = heart.pseudo_cli_snapshot()
            assert snapshot and snapshot.request and snapshot.request.key == key
            for message in assemble_messages(plan):
                assert message["content"] in snapshot.model_context_text
        for category in ("finding", "reflection", "topic"):
            assert (f"PRIVATE_{category.upper()}" in private) == (category in expected)
        if case == "expired":
            env.clock.advance(
                timedelta(days=heart._exploration.config.share_within_days, seconds=1)
            )
        if case in ("switched", "renewed"):
            from aureus.heartbeat.planner_navigation import PlatformConversationEntry

            newer = PlatformConversationEntry(WEB_KEY if case == "switched" else OWNER_KEY, "newer")
            heart._navigation.current = newer
        await _lobby_beats(heart, 2)
        query = TimelineQuery(event_type=EVENT_PROACTIVE_SHARED)
        assert not env.timeline.query(query)
        if case in ("expired", "switched", "renewed", "illegal", "elsewhere"):
            assert not env.sent and heart._initiative.state.contacts_today == 0
            if case in ("switched", "renewed"):
                assert newer and heart._navigation.current == newer
            return
        [sent] = cast(list[OutgoingMessage], env.sent)
        assert sent.confirm_delivery
        sent.confirm_delivery()
        await heart.flush_channel_records()
        assert heart._initiative.state.contacts_today == 1
        shared = env.timeline.query(query)
        assert len(shared) == int(selected in ("finding", "reflection"))
        if selected == "finding":
            assert shared[0].metadata["finding_id"] == finding.id
        elif case == "reflection":
            assert note and shared[0].metadata["reflection_id"] == note.id
        assert (findings.recent(1)[0].shared_at is not None) == (selected == "finding")


@pytest.mark.parametrize("sent", [False, True])
async def test_rejected_lobby_only_retries_if_not_dispatched(tmp_path: Path, sent: bool) -> None:
    class Denied(ProactiveOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if not self.requests:
                self.requests.append(request)
                raise CallRejectedError("planner", "synthetic", sent=sent)
            return await super().call(request)

    organs = Denied()
    async with _scenario(tmp_path, organs) as (env, findings):
        await _lobby_beats(env.heartbeat, 8)
        assert [r.context.get("task") for r in organs.requests] == ["lobby"] * (1 if sent else 2)
        assert not env.sent and findings.recent(1)[0].shared_at is None


async def test_private_source_stays_out_of_delegate_history_and_returned_lobby(
    tmp_path: Path,
) -> None:
    class Leave(_Visit):
        async def call(self, request: OrganRequest) -> OrganResponse:
            task = request.context.get("task")
            if not self.requests:
                return await super().call(request)
            self.requests.append(request)
            if task == "subagent":
                return OrganResponse(request.organ_id, "委派完毕")
            if task == "plan" and len(self.requests) == 2:
                tool = ToolCall("subagent", "ask", {"task": "检查时间"})
            elif task == "plan":
                tool = ToolCall("leave_conversation", "leave", {"open_lobby": True})
            else:
                tool = ToolCall("stop", "finish", {})
            return OrganResponse(request.organ_id, "", tool_calls=(tool,))

    organs = Leave(OWNER_KEY, None)
    async with _scenario(tmp_path, organs) as (env, findings):
        await _lobby_beats(env.heartbeat, 6)
        assert [r.context["task"] for r in organs.requests] == [
            "lobby",
            "plan",
            "subagent",
            "plan",
            "lobby",
        ]
        for request in organs.requests:
            assert ("PRIVATE_FINDING" in str(assemble_messages(request))) == (
                request.context["task"] == "plan"
            )
            assert "PRIVATE_FINDING" not in str(request.tool_history)
        assert "PRIVATE_FINDING" not in str(await env.heartbeat.planner_ui_snapshot())
        assert "PRIVATE_FINDING" not in str(env.timeline.query(TimelineQuery()))
        assert not env.sent and findings.recent(1)[0].shared_at is None
