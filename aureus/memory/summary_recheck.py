"""Recheck exactly the source groups selected at retrieval, after final prompt fitting."""

from collections.abc import Sequence
from datetime import datetime
from functools import cache
from sqlite3 import Connection

from aureus.memory.fact_supports import EvidenceCheck, PersonForClaim, ScopeCheck
from aureus.memory.history import MemoryEvidence, MemorySource
from aureus.memory.index_store import MemoryHit
from aureus.memory.recall_constraints import RecallConstraints
from aureus.memory.summary_protocol import SummaryScope
from aureus.memory.summary_store import knowledge_summaries, recall_scope


def recheck(
    conn: Connection,
    hits: Sequence[MemoryHit],
    check: EvidenceCheck,
    allows: ScopeCheck,
    permitted: ScopeCheck,
    resolve: PersonForClaim | None,
    target: SummaryScope | ScopeCheck | None,
    now: datetime,
) -> list[MemoryHit]:
    """One authorized snapshot per proof. Separate chronological reports from current facts."""
    # The same scoped proof may support more than one selected unit.
    verified = cache(check)
    proofs: dict[tuple[tuple[MemoryEvidence, ...], bool], list[MemorySource]] = {}
    for hit in hits:
        if hit.requires_summary_recheck and hit.source:
            proofs.setdefault(
                (hit.evidence, hit.actor_label in ("过往会话事实", "会话事件")), []
            ).append(hit.source)
    current = {
        (item.source.encode(), item.evidence, history): MemoryHit.from_knowledge(item, 0)
        for (evidence, history), sources in proofs.items()
        for _, item in knowledge_summaries(
            conn,
            verified,
            allows,
            sources=sources,
            person_for_claim=resolve,
            constraints=RecallConstraints(required=evidence, when=now, is_history=history),
        )
    }
    if recall_scope(permitted, target) is None:
        current.clear()
    return [
        hit
        for hit in hits
        if not hit.requires_summary_recheck
        or (
            hit.source is not None
            and (
                live := current.get(
                    (
                        hit.source.encode(),
                        hit.evidence,
                        hit.actor_label in ("过往会话事实", "会话事件"),
                    )
                )
            )
            is not None
            and live.text == hit.text
            and live._source_fingerprint == hit._source_fingerprint
            and live.owner_key == hit.owner_key
            and live.is_shared_fact == hit.is_shared_fact
            and live.recorded_at == hit.recorded_at
        )
    ]
