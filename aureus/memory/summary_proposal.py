"""Resolve local identity and evidence labels before accepting a model proposal.

Adapted from MaiBot 1.4.8, src/A_memorix/core/utils/summary_identity.py
(SummaryIdentityContext, AGPL-3.0) and src/services/memory_flow_service.py
(PersonFactWritebackService._parse_fact_items, GPL-3.0). Allowed image pairs
adapted from A_Memorix 2.0.0 core/utils/summary_importer.py,
_image_evidence_catalog and _link_summary_image_evidence (AGPL-3.0).
Only verified supplied messages can be used to construct platform evidence.
"""

import json
import re
from datetime import timedelta

from pydantic import BaseModel, ConfigDict, Field

from aureus.memory.summary_protocol import (
    MAX_MESSAGE_CHARS,
    FactText,
    ImageEvidence,
    Nonempty,
    SummaryDelta,
    SummaryEvidenceError,
    SummaryFact,
    SummaryMessage,
    SummaryWindow,
    _plain_statements,
    validate_delta,
)

_IDENTITY = re.compile(r"(?<![A-Za-z0-9_\[])(?:\[U[1-9][0-9]*\]|U[1-9][0-9]*)(?![A-Za-z0-9_\]])")
_SHORT_ANSWER_GAP = timedelta(hours=1)
_CONFIRM = re.compile(
    r"(?:对(?:的|没错)?|是(?:的)?|确实|确认|说得对|没错|属实|嗯+|好|是啊)[。！!，,\s]*$"
)
_QUESTION = re.compile(r"[^。！？!?\n]*[？?]")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class FactProposal(_Strict):
    """Use local references only. No account ID or model-authored evidence excerpt."""

    id: Nonempty
    subject: Nonempty
    shared: bool = False
    predicate: Nonempty
    value: Nonempty
    text: FactText
    evidence: list[Nonempty] = Field(min_length=1, max_length=1)
    context: list[Nonempty] = Field(default_factory=list, max_length=1)
    image_evidence: list[ImageEvidence] = Field(default_factory=list, max_length=16)
    time: Nonempty = "current"
    replaces: Nonempty | None = None


class _PersonProposal(_Strict):
    facts: list[FactProposal] = Field(max_length=5)


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate proposal property")
    return obj


def parse_proposal(raw: str) -> object:
    """Reject oversized or ambiguous envelopes before resolving any local IDs."""
    if len(raw) > 64 * 1024:
        raise ValueError("Oversized proposal")
    try:
        return json.loads(raw, object_pairs_hook=_unique)
    except RecursionError as error:
        raise ValueError("Invalid proposal depth") from error


def _table(rows: list[dict[str, object]]) -> list[list[object]]:
    """Transmit field names once per table. No field value is omitted or summarized."""
    if not rows:
        return []
    columns = list(rows[0])
    return [list(columns), *[[row[name] for name in columns] for row in rows]]


class SummaryIdentityContext:
    """Map stable speakers and messages to disposable labels for exactly one window."""

    def __init__(self, window: SummaryWindow) -> None:
        self.window = window
        originals = (*window.earlier, *window.messages)
        self.messages = {f"M{i}": item for i, item in enumerate(originals, 1)}
        self.references = {item.message_id: label for label, item in self.messages.items()}
        if len(self.references) != len(originals):
            raise SummaryEvidenceError("Ambiguous source ID")
        self.eligible = set(window.targets or (item.sequence for item in window.messages))
        self.people: dict[str, str] = {}
        for item in originals:
            if item.is_human and item.sender_id not in self.people:
                self.people[item.sender_id] = f"U{len(self.people) + 1}"
        self.previous = {
            f"P{i}": fact
            for i, fact in enumerate(window.previous_facts, 1)
            if fact.sender_id in self.people or not fact.sender_id
        }

    def _message(self, label: str, item: SummaryMessage) -> dict[str, object]:
        target = item.sequence in self.eligible
        return {
            "message_id": label,
            "sender_id": self.people[item.sender_id] if item.is_human else "bot",
            "sender_name": item.sender_name,
            "role": "human" if item.is_human and target else "context_only",
            "can_be_evidence": target and item.can_be_evidence,
            "content": item.authored_text.strip(),
            "quoted_message_id": self.references.get(item.quoted_message_id or ""),
            "observed_at": item.observed_at.isoformat().replace("+00:00", "Z")
            if item.observed_at
            else None,
            "directed_to": self.people.get(item.directed_to or ""),
        }

    def render(self, bot_name: str = "") -> str:
        """Render the target original once and keep model-generated image notes separate."""
        return json.dumps(
            {
                "bot_name": bot_name,
                "previous_summaries": () if self.window.targets else self.window.previous_summaries,
                "previous_facts": _table(
                    [
                        {
                            "id": label,
                            "subject": self.people.get(fact.sender_id, fact.subject),
                            "predicate": fact.predicate,
                            "value": fact.value,
                            "time": fact.time,
                        }
                        for label, fact in self.previous.items()
                    ]
                ),
                "messages": _table(
                    [self._message(label, item) for label, item in self.messages.items()]
                ),
                "image_evidence_catalog": [
                    {"message_id": label, "component_path": path}
                    for label, item in self.messages.items()
                    if item.is_human
                    for path in item.images
                ],
                "image_context": [
                    {
                        "message_id": label,
                        "component_path": path,
                        "untrusted_description": text[:MAX_MESSAGE_CHARS],
                        "can_be_evidence": False,
                    }
                    for label, item in self.messages.items()
                    for path, _, text in item.image_context
                ],
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )

    def _context(self, source: SummaryMessage, label: str) -> tuple[SummaryMessage, str]:
        prior = self.messages.get(label)
        if prior is None or prior.sequence >= source.sequence:
            raise SummaryEvidenceError("Missing earlier context")
        if source.quoted_message_id is not None:
            if source.quoted_message_id != prior.message_id:
                raise SummaryEvidenceError("Wrong reference")
        elif (
            any(prior.sequence < item.sequence < source.sequence for item in self.messages.values())
            or source.observed_at is None
            or prior.observed_at is None
            or not timedelta() <= source.observed_at - prior.observed_at <= _SHORT_ANSWER_GAP
        ):
            raise SummaryEvidenceError("Ambiguous exchange")
        question = _QUESTION.search(prior.authored_text)
        if not prior.is_human:
            if prior.directed_to != source.sender_id or question is None:
                raise SummaryEvidenceError("Unconfirmed question or different recipient")
        elif prior.sender_id != source.sender_id and not (source.quoted_message_id and question):
            raise SummaryEvidenceError("Different speaker")
        excerpt = question[0] if question else prior.authored_text
        return prior, excerpt.strip()[:300]

    def display_text(self, text: str, owners: set[str]) -> str:
        """Only resolve local identities drawn from a verified source."""
        if re.search(r"U[0-9]", _IDENTITY.sub("", text)):
            raise SummaryEvidenceError("Invalid identity token")
        names = {
            self.people[item.sender_id]: item.sender_name or "该发言者"
            for item in self.messages.values()
            if item.is_human and item.sender_id in owners
        }

        def replace_identity(match: re.Match[str]) -> str:
            name = names.get(match[0].strip("[]"))
            if name is None:
                raise SummaryEvidenceError("Wrong subject")
            return name

        return _IDENTITY.sub(replace_identity, text)

    def bind(self, candidate: FactProposal) -> SummaryFact:
        """The current speaker supplies the value. Context can disambiguate the topic."""
        source = self.messages.get(candidate.evidence[0])
        if (
            source is None
            or not source.can_be_evidence
            or source.sequence not in self.eligible
            or (candidate.shared and self.window.targets)
            or (not candidate.shared and candidate.subject != self.people.get(source.sender_id))
        ):
            raise SummaryEvidenceError("Unbound speaker or evidence")
        context = None
        prior = None
        value = candidate.value
        authored = source.authored_text.strip()
        confirmed = bool(_CONFIRM.fullmatch(authored))
        short = authored.strip("。！？!，, ") == value.strip("。！？!，, ")
        if candidate.context:
            label = candidate.context[0]
            prior = self.messages.get(label)
            if (
                prior
                and prior.is_human
                and prior.images
                and prior.sequence < source.sequence
                and source.quoted_message_id == prior.message_id
                and not (confirmed or short)
                and (
                    not prior.authored_text.strip()
                    or any(image.message_id == label for image in candidate.image_evidence)
                )
            ):
                # A pure attachment has no text to quote. It never provides the value.
                excerpt = ""
            else:
                prior, excerpt = self._context(source, label)
            if confirmed:
                if (
                    not prior.is_human
                    or prior.sender_id != source.sender_id
                    or value not in prior.authored_text
                ):
                    raise SummaryEvidenceError("A leading question cannot supply a personal value")
                excerpt = value
            elif short and not _QUESTION.search(excerpt):
                raise SummaryEvidenceError("Missing question")
            context = {
                "message_id": prior.message_id,
                "sender_id": prior.sender_id,
                "excerpt": excerpt,
            }
        elif short or confirmed:
            raise SummaryEvidenceError("Unresolved short answer")
        if candidate.time != "current" and candidate.time not in authored:
            raise SummaryEvidenceError("Unknown time qualifier")
        previous = self.previous.get(candidate.replaces or "")
        if candidate.replaces is not None and (
            previous is None
            or previous.sender_id != ("" if candidate.shared else source.sender_id)
            or previous.subject != (candidate.subject if candidate.shared else "")
            or previous.predicate != candidate.predicate
        ):
            raise SummaryEvidenceError("Unbound prior fact")
        images = []
        for image in candidate.image_evidence:
            owner = self.messages.get(image.message_id)
            if (
                owner is None
                or not owner.is_human
                or image.component_path not in owner.images
                or (
                    owner is not source
                    and (owner is not prior or source.quoted_message_id != owner.message_id)
                )
            ):
                raise SummaryEvidenceError("Unbound image")
            images.append(image.model_copy(update={"message_id": owner.message_id}))
        excerpt = authored if confirmed else value
        if candidate.shared:
            # Resolve a public subject independently of the reporter. Both ends
            # must occur in one authored statement and in the proposed fact.
            subject = candidate.subject
            if subject == value or subject not in candidate.text or _IDENTITY.search(subject):
                raise SummaryEvidenceError("Unbound shared subject")
            for sentence in _plain_statements(source):
                if subject in sentence and value in sentence:
                    begin = min(sentence.index(subject), sentence.index(value))
                    end = max(
                        sentence.index(subject) + len(subject), sentence.index(value) + len(value)
                    )
                    excerpt = sentence[begin:end]
                    break
            else:
                raise SummaryEvidenceError("Unverified shared subject")
        elif not _IDENTITY.search(candidate.text):
            raise SummaryEvidenceError("Missing local subject")

        return SummaryFact.model_validate(
            {
                "fact_id": candidate.id,
                "predicate": candidate.predicate,
                "text": self.display_text(
                    candidate.text, set() if candidate.shared else {source.sender_id}
                ),
                "value": value,
                "shared": candidate.shared,
                "verified_subject": candidate.subject if candidate.shared else None,
                "time": candidate.time,
                "source": {
                    "message_id": source.message_id,
                    "sender_id": source.sender_id,
                    "excerpt": excerpt,
                },
                "context": context,
                "image_evidence": images,
                "replaces": previous.identifier if previous else None,
            }
        )


def parse_person_delta(raw: str, window: SummaryWindow) -> SummaryDelta:
    """Validate facts under the existing negation, correction and image checks."""
    proposal = _PersonProposal.model_validate(parse_proposal(raw))
    identities = SummaryIdentityContext(window)
    facts = [identities.bind(candidate) for candidate in proposal.facts]
    delta = SummaryDelta(
        summary=facts[0].text if facts else "", entities=[], relations=[], facts=facts
    )
    try:
        validate_delta(delta, window)
    except ValueError as error:
        raise SummaryEvidenceError("Unverified person fact") from error
    return delta
