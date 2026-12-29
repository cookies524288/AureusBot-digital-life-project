"""T5: imported two-hop ranking without scanning unrelated graph or paragraph text."""

from sqlite3 import Row

import pytest

from aureus.memory import (
    HistoricalMemory,
    MemoryGraph,
    MemoryGraphSource,
    MemorySource,
    graph_recall,
)
from tests.heartbeat.test_memory_summary import Rig
from tests.heartbeat.test_memory_summary import rig as rig


def test_graph_text_projection_is_local_and_ambiguity_preserved(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    entities = [MemorySource("scope", "memory", "entities", (i,)) for i in range(104)]
    names = ["Alpha", "Beta", "Middle", "ALPHA", *(f"Else{i}" for i in range(100))]
    graph = [
        MemoryGraphSource(key, "entity", "active", name=name)
        for key, name in zip(entities, names, strict=True)
    ]
    for i, (left, right) in enumerate([(0, 2), (2, 1), *((i, i + 1) for i in range(4, 103))]):
        graph.append(
            MemoryGraphSource(
                MemorySource("scope", "memory", "relations", (i,)),
                "relation",
                "active",
                subject_source=entities[left],
                object_source=entities[right],
                predicate="connected",
            )
        )
    rig.index.publish(
        [HistoricalMemory(item.source, "fixture") for item in graph],
        snapshot=("scope", "projection"),
        graph_sources=graph,
    )
    projected: list[str] = []
    original = graph_recall.project_graph

    def capture(rows: list[Row]) -> MemoryGraph:
        projected.extend(row["source_key"] for row in rows)
        return original(rows)

    monkeypatch.setattr(graph_recall, "project_graph", capture)
    assert not rig.index.search_graph_recall(["missing"], 2)
    assert not projected
    assert not rig.index.search_graph_recall(["Alpha", "Beta"], 2)
    assert len(projected) == 6
    projected.clear()
    grants = tuple(item.source.encode() for item in graph if item.source != entities[3])
    legs = rig.index.search_graph_recall(["Alpha", "Beta"], 2, display_keys=grants)
    assert len(legs) == 2 and len(projected) == 5
    assert all("Middle" in hit.text for hit in legs)
    assert set(projected) == {item.source.encode() for item in (*graph[:3], *graph[104:106])}
