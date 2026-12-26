"""适配 A_Memorix 2.0.0 的实体图关系召回（AGPL-3.0）。

来源：https://github.com/Mai-with-u/MaiBot/blob/062d45cf8bd4272ac57d7ec03fcf405e5a458211/src/A_memorix/core/retrieval/graph_relation_recall.py
保留一实体的入边/出边、两实体的直连/有限两跳，以及原关系方向。
以 Aureus 的迁移快照与维护状态约束材料，不复用上游存储、模型或向量调用。

The display allowlist and evidence projection adapt GraphRelationRecallService.recall
and _build_candidate in MaiBot 1.4.8, src/A_memorix/core/retrieval/graph_relation_recall.py
(A_Memorix 2.0.0, AGPL-3.0). Restrict every displayed source before traversing edges.
"""

import json
import sqlite3
from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from itertools import batched

from aureus.memory.fact_supports import Observation, PersonForClaim
from aureus.memory.graph import (
    MemoryGraph,
    MemoryGraphEdge,
    MemoryGraphNode,
    MemoryGraphRelation,
    has_graph_sources,
    project_graph,
    relation_dependencies,
)
from aureus.memory.graph_query import MemoryGraphRelationDetail
from aureus.memory.history import HistoricalMemory, MemoryEvidence, MemorySource
from aureus.memory.recall_constraints import RecallConstraints
from aureus.memory.summary_store import EvidenceCheck, ScopeCheck, runtime_graph_facts
from aureus.memory.token_index import graph_endpoint, graph_name, normalize_term

_MAX_GRAPH_SEEDS = 2
_MIN_DIRECT_RELATIONS = 3
_MAX_PAIR_PATHS = 4


def _potential_seed(name: str, words: Sequence[str]) -> bool:
    normalized = name.strip().lower()
    return any(normalized in word for word in words)


def _seed_names(graph: MemoryGraph, words: Sequence[str]) -> list[str]:
    names = {node.name.strip().lower() for node in graph.nodes}
    matches = [name for name in names if _potential_seed(name, words)]
    ranked = sorted(matches, key=lambda name: (name not in words, -len(name), name))
    return ranked[:_MAX_GRAPH_SEEDS]


def _collect_edges(graph: MemoryGraph, seeds: Sequence[str]) -> Iterable[MemoryGraphRelationDetail]:
    nodes = {node.source.encode(): node for node in graph.nodes}
    neighbors: dict[str, dict[str, list[MemoryGraphRelationDetail]]] = defaultdict(dict)
    scopes: dict[tuple[object, ...], dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for key, node in nodes.items():
        if (name := node.name.strip().lower()) in seeds:
            group = (
                (node.source.instance, node.source.role, *node.source.key[:2])
                if (node.source.table == "summary_entities")
                else (node.source.instance, node.source.role)
            )
            scopes[group][name].append(key)
    for edge in graph.edges:
        subject, target = edge.subject.encode(), edge.object.encode()
        pair = neighbors[subject].setdefault(target, [])
        neighbors[target][subject] = pair
        pair.extend(
            MemoryGraphRelationDetail(relation, nodes[subject], nodes[target])
            for relation in edge.relations
        )
    for names in scopes.values():
        if any(len(matches) != 1 for matches in names.values()):
            continue
        anchors = [names[seed][0] for seed in seeds if seed in names]
        first = anchors[0]
        if len(anchors) == 1:
            for relations in neighbors[first].values():
                yield from relations
            continue
        second = anchors[1]
        direct = neighbors[first].get(second, [])
        yield from direct
        if len(direct) < _MIN_DIRECT_RELATIONS:
            middle_nodes = (neighbors[first].keys() & neighbors[second].keys()) - {first, second}
            for middle in sorted(middle_nodes)[:_MAX_PAIR_PATHS]:
                yield from neighbors[first][middle]
                yield from neighbors[middle][second]


def _runtime_graph(
    connection: sqlite3.Connection,
    check: EvidenceCheck,
    allows: ScopeCheck,
    words: Sequence[str],
    constraints: RecallConstraints,
    person_for_claim: PersonForClaim | None,
) -> tuple[MemoryGraph, dict[str, HistoricalMemory]]:
    def owner_key(group: Observation) -> str | None:
        owner = constraints.owner_id(connection, group, person_for_claim)
        return f"aureus:{owner}" if owner is not None else None

    nodes: dict[str, MemoryGraphNode] = {}
    edges: list[MemoryGraphEdge] = []
    facts: dict[str, HistoricalMemory] = {}
    for scope, (subject, predicate, target), memory in runtime_graph_facts(
        connection,
        check,
        allows,
        lambda name: _potential_seed(name, words),
        eligible=lambda group: constraints.check_observation(connection, group, person_for_claim),
        keywords=words,
        owner_key_of=owner_key,
    ):
        ends = tuple(
            MemorySource("aureus-runtime", "memory", "summary_entities", (*scope, name))
            for name in (subject, target)
        )
        for source, name in zip(ends, (subject, target), strict=True):
            nodes[source.encode()] = MemoryGraphNode(source, name, ())
        relation = MemoryGraphRelation(memory.source, predicate, None, ())
        edges.append(MemoryGraphEdge(ends[0], ends[1], (relation,)))
        facts[memory.source.encode()] = memory
    return MemoryGraph(nodes=tuple(nodes.values()), edges=tuple(edges)), facts


def _graph_matches(
    connection: sqlite3.Connection,
    markers: set[str],
    kind: str,
    displayed: Sequence[str] | None,
) -> Iterable[sqlite3.Row]:
    """Fetch authorized entity names and endpoints without retrieving unrelated bodies."""
    if not markers:
        return
    permission = "" if displayed is None else "AND h.source_key IN (SELECT value FROM json_each(?))"
    grants = () if displayed is None else (json.dumps(displayed),)
    for chunk in batched(sorted(markers), 128):
        terms = " OR ".join(f'"{marker}"' for marker in chunk)
        yield from connection.execute(
            f"""WITH matches AS MATERIALIZED (
            SELECT d.entry_id FROM memory_token_fts
            CROSS JOIN memory_token_documents d ON d.id=memory_token_fts.rowid
            JOIN memory_token_coverage c ON c.kind=d.kind AND c.generation=d.generation
            WHERE memory_token_fts MATCH ? AND d.kind='history')
            SELECT g.source_key,g.name,g.subject_source,g.object_source
            FROM matches CROSS JOIN memory_history h ON h.id=matches.entry_id
            CROSS JOIN memory_graph_sources g USING(source_key)
            WHERE g.kind=? AND g.status='active' {permission}""",
            (terms, kind, *grants),
        )


def _incident_keys(
    connection: sqlite3.Connection,
    words: Sequence[str],
    display_keys: Sequence[str] | None,
) -> tuple[str, ...]:
    """All homonyms must survive until ambiguity checks. Both legs touch a seed."""
    if (display_keys is not None and not display_keys) or not has_graph_sources(connection):
        return ()
    # A partial name index can hide a competing homonym. Defer just the imported graph
    # until this generation covers existing history. Text and current facts remain active.
    if connection.execute(
        "SELECT 1 FROM memory_token_coverage WHERE kind='history' AND through_id<upper_id"
    ).fetchone():
        return ()
    markers = {
        graph_name(term[i : i + size])
        for word in words
        for term in (normalize_term(word),)
        for i in range(len(term))
        for size in (1, 2)
    }
    seeds = {
        row["source_key"]
        for row in _graph_matches(connection, markers, "entity", display_keys)
        if _potential_seed(row["name"], words)
    }
    endpoints = {graph_endpoint(key) for key in seeds}
    edges = {
        row["source_key"]
        for row in _graph_matches(connection, endpoints, "relation", display_keys)
        if row["subject_source"] in seeds or row["object_source"] in seeds
    }
    return tuple(seeds | edges) if edges else ()


def _imported_rows(
    connection: sqlite3.Connection,
    now: datetime,
    keys: Sequence[str],
    *,
    display_keys: Sequence[str] | None = None,
) -> list[sqlite3.Row]:
    if not keys or not has_graph_sources(connection):
        return []
    point = now.timestamp()
    scope = "AND history.source_key IN (SELECT value FROM json_each(?))"
    parameters: tuple[object, ...] = (
        point,
        point,
        json.dumps(relation_dependencies(connection, keys)),
    )
    if display_keys is not None:
        scope += " AND history.source_key IN (SELECT value FROM json_each(?))"
        parameters += (json.dumps(display_keys),)
    return connection.execute(
        f"""SELECT history.source_key, graph.kind, graph.status AS graph_status, graph.name,
                  graph.subject_source, graph.object_source, graph.predicate,
                  graph.confidence, graph.evidence, history.person_key, history.recorded_at,
                  history.time_precision,
                  coalesce(edit.edited_content, history.content) AS content
           FROM memory_history history
           JOIN memory_history_snapshots snapshot
                ON snapshot.instance = json_extract(history.source_key, '$[0]')
           LEFT JOIN memory_graph_sources graph ON graph.source_key = history.source_key
           LEFT JOIN memory_edits edit ON edit.kind = 'history' AND edit.entry_id = history.id
           WHERE json_extract(history.source_key, '$[1]') = 'memory'
             AND json_extract(history.source_key, '$[2]') IN
                 ('entities', 'relations', 'paragraphs',
                  'paragraph_entities', 'paragraph_relations')
             AND (history.status = 'active' OR (history.status = 'missing' AND (
                 graph.kind = 'entity' OR json_extract(history.source_key, '$[2]') IN
                     ('paragraph_entities', 'paragraph_relations'))))
             AND (history.valid_from IS NULL OR history.valid_from <= ?)
             AND (history.valid_to IS NULL OR history.valid_to > ?)
             AND coalesce(edit.is_enabled, 1) AND NOT coalesce(edit.is_removed, 0)
             AND NOT coalesce(edit.is_bundle_removed, 0)
             AND (graph.kind IS NULL OR edit.edited_content IS NULL)
             {scope}
           ORDER BY history.source_key""",
        parameters,
    ).fetchall()


def _recorded_at(row: sqlite3.Row) -> datetime | None:
    stamp = row["recorded_at"]
    return datetime.fromtimestamp(stamp, UTC) if stamp is not None else None


def _render(
    detail: MemoryGraphRelationDetail, sources: dict[str, sqlite3.Row], max_chars: int
) -> HistoricalMemory:
    relation = detail.relation
    text = f"{detail.subject.name} —[{relation.predicate}]→ {detail.object.name}"
    evidence: tuple[MemoryEvidence, ...] = ()
    marker = "；证据："
    if len(text) + len(marker) < max_chars:
        for paragraph in relation.evidence:
            if excerpt := sources[paragraph.encode()]["content"].strip():
                # MemoryHit clips only after fingerprinting the full selected resource.
                text += marker + excerpt
                evidence = (MemoryEvidence("paragraph", paragraph.encode(), paragraph),)
                break
    source = sources[relation.source.encode()]
    return HistoricalMemory(
        relation.source,
        text,
        "关系图",
        person_key=source["person_key"],
        recorded_at=_recorded_at(source),
        time_precision=source["time_precision"],
        evidence=evidence,
    )


def current_graph_relations(
    connection: sqlite3.Connection,
    keys: Sequence[str],
    now: datetime,
    max_chars: int,
    display_keys: Sequence[str] | None = None,
) -> dict[str, HistoricalMemory]:
    """Reproject selected proofs without repeating seed search or scanning unrelated graphs."""
    rows = _imported_rows(connection, now, keys, display_keys=display_keys)
    graph = project_graph(rows)
    nodes = {node.source.encode(): node for node in graph.nodes}
    sources = {row["source_key"]: row for row in rows}
    return {
        relation.source.encode(): _render(
            MemoryGraphRelationDetail(
                relation, nodes[edge.subject.encode()], nodes[edge.object.encode()]
            ),
            sources,
            max_chars,
        )
        for edge in graph.edges
        for relation in edge.relations
    }


def search_graph_relations(
    connection: sqlite3.Connection,
    keywords: Sequence[str],
    limit: int,
    *,
    now: datetime,
    max_chars: int,
    check: EvidenceCheck | None = None,
    allows: ScopeCheck | None = None,
    constraints: RecallConstraints,
    person_for_claim: PersonForClaim | None = None,
    display_keys: Sequence[str] | None = None,
) -> list[HistoricalMemory]:
    """合并迁移图谱和证据仍有效的运行时总结。"""
    words = tuple(word.strip().lower() for word in keywords if word.strip())
    if not words or limit <= 0:
        return []
    keys = _incident_keys(connection, words, display_keys)
    rows = _imported_rows(connection, now, keys, display_keys=display_keys)
    # Resolve eligibility before seed ranking and two-hop expansion. A display name is
    # never evidence that an imported relation belongs to the speaker.
    rows = [
        row
        for row in rows
        if row["kind"] != "relation"
        or constraints.check_history(row["person_key"], _recorded_at(row))
    ]
    graph = project_graph(rows)
    runtime: dict[str, HistoricalMemory] = {}
    if check is not None and allows is not None:
        runtime_graph, runtime = _runtime_graph(
            connection, check, allows, words, constraints, person_for_claim
        )
        graph = MemoryGraph(
            graph.covered, graph.nodes + runtime_graph.nodes, graph.edges + runtime_graph.edges
        )
    seeds = _seed_names(graph, words)
    if not seeds:
        return []
    sources = {row["source_key"]: row for row in rows}
    selected: dict[str, HistoricalMemory] = {}
    for detail in _collect_edges(graph, seeds):
        relation = detail.relation
        key = relation.source.encode()
        if key in selected:
            continue
        if (fact := runtime.get(key)) is not None:
            selected[key] = fact
            if len(selected) == limit:
                break
            continue
        item = _render(detail, sources, max_chars)
        if any(
            not constraints.check_history(proof["person_key"], _recorded_at(proof))
            for evidence in item.evidence
            if evidence.source is not None
            for proof in (sources[evidence.source.encode()],)
        ):
            continue
        selected[key] = item
        if len(selected) >= limit:
            break
    return list(selected.values())
