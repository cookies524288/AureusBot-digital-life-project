"""Calibrate lexical ranks and deduplicate verified narrative projections.

Adapt A_Memorix core/retrieval/score_calibration.py and core/utils/
search_postprocess.py (AGPL-3.0), calibrate_score_map, _average_rank_scores
and apply_safe_content_dedup. Keep distinct owners, evidence and versions.
"""

from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence

from aureus.memory.index_store import MemoryHit


def _family(hit: MemoryHit) -> str:
    return hit.source.table if hit.source is not None else "timeline"


def lexical_percentiles(hits: Sequence[MemoryHit]) -> dict[tuple[str, float], float]:
    """BM25 values are local to the indexed corpus. Ties share a rank."""
    values: dict[str, set[float]] = defaultdict(set)
    for hit in hits:
        values[_family(hit)].add(hit.sparse_score)
    result = {}
    for family, scores in values.items():
        # SQLite negates BM25, so the strongest match has the lowest raw score.
        for index, score in enumerate(sorted(scores)):
            result[family, score] = 1.0 - index / max(1, len(scores) - 1)
    return result


def lexical_order(hits: list[MemoryHit], weights: dict[str, float]) -> None:
    """Prioritize direct answers on equal overlap, keeping retention and stable tails."""
    scores = lexical_percentiles(hits)
    hits.sort(
        key=lambda hit: (
            (hit.relevance or 1.0) * weights.get(hit.recall_key or "", 1.0),
            hit.is_fact and (hit.owner_key is not None or hit.is_shared_fact),
            hit.recorded_at.timestamp() if hit.recorded_at else float("-inf"),
            scores[_family(hit), hit.sparse_score],
        ),
        reverse=True,
    )


def preferred_explanation(earlier: MemoryHit, later: MemoryHit) -> MemoryHit:
    """Use one intact representation per source, including its original proof."""

    def quality(hit: MemoryHit) -> tuple[bool, bool, bool, bool, int]:
        return (
            bool(hit.first_person),
            bool(hit.candidate_speaker),
            hit.matched_by_name,
            bool(hit.evidence),
            len(hit.text),
        )

    return max(earlier, later, key=quality)


def unique_narratives(
    hits: Iterable[MemoryHit], limit: int, on_duplicate: Callable[[MemoryHit], None] | None = None
) -> list[MemoryHit]:
    """Retain time-distinct observations and never deduplicate on a clipped prefix."""
    result: list[MemoryHit] = []
    # Distinct facts remain independently attributable even when the literal
    # text, speaker and timestamp agree. Only collapse a derived retelling that
    # repeats an entire summary fact from exactly the same scoped originals.
    positions: dict[tuple[str, bytes | None, tuple[str, ...]], int] = {}
    for hit in hits:
        if hit.requires_summary_recheck and hit.evidence:
            proof = tuple(e.source.encode() for e in hit.evidence if e.source)
            if len(proof) == len(hit.evidence):
                key = hit.text.strip(), hit._source_fingerprint, proof
                index = positions.get(key)
                if index is not None and result[index].is_summary_fact != hit.is_summary_fact:
                    if on_duplicate:
                        on_duplicate(result[index] if hit.is_summary_fact else hit)
                    if hit.is_summary_fact:
                        result[index] = hit
                    continue
                positions[key] = len(result)
        result.append(hit)
    return result[: max(limit, 0)]
