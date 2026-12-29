"""Keep a shown linked account brief current throughout planning and delivery."""

import asyncio

import pytest

from aureus.common import HeartbeatConfig, MemoryConfig
from aureus.heartbeat import Heartbeat, Perception, TrustLevel
from aureus.heartbeat.conversation_round import _ReplyJob
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.perception import MessageRoute
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.people import HistoricalKind, HistoricalRecord
from aureus.timeline import VisibilityScope
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.planner_fixtures import plan_response
from tests.prompt_assertions import dialogue_text

pytestmark = pytest.mark.asyncio

_LINKED = "合成水彩画家"
_SUMMARY = _LINKED + "喜欢在海岸画画。" * 10
_LOCAL = "本平台的合成资料。" * 6


def _conversation(
    env: MemoryEnv, *, budget: int = 900, background: bool = False, local: bool = False
) -> tuple[Heartbeat, int]:
    alice = env.people.meet("qq", "alice", "小青")
    env.people.meet("wechat", "beth", "小白")
    records = []
    for platform, account, summary in (
        ("wechat", "beth", _SUMMARY),
        ("qq", "alice", _LOCAL),
    ):
        if platform == "qq" and not local:
            continue
        records.extend(
            [
                HistoricalRecord(
                    instance="sample",
                    kind=HistoricalKind.PROFILE,
                    source_key=account,
                    subject_key=account,
                    account=(platform, account),
                ),
                HistoricalRecord(
                    instance="sample",
                    kind=HistoricalKind.PROFILE_SNAPSHOT,
                    source_key=f"snapshot-{account}",
                    subject_key=account,
                    summary=summary,
                    occurred_at=env.clock.now().timestamp(),
                ),
            ]
        )
    env.people.publish_history(records)
    assert env.people.link_person_account(alice.id, "wechat", "beth")
    inbox = InboxStore(env.database, env.clock)
    heart = env.build(
        MemoryConfig(max_recall_chars=budget),
        HeartbeatConfig(message_debounce_mode="off", planner_subagent_async_enabled=background),
        inbox_store=inbox,
        subagent=background,
    )
    heart.attach_channel("qq", env.sent.append)
    heart.set_inbox_route_filter(lambda key: key.recipient_id == "room")
    incoming = inbox.add(
        Perception(
            "qq",
            "alice",
            "画画的事还记得吗？",
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("bot", "group", "room", "incoming"),
            mentioned=True,
        )
    )
    assert incoming is not None
    heart.on_inbox_message(incoming)
    return heart, alice.id


def _unlink(env: MemoryEnv, person: int) -> None:
    assert env.people.unlink_person_account(person, "wechat", "beth")
    group = env.people.profile_recall.recall_group(person, limit=5, current_platform="qq")
    assert all(profile.summary != _SUMMARY for profile in group.platforms)


@pytest.mark.parametrize(
    "stage", ["unchanged", "planner", "before_reply", "reply", "omitted", "local_only"]
)
async def test_unlinked_brief_cannot_reach_the_next_request_or_delivery(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    omitted = stage in ("omitted", "local_only")
    heart, alice = _conversation(
        env, budget=100 if stage == "omitted" else 900, local=stage == "local_only"
    )
    context = heart._conversation.context
    vision = context._with_vision

    async def prepare(job: _ReplyJob, request: OrganRequest) -> OrganRequest:
        if stage == "before_reply" and request.context["task"] == "reply":
            _unlink(env, alice)
        return await vision(job, request)

    async def call(request: OrganRequest) -> OrganResponse:
        env.organs.requests.append(request)
        if request.context["task"] == "plan":
            if stage == "planner" or omitted:
                _unlink(env, alice)
            return plan_response(
                request, {"reply": True, "monologue": "聊聊绘画" if omitted else _LINKED}
            )
        if stage == "reply":
            _unlink(env, alice)
        return OrganResponse(request.organ_id, "收到。")

    monkeypatch.setattr(context, "_with_vision", prepare)
    monkeypatch.setattr(env.organs, "call", call)
    await heart.beat()
    await heart.wait_for_thought()
    await heart.beat()
    first, *later = env.organs.requests
    assert first.context["task"] == "plan"
    assert (_SUMMARY in dialogue_text(first)) is not omitted
    assert (_LOCAL in dialogue_text(first)) is (stage == "local_only")
    if stage in ("planner", "before_reply"):
        assert not later
    else:
        [reply] = later
        assert reply.context["task"] == "reply"
        assert (_LINKED in dialogue_text(reply)) is not omitted
    assert bool(env.sent) is (stage == "unchanged" or omitted)


@pytest.mark.parametrize("withdraw", [False, True])
async def test_queued_task_rechecks_the_brief_used_to_describe_its_assignment(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, withdraw: bool
) -> None:
    heart, alice = _conversation(env, background=True)
    release = asyncio.Event()

    async def call(request: OrganRequest) -> OrganResponse:
        env.organs.requests.append(request)
        if request.context.get("task") == "subagent":
            assert _LINKED in dialogue_text(request)
            await release.wait()
            return OrganResponse(request.organ_id, _LINKED)
        if not release.is_set() and len(env.organs.requests) == 1:
            assert _SUMMARY in dialogue_text(request)
            action = ToolCall("subagent", "check", {"task": _LINKED})
        else:
            action = ToolCall("stop", "finish", {})
        return OrganResponse(request.organ_id, "", tool_calls=(action,))

    monkeypatch.setattr(env.organs, "call", call)
    await heart.beat()
    await heart.wait_for_thought()
    await heart.beat()
    release.set()
    async with asyncio.timeout(3):
        while not heart._subagent_callbacks:
            await asyncio.sleep(0)
    [callback] = heart._subagent_callbacks
    assert callback.result_summary == _LINKED
    if withdraw:
        _unlink(env, alice)
    env.organs.requests.clear()
    await heart.beat()
    await heart.wait_for_thought()
    await heart.beat()
    assert not heart._subagent_callbacks
    if withdraw:
        assert not env.organs.requests
    else:
        [continued] = env.organs.requests
        assert _LINKED in dialogue_text(continued)


@pytest.mark.parametrize("withdraw", [False, True])
async def test_navigation_rechecks_brief_used_in_retained_query(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, withdraw: bool
) -> None:
    heart, alice = _conversation(env)
    actions = iter(
        [
            ToolCall("query_memory", "lookup", {"keywords": [_LINKED]}),
            ToolCall("leave_conversation", "leave", {"open_lobby": True}),
            ToolCall("stop", "end", {}),
        ]
    )

    async def call(request: OrganRequest) -> OrganResponse:
        env.organs.requests.append(request)
        return OrganResponse(request.organ_id, "", tool_calls=(next(actions),))

    monkeypatch.setattr(env.organs, "call", call)
    await heart.beat()
    await heart.wait_for_thought()
    first, _second = env.organs.requests
    assert _SUMMARY in dialogue_text(first)
    if withdraw:
        _unlink(env, alice)
    await heart.beat()
    await heart.wait_for_thought()
    assert len(env.organs.requests) == (2 if withdraw else 3)
    if not withdraw:
        lobby = env.organs.requests[-1]
        assert lobby.context["task"] == "lobby"
        assert _LINKED in str(lobby.tool_history)
