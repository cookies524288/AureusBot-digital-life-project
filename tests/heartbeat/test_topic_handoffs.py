"""J15 with the R72–R74 selection, packing, query and adoption boundaries."""

import asyncio
from dataclasses import replace
from datetime import timedelta
from unittest.mock import Mock

import pytest
from alembic import command

from aureus.common import PeopleConfig
from aureus.common.write_queue import DatabaseWriteQueue
from aureus.core.migrations import _alembic_config
from aureus.heartbeat.events import EVENT_TOOL_CALLED
from aureus.heartbeat.heartbeat_navigation import WEB_KEY
from aureus.heartbeat.memory_clear import clear_working_memory
from aureus.heartbeat.perception import MessageRoute
from aureus.heartbeat.planner_continuation import _SummaryRecallChangedError
from aureus.heartbeat.social_observer import SocialObserver
from aureus.heartbeat.subagent_tools import SubagentToolResult
from aureus.identity import IdentityLayer
from aureus.memory import HistoricalMemory, MemorySource
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.people.social_ledger import SocialLedger
from tests.heartbeat.test_recall_continuation import _ENTER, _LEAVE, _STOP, _history
from tests.heartbeat.test_recall_dispatch import _FACT, _group
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.planner_fixtures import plan_response
from tests.prompt_assertions import dialogue_text

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize(
    "stage",
    [
        "child",
        "queued",
        "other",
        "adopt",
        "delivered",
        "siblings",
        "preparing",
        "before_child",
        "withdraw",
        "clear",
    ],
)
async def test_closed_topic_across_handoffs(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    monkeypatch.setenv("AUREUS_DB_PATH", str(env.database))
    migration = _alembic_config()
    command.stamp(migration, "0004_hybrid_memory")
    command.upgrade(migration, "0005_people_social_ledger")
    bob = env.people.meet("qq", "bob")
    memory = "蓝湾的独立记录"
    source = MemorySource("fixture", "memory", "paragraphs", (2,))
    env.index.publish(
        [
            HistoricalMemory(source, memory),
            HistoricalMemory(
                MemorySource("fixture", "memory", "fact_claims", (2,)),
                "喜欢冰镇酸梅汤",
                person_key=f"aureus:{bob.id}",
            ),
        ]
    )
    heart, row = _group(env, 12000, delegated=True)
    queue = DatabaseWriteQueue(env.database)
    release, started = asyncio.Event(), asyncio.Event()
    try:
        ledger = SocialLedger(
            env.database, env.clock, PeopleConfig(social_ledger_budget_chars=170), env.people, queue
        )
        heart._conversation.context._social_ledger = ledger
        scope = row.conversation.language_scope_key()
        selected, clipped = "继续核对海图", "未选中的话题" + "长" * 145
        inbox = heart._platform_inbox
        assert inbox
        original = inbox.store.get_message_by_id(row.id + 1)
        assert original and original.perception.sender_id == "bob"
        SocialObserver(ledger, env.clock, env.organs.call, inbox=inbox.store, people=env.people)
        topic = await ledger.add_thread(bob.id, selected, f"inbox:{original.id}", scope, 1)
        other = await ledger.add_thread(bob.id, clipped, "m2", scope, 1)
        conclusion, independent = "核对后发现旧码头", "无关的星图"
        phase = "mixed"
        calls: list[OrganRequest] = []

        async def call(request: OrganRequest) -> OrganResponse:
            calls.append(request)
            task = request.context["task"]
            if task == "subagent":
                assert selected in dialogue_text(request)
                started.set()
                await release.wait()
                return OrganResponse(request.organ_id, conclusion)
            if task == "reply":
                return OrganResponse(
                    request.organ_id, "收到。///补充说明。" if phase == "callback" else "收到。"
                )
            if phase == "mixed":
                return plan_response(
                    request, {"reply": True, "target_record_id": row.id, "intent": "回应"}
                )
            if phase == "single" and not request.tool_history:
                action = ToolCall("query_memory", "empty", {"keywords": ["杜鹃"]})
            elif phase == "single" and len(request.tool_history) == 1:
                if stage == "before_child":
                    assert await ledger.close_thread(bob.id, topic, fulfilled=True)
                action = ToolCall("subagent", "work", {"task": "核对", "context_hint": selected})
            elif phase == "single":
                assert single is not None
                result = plan_response(
                    request, {"reply": True, "target_record_id": single.id, "intent": "回应"}
                )
                return replace(result, tool_calls=(*result.tool_calls, _STOP))
            elif stage == "siblings" or conclusion not in dialogue_text(request):
                action = _STOP
            else:
                action = ToolCall("reply", "speak", {"monologue": "回应"})
            return OrganResponse(request.organ_id, "", tool_calls=(action,))

        async def exchange() -> None:
            await heart.beat()
            await heart.wait_for_thought()
            if phase == "single" and stage == "before_child":
                assert "来源已变化" in heart._conversation.recall.describe_recall()
            await heart.beat()

        async def confirm() -> None:
            delivered = env.sent[-1].confirm_platform_delivery
            assert delivered
            delivered("part-" + str(len(env.sent)))
            await heart.flush_channel_records()

        discarded = Mock(wraps=heart._discard_inbox_thought)
        monkeypatch.setattr(heart, "_discard_inbox_thought", discarded)
        env.organs.call = call
        await exchange()
        mixed, reply = calls
        assert not {"query_memory", "subagent"}.intersection(t.name for t in mixed.tools)
        assert not [
            value
            for value in (selected, _FACT, "喜欢冰镇酸梅汤")
            if value not in dialogue_text(mixed)
        ]
        assert clipped not in dialogue_text(mixed)
        assert selected not in dialogue_text(reply) and memory not in dialogue_text(reply)
        await confirm()
        phase = "single"
        calls.clear()
        single = inbox.store.add(
            replace(
                row.perception,
                sender_id="bob",
                content="还记得蓝湾吗？",
                route=MessageRoute("bot", "group", "room", "again"),
            )
        )
        assert single
        heart.on_inbox_message(single)
        await exchange()
        plans = [request for request in calls if request.context["task"] == "plan"]
        if stage == "before_child":
            assert len(plans) == 2 and not started.is_set() and len(env.sent) == 1
            return
        assert len(plans) == 3
        assert {"query_memory", "subagent"} <= {tool.name for tool in plans[0].tools}
        assert "命中：0 条" in _history(plans[1])
        assert all(selected in dialogue_text(r) and clipped not in dialogue_text(r) for r in plans)
        [reply] = [request for request in calls if request.context["task"] == "reply"]
        assert memory in dialogue_text(reply)
        assert source.encode() in env.records("message")[-1].metadata["recall_source_keys"]
        await confirm()
        await asyncio.wait_for(started.wait(), 3)
        manager = heart._subagent_manager
        assert manager
        [pending] = manager._tasks.values()
        phase = "callback"
        calls.clear()
        if stage in {"child", "other"}:
            assert await ledger.close_thread(
                bob.id, topic if stage == "child" else other, fulfilled=True
            )
        release.set()
        await asyncio.wait_for(pending, 3)
        [audit] = [
            event
            for event in env.records(EVENT_TOOL_CALLED)
            if event.metadata["tool"] == "subagent"
        ]
        assert selected in audit.content
        if stage == "child":
            [finished] = manager.snapshot()["recent"]
            assert "来源已变化" in manager.status(row.conversation.parameters())[0].result_summary
            assert finished["status"] == "cancelled" and not heart._subagent_callbacks
            return
        [callback] = heart._subagent_callbacks
        assert callback.sources
        assert [t.id for b in callback.sources.recall for t in b.topics] == [topic]
        if stage in {"siblings", "preparing"}:

            async def fresh() -> SubagentToolResult[None]:
                return SubagentToolResult("completed", independent, 0, 1, 0)

            work = manager.spawn(
                callback.session_scope,
                callback.conversation_key,
                callback.destination,
                "独立",
                fresh,
                purpose=callback.purpose,
                person_id=callback.person_id,
            )
            await asyncio.wait_for(manager._tasks[work.task_id], 3)
        if stage == "preparing":
            prepare = heart._reply_job

            async def change_during_preparation(*args, **kwargs):
                job = await prepare(*args, **kwargs)
                if job.messages and job.messages[-1].metadata.get("is_subagent_callback"):
                    assert await ledger.close_thread(bob.id, topic, fulfilled=True)
                    heart._live_identity_changes.append(IdentityLayer.BEHAVIOR_STYLE)
                return job

            monkeypatch.setattr(heart, "_reply_job", change_during_preparation)
        if stage == "withdraw":
            inbox.store.mark_recalled(row.conversation, "bob")
            assert not ledger.social_current(
                [t for b in callback.sources.recall for t in b.topics], None
            )
        if stage in {"queued", "siblings"}:
            assert await ledger.close_thread(bob.id, topic, fulfilled=True)
        await heart.beat()
        await heart.wait_for_thought()
        if heart._thought and heart._thought.task.get_name() == "aureus-navigation-conversation":
            assert all(conclusion not in dialogue_text(request) for request in calls)
            calls.clear()
            await heart.beat()
            await heart.wait_for_thought()
        if stage == "preparing":
            assert IdentityLayer.BEHAVIOR_STYLE in heart._live_identity_changes
        if stage == "adopt":
            assert await ledger.close_thread(bob.id, topic, fulfilled=True)
        await heart.beat()
        if stage in {"queued", "withdraw"}:
            assert not calls and not heart._subagent_callbacks
            with pytest.raises(_SummaryRecallChangedError):
                await heart._conversation.recall.require_continuation(callback.sources)
            if stage == "queued":
                assert "来源已变化" in heart._conversation.recall.describe_recall()
        elif stage in {"siblings", "preparing"}:
            [request] = calls
            assert independent in dialogue_text(request) and conclusion not in dialogue_text(
                request
            )
        else:
            planner, reply = calls
            assert conclusion in dialogue_text(planner)
            if stage == "adopt":
                assert len(env.sent) == 2
                assert "来源已变化" in discarded.call_args.args[1]
                return
            assert len(env.sent) == 3
            await confirm()
            if stage in {"delivered", "clear"}:
                assert await ledger.close_thread(bob.id, topic, fulfilled=True)
            if stage == "clear":
                command_message = replace(single.perception, content="/clear_hard")
                await clear_working_memory(
                    heart, command_message, before_id=single.id + 1, hard=True
                )
            env.clock.advance(timedelta(minutes=1))
            heart._reply_outbox.deliver_due()
            if stage == "clear":
                assert len(env.sent) == 3 and not heart._reply_outbox.pending
                return
            assert len(env.sent) == 4
            await confirm()
    finally:
        release.set()
        queue.close()


@pytest.mark.parametrize("change", ["open", "closed", "before", "at", "after"])
async def test_topic_recheck_during_navigation(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    monkeypatch.setenv("AUREUS_DB_PATH", str(env.database))
    migration = _alembic_config()
    command.stamp(migration, "0004_hybrid_memory")
    command.upgrade(migration, "0005_people_social_ledger")
    queue = DatabaseWriteQueue(env.database)
    try:
        ledger = SocialLedger(env.database, env.clock, PeopleConfig(), env.people, queue)
        user = env.people.ensure_user("合成用户", [("terminal", "local"), ("web", "local")])
        topic = await ledger.add_thread(user.id, "核对星图", "m1", WEB_KEY.language_scope_key(), 1)
        heart = env.build()
        heart.attach_channel("web", env.sent.append)
        heart._conversation.context._social_ledger = ledger
        sequence = iter([ToolCall("enter_conversation", "first", _ENTER), _LEAVE, _STOP])

        async def call(request: OrganRequest) -> OrganResponse:
            env.organs.requests.append(request)
            return OrganResponse(request.organ_id, "", tool_calls=(next(sequence),))

        planning = heart._conversation.planning
        plan_lobby = planning.plan_lobby

        async def enter_lobby(*args, **kwargs):
            if len(env.organs.requests) == 2:
                proof = kwargs["continuation"].recall
                assert [t.id for b in proof for t in b.topics] == [topic]
                if change == "closed":
                    assert await ledger.close_thread(user.id, topic, fulfilled=True)
                elif change != "open":
                    env.clock.advance(
                        timedelta(days=1, microseconds={"before": -1, "at": 0, "after": 1}[change])
                    )
            return await plan_lobby(*args, **kwargs)

        monkeypatch.setattr(planning, "plan_lobby", enter_lobby)
        env.organs.call = call
        heart._navigation.open_lobby("Synthetic topic navigation")
        for _ in range(2):
            await heart.beat()
            await heart.wait_for_thought()
        assert "核对星图" in dialogue_text(env.organs.requests[1])
        await heart.beat()
        await heart.wait_for_thought()
        invalid = change in {"closed", "at", "after"}
        assert len(env.organs.requests) == (2 if invalid else 3)
        if invalid:
            assert "来源已变化" in heart._conversation.recall.describe_recall()
    finally:
        queue.close()
