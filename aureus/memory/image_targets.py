"""Resolve only the current V2 owners behind a single image evidence edge (D524)."""

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime
from math import hypot
from sqlite3 import Connection, Row
from typing import TYPE_CHECKING, Literal

from aureus.memory.conversation_episodes import digest
from aureus.memory.correction import correction_available
from aureus.memory.episode_store import visible_episodes
from aureus.memory.fact_paragraphs import bound_edges, bound_paragraphs
from aureus.memory.fact_supports import (
    RESOURCE_ROWS,
    EvidenceCheck,
    Observation,
    PersonForClaim,
    ScopeCheck,
    fact_revision,
    valid_groups,
)
from aureus.memory.history import MemorySource
from aureus.memory.image_occurrences import ImageWitness
from aureus.memory.recall_constraints import RecallConstraints

if TYPE_CHECKING:
    from aureus.memory.image_search import ImageSearchContext
    from aureus.memory.index_store import MemoryHit

type ImageCheck = Callable[[Connection, ImageWitness], bool]
type TargetKind = Literal["fact", "summary", "episode", "entity", "relation", "action"]


@dataclass(frozen=True, slots=True)
class LinkAccess:
    """Use a learning grant for new links and a recall grant for already acquired ones."""

    allows: ScopeCheck
    check: EvidenceCheck
    current: ImageCheck
    now: datetime
    constraints: RecallConstraints | None = None
    person_for_claim: PersonForClaim | None = None
    graph: bool = True

    def eligible(self, conn: Connection, group: Observation) -> bool:
        """Apply D517 person and time constraints before returning a target."""
        return self.constraints is None or self.constraints.check_observation(
            conn, group, self.person_for_claim
        )


@dataclass(frozen=True, slots=True)
class ImageTarget:
    """Internal owner identity. Never issue a raw target or support key as a tool handle."""

    kind: TargetKind
    identifier: str


@dataclass(frozen=True, slots=True)
class Projection:
    """A stable source signature plus the live revision used at final dispatch."""

    target: ImageTarget
    relation: str
    evidence: str
    revision: str


@dataclass(frozen=True, slots=True)
class SupportedFact:
    """A checked fact paired with exactly one authorized support."""

    row: Row
    group: Observation

    def projection(
        self, target: ImageTarget, relation: str, proof: object = (), edit: int = 0
    ) -> Projection:
        """Pin immutable evidence separately from the dispatch-time owner revision."""
        # The stable signature permits a reversible disable/restore. Any intervening
        # edit still invalidates the live revision retained by a dispatched result.
        evidence = digest(
            (
                self.group.scope,
                self.group.assertion.locations,
                self.group.assertion.revisions,
                self.row["text"],
                self.row["value"],
                self.row["predicate"],
                self.row["verified_subject"],
                target.kind,
                target.identifier if target.kind != "fact" else None,
                relation,
                proof,
            )
        )
        return Projection(
            target, relation, evidence, digest((evidence, fact_revision(self.row), edit))
        )


def supported_fact(
    conn: Connection, key: str, access: LinkAccess, identifier: int | None = None
) -> SupportedFact | None:
    """Revalidate exactly the supporting original, never an alternative for the same fact."""
    row = conn.execute(
        RESOURCE_ROWS + " WHERE fact.id=(SELECT fact_id FROM memory_fact_supports "
        "WHERE observation=?)",
        (key,),
    ).fetchone()
    if (
        not row
        or (identifier is not None and row["id"] != identifier)
        or not row["is_enabled"]
        or row["is_removed"]
        or row["is_bundle_removed"]
        or row["edited_content"] is not None
        or row["superseded_by"] is not None
    ):
        return None
    if access.constraints and not access.constraints.dated:
        when = access.constraints.when or access.now
        if (row["valid_from"] and when < datetime.fromisoformat(row["valid_from"])) or (
            row["valid_to"] and when >= datetime.fromisoformat(row["valid_to"])
        ):
            return None
    group = next(
        valid_groups(
            conn,
            row,
            access.check,
            access.allows,
            support_key=key,
            eligible=lambda group: access.eligible(conn, group),
        ),
        None,
    )
    if not group or group.family != "inbox" or not group.assertion.revisions:
        return None
    return SupportedFact(row, group)


def _inline_summary(conn: Connection, fact: SupportedFact, access: LinkAccess) -> bool:
    """Pre-D516 inline paragraphs require every member in their original scope."""
    parent = fact.row["delta_id"]
    if (
        correction_available(conn)
        and conn.execute(
            """SELECT 1 FROM memory_stale_marks WHERE target_kind='summary'
           AND target_key=? AND resolved_at IS NULL""",
            (str(parent),),
        ).fetchone()
    ):
        return False
    for row in conn.execute(RESOURCE_ROWS + " WHERE fact.delta_id=?", (parent,)):
        if (
            row["superseded_by"] is not None
            or not row["is_enabled"]
            or row["is_removed"]
            or row["is_bundle_removed"]
            or row["edited_content"] is not None
            or not next(
                valid_groups(
                    conn,
                    row,
                    access.check,
                    fact.group.scope.__eq__,
                    eligible=lambda group: access.eligible(conn, group),
                ),
                None,
            )
        ):
            return False
    return access.allows(fact.group.scope)


def _units(
    conn: Connection, fact: SupportedFact, access: LinkAccess, only: int | None
) -> Iterator[Projection]:
    """Share paragraph and edge validation with D516, including dependent revisions."""
    scope = fact.group.scope
    owner = fact.row["id"]
    rows = conn.execute(
        """SELECT d.*,coalesce(e.revision,0) AS edit FROM memory_summary_deltas d
           LEFT JOIN memory_edits e ON e.kind='summary_delta' AND e.entry_id=d.id
           WHERE d.id IN (
             SELECT ? UNION ALL SELECT delta_id FROM memory_fact_dependencies WHERE fact_id=?
           ) AND d.route=? AND d.visibility=? AND coalesce(e.is_enabled,1)
           AND NOT coalesce(e.is_removed,0) AND NOT coalesce(e.is_bundle_removed,0)
           AND e.edited_content IS NULL"""
        + (" AND d.id=?" if only is not None else ""),
        (fact.row["delta_id"], owner, *scope, *((only,) if only is not None else ())),
    )

    def eligible(group: Observation) -> bool:
        return access.eligible(conn, group)

    for row in rows:
        delta, edit = row["id"], row["edit"]
        inline = delta == fact.row["delta_id"]
        if row["summary"]:
            valid = (
                _inline_summary(conn, fact, access)
                if inline
                else next(
                    bound_paragraphs(conn, access.check, access.allows, {delta}, eligible=eligible),
                    None,
                )
            )
            if valid:
                yield fact.projection(
                    ImageTarget("summary", str(delta)), "paragraph", row["summary"], edit
                )
        if not access.graph or row["relations"] == "[]":
            continue
        if not inline and not next(
            bound_edges(conn, access.check, access.allows, lambda _: True, [delta], eligible), None
        ):
            continue
        for index, edge in enumerate(json.loads(row["relations"])):
            ends = edge["subject"], edge["object"]
            if not all(name in fact.row["text"] for name in ends):
                continue
            # A legacy delta can contain several edges with overlapping endpoints.
            key = f"{delta}:{index}"
            relation = "edge:" + key
            yield fact.projection(ImageTarget("relation", key), relation, edge, edit)
            for name in dict.fromkeys(ends):
                node = MemorySource("aureus-runtime", "memory", "summary_entities", (*scope, name))
                yield fact.projection(ImageTarget("entity", node.encode()), relation, edge, edit)


def _episodes(
    conn: Connection, fact: SupportedFact, access: LinkAccess, only: int | None
) -> Iterator[Projection]:
    """Membership is by the proof recorded in the episode, not by current fact ID alone."""
    identifier = fact.row["id"]
    rows = conn.execute(
        """SELECT DISTINCT m.delta_id,coalesce(a.revision,0) AS edit
           FROM memory_episode_inputs i JOIN memory_episode_members m ON m.input_id=i.id
           LEFT JOIN memory_edits a ON a.kind='summary_delta' AND a.entry_id=m.delta_id
           WHERE ((i.kind='summary' AND i.entry_id=?1)
              OR (i.kind='summary_delta' AND i.entry_id IN (
                SELECT ?2 UNION ALL SELECT delta_id FROM memory_fact_dependencies WHERE fact_id=?1
              ))) AND a.edited_content IS NULL AND EXISTS(
                SELECT 1 FROM json_each(i.observation)
                WHERE json_extract(value,'$[0]')=?1 AND json_extract(value,'$[1]')=?3
              )"""
        + (" AND m.delta_id=?4" if only is not None else ""),
        (identifier, fact.row["delta_id"], fact.group.key, *((only,) if only is not None else ())),
    )
    edits = dict(rows)
    for event in visible_episodes(
        conn, (access.allows, access.check), set(edits), constraints=access.constraints
    ):
        if event.entry_id is not None:
            yield fact.projection(
                ImageTarget("episode", str(event.entry_id)),
                "episode",
                (event.text, str(event.valid_from), str(event.valid_to)),
                edits[event.entry_id],
            )


def projections(
    conn: Connection,
    fact: SupportedFact,
    access: LinkAccess,
    *,
    target: ImageTarget | None = None,
    relation: str = "",
) -> Iterator[Projection]:
    """One support expands to verified owners only, without recursive image traversal."""
    if target is None or target.kind == "fact":
        yield fact.projection(ImageTarget("fact", str(fact.row["id"])), "assertion")
    if target is None or target.kind in ("summary", "entity", "relation"):
        only = None
        if target is not None:
            if target.kind == "summary":
                only = int(target.identifier)
            elif relation.startswith("edge:"):
                only = int(relation.split(":")[1])
            else:
                return
        yield from _units(conn, fact, access, only)
    if target is None or target.kind == "episode":
        yield from _episodes(conn, fact, access, int(target.identifier) if target else None)


def history_target(source: MemorySource) -> ImageTarget | None:
    """Imported targets keep their full scoped key, even for numeric source IDs."""
    names: dict[str, TargetKind] = {
        "paragraphs": "summary",
        "episodes": "episode",
        "relations": "relation",
        "entities": "entity",
        "fact_claims": "fact",
    }
    if kind := names.get(source.table):
        return ImageTarget(kind, source.encode())
    return None


def image_targets_for_hit(hit: "MemoryHit") -> Iterator[ImageTarget]:
    """Resolve only typed memory sources into possible one-hop image targets."""
    source = hit.source
    if not source or not hit.is_enabled or not hit.is_recallable:
        return
    if imported := history_target(source):
        yield imported
        return
    if source.instance == "aureus-runtime" and source.table == "summary_entities":
        yield ImageTarget("entity", source.encode())
    if source.instance != "aureus" or source.role != "memory" or len(source.key) != 1:
        return
    key = str(source.key[0])
    if source.table == "summary_facts":
        yield ImageTarget("fact", key)
    if source.table == "summary_deltas":
        yield ImageTarget("summary", key)
        yield ImageTarget("episode", key)


def query_targets(
    ctx: "ImageSearchContext", words: tuple[str, ...], limit: int
) -> dict[ImageTarget, float]:
    """Fuse V2 hits under their existing person, time, graph and vector policies."""
    hits = list(ctx.recalled[:limit])
    criteria = ctx.access.constraints or RecallConstraints()
    index = ctx.index
    if index and words and not ctx.cancelled():
        sparse = index.search(
            words,
            (),
            limit,
            person_key=tuple(criteria.person_keys) if criteria.person_keys is not None else None,
            window_person_keys=criteria.window_person_keys,
            since=criteria.since,
            before=criteria.before,
            summary_scope=ctx.access.allows,
            include_user_extractions=False,
        )

        graph = (
            index.search_graph_recall(
                words,
                limit,
                summary_scope=ctx.access.allows,
                person_keys=criteria.person_keys,
                window_person_keys=criteria.window_person_keys,
                since=criteria.since,
                before=criteria.before,
            )
            if ctx.access.graph and not ctx.cancelled()
            else []
        )
        ready = []
        if ctx.vector and not ctx.cancelled():
            space, vector = ctx.vector
            if space and 0 < hypot(*vector) < float("inf"):
                ready = index.search_knowledge_vectors(
                    space,
                    vector,
                    limit,
                    summary_scope=ctx.access.allows,
                    person_keys=criteria.person_keys,
                    window_person_keys=criteria.window_person_keys,
                    since=criteria.since,
                    before=criteria.before,
                    include_user_extractions=False,
                )
        hits.extend(index.fuse_recall(sparse, ready, graph, limit))
    result = {}
    for rank, hit in enumerate(hits, 1):
        for target in image_targets_for_hit(hit):
            result.setdefault(target, 1.0 / rank)
    return result
