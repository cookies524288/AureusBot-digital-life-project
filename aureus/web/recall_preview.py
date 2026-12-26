"""Run only the local retrieval and fitting stages, under management permissions."""

from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from aureus.common import RuntimeConfig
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
    SummaryScope,
)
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


def source_id(key: str) -> str:
    """Use the same digest as the prompt label, without account or source details."""
    return sha256(key.encode()).hexdigest()[:12]


def _ranks(hits: list[MemoryHit]) -> dict[str, int]:
    return {key: rank for rank, hit in enumerate(hits, 1) if (key := hit.recall_key)}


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
    sparse = index.search(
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
    original = access.graph_access(token) if settings.graph_recall_enabled else None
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
    _project(index, config, result, sparse, graph)
    hits = sparse + graph
    if (
        index.recheck_resource_hits(hits, display_keys=original[1] if original else None) != hits
        or index.recheck_summary_hits(hits, allows) != hits
        or (query.person and resolve_person(access.people, query.person) != person)
        or (original is not None and original != access.graph_access(token))
    ):
        raise SummaryVisibilityChangedError()
    return result
