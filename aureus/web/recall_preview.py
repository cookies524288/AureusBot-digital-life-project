"""Run only the local retrieval and fitting stages, under management permissions."""

from collections.abc import Callable, Sequence
from copy import copy
from dataclasses import dataclass
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from aureus.common import RuntimeConfig
from aureus.heartbeat.conversation_recall_status import source_id
from aureus.heartbeat.heuristic_recall import HeuristicRecallPayload, format_heuristic_recall
from aureus.heartbeat.memory_query import (
    CivilDate,
    PersonReference,
    check_range,
    civil_date,
    local_bounds,
    resolve_person,
)
from aureus.heartbeat.recall import MAX_RECALL_CHARS
from aureus.memory import (
    MemoryGraphDisplay,
    MemoryHit,
    MemoryIndex,
    MemorySource,
    SummaryScope,
)
from aureus.memory.recall_constraints import RecallConstraints
from aureus.memory.sparse import topic_terms
from aureus.memory.summary_store import SummaryVisibilityChangedError
from aureus.people import PeopleDirectory
from aureus.web import recall_contracts as contracts
from aureus.web.memory_graph_api import GraphGrants


class PreviewQuery(BaseModel):
    """A standalone authored line. No untrusted account or session mapping."""

    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=1000)
    person: PersonReference | None = None
    from_date: CivilDate | None = None
    before_date: CivilDate | None = None

    @model_validator(mode="after")
    def _validate(self) -> Self:
        check_range(self.from_date, self.before_date)
        return self


@dataclass(frozen=True)
class PreviewAccess:
    """The same independent People and graph providers used by the console."""

    people: PeopleDirectory | None = None
    display: MemoryGraphDisplay | None = None
    grants: GraphGrants | None = None

    def graph_access(self, token: str) -> tuple[int, tuple[str, ...]]:
        """Resolve the current graph view with the same provider as the graph browser."""
        if self.display:
            access = self.display.access()
            return access.generation, tuple(source.encode() for source in access.sources)
        return 0, tuple(
            sorted(source.encode() for source in self.grants(token))
        ) if self.grants else ()


def _ranks(hits: list[MemoryHit]) -> dict[str, int]:
    return {key: rank for rank, hit in enumerate(hits, 1) if (key := hit.recall_key)}


def _inactive(
    index: MemoryIndex,
    terms: Sequence[str],
    allows: Callable[[SummaryScope], bool],
    limit: int,
) -> dict[str, contracts.PreviewCandidate]:
    """Only text visible in the management catalog can explain a disabled source."""
    excluded = {}
    for term in terms:
        rows, _, _ = index.browse_text_resources(
            term, "", "", "disabled", 0, limit, can_show_summary=allows
        )
        for row in rows:
            # The catalog also matches labels and source keys. Never expose those matches.
            if term.casefold() not in row["text"].casefold():
                continue
            key = (
                MemorySource(**row["source"]).encode()
                if row.get("source")
                else f"timeline:{row['record_id']}"
            )
            excluded[key] = contracts.PreviewCandidate(
                id=source_id(key),
                text_rank=None,
                graph_rank=None,
                rank=None,
                reason="stale" if row["is_enabled"] else "disabled",
            )
            if len(excluded) >= limit:
                return excluded
    return excluded


def _omissions(
    result: contracts.RecallPreview,
    disabled: dict[str, contracts.PreviewCandidate],
    repeats: Sequence[MemoryHit],
    peers: Sequence[MemoryHit],
    constraints: RecallConstraints,
) -> None:
    """Use explanations from separate diagnostic reads without changing any branch ranks."""
    duplicate_ids = {source_id(key) for hit in repeats if (key := hit.recall_key)}
    for item in result["rejected"]:
        if item["reason"] == "zero_weight" and item["id"] in duplicate_ids:
            item["reason"] = "duplicate"
    seen = {row["id"] for row in (*result["selected"], *result["rejected"])}
    excluded = disabled.copy()
    for hit in peers:
        key = hit.recall_key
        if key is None or constraints.check_history(hit.owner_key, hit.recorded_at):
            continue
        owner = constraints.person_keys
        excluded[key] = contracts.PreviewCandidate(
            id=source_id(key),
            text_rank=None,
            graph_rank=None,
            rank=None,
            reason="wrong_person" if owner is not None and hit.owner_key not in owner else "time",
        )
    for hit in repeats:
        if key := hit.recall_key:
            excluded[key] = contracts.PreviewCandidate(
                id=source_id(key),
                text_rank=None,
                graph_rank=None,
                rank=None,
                reason="duplicate",
            )
    result["rejected"].extend(row for row in excluded.values() if row["id"] not in seen)


def _project(
    index: MemoryIndex,
    config: RuntimeConfig,
    result: contracts.RecallPreview,
    sparse: list[MemoryHit],
    graph: list[MemoryHit],
) -> None:
    """Rank once across the bounded pools and use the Planner's whole-entry budget."""
    ranked = index.fuse_recall(sparse, (), graph, len(sparse) + len(graph))
    material, memories, facts = format_heuristic_recall(
        tuple(result["terms"]),
        HeuristicRecallPayload.from_search(ranked[: result["count_limit"]]),
        config.time.build_calendar().timezone,
        result["character_limit"],
    )
    result["projected_chars"] = len(material)
    selected = {hit.recall_key for hit in (*memories, *facts)}
    text_ranks, graph_ranks, ranks = _ranks(sparse), _ranks(graph), _ranks(ranked)
    for key in ranks | text_ranks | graph_ranks:
        rank = ranks.get(key)
        row = contracts.PreviewCandidate(
            id=source_id(key),
            text_rank=text_ranks.get(key),
            graph_rank=graph_ranks.get(key),
            rank=rank,
            reason="selected",
        )
        if key in selected:
            result["selected"].append(row)
            continue
        if rank is None:
            row["reason"] = "zero_weight"
        elif rank > result["count_limit"]:
            row["reason"] = "count_limit"
        else:
            row["reason"] = "character_limit"
        result["rejected"].append(row)


def preview_recall(
    index: MemoryIndex,
    config: RuntimeConfig,
    query: PreviewQuery,
    allows: Callable[[SummaryScope], bool],
    access: PreviewAccess,
    token: str,
) -> contracts.RecallPreview:
    """Never call a provider or use the conversation cache or feedback writer."""
    settings = config.memory
    person = resolve_person(access.people, query.person) if query.person else None
    since, before = local_bounds(
        civil_date(query.from_date),
        civil_date(query.before_date),
        config.time.build_calendar().timezone,
    )
    coverage = index.token_coverage()
    result = contracts.RecallPreview(
        state="disabled",
        terms=[],
        branches={"text": None, "graph": None, "vector": None},
        coverage={
            "revision": coverage.revision,
            "complete": coverage.complete,
        },
        selected=[],
        rejected=[],
        count_limit=settings.heuristic_max_results,
        character_limit=min(MAX_RECALL_CHARS, settings.max_recall_chars),
        projected_chars=0,
    )
    if not (
        settings.enabled
        and settings.recall_enabled
        and settings.heuristic_recall_enabled
        and settings.heuristic_topic_enabled
    ):
        return result
    words = topic_terms(query.text, names=(query.person,) if query.person else ())
    result["terms"] = list(words)
    if not words:
        result["state"] = "no_terms"
        return result
    keys = person.keys if person else None
    pool = settings.heuristic_max_results * 3
    disabled = _inactive(index, words, allows, pool)
    peers = []
    original = access.graph_access(token) if settings.graph_recall_enabled else None
    if keys or since or before:
        peers.extend(
            index.search(
                words,
                (),
                pool,
                summary_scope=allows,
                include_user_extractions=False,
                apply_retention=False,
            )
        )
        if original is not None:
            peers.extend(
                index.search_graph_recall(
                    words, pool, summary_scope=allows, display_keys=original[1]
                )
            )
    repeats: list[MemoryHit] = []
    # Record omitted narratives only for this read. The shared index remains unchanged.
    projection = copy(index)
    projection.on_duplicate = repeats.append
    sparse = projection.search(
        words,
        (),
        pool,
        person_key=keys,
        since=since,
        before=before,
        summary_scope=allows,
        include_user_extractions=False,
        apply_retention=False,
    )
    result["branches"]["text"] = len(sparse)
    graph: list[MemoryHit] = []
    if original is not None:
        graph = index.search_graph_recall(
            words,
            pool,
            summary_scope=allows,
            person_keys=keys,
            since=since,
            before=before,
            display_keys=original[1],
        )
        result["branches"]["graph"] = len(graph)
    result["state"] = "ready" if sparse or graph else "no_match"
    _project(projection, config, result, sparse, graph)
    _omissions(
        result, disabled, repeats, peers, RecallConstraints(keys, since=since, before=before)
    )
    hits = sparse + graph + repeats + peers
    if (
        index.recheck_resource_hits(hits, display_keys=original[1] if original else None) != hits
        or index.recheck_summary_hits(hits, allows) != hits
        or (query.person and resolve_person(access.people, query.person) != person)
        or (original is not None and original != access.graph_access(token))
        or (disabled and disabled != _inactive(index, words, allows, pool))
    ):
        raise SummaryVisibilityChangedError()
    return result
