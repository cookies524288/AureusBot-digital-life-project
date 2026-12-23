"""Cross-check stale background work against one real unified lobby opportunity."""

import asyncio
import json
from datetime import timedelta
from pathlib import Path

import pytest

from aureus.agenda.findings import FindingStore
from aureus.agenda.thoughts import ThoughtDraft, ThoughtStore
from aureus.body import Body
from aureus.common import (
    BodyConfig,
    ExplorationConfig,
    HeartbeatConfig,
    InitiativeConfig,
    LanguageConfig,
)
from aureus.common.sqlite import read_only_connection, write_transaction
from aureus.heartbeat import TrustLevel
from aureus.heartbeat.events import EVENT_EXPLORATION_STARTED
from aureus.heartbeat.language_curation import LanguageCuration
from aureus.heartbeat.thought_runtime import ThoughtRuntime
from aureus.identity import IdentityEditResult, IdentityLayer
from aureus.memory import LanguageKind, LanguageProposal, LanguageSample, LanguageStore
from aureus.organs import OrganRequest, OrganResponse
from aureus.timeline import ActorType, TimelineQuery, VisibilityScope
from tests.heartbeat.test_exploration_flow import Search
from tests.heartbeat.test_inbox_attention import _no_names
from tests.heartbeat.test_judging_flow import CALENDAR, MONTHLY_LIMIT
from tests.heartbeat.test_proactive_entry_identity import (
    FRIEND_QQ,
    GROUP_KEY,
    OWNER_KEY,
    ProactiveEnv,
    _append_inbox,
    _make_env,
    _request_text,
)

TOPIC = "合成话题：等比赛复盘"
CURIOSITY = "合成好奇：流星雨观测"
FINDING = "独立收获：海上盐雾的成因"


def _curator(env: ProactiveEnv, entered: asyncio.Event, release: asyncio.Event) -> LanguageCuration:
    heart = env.heartbeat
    store = LanguageStore(env.db_path, clock=env.clock)
    store.open()
    row = env.timeline.append(
        "message",
        "欢迎点亮星灯",
        ActorType.PERSON,
        FRIEND_QQ,
        VisibilityScope.GROUP,
        {
            "channel": "qq",
            "message_type": "group",
            "account_id": GROUP_KEY.account_id,
            "recipient_id": GROUP_KEY.recipient_id,
        },
    )
    store.observe(
        [LanguageSample(f"t:{row.id}", row.id, FRIEND_QQ, row.content)],
        [LanguageProposal(LanguageKind.EXPRESSION, row.content, "开场", (row.id,))],
    )

    async def judge(request: OrganRequest) -> OrganResponse:
        assert request.context["task"] == "expression_curation" and row.content in request.prompt
        assert not entered.is_set()
        entered.set()
        await release.wait()
        return OrganResponse("judge", '{"reject":[0]}')

    curator = LanguageCuration(
        store,
        None,
        env.clock,
        LanguageConfig(curation_mode="apply"),
        lambda: heart.identity,
        judge,
        persona_lock=heart._persona_lock,
        timeline=env.timeline,
        robot=env.people.robots.is_robot_account,
    )
    curator.has_judge = True
    return curator


async def _prepare(env: ProactiveEnv, findings: FindingStore) -> Search:
    heart = env.heartbeat
    heart._navigation.register_qq(OWNER_KEY.account_id, _no_names, _no_names)
    original = _append_inbox(
        env,
        OWNER_KEY,
        "合成旧来信",
        message_id="original",
        timestamp=env.clock.now() - timedelta(hours=2),
        trust=TrustLevel.VERIFIED_USER,
        visibility=VisibilityScope.USER_ONLY,
    )
    env.inbox.mark_read([original.id])
    heart._last_user_contact = original.perception
    heart._last_user_contact_at = env.clock.now() - timedelta(hours=2)
    heart._thought_runtime = ThoughtRuntime(ThoughtStore(env.db_path, env.clock))
    search = Search()
    search.results.clear()
    heart._body = Body(
        BodyConfig(sleep_enabled=False),
        MONTHLY_LIMIT,
        env.ledger,
        env.clock,
        CALENDAR,
        timeline=env.timeline,
    )
    tracker = heart._exploration
    tracker.search = search
    tracker.config = ExplorationConfig(enabled=True)
    tracker.findings = heart._findings = findings
    heart.update_available_organs(frozenset({"planner", "replyer", "summarizer", "judge"}))
    await heart.beat()
    assert not env.organs.requests
    return search


@pytest.mark.asyncio
@pytest.mark.parametrize("valid_finding", [False, True])
async def test_joint_background_motives(tmp_path: Path, valid_finding: bool) -> None:
    env = _make_env(
        tmp_path,
        config=HeartbeatConfig(
            unified_lobby_wakeup_enabled=True,
            lobby_idle_wakeup_minutes=15,
            message_debounce_mode="off",
            associative_thoughts_enabled=False,
            impulse_arbiter_enabled=False,
        ),
        initiative=InitiativeConfig(enabled=True, share_findings_independently=True),
    )
    heart = env.heartbeat
    findings = FindingStore(env.db_path, env.clock)
    findings.open()
    try:
        search = await _prepare(env, findings)
        runtime = heart._thought_runtime
        assert runtime.store
        curiosity = runtime.store.add_thought(
            ThoughtDraft(CURIOSITY, "curiosity", "subagent", passion=1.0)
        )
        assert curiosity and await runtime.select_impulse_candidate(heart) == curiosity
        scope = OWNER_KEY.language_scope_key()
        evidence = env.timeline.append(
            "message", TOPIC, ActorType.USER, OWNER_KEY.recipient_id, VisibilityScope.USER_ONLY
        )
        identifier = await env.social.add_thread(
            env.owner_id, TOPIC, f"m{evidence.id}", scope, ttl_days=1
        )
        target = heart._last_user_contact
        assert target
        threads = await heart._proactive.urgent_threads(
            env.clock.now(), env.owner_id, target, env.affinity.current(env.owner_id)
        )
        [selected] = threads
        assert selected.id == identifier and await heart._proactive.topics_current(threads)

        entered, release = asyncio.Event(), asyncio.Event()
        curator = _curator(env, entered, release)
        before = curator.store.expression_pool()
        [entry] = before
        review = asyncio.create_task(curator.run())
        try:
            await asyncio.wait_for(entered.wait(), timeout=5)
            layer = IdentityLayer.EXPRESSION_STYLE
            identity = heart.identity
            changed = identity.model_copy(
                update={
                    "persona": identity.persona.model_copy(update={layer.value: "合成新表达风格"})
                }
            )
            await heart.apply_identity_edit(
                lambda: IdentityEditResult(changed, (layer,), 2), via="web"
            )
            assert await env.social.close_thread(env.owner_id, selected.id, fulfilled=False)
            # Transfer the selected item after selection and before the transactional admission.
            with write_transaction(env.db_path, operation="test.transfer") as db:
                db.execute("UPDATE open_loops SET target_scope=? WHERE id=?", (scope, curiosity.id))
            await runtime.start_thought(heart, curiosity)
            assert not heart.is_thinking
            assert await runtime.select_impulse_candidate(heart) is None
            [transferred] = await runtime.scoped_thoughts(scope)
            assert transferred.id == curiosity.id and transferred.target_scope == scope
            finding = (
                findings.add(1, FINDING, "合成资料", "https://example.org/finding")
                if valid_finding
                else None
            )
        finally:
            release.set()
            result = await review
        assert result == (0, 0) and curator.store.expression_pool() == before
        with read_only_connection(env.db_path) as db:
            [report] = db.execute(
                "SELECT disabled, items FROM curation_runs WHERE kind='expression'"
            ).fetchall()
            assert report["disabled"] == 0
            assert json.loads(report["items"]) == [
                {"key": entry.entry_key, "reason": "stale_review"}
            ]
        assert not await heart._proactive.topics_current(threads)
        assert not env.social.open_threads(env.owner_id)
        for _ in range(4):
            await heart.beat()
            await heart.wait_for_thought()
        assert not search.calls and heart._exploration.state.explorations_today == 0
        assert not env.timeline.query(TimelineQuery(event_type=EVENT_EXPLORATION_STARTED))
        assert not env.sent and heart._initiative.state.contacts_today == 0
        assert heart._exploration.finding_to_share(env.clock.now()) == finding
        assert [request.context["task"] for request in env.organs.requests] == (
            ["lobby"] if valid_finding else []
        )
        for request in env.organs.requests:
            assert all(text not in _request_text(request) for text in (TOPIC, CURIOSITY, FINDING))
    finally:
        await heart.shut_down()
        findings.close()
        env.close_sync()
