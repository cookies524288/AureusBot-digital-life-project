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
