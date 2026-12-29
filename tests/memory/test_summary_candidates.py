"""T4. Bound local identities and independent evidence, without the model or database."""

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from aureus.memory.summary_candidates import validate_candidates
from aureus.memory.summary_proposal import SummaryIdentityContext
from aureus.memory.summary_protocol import PreviousFact, SummaryMessage, SummaryWindow
from tests.memory.summary_inputs import summary_inputs

_NOW = datetime(2026, 5, 1, tzinfo=UTC)


def _source(number: int, text: str, *, sender: str = "acct-009") -> SummaryMessage:
    return SummaryMessage(
        number, f"platform-{number}", sender, "小林", text, True, observed_at=_NOW
    )


def _window(*messages: SummaryMessage) -> SummaryWindow:
    return SummaryWindow(("scope", "private"), 0, tuple(messages))


def _fact(number: int, **fields: object) -> dict[str, object]:
    return {
        "id": f"F{number}",
        "subject": "U1",
        "predicate": "自行车类型",
        "value": "公路车",
        "text": "U1 目前骑公路车",
        "evidence": [f"M{number}"],
        "time": "current",
        **fields,
    }


def _envelope(*facts: object, **fields: object) -> str:
    return json.dumps(
        {"facts": list(facts), "summary": [], "relations": [], "entities": [], **fields}
    )


def test_partial_delta_dependencies() -> None:
    sources = [_source(i, f"我的项目代号为松树{i}号。") for i in range(1, 11)]
    facts = [
        _fact(i, predicate="项目代号", text=f"U1 参与松树{i}号", value=f"松树{i}号")
        for i in range(1, 11)
    ]
    facts[8]["evidence"] = ["M1"]
    facts[9]["subject"] = "U2"
    units = [{"text": x["text"], "supports": [x["id"]]} for x in facts]
    relations = [
        {"subject": "U1", "predicate": "项目代号", "object": x["value"], "supports": [x["id"]]}
        for x in facts
    ]
    window, result = validate_candidates(
        _envelope(
            *facts,
            entities=["U1", *(x["value"] for x in facts)],
            relations=relations,
            summary=units,
        ),
        _window(*sources),
    )
    assert window.protocol == 2
    assert {issue.local_id for issue in window.pending} == {"F9", "F10"}
    assert len(result.facts) == len(window.units) == len(result.relations) == 8
    assert not any(bad in result.model_dump_json() for bad in ["松树9号", "松树10号", "U1"])
    assert result.relations[0].supports == ["F1"]


@pytest.mark.parametrize(
    "raw",
    [
        "{}",
        '{"summary":"","facts":[],"relations":[],"entities":[]}',
        '{"summary":[],"facts":[],"facts":[],"relations":[],"entities":[]}',
        _envelope(*[_fact(1)] * 17),
        _envelope(_fact(1), message_id="outside"),
        _envelope() + " " * (64 * 1024),
    ],
)
def test_bad_envelope_is_not_an_empty_proposal(raw: str) -> None:
    with pytest.raises(ValueError):
        validate_candidates(raw, _window())


def test_invalid_group_does_not_cancel_other_facts() -> None:
    window = _window(_source(1, "最近我开始骑公路车。"))
    proposal = _envelope(
        _fact(1),
        _fact(2, evidence=["M1"]),
        _fact(2, subject="U9", evidence=["M1"]),
        _fact(3, id="a secret", evidence=["M1"]),
        _fact(4, evidence=["M1"], image_evidence=[{"message_id": "M1", "component_path": "0"}]),
        summary=[
            {"text": "U1 目前骑公路车，已经获得全国冠军", "supports": ["F1"]},
            {"text": "U1 目前骑公路车", "supports": ["F1", "F1"]},
        ],
        relations=[
            {"subject": "U1", "object": "公路车", "predicate": "自行车类型", "supports": ["F99"]},
        ],
    )
    bound, result = validate_candidates(proposal, window)
    assert [fact.fact_id for fact in result.facts] == ["F1"]
    assert not result.relations and not bound.units and len(bound.pending) == 7
    assert "冠军" not in result.summary and "secret" not in str(bound.pending)


def test_previous_question_is_context_only() -> None:
    question = replace(
        _source(8, "请问你骑什么车？", sender="bot"),
        is_human=False,
        directed_to="acct-009",
        observed_at=_NOW - timedelta(minutes=1),
    )
    window = replace(_window(_source(9, "公路车")), earlier=(question,), start=8)
    materials = SummaryIdentityContext(window).render("名字")
    assert "platform-" not in materials and "acct-" not in materials
    inputs = summary_inputs(materials)["messages"]
    assert [item["can_be_evidence"] for item in inputs] == [False, True]
    bound, result = validate_candidates(_envelope(_fact(2, context=["M1"])), window)
    assert not bound.pending
    [fact] = result.facts
    assert fact.source.message_id == "platform-9" and fact.source.sender_id == "acct-009"
    assert fact.context and fact.context.message_id == "platform-8"
    assert fact.text == "小林 目前骑公路车"
    missing, rejected = validate_candidates(
        _envelope(_fact(2, context=["M1"])),
        replace(
            window,
            earlier=(replace(question, directed_to="wrong"),),
        ),
    )
    assert missing.pending and not rejected.facts


def test_shared_claim_keeps_reporter_distinct() -> None:
    window = _window(_source(1, "今天确定星舟项目活动场地是海桐馆。"))
    fact = _fact(
        1,
        subject="星舟项目",
        shared=True,
        value="海桐馆",
        predicate="场地",
        text="星舟项目将在海桐馆举行",
    )
    proposal = _envelope(
        fact,
        entities=["星舟项目", "海桐馆"],
        relations=[
            {"subject": "星舟项目", "predicate": "场地", "object": "海桐馆", "supports": ["F1"]}
        ],
    )
    bound, delta = validate_candidates(proposal, window)
    assert not bound.pending and delta.relations
    [verified] = delta.facts
    assert not verified.claim_owner and verified.source.sender_id == "acct-009"
    fake = json.dumps(json.loads(proposal), ensure_ascii=False).replace("星舟", "晨风")
    problem, empty = validate_candidates(fake, window)
    assert problem.pending and not empty.facts


@pytest.mark.parametrize("same_name", [False, True])
def test_cannot_swap_answers_or_reverse_relations(same_name: bool) -> None:
    window = _window(
        _source(1, "最近骑公路车上班。"),
        replace(
            _source(2, "我骑山地车上学。", sender="acct-012"),
            sender_name="小林" if same_name else "小何",
        ),
    )
    proposal = _envelope(
        _fact(1),
        _fact(2, subject="U2", value="山地车", text="U2 目前骑山地车"),
        entities=["U1", "U2", "公路车", "山地车"],
        summary=[
            {"text": "U1 目前骑 山地车。U2 目前骑 公路车", "supports": ["F1", "F2"]},
            {"text": "U1 目前骑 公路车。U2 目前骑 山地车", "supports": ["F1", "F2"]},
        ],
        relations=[
            {"subject": "公路车", "predicate": "自行车类型", "object": "U1", "supports": ["F1"]},
            {
                "subject": "U2",
                "predicate": "自行车类型",
                "object": "公路车",
                "supports": ["F1", "F2"],
            },
        ],
    )
    bound, delta = validate_candidates(proposal, window)
    assert {item.local_id for item in bound.pending} == {"S1", "R1", "R2"}
    assert len(delta.facts) == 2 and len(bound.units) == 1 and not delta.relations


@pytest.mark.parametrize("reason", ["unbound", "disputed", "valid"])
def test_correction_bound_to_verified_old_subject(reason: str) -> None:
    prior = PreviousFact(100, "小林 骑山地车", "acct-009", "自行车类型", "山地车", revision="rev")
    window = replace(_window(_source(1, "我改为骑公路车了。")), previous_facts=(prior,))
    proposal = _fact(1)
    if reason != "disputed":
        proposal["replaces"] = "P1" if reason == "valid" else "100"
    bound, delta = validate_candidates(_envelope(proposal), window)
    if reason == "valid":
        assert delta.facts[0].replaces == 100 and not bound.pending
    else:
        [failure] = bound.pending
        assert not delta.facts
        if reason == "disputed":
            assert failure.disputed == (100,) and failure.sequence == 1
        else:
            assert not failure.disputed


def test_person_proposal_cannot_supply_chat_units_or_shared_fact() -> None:
    window = replace(_window(_source(1, "我开始骑公路车了。")), targets=(1,))
    with pytest.raises(ValueError):
        validate_candidates(_envelope(_fact(1)), window)
    bound, result = validate_candidates(
        json.dumps({"facts": [_fact(1), _fact(2, shared=True, evidence=["M1"])]}), window
    )
    assert len(result.facts) == 1 and len(bound.pending) == 1
    assert not bound.units and not result.entities and not result.relations


def test_correction_does_not_reject_another_persons_value() -> None:
    window = replace(
        _window(_source(1, "我改为骑公路车了。"), _source(2, "每天都骑山地车。", sender="other")),
        previous_facts=(
            PreviousFact(100, "小林 骑山地车", "acct-009", "自行车类型", "山地车", revision="old"),
        ),
    )
    bound, delta = validate_candidates(
        _envelope(
            _fact(1, replaces="P1"), _fact(2, subject="U2", value="山地车", text="U2 骑山地车")
        ),
        window,
    )
    assert not bound.pending and len(delta.facts) == 2


def test_copied_unit_does_not_discard_other_claims() -> None:
    window = _window(_source(1, "我骑公路车上班。"), _source(2, "公路车。", sender="other"))
    bound, delta = validate_candidates(
        _envelope(_fact(1), summary=[{"text": "公路车。", "supports": ["F1"]}]), window
    )
    assert not bound.units and len(delta.facts) == 1 and bound.pending[0].field == "summary"
