"""D295 观察器、会话隔离、独立预算和主动门禁。"""

import json
from datetime import timedelta

import pytest

from aureus.common import InitiativeConfig
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.initiative import InitiativeConditions, InitiativeState, decide
from aureus.heartbeat.people_context import format_social_context
from aureus.heartbeat.social_observer import SocialMessage, SocialObserver
from aureus.organs import CallPurpose, OrganRequest, OrganResponse
from tests.people.test_social_ledger import ledger_rig as ledger_rig
from tests.prompt_assertions import dialogue_text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode",
    [
        "unverified",
        "quote",
        "owner_group",
        "withdrawn",
        "racing",
        "valid",
        "forward",
        "card",
        "reply",
        "mixed",
    ],
)
async def test_social_sources_follow_real_qq_records(ledger_rig, mode: str):
    from aureus.common import HeartbeatConfig
    from aureus.heartbeat import Heartbeat, Perception, TrustLevel
    from aureus.heartbeat.inbox_store import InboxStore
    from aureus.heartbeat.perception import MessageRoute
    from aureus.safety import EmergencyStop, PermissionChecker
    from aureus.timeline import TimelineDatabase, VisibilityScope
    from tests.heartbeat.test_main_loop import make_identity

    ledger, people, clock, path = ledger_rig
    user = people.ensure_user("维护员", [("qq", "owner")])
    friend = people.meet("qq", "friend", "同名")
    room = mode != "unverified"
    key = ConversationKey(
        "qq", "bot", "group" if room else "private", "group" if room else "friend"
    )
    visibility = VisibilityScope.GROUP if room else VisibilityScope.PRIVATE
    owner = mode == "owner_group"
    source = user if owner else friend
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    store = InboxStore(path, clock)
    stop = EmergencyStop(path.with_suffix(".halt"), clock)
    calls = []

    def send(sender: str, ref: str, *, quote: str | None = None) -> Perception:
        from aureus.heartbeat.perception import MessageComponent

        components = ()
        if ref == "one" and mode in {"forward", "card", "reply", "mixed"}:
            components = (
                MessageComponent(
                    "card" if mode == "card" else "reply" if mode == "reply" else "forward",
                    0,
                    text="比赛转发内容",
                ),
            )
            if mode == "mixed":
                components += (MessageComponent("text", 1, text="亲口说的"),)
        return Perception(
            "qq",
            sender,
            f"当前消息{ref}",
            visibility,
            TrustLevel.VERIFIED_CONTACT if room else TrustLevel.UNVERIFIED,
            MessageRoute("bot", key.kind, key.recipient_id, ref),
            quoted_message_id=quote,
            components=components,
        )

    class Organs:
        async def call(self, request: OrganRequest) -> OrganResponse:
            calls.append(request)
            if mode == "racing":
                store.mark_recalled(key, "one")
            return OrganResponse(
                "fast_model",
                json.dumps(
                    {
                        "threads": [{"ref": first_ref, "topic": "准备比赛"}],
                        "edges": [
                            {
                                "a": first_ref,
                                "b": second_ref,
                                "kind": "friendly",
                                "strength": 0.5,
                            }
                        ],
                        "closed": [{"id": old, "ref": first_ref}],
                    }
                ),
            )

    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=Organs(),
        identity=make_identity(),
        config=HeartbeatConfig(shutdown_grace_seconds=0),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        people=people,
        inbox_store=store,
        social_ledger=ledger,
    )
    heart.attach_channel("qq", lambda _: None)
    heart.set_inbox_route_filter(lambda candidate: candidate == key)
    heart.wake_up()
    try:
        await ledger.note_interaction(
            source.id, outbound=True, at=clock.now(), inbox_order=store.committed_message_id()
        )
        old = await ledger.add_thread(source.id, "先前话题", "m1", key.language_scope_key())
        store.add_delivered(send("bot", "sent"), sender_name="助手")
        first = store.add(send("owner" if owner else "friend", "one", quote="sent"))
        second = store.add(send("other", "two"))
        assert first and second
        first_ref, second_ref = f"inbox:{first.id}", f"inbox:{second.id}"
        heart._submit_inbox([first, second] if room else [first])
        await heart._take_in_perceptions()
        observer = heart._social_observer
        assert observer is not None
        if mode in ("quote", "owner_group", "unverified"):
            assert ledger.interaction(source.id).unanswered_outbound_streak == int(not room)
            assert not observer._private
            return
        messages = observer._groups[key].items
        if mode == "withdrawn":
            store.mark_recalled(key, "one")
        await observer.observe(key, messages, lambda k: k == key)
        if mode in {"forward", "card", "reply", "mixed"}:
            assert "当前消息one" not in calls[0].prompt and "比赛转发内容" not in calls[0].prompt
            assert ("亲口说的" in calls[0].prompt) == (mode == "mixed")
            assert bool(ledger.edges(source.id)) == (mode == "mixed")
            return
        if mode == "valid":
            assert [thread.topic for thread in ledger.open_threads(source.id)] == ["准备比赛"]
            assert len(ledger.edges(source.id)) == 1
            assert "inbox:" in calls[0].prompt.split("\n", 1)[0]
            scope = key.language_scope_key()
            peer = people.find("qq", "other")
            assert peer
            pair = {source.id, peer.id}
            [thread] = ledger.open_threads(source.id)
            assert ledger.tone_edge(source.id, pair, scope)
            assert ledger.tone_edge(source.id, {source.id}, scope) is None
            assert ledger.tone_edge(source.id, pair, "unrelated") is None
            assert "准备比赛" in format_social_context(ledger, source.id, scope, None)
            from aureus.common.sqlite import write_transaction

            with write_transaction(path, operation="test.archive") as conn:
                store.archive_chat_window(conn, key, second.id, 2)
            assert ledger.open_threads(source.id) == (thread,)
            store.mark_recalled(key, "one")
            assert ledger.tone_edge(source.id, pair, scope) is None
            assert ledger.open_threads(source.id) == ()
            assert "准备比赛" not in format_social_context(ledger, source.id, scope, None)
            assert not ledger.social_current([thread], None)
            await observer.observe(key, messages, lambda k: k == key)
            assert "准备比赛" not in calls[-1].prompt
            with ledger.read_connection() as conn:
                assert (
                    conn.execute(
                        "SELECT status FROM person_threads WHERE id=?", (thread.id,)
                    ).fetchone()[0]
                    == "open"
                )
        else:
            assert [thread.topic for thread in ledger.open_threads(source.id)] == ["先前话题"]
            assert not ledger.edges(source.id)
            if mode == "withdrawn":
                assert len(calls) == 1 and "当前消息two" in calls[0].prompt
                assert all("当前消息one" not in request.prompt for request in calls)
    finally:
        await heart.shut_down()
        timeline.close()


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
            due_items=(),
            conditions=InitiativeConditions(
                effective_tier=None,
                night=False,
                halted=False,
                busy=False,
                cautious=False,
                has_channel=True,
            ),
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
@pytest.mark.parametrize(
    "scenario",
    [
        "same_session",
        "neglected",
        "other_session",
        "before_plan",
        "after_plan",
        "before_adoption",
        "unrelated",
        "expired",
        "mixed",
        "after_adoption",
        "disabled",
        "unified",
    ],
)
async def test_heartbeat_initiative_uses_only_same_session_expiring_thread(
    ledger_rig, scenario: str, monkeypatch: pytest.MonkeyPatch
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
        config=HeartbeatConfig(
            shutdown_grace_seconds=0,
            split_reply_enabled=False,
            impulse_arbiter_enabled=False,
            unified_lobby_wakeup_enabled=scenario == "unified",
            lobby_idle_wakeup_minutes=0,
        ),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        people=people,
        affinity=affinity,
        social_ledger=social,
        initiative=InitiativeConfig(enabled=scenario != "disabled"),
        calendar=CALENDAR,
    )
    rig = Rig(budget, timeline, organs, heartbeat)
    heartbeat.attach_channel(CHANNEL, rig.sent.append)
    heartbeat.wake_up()
    try:
        topic = "核对观测资料"
        await rig.exchange(topic)
        [incoming] = [record for record in rig.records("message") if record.content == topic]
        channel, recipient = CHANNEL, "local"
        if scenario == "after_adoption":
            channel, recipient = "web", "web-user"
            heartbeat.attach_channel(channel, rig.sent.append)
            submit(rig, channel=channel)
            await heartbeat.beat()
            await finish(rig)
            confirm = rig.sent[-1].confirm_platform_delivery
            assert confirm
            confirm("original")
            await heartbeat.flush_channel_records()
        if scenario == "before_adoption":
            social.config = social.config.model_copy(update={"social_ledger_budget_chars": 0})
        scope = ConversationKey(channel, "", "local", recipient).language_scope_key()
        selected = await social.add_thread(person.id, topic, f"m{incoming.id}", scope, ttl_days=3)
        other = await social.add_thread(
            person.id, "独立材料", f"m{incoming.id}", scope if scenario == "mixed" else "other", 3
        )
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

        if scenario == "before_plan":
            run = heartbeat._proactive.run

            async def close_first(*args, **kwargs):
                assert await social.close_thread(person.id, selected, fulfilled=True)
                return await run(*args, **kwargs)

            monkeypatch.setattr(heartbeat._proactive, "run", close_first)
        if scenario == "after_plan":
            call = organs.call

            async def close_during_plan(request: OrganRequest) -> OrganResponse:
                result = await call(request)
                if request.context.get("task") == "initiative_plan":
                    assert await social.close_thread(person.id, selected, fulfilled=True)
                return result

            monkeypatch.setattr(organs, "call", close_during_plan)

        await heartbeat.beat()
        if scenario in {"other_session", "neglected", "disabled", "unified"}:
            assert not heartbeat.is_thinking
            assert not organs.requests and not rig.sent
            assert not rig.records(EVENT_INITIATIVE_CONSIDERED)
            return

        assert heartbeat.is_thinking
        await heartbeat.wait_for_thought()
        if scenario in {"before_adoption", "mixed", "unrelated"}:
            assert await social.close_thread(
                person.id, other if scenario == "unrelated" else selected, fulfilled=False
            )
        elif scenario == "expired":
            clock.advance(timedelta(days=2))
        await heartbeat.beat()
        reason = f"待续话题即将到期：{topic}"
        if scenario in {"before_plan", "after_plan", "before_adoption", "expired", "mixed"}:
            assert len(organs.requests) == {"before_plan": 0, "after_plan": 1}.get(scenario, 2)
            assert not rig.sent and heartbeat._initiative.state.contacts_today == 0
            [attempt] = rig.records(EVENT_INITIATIVE_CONSIDERED)
            assert not attempt.metadata["sent"] and "话题" in attempt.metadata["failure"]
            assert reason in attempt.metadata["reasons"]
            if scenario == "mixed":
                assert len(attempt.metadata["reasons"]) == 2
            return
        if scenario == "after_adoption":
            assert await social.close_thread(person.id, selected, fulfilled=True)
            assert heartbeat._initiative.state.contacts_today == 0
            confirm = rig.sent[0].confirm_platform_delivery
            assert confirm
            confirm("confirmed")
            await heartbeat.flush_channel_records()
            assert heartbeat._initiative.state.contacts_today == 1
        planner, replyer = organs.requests
        assert planner.context["task"] == "initiative_plan" and reason in planner.prompt
        assert replyer.context["task"] == "initiative_reply"
        [considered] = rig.records(EVENT_INITIATIVE_CONSIDERED)
        assert considered.metadata["reasons"] == [reason]
        assert considered.metadata["sent"] is True
        [sent] = rig.sent
        assert (sent.channel, sent.recipient_id, sent.content) == (
            channel,
            recipient,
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
    memory_config = MemoryConfig(
        heuristic_recall_enabled=True, heuristic_max_results=6, query_default_limit=8
    )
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
        for text in (planner.prompt, dialogue_text(replyer)):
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


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "relation", ["friendly", "banter", "conflict", "stale", "withdrawn", "reflection"]
)
async def test_mixed_qq_heartbeat_ranks_known_people_and_expands_selected_person(
    ledger_rig, relation
):
    from datetime import UTC

    from aureus.common import BudgetCalendar, HeartbeatConfig
    from aureus.heartbeat import Heartbeat, Perception, TrustLevel
    from aureus.heartbeat.events import EVENT_NIGHTLY_REFLECTION
    from aureus.heartbeat.perception import MessageRoute
    from aureus.people import AffinityBook, AffinityEvent, AffinityReason
    from aureus.safety import EmergencyStop, PermissionChecker
    from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery, VisibilityScope
    from tests.heartbeat.test_main_loop import make_identity
    from tests.planner_fixtures import plan_response

    ledger, people, clock, db = ledger_rig
    people.ensure_user("维护员", [("terminal", "local")])
    known = {name: people.meet("qq", name, name).id for name in ("甲", "乙", "丙", "场外")}
    scope = ConversationKey("qq", "bot", "group", "room").language_scope_key()
    affinity = AffinityBook(db, clock, ledger.config, BudgetCalendar(UTC), min_confidence=0.3)
    affinity.open()
    for name in ("甲", "场外"):
        affinity.record_judgment(known[name], [AffinityEvent(AffinityReason.PRAISE, 1, 1)], None)
    for name, person_id in known.items():
        await ledger.note_interaction(person_id, outbound=True)
        await ledger.add_thread(person_id, f"{name}最临期线头", f"{name}1", scope, 1)
        await ledger.add_thread(person_id, f"{name}另一临期线头", f"{name}2", scope, 2)
        await ledger.add_thread(person_id, f"{name}尚早线头", f"{name}3", scope)
        await ledger.add_thread(person_id, f"{name}别处私下线头", f"{name}4", "private", 1)

    timeline = TimelineDatabase(db, clock)
    timeline.open()
    requests: list[OrganRequest] = []

    class Organs:
        async def call(self, request: OrganRequest) -> OrganResponse:
            requests.append(request)
            if request.context["task"] == "plan":
                candidates = timeline.query(TimelineQuery(event_type="message"))
                selected = next(record.id for record in candidates if record.content == "乙发言")
                return plan_response(
                    request, {"reply": True, "intent": "回应", "target_record_id": selected}
                )
            assert request.context["task"] == "reply"
            return OrganResponse("replyer", "收到。")

    stop = EmergencyStop(db.with_suffix(".halt"), clock)
    heartbeat = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=Organs(),
        identity=make_identity(),
        config=HeartbeatConfig(message_debounce_mode="off", split_reply_enabled=False),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        people=people,
        social_ledger=ledger,
        affinity=affinity,
    )
    sent = []
    heartbeat.attach_channel("qq", sent.append)
    heartbeat.wake_up()
    if relation == "reflection":
        heartbeat.attach_channel("terminal", sent.append)
        timeline.append(
            "message",
            "关于倾听",
            ActorType.USER,
            actor_id="local",
            visibility=VisibilityScope.USER_ONLY,
            metadata={"channel": "terminal", "trust": "verified_user"},
        )
        [item] = heartbeat._reflection._material().select(clock.now(), 24)
        heartbeat._reflection._latest = timeline.append(
            EVENT_NIGHTLY_REFLECTION,
            "留意大家的想法",
            ActorType.ME,
            visibility=VisibilityScope.PRIVATE,
            metadata={"evidence": {item.key: item.version}},
        )
    from aureus.heartbeat.inbox_store import InboxStore

    store = InboxStore(db, clock)
    sources = []
    for name in ("甲", "乙"):
        row = store.add(
            Perception(
                "qq",
                name,
                name + "原话",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "room", "prior-" + name),
            )
        )
        assert row
        sources.append("inbox:" + str(row.id))
    SocialObserver(ledger, clock, Organs().call, inbox=store, people=people)
    assert await ledger.note_edge(
        known["甲"],
        known["乙"],
        "friendly" if relation in ("stale", "withdrawn", "reflection") else relation,
        0.9,
        ",".join(sources),
    )
    if relation == "stale":
        from aureus.common.sqlite import write_transaction

        with write_transaction(db, operation="test.edge_age") as conn:
            conn.execute(
                "UPDATE person_social_edges SET updated_at=?",
                ((clock.now() - timedelta(days=90)).isoformat(),),
            )
    try:
        for number, name in enumerate(("甲", "乙", "丙", "陌生人", "丙")):
            clock.advance(timedelta(seconds=1))
            assert heartbeat.submit(
                Perception(
                    "qq",
                    name,
                    f"{name}发言",
                    VisibilityScope.GROUP,
                    TrustLevel.VERIFIED_CONTACT,
                    route=MessageRoute("bot", "group", "room", f"incoming-{number}"),
                    mentioned=True,
                )
            )
        await heartbeat.beat()
        await heartbeat.wait_for_thought()
        if relation == "withdrawn":
            store.mark_recalled(ConversationKey("qq", "bot", "group", "room"), "prior-甲")
        if relation == "reflection":
            heartbeat.detach_channel("terminal")
        await heartbeat.beat()
        assert bool(sent) is (relation not in ("withdrawn", "reflection"))
        planner, replyer = requests
        records = timeline.query(TimelineQuery(event_type="message"))
        first = next(record.id for record in records if record.content == "甲发言")
        newest = [record.id for record in records if record.content == "丙发言"][-1]
        block = planner.prompt.split("【候选发言人的关系记录】", 1)[1].split("\n\n", 1)[0]
        _, top, second = block.splitlines()
        assert top.startswith(f"候选记录 {first}：") and "甲最临期线头" in top
        assert second.startswith(f"候选记录 {newest}：") and "丙最临期线头" in second
        assert "最近双向互动" in top and "最近双向互动" in second
        assert all(len(line) <= 175 for line in (top, second))
        for text in (planner.prompt, dialogue_text(replyer)):
            if relation == "reflection":
                assert "留意大家的想法" in text
            assert "别处私下线头" not in text and "场外最临期线头" not in text
        assert (
            "另一临期线头" not in block and "尚早线头" not in block and "乙最临期线头" not in block
        )
        assert "【当前对象的关系记录】" in dialogue_text(replyer)
        assert "乙最临期线头" in dialogue_text(replyer) and "乙尚早线头" in dialogue_text(replyer)
        assert "群友关系观察" not in planner.prompt
        assert ("群友关系观察" in dialogue_text(replyer)) == (relation != "stale")
        if relation != "stale":
            assert {
                "friendly": "相处友好",
                "withdrawn": "相处友好",
                "reflection": "相处友好",
                "banter": "在开玩笑",
                "conflict": "有过分歧",
            }[relation] in dialogue_text(replyer)
        assert "甲最临期线头" not in dialogue_text(replyer) and "丙最临期线头" not in dialogue_text(
            replyer
        )
    finally:
        await heartbeat.shut_down()
        affinity.close()
        timeline.close()
