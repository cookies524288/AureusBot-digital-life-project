"""T7. Profile inputs and dispatch-independent retention through the real source verifier."""

import json
from contextlib import closing
from datetime import timedelta

import pytest
from alembic import command

from aureus.common import MemoryConfig
from aureus.common.sqlite import open_connection, write_transaction
from aureus.core.migrations import _alembic_config
from aureus.heartbeat.profile_evidence import fingerprint, profile_prompt, references
from aureus.heartbeat.profile_refresh import ProfileRefresh
from aureus.memory import parse_delta
from aureus.memory.summary_store import mark_profile_fact
from aureus.organs import ModelPreference
from aureus.people import PeopleDirectory
from tests.heartbeat.test_main_loop import ScriptedOrgans
from tests.heartbeat.test_memory_summary import Rig
from tests.heartbeat.test_memory_summary import rig as rig
from tests.heartbeat.test_profile_refresh import _activities, _activity
from tests.memory.test_fact_supports import _FACT, _VALUE, _publish


def test_profile_evidence_fingerprint_ignores_rank() -> None:
    texts = (
        "职业是教师",
        "每天慢跑",
        "喜欢摄影",
        "最近在学法语",
        "开发新项目",
        "一起看过展览",
        "可能喜欢下雨天",
        "每天慢跑",
    )
    facts = tuple(enumerate(texts))
    key = fingerprint(1, references(facts))
    assert key == fingerprint(1, references(facts[::-1]))
    assert key != fingerprint(1, references((*facts[:-1], (7, "每天散步"))))
    assert key != fingerprint(2, references(facts))
    instruction, material = profile_prompt(facts, 1200).split("\n")
    for number, name in enumerate(
        ("稳定身份", "习惯", "偏好", "近期活动", "项目进展", "共同经历", "主观印象与关系"), 1
    ):
        assert f"{name}第{number}条" in instruction
    assert "只可影响语气" in instruction
    assert json.loads(material) == list(texts[:-1])


@pytest.mark.asyncio
@pytest.mark.parametrize("rig", [True], indirect=True)
async def test_profile_override_and_support_loss(rig: Rig) -> None:
    command.upgrade(_alembic_config(), "0009_profile_refresh")
    people = PeopleDirectory(rig.path, rig.clock)
    people.open()
    try:
        person = people.ensure_user("阿青", [("qq", "200")])
        linked = {"200": person.id}
        rig.index.summary_person_for_claim = lambda _, _scope, sender: linked.get(sender)
        rig.index.summary_scope_allowed = rig.source.allows_scope
        organs = ScriptedOrgans(
            '{"summary":"练双拼"}', '{"summary":"练双拼、速算"}', '{"summary":"练双拼"}'
        )
        rig.add("older", "今天我在练速算", sender="201")
        rig.add("newer", "我在练双拼")
        window = rig.window()
        facts = _activities(
            _activity("older", "201", "速算") | {"time": "今天"},
            _activity("newer", "200", "双拼"),
        )
        delta = parse_delta(facts, window)
        assert rig.index.commit_summary(window, delta, rig.source.check_window)

        async def attempt() -> bool:
            # Every pass reopens the coordinator to verify database-backed debounce.
            return await ProfileRefresh(rig.index, rig.clock, debounce=True).run(
                organs.call, ModelPreference.CHEAPEST, lambda: True
            )

        assert await attempt()
        assert "速算" not in organs.requests[-1].prompt
        linked["201"] = person.id
        rig.clock.advance(timedelta(seconds=119))
        assert not await attempt()
        assert len(organs.requests) == 1
        rig.clock.advance(timedelta(seconds=1))
        assert await attempt()
        assert "速算" in organs.requests[-1].prompt
        assert rig.clock.now().date().isoformat() in organs.requests[-1].prompt

        del linked["201"]
        profile = ProfileRefresh(rig.index, rig.clock)
        assert not (profile.details(person.id, lambda _: True) or {}).get("current")
        assert not await attempt()
        rig.clock.advance(timedelta(minutes=2))
        assert await attempt()
        assert "速算" not in organs.requests[-1].prompt
        with write_transaction(rig.path, operation="test.same_support") as conn:
            mark_profile_fact(conn, person.id, rig.clock.now())
        rig.clock.advance(timedelta(minutes=2))
        assert await attempt()
        assert not await attempt()
        assert len(organs.requests) == 3
        with closing(open_connection(rig.path, read_only=True)) as conn:
            assert (
                conn.execute("SELECT count(*) FROM people_profile_refresh_versions").fetchone()[0]
                == 3
            )
    finally:
        people.close()


@pytest.mark.parametrize("rig", [True], indirect=True)
def test_retention_once(rig: Rig) -> None:
    config = MemoryConfig()
    assert (config.consolidation_half_life_days, config.reinforcement_max_half_life_days) == (
        30,
        180,
    )
    rig.index.summary_scope_allowed = rig.source.allows_scope
    rig.index.summary_person_for_claim = lambda *_: 9
    assert _publish(rig, "one") == 1
    assert _publish(rig, "two") == 0
    rig.clock.advance(timedelta(days=45))
    key = _FACT.encode()

    def weight() -> float:
        [hit] = rig.index.search([_VALUE], (), 2, summary_scope=rig.scope, fact_only=True)
        assert hit.source == _FACT
        # The same source in three channels still has just one effective time weight.
        [fused] = rig.index.fuse_recall([hit], [hit], [hit], 1)
        return rig.index._recall_weights({key: fused})[key]

    assert weight() == weight() == 0.5
    rig.index.close()
    rig.index.open()
    assert weight() == 0.5
    rig.inbox.mark_recalled(rig.key, "two")
    assert weight() == pytest.approx(2**-1.5)
    with closing(open_connection(rig.path, read_only=True)) as conn:
        assert conn.execute("SELECT count(*) FROM memory_reinforcement").fetchone()[0] == 0
