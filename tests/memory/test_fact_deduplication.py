"""Adapt A_Memorix 2.0.0 pytests/A_memorix_test/test_fact_deduplication.py
(AGPL-3.0) for the revision-bound planner, without upstream host or network.
"""

import json
from dataclasses import replace

import pytest

from aureus.memory.fact_decision import FactDecision
from aureus.memory.fact_deduplication import (
    Claim,
    can_reuse,
    compare,
    comparison_payload,
    plan_facts,
)

NEW = Claim("f1", "private-owner", "", "饮品偏好", "绿茶", "甲偏爱喝绿茶。", "current")
OLD = replace(NEW, identifier=9013, text="甲喜欢绿茶。", revision="private-revision", time="")


def _answer(**decision: object) -> str:
    return json.dumps({"decisions": [{"fact_id": "f1", **decision}]})


def test_semantic_reuse_guards() -> None:
    batch = [compare(NEW, [OLD], [], [])]
    payload = json.dumps(comparison_payload(batch))
    assert "private-" not in payload and "9013" not in payload and "c1" in payload
    reuse = _answer(action="reuse", target_id="c1")
    assert plan_facts(batch, reuse) == (FactDecision("f1", "reuse", 9013, OLD.revision),)
    uncertain = _answer(action="possible_duplicate", candidate_ids=["c1"])
    assert plan_facts(batch, uncertain) == (
        FactDecision("f1", "possible_duplicate", possible=(9013,)),
    )
    for other in (
        replace(OLD, owner="same-name-other-sender"),
        replace(OLD, subject="other"),
        replace(OLD, value="红茶"),
        replace(OLD, time="2026-06-05"),
        replace(OLD, predicate="临时选择"),
        replace(OLD, correction=True),
    ):
        assert not can_reuse(NEW, other)
        entry = compare(NEW, [other], [other], [])
        assert not entry.options and plan_facts([entry], None) == (FactDecision("f1", "keep"),)
        with pytest.raises(ValueError):
            plan_facts([entry], reuse)


def test_unresolved_source_time_keeps_its_revision_private() -> None:
    qualifier = "昨天@" + "a" * 64
    batch = [compare(replace(NEW, time=qualifier), [replace(OLD, time=qualifier)], [], [])]
    payload = json.dumps(comparison_payload(batch), ensure_ascii=False)
    assert payload.count("昨天") == 2 and "@" not in payload


@pytest.mark.parametrize(
    "text",
    [
        "甲不喜欢绿茶。",
        "甲每天喝两杯绿茶。",
        "甲昨天喝了绿茶。",
        "甲喜欢绿茶，尤其喜欢龙井。",
        "甲喜欢周末喝绿茶。",
        "甲通常喝绿茶。",
        "甲只喜欢绿茶。",
        "甲喜欢绿茶，每次 200ml。",
    ],
)
def test_non_equivalent_facts_remain_independent(text: str) -> None:
    incoming = replace(NEW, text=text)
    assert not can_reuse(incoming, OLD)
    assert compare(incoming, [OLD], [OLD], []).fixed == FactDecision("f1", "keep")


@pytest.mark.parametrize(
    "first,second",
    [
        ("甲白天在北京骑公路车", "甲夜间在上海骑公路车"),
        ("甲在北京骑公路车", "甲在上海骑公路车"),
        ("甲骑公路车", "甲在北京骑公路车"),
        ("甲骑公路车", "甲骑公路车去上班"),
        ("甲喜欢绿茶", "甲讨厌绿茶"),
    ],
)
def test_more_specific_observation_cannot_be_merged_in_either_direction(
    first: str, second: str
) -> None:
    for old, new in ((first, second), (second, first)):
        value = "绿茶" if "绿茶" in new else "公路车"
        incoming = replace(NEW, text=new, value=value)
        saved = replace(OLD, text=old, value=value)
        assert not can_reuse(incoming, saved)
        entry = compare(incoming, [saved], [saved], [])
        assert entry.fixed == FactDecision("f1", "keep")
        with pytest.raises(ValueError):
            plan_facts([entry], _answer(action="reuse", target_id="c1"))


def test_historical_candidates_do_not_crowd_out_same_batch_duplicate() -> None:
    lexical = [replace(OLD, identifier=i) for i in range(1, 9)]
    vectors = [replace(OLD, identifier=i) for i in range(9, 17)]
    earlier = [replace(OLD, identifier="first", revision="")]
    comparison = compare(NEW, lexical, vectors, earlier)
    assert [row.identifier for row in comparison.options] == [9, 1, "first", 10, 2, 11, 3, 12]
    vote = _answer(action="reuse", target_id="input:first")
    assert plan_facts([comparison], vote) == (FactDecision("f1", "reuse", "first"),)
    exact = compare(NEW, lexical, vectors, [replace(NEW, identifier="original")])
    assert plan_facts([exact], None) == (FactDecision("f1", "reuse", "original"),)


@pytest.mark.parametrize(
    "invalid",
    [
        _answer(action="reuse", target_id="invented"),
        _answer(action="reuse", target_id="9013"),
        _answer(action="keep", target_id="c1"),
        _answer(action="possible_duplicate", candidate_ids=["c1", "c1"]),
        _answer(action="possible_duplicate", candidate_ids=[]),
        _answer(action="possible_duplicate", candidate_ids=["c2"]),
        _answer(action="replace", target_id="c1"),
        '{"decisions":[{"fact_id":"f1","action":"keep","action":"reuse","target_id":"c1"}]}',
        '{"decisions":[{"fact_id":"f1","action":"keep"},{"fact_id":"f1","action":"keep"}]}',
        '{"decisions":[]}',
    ],
)
def test_invalid_model_target_does_not_write(invalid: str) -> None:
    with pytest.raises(ValueError):
        plan_facts([compare(NEW, [OLD], [], [])], invalid)
