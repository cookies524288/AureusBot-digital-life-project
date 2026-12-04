"""D295 观察器、会话隔离、独立预算和主动门禁。"""

import json
from datetime import timedelta

import pytest

from aureus.common import InitiativeConfig
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.initiative import InitiativeState, decide
from aureus.heartbeat.people_context import format_social_context
from aureus.heartbeat.social_observer import SocialMessage, SocialObserver
from aureus.organs import CallPurpose, OrganRequest, OrganResponse
from tests.people.test_social_ledger import ledger_rig as ledger_rig


@pytest.mark.asyncio
async def test_group_reflection_drops_invalid_or_same_person_message_refs(ledger_rig):
    ledger, people, clock, _ = ledger_rig
    first = people.meet("qq", "first", "同名").id
    second = people.meet("qq", "second", "同名").id
    key = ConversationKey("qq", "bot", "group", "group")
    messages = [SocialMessage(11, first, "笑一下"), SocialMessage(12, second, "是玩笑")]
    calls: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        calls.append(request)
        suggestion = {
            "threads": [{"ref": "m11", "topic": "约定复盘"}, {"ref": "m21", "topic": "假证据"}],
            "edges": [
                {"a": "m11", "b": "m12", "kind": "banter", "strength": 0.9},
                {"a": "m11", "b": "m11", "kind": "conflict", "strength": 0.8},
                {"a": "同名", "b": "m11", "kind": "conflict", "strength": 0.8},
            ],
        }
        return OrganResponse("fast_model", json.dumps(suggestion))

    observer = SocialObserver(ledger, clock, call)
    await observer.observe(key, messages, lambda _: True)
    assert len(calls) == 1 and calls[0].purpose == CallPurpose.OPTIONAL
    assert [entry.topic for entry in ledger.open_threads(first)] == ["约定复盘"]
    assert [edge.relation_kind for edge in ledger.edges(second)] == ["banter"]
    await observer.observe(key, messages, lambda _: False)
    assert len(ledger.edges(second)) == 1


@pytest.mark.asyncio
async def test_social_block_has_own_budget_and_never_uses_another_session(ledger_rig):
    ledger, people, _, _ = ledger_rig
    person = people.meet("qq", "first").id
    await ledger.add_thread(person, "群内可见约定", "m1", "group")
    await ledger.add_thread(person, "私下约定", "m2", "private")
    for number in range(3):
        await ledger.add_thread(person, f"话题{number}" + "长" * 140, f"m{number + 3}", "group")
    memory = "记" * 900
    block = format_social_context(ledger, person, "group", None)
    assert 0 < len(block) <= 350
    assert len(memory + block) > 900
    assert "群内可见约定" in block and "私下约定" not in block
    assert all(line.endswith("。") for line in block.strip().splitlines())


@pytest.mark.asyncio
async def test_expiring_thread_as_only_initiative_reason_obeys_neglect_and_daily_limit(ledger_rig):
    ledger, people, clock, _ = ledger_rig
    person = people.meet("qq", "first").id
    await ledger.add_thread(person, "讨论复盘", "m1", "private", 1)
    [thread] = ledger.open_threads(person, source_scope="private")
    assert thread.expires_at <= clock.now() + timedelta(days=2)
    reasons = (f"待续话题即将到期：{thread.topic}",)
    config = InitiativeConfig(enabled=True)

    def decision(state: InitiativeState):
        return decide(
            now=clock.now(),
            config=config,
            state=state,
            social_need=None,
            due_items=(),
            effective_tier=None,
            night=False,
            halted=False,
            busy=False,
            cautious=False,
            has_channel=True,
            thread_reasons=reasons,
            relationship_neglected=ledger.interaction(person).neglect
            >= ledger.config.neglect_initiative_block_at,
        )

    assert decision(InitiativeState()).reasons == reasons
    assert not decision(InitiativeState(contacts_today=config.max_per_day)).allowed
    for _ in range(3):
        await ledger.note_interaction(person, outbound=True)
    assert "未回应" in decision(InitiativeState()).blocked_by


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["same_session", "neglected", "other_session"])
async def test_heartbeat_initiative_uses_only_same_session_expiring_thread(
    ledger_rig, scenario: str
) -> None:
    from aureus.common import HeartbeatConfig
    from aureus.heartbeat import EVENT_INITIATIVE_CONSIDERED, Heartbeat
    from aureus.people import AffinityBook
    from aureus.safety import EmergencyStop, Ledger, PermissionChecker
    from aureus.timeline import TimelineDatabase
    from tests.heartbeat.test_initiative_flow import InitiativeOrgans, finish, submit
    from tests.heartbeat.test_judging_flow import CALENDAR, CHANNEL, Rig
    from tests.heartbeat.test_main_loop import make_identity

    social, people, clock, db = ledger_rig
    person = people.ensure_user("阿明", [(CHANNEL, "local"), ("web", "web-user")])
    timeline = TimelineDatabase(db, clock)
    timeline.open()
    budget = Ledger(db, clock, calendar=CALENDAR)
    budget.open()
    affinity = AffinityBook(db, clock, social.config, CALENDAR, min_confidence=0.5)
    affinity.open()
    assert affinity.current(person.id) >= social.config.reconciliation_affinity_below
    organs = InitiativeOrgans()
    organs.plans = ['{"reach_out":true,"intent":"继续核对资料","reason":"待续话题临期"}']
    organs.replies = ["还想继续核对资料吗？"]
    stop = EmergencyStop(db.with_suffix(".halt"), clock)
    heartbeat = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=make_identity(),
        config=HeartbeatConfig(shutdown_grace_seconds=0, split_reply_enabled=False),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        people=people,
        affinity=affinity,
        social_ledger=social,
        initiative=InitiativeConfig(enabled=True),
        calendar=CALENDAR,
    )
    rig = Rig(budget, timeline, organs, heartbeat)
    heartbeat.attach_channel(CHANNEL, rig.sent.append)
    heartbeat.wake_up()
    try:
        topic = "核对观测资料"
        await rig.exchange(topic)
        [incoming] = [record for record in rig.records("message") if record.content == topic]
        scope = ConversationKey(CHANNEL, "", "local", "local").language_scope_key()
        await social.add_thread(person.id, topic, f"m{incoming.id}", scope, ttl_days=3)
        if scenario == "other_session":
            heartbeat.attach_channel("web", rig.sent.append)
            submit(rig, channel="web")
            await heartbeat.beat()
            await finish(rig)
            assert rig.sent[-1].channel == "web"
        clock.advance(timedelta(days=1, hours=1))  # 线头由三天有效期进入两天临期窗口。
        if scenario == "neglected":
            for _ in range(3):
                await social.note_interaction(person.id, outbound=True)
        assert (
            social.interaction(person.id).neglect >= social.config.neglect_initiative_block_at
        ) == (scenario == "neglected")
        organs.requests.clear()
        rig.sent.clear()

        await heartbeat.beat()
        if scenario != "same_session":
            assert not heartbeat.is_thinking
            assert not organs.requests and not rig.sent
            assert not rig.records(EVENT_INITIATIVE_CONSIDERED)
            return

        assert heartbeat.is_thinking
        await finish(rig)
        reason = f"待续话题即将到期：{topic}"
        planner, replyer = organs.requests
        assert planner.context["task"] == "initiative_plan" and reason in planner.prompt
        assert replyer.context["task"] == "initiative_reply"
        [considered] = rig.records(EVENT_INITIATIVE_CONSIDERED)
        assert considered.metadata["reasons"] == [reason]
        assert considered.metadata["sent"] is True
        [sent] = rig.sent
        assert (sent.channel, sent.recipient_id, sent.content) == (
            CHANNEL,
            "local",
            "还想继续核对资料吗？",
        )
    finally:
        await heartbeat.shut_down()
        affinity.close()
        budget.close()
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [True, False])
async def test_heartbeat_keeps_social_and_recall_budgets_independent(ledger_rig, enabled: bool):
    from aureus.common import HeartbeatConfig, MemoryConfig
    from aureus.heartbeat import Heartbeat
    from aureus.heartbeat.recall import MAX_RECALL_CHARS
    from aureus.memory import HistoricalMemory, MemoryIndex, MemorySource
    from aureus.safety import EmergencyStop, PermissionChecker
    from aureus.timeline import TimelineDatabase
    from tests.heartbeat.test_main_loop import make_identity, said
    from tests.heartbeat.test_recall_flow import RecallOrgans
    from tests.prompt_assertions import dialogue_text

    ledger, people, clock, db = ledger_rig
    person = people.ensure_user("阿明", [("terminal", "local")])
    scope = ConversationKey("terminal", "", "local", "local").language_scope_key()
    await ledger.add_thread(person.id, "周五继续核对资料", "m1", scope)
    await ledger.add_thread(person.id, "另一会话的约定", "m2", "different-conversation")
    for number in range(3):
        await ledger.add_thread(
            person.id, f"待续话题 {number}" + "长" * 140, f"m{number + 3}", scope
        )

    timeline = TimelineDatabase(db, clock)
    timeline.open()
    memory_config = MemoryConfig(heuristic_recall_enabled=True, query_default_limit=8)
    memory = MemoryIndex(db, timeline, clock, config=memory_config)
    memory.open()
    markers = tuple(f"历史木卫二{number}号" for number in range(6))
    memory.publish(
        HistoricalMemory(
            MemorySource("fixture", "memory", "paragraphs", (number,)),
            marker + "甲" * 170,
            recorded_at=clock.now() - timedelta(days=1),
        )
        for number, marker in enumerate(markers)
    )

    class SocialReplay(RecallOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") == "social_observation":
                self.requests.append(request)
                return OrganResponse("fast_model", '{"threads":[],"closed":[],"edges":[]}')
            return await super().call(request)

    organs = SocialReplay()
    organs.keywords = None
    stop = EmergencyStop(db.with_suffix(".halt"), clock)
    heartbeat = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=make_identity(),
        config=HeartbeatConfig(shutdown_grace_seconds=0),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        people=people,
        memory=memory,
        memory_config=memory_config,
        social_ledger=ledger if enabled else None,
    )
    heartbeat.attach_channel("terminal", lambda _: None)
    heartbeat.update_available_organs(frozenset({"planner", "replyer", "fast_model"}))
    heartbeat.wake_up()
    try:
        assert heartbeat.submit(said("还记得木卫二吗？"))
        await heartbeat.beat()
        await heartbeat.wait_for_thought()
        observer = heartbeat._social_observer
        if observer is not None:
            await observer.finish()  # 首拍过期清理让出观察器。
        await heartbeat.beat()
        if observer is not None:
            await observer.finish()

        planner = next(request for request in organs.requests if request.context["task"] == "plan")
        replyer = next(request for request in organs.requests if request.context["task"] == "reply")
        blocks = []
        for text in (planner.prompt, replyer.system_context):
            heading = "【当前对象的关系记录】"
            assert (heading in text) is enabled
            assert "另一会话的约定" not in text
            if enabled:
                relation = heading + text.split(heading, 1)[1].split("\n\n", 1)[0]
                assert len(relation) + 2 <= ledger.config.social_ledger_budget_chars
                assert "周五继续核对资料" in relation
                assert all(line.endswith("。") for line in relation.splitlines())
                assert 0 < relation.count("待续话题 ") < 3
                blocks.append(relation)
        if enabled:
            assert blocks[0] == blocks[1]
        for text in (planner.prompt, dialogue_text(replyer)):
            recall = text[text.index("【启发式记忆") :].split("\n\n", 1)[0]
            shown = [marker for marker in markers if marker in recall]
            assert 0 < len(shown) < len(markers)
            # 剩余额度少于下一条的正文，无法再纳入一个完整命中。
            assert 0 <= MAX_RECALL_CHARS - len(recall) < 170
        observations = [r for r in organs.requests if r.context["task"] == "social_observation"]
        assert len(observations) == int(enabled)
        if observations:
            assert "还记得木卫二吗？" in observations[0].prompt
    finally:
        await heartbeat.shut_down()
        memory.close()
        timeline.close()
