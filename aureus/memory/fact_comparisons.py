"""Keep completed comparison batches beside the validated proposal (D516).

Adapted from A_Memorix 2.0.0, src/A_memorix/core/utils/summary_importer.py
_finish_fact_summary (AGPL-3.0). Store only candidate IDs and verified decisions,
never embedding vectors or raw output. Use the existing Core writer.
"""

import json
from dataclasses import asdict, dataclass
from datetime import datetime
from sqlite3 import Connection

from aureus.memory.fact_decision import FactDecision
from aureus.memory.summary_work import StaleWorkError, WorkItem, get_work, record_dispatch


@dataclass(frozen=True)
class ComparisonProgress:
    """The prefix is complete. Vector IDs apply only to the next comparison batch."""

    decisions: tuple[FactDecision, ...] = ()
    vector_ids: tuple[tuple[int, ...], ...] = ()
    space: str | None = None


def restore_comparisons(work: WorkItem) -> ComparisonProgress:
    """Resume at the first unfinished comparison after an interruption."""
    if not work.checkpoint or work.stage not in ("validated", "deduplicated"):
        raise StaleWorkError("A comparison requires a validated proposal")
    saved = json.loads(work.checkpoint).get("comparisons")
    if saved is None:
        return ComparisonProgress()
    return ComparisonProgress(
        tuple(
            FactDecision(**(row | {"possible": tuple(row["possible"])}))
            for row in saved["decisions"]
        ),
        tuple(tuple(ids) for ids in saved["vector_ids"]),
        saved["space"],
    )


def checkpoint_comparisons(
    conn: Connection, work: WorkItem, progress: ComparisonProgress, now: datetime, *, complete: bool
) -> WorkItem:
    """Reset the attempt counter only on a transition to a different stage input."""
    if not work.checkpoint:
        raise StaleWorkError("Missing validated proposal")
    payload = json.loads(work.checkpoint)
    if "comparisons" not in payload:
        payload["extraction_attempts"] = [work.stage_attempts, work.attempt_limit]
    payload["comparisons"] = asdict(progress)
    changed = conn.execute(
        """UPDATE memory_summary_work SET checkpoint=?, stage=?, state='pending',
           stage_attempts=0,attempt_limit=NULL,reason='',field='',updated_at=?, next_check=?,
           revision=revision+1 WHERE work_key=? AND revision=? AND stage='validated'""",
        (
            json.dumps(payload, ensure_ascii=False),
            "deduplicated" if complete else "validated",
            now.timestamp(),
            now.timestamp(),
            work.key,
            work.revision,
        ),
    )
    if not changed.rowcount:
        raise StaleWorkError("Stale comparison checkpoint")
    return get_work(conn, work.key)


def admit_comparison(conn: Connection, work: WorkItem, now: datetime, limit: int) -> WorkItem:
    """Budget each distinct comparison input independently of extraction."""
    if not work.checkpoint or work.stage != "validated":
        raise StaleWorkError("Missing validated proposal")
    if "comparisons" not in json.loads(work.checkpoint):
        work = checkpoint_comparisons(conn, work, ComparisonProgress(), now, complete=False)
    return record_dispatch(conn, work, now, limit)
