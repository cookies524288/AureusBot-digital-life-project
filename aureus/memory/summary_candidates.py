"""Validate one proposal in independent dependency groups (D516).

Adapted from A_Memorix 2.0.0, core/utils/summary_importer.py (AGPL-3.0).
Bind identities before normalization. Only facts with verified evidence can
supply entities, paragraphs or relations.
"""

import re
from collections import Counter, defaultdict
from dataclasses import replace
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from aureus.memory.fact_dependencies import PendingFact, SummaryUnit
from aureus.memory.summary_proposal import FactProposal, SummaryIdentityContext, parse_proposal
from aureus.memory.summary_protocol import (
    _CORRECTION,
    _MAX_FACTS,
    _MAX_SUMMARY,
    Nonempty,
    SummaryDelta,
    SummaryEvidenceError,
    SummaryFact,
    SummaryRelation,
    SummaryWindow,
    _is_copy,
    _validate_fact,
    claim_subject,
    validate_delta,
)

PROTOCOL = 2
_FACT_ID = re.compile(r"F[1-9][0-9]{0,3}")
_SENTENCE_SEPARATOR = re.compile(r"[。；;！？!?\n]+|\.(?=\s|$)")
_FORMATTING = re.compile(r"[，、,\s\[\]]+")


class _Envelope(BaseModel):
    """Check the shape and lengths before any per-item normalization."""

    model_config = ConfigDict(extra="forbid", strict=True)
    facts: list[object] = Field(max_length=_MAX_FACTS)
    summary: list[object] = Field(max_length=_MAX_FACTS)
    entities: list[Nonempty] = Field(max_length=2 * _MAX_FACTS)
    relations: list[object] = Field(max_length=_MAX_FACTS)


class _Paragraph(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    supports: list[Nonempty] = Field(min_length=1, max_length=_MAX_FACTS)
    text: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=_MAX_SUMMARY)
    ]


def _envelope(text: str, person: bool) -> _Envelope:
    raw = parse_proposal(text)
    if person:
        if not isinstance(raw, dict) or set(raw) != {"facts"}:
            raise ValueError("Expected a person proposal")
        raw = dict(raw, summary=[], entities=[], relations=[])
    proposal = _Envelope.model_validate(raw)
    if person and len(proposal.facts) > 5:
        raise ValueError("Too many person claims")
    if len(set(proposal.entities)) != len(proposal.entities):
        raise ValueError("Duplicate entities")
    return proposal


def _candidate_id(raw: object) -> str:
    value = raw.get("id") if isinstance(raw, dict) else None
    return value if isinstance(value, str) and _FACT_ID.fullmatch(value) else ""


def _independent_facts(
    proposal: _Envelope,
    bindings: SummaryIdentityContext,
    pending: list[PendingFact],
    require_image: bool,
) -> tuple[list[SummaryFact], dict[str, set[str]]]:
    window = bindings.window
    originals = {item.message_id: item for item in bindings.messages.values()}
    identifiers = Counter(map(_candidate_id, proposal.facts))
    groups: dict[tuple[str, str, str], list[SummaryFact]] = defaultdict(list)
    anchors: dict[str, set[str]] = {}
    corrections: dict[str, int] = {}
    for position, raw in enumerate(proposal.facts, 1):
        key = _candidate_id(raw)
        try:
            if not key or identifiers[key] > 1:
                raise ValueError("Invalid or duplicate fact ID")
            candidate = FactProposal.model_validate(raw)
        except ValueError:
            pending.append(PendingFact(key or f"item{position}", "format", "facts", True))
            continue
        try:
            fact = bindings.bind(candidate)
            if require_image:
                current = {
                    (item.message_id, path)
                    for item in window.messages
                    for path, _, _ in item.image_context
                }
                if not fact.image_evidence or any(
                    (image.message_id, image.component_path) not in current
                    for image in fact.image_evidence
                ):
                    raise SummaryEvidenceError("Missing current image evidence")
            source, names, parts = _validate_fact(
                fact, window, originals, require_image=require_image
            )
            subject = candidate.subject if fact.shared else ""
            if subject and subject not in proposal.entities:
                raise SummaryEvidenceError("Missing shared subject")
        except ValueError:
            pending.append(PendingFact(key, "evidence", "facts", False))
            continue
        if any(_CORRECTION.search(part) for part in parts):
            corrections[key] = source.sequence
        anchors[key] = names
        groups[fact.claim_owner, subject, fact.predicate].append(fact)

    accepted = []
    for (owner, subject, predicate), facts in groups.items():
        # Keep competing revisions together. Failure of one property cannot
        # suppress an unrelated observation by the same speaker.
        sample = SummaryDelta(
            summary=facts[0].text, facts=facts, entities=[subject] if subject else [], relations=[]
        )
        try:
            validate_delta(sample, window)
        except ValueError:
            disputed = tuple(
                old.identifier
                for old in window.previous_facts
                if (old.sender_id, old.subject, old.predicate) == (owner, subject, predicate)
            )
            for fact in facts:
                sequence = corrections.get(fact.fact_id)
                conflict = sequence is not None and bool(disputed)
                pending.append(
                    PendingFact(
                        fact.fact_id,
                        "conflict" if conflict else "evidence",
                        "facts",
                        False,
                        disputed if conflict else (),
                        sequence if conflict else None,
                    )
                )
            continue
        accepted.extend(facts)
    return accepted, anchors


def _supports(
    labels: list[str], facts: dict[str, SummaryFact], rejected: set[str]
) -> list[SummaryFact]:
    if not labels or len(set(labels)) != len(labels) or not set(labels) <= facts.keys() | rejected:
        raise ValueError("Missing or duplicate support")
    # An invalid fact and its derivatives count as a single unresolved group.
    return [] if rejected.intersection(labels) else [facts[label] for label in labels]


def _units(
    proposal: _Envelope,
    facts: dict[str, SummaryFact],
    bindings: SummaryIdentityContext,
    pending: list[PendingFact],
) -> tuple[SummaryUnit, ...]:
    statements = {
        _candidate_id(item): _FORMATTING.sub("", item["text"])
        for item in proposal.facts
        if isinstance(item, dict) and _candidate_id(item) in facts
    }
    units: dict[str, SummaryUnit] = {}
    rejected = {item.local_id for item in pending}
    for index, raw in enumerate(proposal.summary, 1):
        try:
            part = _Paragraph.model_validate(raw)
            supports = _supports(part.supports, facts, rejected)
            if not supports:
                continue
            text = bindings.display_text(part.text, {fact.claim_owner for fact in supports})
            # Match a whole clause against one named fact *before* replacing
            # identities. Equal display names cannot then exchange values.
            seen: set[str] = set()
            for clause in _SENTENCE_SEPARATOR.split(part.text):
                if not (phrase := _FORMATTING.sub("", clause)):
                    continue
                matched = {
                    fact.fact_id
                    for fact in supports
                    if phrase in statements[fact.fact_id]
                    and _FORMATTING.sub("", fact.value) in phrase
                }
                if not matched:
                    raise SummaryEvidenceError("Unbound paragraph")
                seen.update(matched)
            if seen != set(part.supports):
                raise SummaryEvidenceError("Missing supporting statement")
            if text not in units and len(" ".join((*units, text))) > _MAX_SUMMARY:
                raise ValueError("Summary too long")
            units.setdefault(text, SummaryUnit(text, tuple(part.supports)))
        except ValueError as error:
            repair = not isinstance(error, SummaryEvidenceError)
            pending.append(
                PendingFact(f"S{index}", "format" if repair else "evidence", "summary", repair)
            )
    return tuple(units.values())


def _relations(
    proposal: _Envelope,
    facts: dict[str, SummaryFact],
    bindings: SummaryIdentityContext,
    entities: dict[str, set[str]],
    pending: list[PendingFact],
) -> list[SummaryRelation]:
    relations = []
    rejected = {item.local_id for item in pending if item.field == "facts"}
    triples: set[tuple[str, str, str]] = set()
    for index, raw in enumerate(proposal.relations, 1):
        try:
            relation = SummaryRelation.model_validate(raw)
            supports = _supports(relation.supports, facts, rejected)
            if not supports:
                continue
            owners = {fact.claim_owner for fact in supports}
            left = bindings.display_text(relation.subject, owners)
            right = bindings.display_text(relation.object, owners)
            triple = left, relation.predicate, right
            if triple in triples or not any(
                {left, right} <= entities[fact.fact_id]
                and right == fact.value
                and relation.predicate == fact.predicate
                and (
                    (fact.shared and left == fact.verified_subject)
                    or relation.subject == bindings.people.get(fact.claim_owner)
                )
                for fact in supports
            ):
                raise SummaryEvidenceError("Unsupported relation")
            triples.add(triple)
            relations.append(relation.model_copy(update={"subject": left, "object": right}))
        except ValueError as error:
            repair = not isinstance(error, SummaryEvidenceError)
            pending.append(
                PendingFact(f"R{index}", "format" if repair else "evidence", "relations", repair)
            )
    return relations


def validate_candidates(
    text: str, window: SummaryWindow, *, require_image: bool = False
) -> tuple[SummaryWindow, SummaryDelta]:
    """Return separately verified claims and unresolved groups, without writing state."""
    proposal = _envelope(text, bool(window.targets))
    window = replace(window, protocol=PROTOCOL)
    bindings = SummaryIdentityContext(window)
    pending: list[PendingFact] = []
    verified, anchors = _independent_facts(proposal, bindings, pending, require_image)
    facts = {fact.fact_id: fact for fact in verified}
    entities: dict[str, set[str]] = {key: set() for key in facts}
    names = []
    for index, label in enumerate(proposal.entities, 1):
        try:
            name = bindings.display_text(label, set(bindings.people))
        except SummaryEvidenceError:
            pending.append(PendingFact(f"E{index}", "evidence", "entities", False))
            continue
        grounded = [
            key
            for key, fact in facts.items()
            if name in fact.text and any(name in part for part in anchors[key])
        ]
        if grounded and name not in names:
            names.append(name)
            for key in grounded:
                entities[key].add(name)
        elif not grounded and not pending:
            pending.append(PendingFact(f"E{index}", "evidence", "entities", False))
    units = _units(proposal, facts, bindings, pending)
    relations = _relations(proposal, facts, bindings, entities, pending)
    summary = " ".join(unit.text for unit in units)
    if summary and any(_is_copy(summary, item) for item in bindings.messages.values()):
        units = ()
        summary = ""
        pending.append(PendingFact("S0", "evidence", "summary", False))
    delta = SummaryDelta(
        summary=summary or (verified[0].text if verified else ""),
        facts=verified,
        entities=names,
        relations=relations,
    )
    try:
        validate_delta(delta, window)
        if any(fact.shared and not claim_subject(fact, delta) for fact in verified):
            raise SummaryEvidenceError("Ambiguous shared subject")
    except ValueError as error:
        raise SummaryEvidenceError("Unresolved dependencies") from error
    return replace(window, pending=tuple(pending), units=units), delta
