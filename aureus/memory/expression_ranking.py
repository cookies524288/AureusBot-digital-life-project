"""Group and rank current expressions for recall and workbench display.

Adapted from MaiBot 1.3.15 expression_vector_index.py (GPL-3.0, see THIRD_PARTY.md).
"""

import json
import re
from collections import defaultdict, deque
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from math import sumprod

from aureus.memory.expression_clusters import _embedding_text, _fingerprint, _unit
from aureus.memory.language_matching import (
    LanguageEntry,
    _terms,
    expression_usage,
    format_language,
    normalize,
    usage_member,
)

MIN_INDEXED_EXPRESSIONS = 10
# D119 caps ordinary selection even when expression_vector_candidates is higher.
MAX_VECTOR_CANDIDATES = 50
_CLUSTER_POOL_SIZE = 16
_ITEM_WEIGHT = 0.875
_CLUSTER_WEIGHT = 0.125
_DIVERSITY_LAMBDA = 0.85

type Vector = Sequence[float]


@dataclass(frozen=True)
class IndexedExpression:
    """A vector and cluster matching the current expression fingerprint."""

    entry: LanguageEntry
    vector: Vector
    cluster: int


def usage_groups(
    entries: Collection[LanguageEntry], labels: Mapping[str, str]
) -> list[list[LanguageEntry]]:
    """Group current display entries by D451 usage, including unindexed variants."""
    groups: dict[str, list[LanguageEntry]] = defaultdict(list)
    for entry in sorted(entries, key=lambda item: item.entry_key):
        usage = expression_usage(entry)
        groups[labels.get(usage, usage)].append(entry)
    return list(groups.values())


def embedding_text(entry: LanguageEntry) -> str:
    """Embed the situation and style without examples or evidence."""
    return _embedding_text(entry)


def fingerprint(entry: LanguageEntry) -> str:
    """Hash the stable key with the normalized situation and style."""
    return _fingerprint(f"{entry.entry_key}\n{embedding_text(entry)}")


def display_version(entry: LanguageEntry) -> str:
    """Bind display grants to exact text before embedding normalization."""
    return _fingerprint(json.dumps([entry.entry_key, entry.text, entry.detail], ensure_ascii=False))


def distinct_expressions(
    entries: Sequence[LanguageEntry], avoid: tuple[str, ...]
) -> list[LanguageEntry]:
    """Exclude avoided styles and keep one candidate per situation and style."""
    excluded = tuple(filter(None, map(normalize, avoid)))
    distinct: dict[tuple[str, str], LanguageEntry] = {}
    for entry in entries:
        style, situation = normalize(entry.text), normalize(entry.detail)
        if style and situation and not any(term in style for term in excluded):
            distinct.setdefault((situation, style), entry)
    return list(distinct.values())


# Require independent lexical overlap in addition to strong vector support.
# The embedding also describes style, so vector proximity alone can join homonyms.
_USAGE_SIMILARITY = 0.92
_MIN_SHARED_TERMS = 2
_MAX_TERM_ANCHORS = 8


def usage_labels(indexed: Sequence[IndexedExpression]) -> dict[str, str]:
    """Join compatible situation paraphrases without all-pairs vector comparison."""
    labels: dict[str, str] = {}
    anchors: dict[str, deque[IndexedExpression]] = defaultdict(
        lambda: deque(maxlen=_MAX_TERM_ANCHORS)
    )
    for item in sorted(indexed, key=lambda source: source.entry.entry_key):
        usage = expression_usage(item.entry)
        if usage in labels:
            continue
        labels[usage] = usage
        terms = _terms(usage)
        overlaps: dict[str, int] = defaultdict(int)
        for term in sorted(terms):
            for previous in anchors.get(term, ()):
                prior = expression_usage(previous.entry)
                overlaps[prior] += 1
                if overlaps[prior] != _MIN_SHARED_TERMS:
                    continue
                if (
                    item.entry.text != previous.entry.text
                    and re.findall(r"\d+", usage) == re.findall(r"\d+", prior)
                    and len(item.vector) == len(previous.vector)
                    and sumprod(item.vector, previous.vector) >= _USAGE_SIMILARITY
                ):
                    labels[usage] = prior
                    break
            if labels[usage] != usage:
                break
        if labels[usage] == usage:
            for term in terms:
                anchors[term].append(item)
    return labels


def rank_expressions(
    indexed: Sequence[IndexedExpression],
    raw_query: Vector,
    candidate_limit: int,
    *,
    rerank_pool: bool = False,
    usage_draws: dict[str, LanguageEntry] | None = None,
) -> list[LanguageEntry]:
    """Score members of nearby clusters and diversify the selection with MMR.

    D119 limits ordinary selection. D293 gives reranking a separate pool size.
    """
    query = _unit(tuple(raw_query), label="表达查询向量")
    if any(len(item.vector) != len(query) for item in indexed):
        raise ValueError("表达查询与索引向量维度不一致。")
    limit = candidate_limit if rerank_pool else min(candidate_limit, MAX_VECTOR_CANDIDATES)
    groups: dict[int, list[IndexedExpression]] = defaultdict(list)
    for item in indexed:
        groups[item.cluster].append(item)
    similarities = {
        cluster: sumprod(
            query,
            _unit(
                tuple(map(sum, zip(*(item.vector for item in group), strict=True))),
                label="表达簇中心",
            ),
        )
        for cluster, group in groups.items()
    }
    pool: list[tuple[float, IndexedExpression]] = []
    labels = usage_labels(indexed) if usage_draws is not None else {}
    usages: set[str] = set()
    for number, cluster in enumerate(sorted(groups, key=similarities.__getitem__, reverse=True), 1):
        pool.extend(
            (
                _ITEM_WEIGHT * sumprod(query, item.vector)
                + _CLUSTER_WEIGHT * similarities[cluster],
                item,
            )
            for item in groups[cluster]
        )
        if usage_draws is not None:
            usages.update(labels[expression_usage(item.entry)] for item in groups[cluster])
        size = len(pool) if usage_draws is None else len(usages)
        if number >= _CLUSTER_POOL_SIZE and size >= limit:
            break
    if usage_draws is None:
        return _select_by_mmr(pool, limit)

    # Coarse vector partitions are an accelerator. Small indexes can split a single
    # usage across many partitions, while incremental indexes can mix unrelated uses.
    best: dict[str, tuple[float, IndexedExpression]] = {}
    variants: dict[str, list[LanguageEntry]] = defaultdict(list)
    for score, item in pool:
        usage = labels[expression_usage(item.entry)]
        if usage not in best or score > best[usage][0]:
            best[usage] = (score, item)
    for item in indexed:
        usage = labels[expression_usage(item.entry)]
        if usage in best:
            variants[usage].append(item.entry)
    selected = []
    for entry in _select_by_mmr(list(best.values()), limit):
        usage = labels[expression_usage(entry)]
        if usage not in usage_draws:
            usage_draws[usage] = usage_member(variants[usage])
        selected.append(usage_draws[usage])
    return selected


def _select_by_mmr(pool: list[tuple[float, IndexedExpression]], limit: int) -> list[LanguageEntry]:
    remaining = dict(enumerate(pool))
    penalties: dict[int, float] = {}
    selected: list[tuple[float, IndexedExpression]] = []
    for _ in range(min(limit, len(pool))):
        best = max(
            remaining,
            key=lambda key: (
                _DIVERSITY_LAMBDA * remaining[key][0]
                - (1 - _DIVERSITY_LAMBDA) * penalties.get(key, 0)
            ),
        )
        match = remaining.pop(best)
        selected.append(match)
        for key, (_, item) in remaining.items():
            similarity = sumprod(item.vector, match[1].vector)
            penalties[key] = max(penalties.get(key, similarity), similarity)
    return [item.entry for _, item in sorted(selected, key=lambda match: match[0], reverse=True)]


def format_vector_expressions(entries: Sequence[LanguageEntry]) -> str:
    """Render the selected expressions without clipping the reference block (D120)."""
    return format_language(entries, jargon=False)
