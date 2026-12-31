"""D478. Only a foreground reply may select one of its current private sources."""

from dataclasses import replace
from pathlib import Path

import pytest

from aureus.heartbeat import navigation_enter
from aureus.heartbeat.conversation_round import _ReplyJob, _ThoughtOutcome
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.planner_continuation import PlannerContinuation
from aureus.heartbeat.planner_slimming import PlannerSlimmingConfig
from aureus.heartbeat.planner_tools import (
    PlannerAction,
    PlannerExecutionPolicy,
    PlannerOperations,
    PlannerToolLoopConfig,
    PlannerToolOptions,
    SubagentDispatch,
    dispatch_planner_tools,
    planner_tools,
)
from aureus.heartbeat.planning import Plan
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from tests.heartbeat.test_proactive_entry_identity import (
    FRIEND_KEY,
    GROUP_KEY,
    OWNER_KEY,
    TEMP_KEY,
    WEB_KEY,
    _enter_entry,
    _make_env,
)


async def _retrieve(words: tuple[str, ...], limit: int | None) -> None:
    pytest.fail("A proposed source is not a memory query")


@pytest.mark.asyncio
@pytest.mark.parametrize("selected", [None, "finding", "reflection", "topic"])
@pytest.mark.parametrize("slim", [False, True])
async def test_single_selection_survives_skipped_wait(selected: str | None, slim: bool) -> None:
    options = PlannerToolOptions(conversation_wait=True, subagent=True, subagent_async=True)
    offers = ("topic", "reflection", "topic", "finding")
    tools = planner_tools(options, slimming=slim, lobby_motives=offers)
    requests: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        args = {"monologue": "主动问候"}
        if selected is not None:
            args["motive"] = selected
        return OrganResponse(
            "planner",
            "",
            tool_calls=(ToolCall("reply", "say", args), ToolCall("wait", "pause", {"seconds": 10})),
        )

    result, _ = await dispatch_planner_tools(
        OrganRequest("planner", "private"),
        tools,
        call,
        PlannerOperations(retrieve=_retrieve),
        policy=PlannerExecutionPolicy(
            loop_config=PlannerToolLoopConfig(), slimming=PlannerSlimmingConfig() if slim else None
        ),
        subagent_dispatch=SubagentDispatch(continuation=PlannerContinuation()),
    )
    [request] = requests
    [reply] = [t for t in request.tools if "motive" in t.parameters["properties"]]
    assert reply.name == "reply"
    assert "motive" not in reply.parameters.get("required", ())
    assert "default" not in reply.parameters["properties"]["motive"]
    assert reply.parameters["properties"]["motive"]["enum"] == ["finding", "reflection", "topic"]
    assert isinstance(result, Plan) and result.should_reply and result.wait_seconds == 0
    assert result.continuation and result.continuation.used_ids == {"say"}
    assert result.motive == selected and "motive" not in result.to_metadata()
    # Rebuilding for a delegate or another window must not inherit foreground choices.
    assert all(
        "motive" not in t.definition().parameters["properties"] for t in planner_tools(options)
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("offers", "args"),
    [
        ((), {"motive": "finding"}),
        (("topic",), {"motive": "reflection"}),
        (("topic",), {"motive": ["topic"]}),
        (("topic",), {"motive": 1}),
        (("topic",), {"motive": None}),
        (("topic",), {"motive": ""}),
        (("topic",), {"motive": "topic", "reply_mode": "sticker"}),
        (("topic",), {"motive": "topic", "finding_id": 11}),
        (("topic", "unknown"), {"motive": "unknown"}),
    ],
)
async def test_refuse_unavailable_or_ambiguous_source(
    offers: tuple[str, ...], args: dict[str, object]
) -> None:
    requests: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse("planner", "", tool_calls=(ToolCall("reply", "try", args),))

    actions: list[PlannerAction] = []
    result, _ = await dispatch_planner_tools(
        OrganRequest("planner", "private"),
        planner_tools(PlannerToolOptions(emoji=True), lobby_motives=offers),
        call,
        PlannerOperations(retrieve=_retrieve),
        actions=actions,
    )
    [request] = requests
    [reply] = [t for t in request.tools if t.name == "reply"]
    properties = reply.parameters["properties"]
    if offers:
        assert properties["motive"]["enum"] == ["topic"]
    else:
        assert "motive" not in properties
    assert result is None and actions[-1].status == "rejected"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("key", "mode", "exposed"),
    [
        (OWNER_KEY, "opened", ["finding", "reflection", "topic"]),
        (WEB_KEY, "opened", ["finding", "reflection", "topic"]),
        (FRIEND_KEY, "opened", ["topic"]),
        (TEMP_KEY, "opened", []),
        (GROUP_KEY, "opened", []),
        (OWNER_KEY, "timed", []),
        (OWNER_KEY, "inbound", []),
        (OWNER_KEY, "callback", []),
        (OWNER_KEY, "ordinary", []),
    ],
)
async def test_only_eligible_foreground_window_has_choices(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    key: ConversationKey,
    mode: str,
    exposed: list[str],
) -> None:
    env = _make_env(tmp_path)
    heart = env.heartbeat
    think = heart._conversation._think

    async def with_offers(job: _ReplyJob) -> _ThoughtOutcome:
        # Inject the eligibility result at the job boundary to isolate exposure from discovery.
        return await think(
            replace(
                job,
                lobby_motives=("topic", "reflection", "finding"),
                navigation_opened=mode != "ordinary",
                has_inbound_source=mode == "inbound",
                subagent_callback_text="合成结果" if mode == "callback" else "",
            )
        )

    monkeypatch.setattr(heart._conversation, "_think", with_offers)
    try:
        await navigation_enter.enter(heart._navigation, _enter_entry(key), timed=mode == "timed")
        await heart.wait_for_thought()
        await heart.beat()
        [request] = [r for r in env.organs.requests if r.context.get("task") == "plan"]
        [reply] = [tool for tool in request.tools if tool.name == "reply"]
        properties = reply.parameters["properties"]
        if exposed:
            assert properties["motive"]["enum"] == exposed
        else:
            assert "motive" not in properties
        assert not env.sent
        child = heart._conversation.planning.subagent_tools(
            planner_tools(lobby_motives=("topic",), slimming=True)
        )
        assert child and all(tool.name != "reply" for tool in child)
    finally:
        await heart.shut_down()
        env.close_sync()
