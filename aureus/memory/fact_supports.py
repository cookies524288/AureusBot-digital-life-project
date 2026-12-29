"""Bind independent evidence groups to current facts (D516).

Adapted from A_Memorix 2.0.0 (AGPL-3.0), src/A_memorix/core/utils/
fact_deduplication.py, normalized_fact, observation_id and FactDeduplicator.commit.
Use verified account bindings and the original human assertion, independent
of producer, extraction time, display name and optional surrounding context.
"""

import json
import re
import unicodedata
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from hashlib import sha256
from sqlite3 import Connection, Row

from aureus.memory.history import (
    FactOrigin,
    FactSupport,
    MemoryEvidence,
    MemorySource,
    MemoryStatus,
)
from aureus.memory.summary_protocol import (
    PreviousFact,
    SummaryDelta,
    SummaryEvidence,
    SummaryFact,
    SummaryScope,
    SummaryWindow,
    claim_subject,
    shared_subject,
    source_revision,
)

type EvidenceCheck = Callable[[Connection, SummaryScope, SummaryEvidence], bool]
type ScopeCheck = Callable[[SummaryScope], bool]
type PersonForClaim = Callable[[Connection, SummaryScope, str], int | None]

RESOURCE_ROWS = """SELECT fact.*, delta.route, delta.visibility, delta.recorded_at,
    delta.relations, delta.entities, delta.summary,
    version.subject AS verified_subject, version.valid_from, version.valid_to,
    edit.edited_content, coalesce(edit.is_enabled, 1) AS is_enabled,
    coalesce(edit.is_removed, 0) AS is_removed,
    coalesce(edit.is_bundle_removed, 0) AS is_bundle_removed,
    edit.revision AS edit_revision,
    delta_edit.edited_content AS summary_edited_content,
    coalesce(delta_edit.is_enabled, 1) AS summary_is_enabled,
    coalesce(delta_edit.is_removed, 0) AS summary_is_removed,
    coalesce(delta_edit.is_bundle_removed, 0) AS summary_is_bundle_removed
    FROM memory_summary_facts fact JOIN memory_summary_deltas delta ON delta.id=fact.delta_id
    LEFT JOIN memory_fact_versions version ON version.fact_id=fact.id
    LEFT JOIN memory_edits edit ON edit.kind='summary' AND edit.entry_id=fact.id
    LEFT JOIN memory_edits delta_edit
      ON delta_edit.kind='summary_delta' AND delta_edit.entry_id=delta.id"""


def _digest(value: object) -> str:
    return sha256(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def normalized_fact(text: str) -> str:
    """Ignore presentation differences while retaining literals and qualifiers."""
    return " ".join(unicodedata.normalize("NFKC", text).split()).casefold()


def scope_of(row: Row) -> SummaryScope:
    """Use the route and visibility belonging to this original."""
    return row["route"], row["visibility"]


def subject_of(row: Row) -> str:
    """Identify a shared subject independently from its reporter."""
    if row["sender_id"]:
        return ""
    if row["verified_subject"] is not None:
        return row["verified_subject"]
    return shared_subject(
        row["text"],
        row["value"],
        json.loads(row["entities"]),
        ((edge["subject"], edge["object"]) for edge in json.loads(row["relations"])),
    )


@dataclass(frozen=True)
class Observation:
    """Private source pointers. Do not project these keys or versions into model inputs."""

    key: str
    meaning: str
    family: str
    scope: SummaryScope
    assertion: SummaryEvidence
    origin: FactOrigin
    observed_at: datetime | None
    recorded_at: datetime
    time: str

    def attach(self, conn: Connection, identifier: int) -> None:
        """A duplicate key is a stale write unless already filtered during planning."""
        conn.execute(
            """INSERT INTO memory_fact_supports
               (observation,fact_id,meaning,family,route,visibility,sender_id,person_id,
                locations,revisions,origin,time_qualifier,observed_at,recorded_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                self.key,
                identifier,
                self.meaning,
                self.family,
                *self.scope,
                self.assertion.sender_id,
                self.assertion.person_id,
                json.dumps(self.assertion.locations, ensure_ascii=False),
                json.dumps(self.assertion.revisions),
                self.origin,
                self.time,
                self.observed_at.isoformat() if self.observed_at else None,
                self.recorded_at.isoformat(),
            ),
        )

    def evidence(self) -> tuple[MemoryEvidence, ...]:
        """Project public source pointers without any copied text."""
        table = "timeline" if self.family == "timeline" else "inbox_messages"
        result = []
        for seq, message, paths in self.assertion.locations:
            original = MemorySource("aureus", "platform", table, (*self.scope, seq, message))
            result.append(MemoryEvidence("platform_message", message, original))
            result.extend(MemoryEvidence("platform_image", path, original) for path in paths)
        return tuple(result)

    def detail(self, status: MemoryStatus) -> FactSupport:
        """Hide unavailable source identifiers even on the authorized detail page."""
        return FactSupport(
            self.origin,
            self.observed_at,
            self.recorded_at,
            status,
            self.evidence() if status == "active" else (),
        )


_DAY_OFFSETS = {
    "前天": -2,
    "昨天": -1,
    "今天": 0,
    "明天": 1,
    "后天": 2,
    "yesterday": -1,
    "today": 0,
    "tomorrow": 1,
}
_RELATIVE_DAY = re.compile("|".join(_DAY_OFFSETS))
_DATE = re.compile(r"(?<!\d)(\d{4})[-年/](\d{1,2})[-月/](\d{1,2})日?(?!\d)")


def current_at(group: Observation, when: datetime | None) -> bool:
    """An explicit civil day constrains current claims, never erases historical evidence."""
    if when is None or not group.time:
        return True
    dates = _DATE.findall(group.time)
    if not dates:
        # A relative day without a source timestamp cannot assert current state.
        return not _RELATIVE_DAY.search(group.time)
    try:
        start = date(*map(int, dates[0]))
        end = date(*map(int, dates[-1]))
    except ValueError:
        return False
    today = (
        when.astimezone(group.observed_at.tzinfo).date()
        if group.observed_at and group.observed_at.tzinfo
        else when.date()
    )
    if len(dates) == 1 and ("起" in group.time or "以来" in group.time):
        return today >= start
    if len(dates) == 1 and group.time.startswith(("截至", "直到")):
        return today <= end
    return start <= today <= end


def time_qualifier(fact: SummaryFact, window: SummaryWindow) -> str:
    """Resolve relative days against source time, preserving the rest of the qualifier."""
    qualifier = normalized_fact(fact.time)
    if not qualifier or qualifier == "current":
        return ""
    day = _RELATIVE_DAY.search(qualifier)
    if day is None:
        return qualifier
    source = next(item for item in window.messages if item.message_id == fact.source.message_id)
    if source.observed_at is None:
        return f"{qualifier}@{source_revision(source)}"
    date = source.observed_at.date() + timedelta(days=_DAY_OFFSETS[day[0]])
    return qualifier.replace(day[0], date.isoformat())


def observation(
    conn: Connection,
    window: SummaryWindow,
    delta: SummaryDelta,
    fact: SummaryFact,
    person_for_claim: PersonForClaim | None,
    timestamp: datetime,
) -> Observation:
    """Separate exact source identity from equivalence of the complete assertion."""
    material = {m.message_id: m for m in (*window.earlier, *window.messages)}
    originals = [material[ref.message_id] for ref in (fact.source, fact.context) if ref is not None]
    source = originals[0]
    locations = tuple(
        (
            item.sequence,
            item.message_id,
            tuple(
                sorted(
                    image.component_path
                    for image in fact.image_evidence
                    if image.message_id == item.message_id
                )
            ),
        )
        for item in originals
    )
    person = (
        person_for_claim(conn, window.scope, fact.claim_owner)
        if person_for_claim and fact.claim_owner
        else None
    )
    revisions = tuple(source_revision(item) for item in originals)
    family = window.work.partition.family if window.work else _family(window.scope)
    subject = claim_subject(fact, delta)
    owner = ("person", person) if person is not None else (window.scope, fact.claim_owner, subject)
    time = time_qualifier(fact, window)
    claim = tuple(map(normalized_fact, (fact.predicate, fact.value, time)))
    key = _digest(
        (family, window.scope, locations[0], revisions[0], source.sender_id, owner, claim)
    )
    meaning = _digest((owner, claim, normalized_fact(fact.text)))
    origin: FactOrigin = "summary"
    if window.work and window.work.purpose == "person":
        origin = "person"
    elif window.work and window.work.partition.lane == "historical":
        origin = "historical"
    return Observation(
        key,
        meaning,
        family,
        window.scope,
        SummaryEvidence(locations, fact.value, fact.claim_owner, revisions, person),
        origin,
        source.observed_at,
        timestamp,
        time,
    )


def _family(scope: SummaryScope) -> str:
    return "timeline" if scope[0].startswith("web:") else "inbox"


def legacy_observation(row: Row, meaning: str = "") -> Observation:
    """Missing original versions and timestamps remain unknown on legacy imports."""
    scope = scope_of(row)
    locations = tuple((seq, key, tuple(paths)) for seq, key, paths in json.loads(row["evidence"]))
    return Observation(
        _digest(("legacy", row["id"], scope, locations)),
        meaning,
        _family(scope),
        scope,
        SummaryEvidence(locations, row["value"], row["sender_id"]),
        "legacy",
        None,
        datetime.fromisoformat(row["recorded_at"]),
        "",
    )


def observations(
    conn: Connection, row: Row, *, support_key: str | None = None
) -> Iterator[Observation]:
    """Fall back to the original location only when a fact predates independent groups."""
    query = "SELECT * FROM memory_fact_supports WHERE fact_id=?"
    if support_key is not None:
        rows = conn.execute(query + " AND observation=?", (row["id"], support_key))
    else:
        rows = conn.execute(
            query + " ORDER BY observed_at DESC,recorded_at DESC,observation", (row["id"],)
        )
    found = False
    for group in rows:
        found = True
        locations = tuple(
            (seq, key, tuple(paths)) for seq, key, paths in json.loads(group["locations"])
        )
        yield Observation(
            group["observation"],
            group["meaning"],
            group["family"],
            scope_of(group),
            SummaryEvidence(
                locations,
                row["value"],
                group["sender_id"],
                tuple(json.loads(group["revisions"])),
                group["person_id"],
            ),
            group["origin"],
            datetime.fromisoformat(group["observed_at"]) if group["observed_at"] else None,
            datetime.fromisoformat(group["recorded_at"]),
            group["time_qualifier"],
        )
    if not found and support_key is None:
        yield legacy_observation(row)


def fact_revision(row: Row) -> str:
    """A second independent source neither changes the text nor breaks a paragraph."""
    return _digest((row["id"], row["text"], row["edit_revision"] or 0, row["superseded_by"]))


def disputed(
    conn: Connection, row: Row, check: EvidenceCheck, allows: ScopeCheck | None = None
) -> bool:
    """Only an unresolved, unmodified, still authorized correction can suppress a fact."""
    if row["superseded_by"] is not None or row["edited_content"] is not None:
        return False
    for source in conn.execute(
        """SELECT d.*,w.route,w.visibility FROM memory_fact_disputes d
           JOIN memory_summary_work w USING(work_key)
           WHERE d.fact_id=? AND w.state IN ('pending','paused')""",
        (row["id"],),
    ):
        scope = scope_of(source)
        if (allows and not allows(scope)) or source["fact_revision"] != fact_revision(row):
            continue
        evidence = SummaryEvidence(
            ((source["sequence"], source["message_id"], ()),),
            "",
            source["sender_id"],
            (source["revision"],),
            source["person_id"],
        )
        if check(conn, scope, evidence) and (not allows or allows(scope)):
            return True
    return False


def valid_groups(
    conn: Connection,
    row: Row,
    check: EvidenceCheck,
    allows: ScopeCheck,
    *,
    include_disputed: bool = False,
    eligible: Callable[[Observation], bool] | None = None,
    when: datetime | None = None,
    support_key: str | None = None,
) -> Iterator[Observation]:
    """A group requires every element, while independent assertions are alternatives."""
    # Check the objection's original authorization, independent of which of
    # several linked accounts supplies the support for this particular read.
    if not include_disputed and disputed(conn, row, check):
        return
    for group in observations(conn, row, support_key=support_key):
        if (
            allows(group.scope)
            and group.assertion.locations
            and current_at(group, when)
            and (eligible is None or eligible(group))
            and check(conn, group.scope, group.assertion)
            and allows(group.scope)
        ):
            yield group


def previous_fact(row: Row, group: Observation) -> PreviousFact:
    """Bind model-facing references to the effective text and an exact underlying revision."""
    revision = _digest(
        (row["id"], row["text"], row["edit_revision"], row["superseded_by"], group.key)
    )
    return PreviousFact(
        row["id"],
        row["edited_content"] or row["text"],
        group.assertion.sender_id,
        row["predicate"],
        row["edited_content"] or row["value"],
        subject_of(row),
        revision,
        group.time,
    )


def candidate_facts(
    conn: Connection,
    scope: SummaryScope,
    sender_id: str,
    check: EvidenceCheck,
    allows: ScopeCheck,
    person_for_claim: PersonForClaim | None,
    *,
    fact_ids: tuple[int, ...] | None = None,
    limit: int = 32,
) -> Iterator[PreviousFact]:
    """Read effective candidates, keeping SQL and evidence checks bounded by the caller's pool."""
    owner = person_for_claim(conn, scope, sender_id) if sender_id and person_for_claim else None
    if sender_id and owner is None:
        return
    where = """ WHERE fact.superseded_by IS NULL AND coalesce(edit.is_enabled,1)
               AND edit.edited_content IS NULL
               AND NOT coalesce(edit.is_removed,0) AND NOT coalesce(edit.is_bundle_removed,0)
               AND (fact.sender_id=? OR fact.id IN (
                   SELECT fact_id FROM memory_fact_supports WHERE person_id=?))"""
    args: list[object] = [sender_id, owner]
    if fact_ids is not None:
        where += " AND fact.id IN (SELECT value FROM json_each(?))"
        args.append(json.dumps(fact_ids))
    args.append(limit)
    for row in conn.execute(RESOURCE_ROWS + where + " ORDER BY fact.id DESC LIMIT ?", args):
        for group in valid_groups(conn, row, check, allows):
            if sender_id:
                if (
                    not person_for_claim
                    or person_for_claim(conn, group.scope, group.assertion.sender_id) != owner
                ):
                    continue
            elif group.scope != scope or group.assertion.sender_id:
                continue
            yield previous_fact(row, group)
            break
