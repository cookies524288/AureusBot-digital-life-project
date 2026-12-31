"""Exercise shared heartbeat collaborators through both supported constructors."""

from collections.abc import Mapping
from unittest.mock import AsyncMock, Mock

import pytest

from aureus.common import FeedbackConfig, HeartbeatConfig
from aureus.feedback import FeedbackStore
from aureus.heartbeat import Heartbeat, idle_coordinator, planning_request, proactive_coordinator
from aureus.heartbeat.deps import LegacyHeartbeatOptions, group_legacy_options
from aureus.heartbeat.planner_limits import planner_limits
from aureus.memory import LanguageStore
from aureus.organs import ModelPreference, OrganRequest, OrganResponse, ToolCall
from aureus.organs.context_window import ContextAllowance
from aureus.safety import EmergencyStop, PermissionChecker
from tests.heartbeat.test_coordinators_isolation import _initiative_job
from tests.heartbeat.test_main_loop import make_identity
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env


@pytest.mark.asyncio
@pytest.mark.parametrize("grouped", [False, True], ids=["legacy", "grouped"])
async def test_heartbeat_assembly_shares_refreshed_allowances_and_owners(
    env: MemoryEnv, grouped: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    stop = EmergencyStop(env.path / "stop.json", env.clock)
    config = HeartbeatConfig(
        split_reply_enabled=False, planner_context_max_tokens=0, associative_thoughts_enabled=False
    )
    feedback = FeedbackStore(env.database, FeedbackConfig(), env.clock)
    feedback.open()
    language = LanguageStore(env.database, clock=env.clock)
    language.open()
    options = LegacyHeartbeatOptions(
        clock=env.clock,
        timeline=env.timeline,
        organs=env.organs,
        identity=make_identity(),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        config=config,
        feedback=feedback,
        language=language,
        people=env.people,
        memory=env.index,
        calendar=env.calendar,
    )
    heart = Heartbeat.from_deps(group_legacy_options(options)) if grouped else Heartbeat(**options)
    active = heart._context_allowances
    assert active == {}
    assert heart._thought is None and not heart._focus_tasks
    assert (
        heart._language_curation and heart._language_curation._persona_lock is heart._persona_lock
    )
    assert heart._dialogue_feedback is not None
    hormones = heart._dialogue_feedback._feedback_hormones
    assert hormones is not None and hormones is heart._agenda_hooks._feedback_hormones
    assert hormones is heart._initiative._feedback_hormones
    assert heart._proactive._tracker is heart._initiative
    assert heart._conversation.context._focus_memory is heart._focus_memory
    assert heart._conversation.context.reflections is heart._reflection
    assert heart._focus_memory._nightly_reflection == heart._reflection.context
    assert heart._platform_summary_source is not None
    assert env.index.summary_evidence == heart._platform_summary_source.check_evidence

    seen: list[tuple[int, int | None]] = []

    def observe(
        settings: HeartbeatConfig, allowances: Mapping[str, ContextAllowance], organ: str
    ) -> tuple[int, int | None]:
        assert allowances is active
        result = planner_limits(settings, allowances, organ)
        seen.append(result)
        return result

    for module in (planning_request, proactive_coordinator, idle_coordinator):
        monkeypatch.setattr(module, "planner_limits", observe)
    dispatch = env.organs.call
    env.organs.keywords = None

    async def call(request: OrganRequest) -> OrganResponse:
        if request.context.get("task") == "initiative_plan":
            return OrganResponse(request.organ_id, '{"reach_out": false}')
        if request.context.get("task") == "qzone_visit":
            return OrganResponse(request.organ_id, "", tool_calls=(ToolCall("stop", "done", {}),))
        return await dispatch(request)

    monkeypatch.setattr(env.organs, "call", call)
    compact = AsyncMock(wraps=heart._focus_memory.compact)
    monkeypatch.setattr(heart._focus_memory, "compact", compact)
    platform = Mock(
        write_available=AsyncMock(return_value=False), visit_available=AsyncMock(return_value=True)
    )
    platform.config.like_enabled = platform.config.comment_enabled = False
    heart.attach_channel("terminal", env.sent.append)
    heart.wake_up()
    try:
        for target, utils in ((9000, 6500), (16000, 11000)):
            limits = {
                "planner": ContextAllowance(target, target),
                "utils": ContextAllowance(utils + 500, utils),
            }
            heart.update_available_organs(
                frozenset({"planner", "replyer"}), context_allowances=limits
            )
            assert heart._context_allowances is active and active == limits
            assert heart._conversation.planning._subagent.config.context_limits() == (
                target,
                target,
            )
            seen.clear()
            await env.exchange(heart)
            assert seen and set(seen) == {(target, target)}
            seen.clear()
            assert (await heart._proactive.run(_initiative_job(config))).declined
            assert seen == [(target, target)]
            seen.clear()
            await heart._idle.visit_qzone(
                platform,
                config=config,
                system_context="",
                memories="",
                preference=ModelPreference.PREFERRED,
                compose=AsyncMock(),
                record_monologue=AsyncMock(),
                allowed=lambda: True,
                write_allowed=lambda: False,
            )
            assert seen and set(seen) == {(target, target)}
            heart.update_available_organs(
                frozenset({"planner", "replyer", "utils"}), context_allowances=limits
            )
            assert heart._thought is None and not heart._pending and not heart._unanswered
            await heart._summarize_focus_memory()
            assert heart._focus_compaction_task is not None
            await heart._focus_compaction_task
            compact.assert_awaited_once()
            assert compact.await_args is not None
            assert compact.await_args.kwargs["selected_limit"] == target // 2
            assert compact.await_args.kwargs["input_limit"] == utils
            compact.reset_mock()
        assert len(env.sent) == 2
        config.__setstate__(HeartbeatConfig(planner_context_max_tokens=3000).__getstate__())
        assert heart._conversation.planning._subagent.config.context_limits() == (3000, 16000)
    finally:
        await heart.shut_down()
        feedback.close()
    assert not heart._focus_tasks and heart._thought is None
