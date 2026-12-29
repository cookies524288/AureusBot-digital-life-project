"""Bounded comparison plans for grounded claims. No model writes to the store.

Adapted from A_Memorix 2.0.0, src/A_memorix/core/utils/fact_deduplication.py
FactDeduplicator._candidates, _compatible_candidates and plan (AGPL-3.0).
The existing evidence reader requires the literal value to remain verifiable.
Only the writer can decide a correction or attach an independent observation.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from itertools import zip_longest
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from aureus.memory.fact_decision import FactDecision
from aureus.memory.fact_supports import normalized_fact, time_qualifier
from aureus.memory.summary_proposal import parse_proposal
from aureus.memory.summary_protocol import (
    PreviousFact,
    SummaryDelta,
    SummaryFact,
    SummaryWindow,
    claim_subject,
)

BATCH = 8
_TERMS = re.compile(r"[a-zA-Z0-9_]+|[\u3400-\u9fff]{2}")
_QUALIFIERS = re.compile(
    r"\d+|不|没|从未|仅|只|每|经常|偶尔|通常|计划|考虑|如果|除非|周[末一二三四五六日]|"
    r"目前|最近|过去|以前|今年|去年|本月|今天|昨天|明天|刚刚|再次|至少|最多|更正|改为|"
    r"讨厌|厌恶|拒绝|反对|害怕|打算|准备|停止|放弃|取消|禁止|避免|"
    r"\b(?:not|never|only|every|often|sometimes|if|unless|before|now|today|yesterday|again)\b"
)


@dataclass(frozen=True)
class Claim:
    """A verified owner and subject are internal. Only text and time go to the organ."""

    identifier: int | str
    owner: str
    subject: str
    predicate: str
    value: str
    text: str
    time: str
    revision: str = ""
    correction: bool = False

    @classmethod
    def proposed(cls, fact: SummaryFact, delta: SummaryDelta, window: SummaryWindow) -> "Claim":
        """Project a validated fact before comparing it with earlier proposals."""
        return cls(
            fact.fact_id,
            fact.claim_owner,
            claim_subject(fact, delta),
            fact.predicate,
            fact.value,
            fact.text,
            time_qualifier(fact, window),
            correction=fact.replaces is not None,
        )

    @classmethod
    def verified(cls, fact: PreviousFact, owner: str) -> "Claim":
        """The evidence reader has already resolved cross-account ownership."""
        return cls(
            fact.identifier,
            owner,
            fact.subject,
            fact.predicate,
            fact.value,
            fact.text,
            fact.time,
            fact.revision,
        )

    def identity(self) -> tuple[str, ...]:
        """Keep evidence-bound literals and time qualifiers intact."""
        qualifier = "" if self.time == "current" else self.time
        return self.owner, self.subject, normalized_fact(self.predicate), self.value, qualifier


def verb_tags() -> dict[str, str]:
    """Read the existing Jieba POS map off-loop, without initializing a tokenizer cache."""
    from jieba.posseg import dt

    return dt.word_tag_tab


def _verb_phrase(phrase: str) -> bool:
    tags = verb_tags()
    return tags.get(phrase) in ("v", "vg") or (
        tags.get(phrase[:-1]) == "v" and tags.get(phrase[-1:]) in ("v", "vg")
    )


def can_reuse(fact: Claim, target: Claim) -> bool:
    """A vote cannot discard a new clause, condition, number or temporal qualifier."""
    if fact.correction or target.correction or fact.identity() != target.identity():
        return False
    old, new = normalized_fact(target.text), normalized_fact(fact.text)
    if old == new:
        return True
    if _QUALIFIERS.findall(old) != _QUALIFIERS.findall(new):
        return False
    # Only allow paraphrased verbs. Dropping a place or time on either side would
    # let one observation count as support for a different, more specific assertion.
    for action, i, j, a, b in SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if action == "equal" or not any(char.isalnum() for char in old[i:j] + new[a:b]):
            continue
        if action != "replace" or not (_verb_phrase(old[i:j]) and _verb_phrase(new[a:b])):
            return False
    return True


@dataclass(frozen=True)
class Comparison:
    """Candidates are ordered, local to one fact and rechecked before publication."""

    fact: Claim
    options: tuple[Claim, ...]
    fixed: FactDecision | None


def compare(
    fact: Claim,
    lexical: Sequence[Claim],
    vectors: Sequence[Claim],
    earlier: Sequence[Claim],
) -> Comparison:
    """Prefer exact matches, then interleave all three bounded candidate streams."""
    if not isinstance(fact.identifier, str):
        raise ValueError("Expected a local fact identifier")
    local = fact.identifier
    identity = fact.identity()

    def eligible(candidates: Iterable[Claim]) -> list[Claim]:
        return [c for c in candidates if not c.correction and c.identity() == identity]

    if fact.correction or not (fact.owner or fact.subject):
        return Comparison(fact, (), FactDecision(local, "keep"))
    text = normalized_fact(fact.text)
    terms = list(dict.fromkeys([normalized_fact(fact.value), *_TERMS.findall(text)]))[:BATCH]
    found = [
        row
        for row in eligible(lexical)
        if normalized_fact(row.text) == text
        or any(term in normalized_fact(row.text) for term in terms)
    ]
    inputs = eligible(earlier)[-BATCH:]
    inputs.sort(
        key=lambda row: SequenceMatcher(None, text, normalized_fact(row.text)).ratio(), reverse=True
    )
    options: dict[int | str, Claim] = {}
    for group in zip_longest(eligible(vectors), found, inputs):
        for row in group:
            if row is None:
                continue
            if normalized_fact(row.text) == text:
                return Comparison(
                    fact, (), FactDecision(local, "reuse", row.identifier, row.revision)
                )
            if len(options) < BATCH and can_reuse(fact, row):
                options.setdefault(row.identifier, row)
    return Comparison(
        fact, tuple(options.values()), None if options else FactDecision(local, "keep")
    )


class _Decision(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    fact_id: str
    action: Literal["keep", "reuse", "possible_duplicate"]
    target_id: str | None = None
    candidate_ids: list[str] = Field(default_factory=list, max_length=BATCH)


class _Answer(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    decisions: list[_Decision] = Field(max_length=BATCH)


def _aliases(batch: Sequence[Comparison]) -> dict[int | str, str]:
    aliases: dict[int | str, str] = {}
    for comparison in batch:
        for option in comparison.options:
            key = option.identifier
            aliases.setdefault(
                key, f"input:{key}" if isinstance(key, str) else f"c{len(aliases) + 1}"
            )
    return aliases


def comparison_payload(batch: Sequence[Comparison]) -> dict[str, object]:
    """Send only unresolved claims and short references. No account, evidence or revision."""
    aliases = _aliases(batch)

    def projection(row: Claim) -> dict[str, str]:
        # A relative date without a source clock has an internal revision suffix.
        return {"text": row.text, "time": re.sub(r"@[0-9a-f]{64}$", "", row.time)}

    return {
        "facts": [
            {"fact_id": entry.fact.identifier, **projection(entry.fact)}
            for entry in batch
            if entry.fixed is None
        ],
        "candidates": {
            entry.fact.identifier: [
                {"id": aliases[row.identifier], **projection(row)} for row in entry.options
            ]
            for entry in batch
            if entry.fixed is None
        },
    }


def plan_facts(batch: Sequence[Comparison], response: str | None) -> tuple[FactDecision, ...]:
    """Validate complete coverage and bind every reusable target to its exact revision."""
    pending = {entry.fact.identifier for entry in batch if entry.fixed is None}
    if len(batch) > BATCH or len({entry.fact.identifier for entry in batch}) != len(batch):
        raise ValueError("Invalid comparison batch")
    rows = (
        _Answer.model_validate(parse_proposal(response)).decisions if response is not None else []
    )
    by_id = {row.fact_id: row for row in rows}
    if len(rows) != len(pending) or set(by_id) != pending:
        raise ValueError("Expected one decision per requested fact")
    aliases = _aliases(batch)
    decisions: list[FactDecision] = []
    for entry in batch:
        if entry.fixed is not None:
            decisions.append(entry.fixed)
            continue
        row = by_id[str(entry.fact.identifier)]
        allowed = {aliases[c.identifier]: c for c in entry.options}
        possible = row.candidate_ids
        if (
            bool(possible) != (row.action == "possible_duplicate")
            or len(set(possible)) != len(possible)
            or not set(possible) <= allowed.keys()
            or (row.target_id is not None) != (row.action == "reuse")
        ):
            raise ValueError("Invalid comparison references")
        if row.target_id is not None:
            target = allowed.get(row.target_id)
            if target is None or not can_reuse(entry.fact, target):
                raise ValueError("Unverified reuse target")
            decisions.append(FactDecision(row.fact_id, "reuse", target.identifier, target.revision))
        else:
            refs = tuple(allowed[token].identifier for token in possible)
            decisions.append(FactDecision(row.fact_id, row.action, possible=refs))
    return tuple(decisions)
