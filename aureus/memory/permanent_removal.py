"""Atomic, version-checked text removal and same-source exclusions (D457)."""

import json
import sqlite3
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from aureus.memory.episode_changes import affected_events, affected_inputs
from aureus.memory.history import MemorySource
from aureus.memory.image_link_changes import drop_fact_links
from aureus.memory.removal_operations import append_removal_operation
from aureus.memory.resource_changes import resource_transaction
from aureus.memory.resources import confirmed_resource
from aureus.memory.summary_exclusions import message_key
from aureus.memory.summary_store import EvidenceCheck, ScopeCheck
from aureus.memory.summary_work import discard_checkpoints
from aureus.memory.token_index import drop_tokens, refresh_tokens

type RemovalTarget = tuple[str, int, str]


def _delete_vector(conn: sqlite3.Connection, key: str) -> None:
    if conn.execute("SELECT 1 FROM sqlite_schema WHERE name='memory_knowledge_vectors'").fetchone():
        conn.execute("DELETE FROM memory_knowledge_vectors WHERE item_key=?", (key,))


def _delete_edits(conn: sqlite3.Connection, kind: str, entry: int, key: str) -> None:
    drop_tokens(conn, kind, entry)
    # Both external-content FTS indexes have insert/update triggers only.
    conn.execute(
        """INSERT INTO memory_edits_fts(memory_edits_fts,rowid,edited_content)
        SELECT 'delete',id,edited_content FROM memory_edits WHERE kind=? AND entry_id=?""",
        (kind, entry),
    )
    conn.execute("DELETE FROM memory_edits WHERE kind=? AND entry_id=?", (kind, entry))
    # Keep audit metadata. Neither a preview nor its undo may retain a text copy.
    conn.execute(
        "UPDATE memory_lifecycle_plans SET previous='{}', proposed='{}' WHERE source_key=?",
        (key,),
    )
    _delete_vector(conn, key)


def _delete_candidates(conn: sqlite3.Connection, key: str) -> None:
    fingerprints = conn.execute(
        "DELETE FROM memory_candidate_evidence WHERE reference=? RETURNING fingerprint", (key,)
    ).fetchall()
    for (fingerprint,) in fingerprints:
        # Equal text supported by independent sources is still a valid memory.
        deleted = conn.execute(
            """DELETE FROM memory_candidates WHERE fingerprint=? AND NOT EXISTS (
              SELECT 1 FROM memory_candidate_evidence WHERE fingerprint=?
            ) RETURNING rowid""",
            (fingerprint, fingerprint),
        ).fetchone()
        if deleted:
            drop_tokens(conn, "candidate", deleted[0])
            conn.execute("DELETE FROM memory_extracted_fts WHERE rowid=?", (deleted[0],))
            _delete_vector(
                conn, MemorySource("aureus", "memory", "extracted_facts", (fingerprint,)).encode()
            )


def _delete_history(conn: sqlite3.Connection, row: sqlite3.Row) -> None:
    key, entry = row["source_key"], row["entry_id"]
    conn.execute(
        "INSERT INTO memory_history_fts(memory_history_fts,rowid,content) VALUES ('delete',?,?)",
        (entry, row["content"]),
    )
    conn.execute("DELETE FROM memory_history WHERE id=?", (entry,))
    conn.execute("DELETE FROM memory_bundle_owned WHERE entry_id=?", (entry,))
    conn.execute("DELETE FROM memory_bundle_members WHERE entry_id=?", (entry,))
    conn.execute("DELETE FROM memory_bundle_sources WHERE source_key=?", (key,))
    conn.execute("DELETE FROM memory_graph_batch_members WHERE source_key=?", (key,))
    if conn.execute("SELECT 1 FROM sqlite_schema WHERE name='memory_graph_sources'").fetchone():
        conn.execute("DELETE FROM memory_graph_sources WHERE source_key=?", (key,))


def _remove_units(conn: sqlite3.Connection, entry: int, fact: bool) -> None:
    """An edge or paragraph loses all dependent text, including edits and vectors."""
    key = "fact_id" if fact else "delta_id"
    units = conn.execute(
        f"SELECT DISTINCT delta_id,unit,source_key FROM memory_fact_dependencies WHERE {key}=?",
        (entry,),
    ).fetchall()
    for delta, unit, source_key in units:
        if unit == -1:
            conn.execute(
                "INSERT OR IGNORE INTO memory_exclusions VALUES('summary_delta',?,?,NULL)",
                (delta, source_key),
            )
        conn.execute(
            "UPDATE memory_summary_deltas SET summary='',entities='[]',relations='[]' WHERE id=?",
            (delta,),
        )
        conn.execute("DELETE FROM memory_fact_dependencies WHERE delta_id=?", (delta,))
        _delete_edits(
            conn,
            "summary_delta",
            delta,
            MemorySource("aureus", "memory", "summary_deltas", (delta,)).encode(),
        )


def _remove_episodes(conn: sqlite3.Connection, kind: str, entry: int) -> None:
    for event in affected_events(conn, kind, entry):
        delta = event["delta_id"]
        conn.execute(
            "INSERT OR IGNORE INTO memory_exclusions VALUES('episode',?,?,NULL)",
            (delta, event["episode_key"]),
        )
        conn.execute(
            """UPDATE memory_episode_inputs SET next_check=NULL,reason='excluded'
            WHERE id IN (SELECT input_id FROM memory_episode_members WHERE delta_id=?)""",
            (delta,),
        )
        conn.execute("DELETE FROM memory_episode_members WHERE delta_id=?", (delta,))
        conn.execute("DELETE FROM memory_conversation_episodes WHERE delta_id=?", (delta,))
        conn.execute("UPDATE memory_summary_deltas SET summary='' WHERE id=?", (delta,))
        _delete_edits(
            conn,
            "summary_delta",
            delta,
            MemorySource("aureus", "memory", "summary_deltas", (delta,)).encode(),
        )
    conn.executemany(
        "DELETE FROM memory_episode_inputs WHERE id=?",
        [(key,) for key in affected_inputs(conn, kind, entry)],
    )


def _delete_summary(conn: sqlite3.Connection, row: sqlite3.Row, now: datetime) -> None:
    entry = row["entry_id"]
    fact = row["kind"] == "summary"
    delta = (
        conn.execute("SELECT delta_id FROM memory_summary_facts WHERE id=?", (entry,)).fetchone()[0]
        if fact
        else entry
    )
    scope = tuple(
        conn.execute(
            "SELECT route,visibility FROM memory_summary_deltas WHERE id=?", (delta,)
        ).fetchone()
    )
    # Candidates can depend on any previous fact supplied for this scope.
    scopes = {scope}
    _remove_episodes(conn, row["kind"], entry)
    _remove_units(conn, entry, fact)
    if fact:
        supports = conn.execute(
            """SELECT route,visibility,locations FROM memory_fact_supports WHERE fact_id=?""",
            (entry,),
        ).fetchall()
        scopes.update((r, v) for r, v, _ in supports)
        conn.executemany(
            "INSERT OR IGNORE INTO memory_support_exclusions VALUES (?)",
            [(message_key((r, v), [json.loads(data)[0][1]]),) for r, v, data in supports],
        )
        drop_fact_links(conn, entry)
        conn.execute("DELETE FROM memory_fact_supports WHERE fact_id=?", (entry,))
        conn.execute("DELETE FROM memory_fact_disputes WHERE fact_id=?", (entry,))
        conn.execute("DELETE FROM memory_fact_versions WHERE fact_id=?", (entry,))
        conn.execute(
            "DELETE FROM memory_fact_candidates WHERE fact_id=?1 OR possible_id=?1", (entry,)
        )
    discard_checkpoints(conn, lambda other: other not in scopes, now, "excluded")
    evidence = {
        item["id"]: json.loads(item["evidence"])[0][1]
        for item in conn.execute(
            "SELECT id,evidence FROM memory_summary_facts WHERE delta_id=?", (delta,)
        )
    }
    if not evidence:
        return
    # A paragraph is derived from all its facts. Keep the parent ID and scope
    # for independent sibling facts, but never retain a paragraph quoting a removed fact.
    conn.execute(
        "INSERT OR IGNORE INTO memory_exclusions VALUES ('summary_delta',?,?,NULL)",
        (delta, message_key(scope, list(evidence.values()))),
    )
    conn.execute("UPDATE memory_summary_deltas SET summary='' WHERE id=?", (delta,))
    _delete_edits(
        conn,
        "summary_delta",
        delta,
        MemorySource("aureus", "memory", "summary_deltas", (delta,)).encode(),
    )
    if not fact:
        refresh_tokens(conn, "summary_delta", delta)
        return
    conn.execute(
        "INSERT INTO memory_exclusions VALUES ('summary',?,?,NULL)",
        (entry, message_key(scope, [evidence[entry]])),
    )
    _delete_edits(conn, "summary", entry, row["source_key"])
    conn.execute("DELETE FROM memory_summary_facts WHERE id=?", (entry,))
    # Retain graph metadata only when independently supported by remaining facts.
    conn.execute(
        """UPDATE memory_summary_deltas SET
        entities=(SELECT json_group_array(e.value) FROM json_each(entities) e
          WHERE EXISTS (SELECT 1 FROM memory_summary_facts f WHERE f.delta_id=?
            AND instr(f.text,e.value)>0)),
        relations=(SELECT json_group_array(json(r.value)) FROM json_each(relations) r
          WHERE EXISTS (SELECT 1 FROM memory_summary_facts f WHERE f.delta_id=?
            AND instr(f.text,r.value ->> '$.subject')>0 AND instr(f.text,r.value ->> '$.object')>0))
        WHERE id=?""",
        (delta, delta, delta),
    )
    refresh_tokens(conn, "summary_delta", delta)


def permanently_remove(
    path: Path,
    targets: Sequence[RemovalTarget],
    now: datetime,
    access: tuple[ScopeCheck, EvidenceCheck] | None,
) -> bool:
    """Validate all targets first, then remove their contents and derived copies together."""
    if not targets or len({(kind, entry) for kind, entry, _ in targets}) != len(targets):
        raise ValueError("请选择不重复的文字记忆。")
    with resource_transaction(path, operation="memory.permanently_remove") as conn:
        rows: list[sqlite3.Row] = []
        for kind, entry, version in targets:
            row = confirmed_resource(conn, kind, entry, version, now, access)
            if row is None:
                return False
            rows.append(row)
        operation = append_removal_operation(
            conn, True, now, [r["original_id"] for r in rows if r["kind"] == "live"]
        )
        for row in rows:
            kind, entry = row["kind"], row["entry_id"]
            if kind in ("summary", "summary_delta"):
                _delete_summary(conn, row, now)
                continue
            key = row["source_key"] or f"timeline:{entry}"
            conn.execute(
                "INSERT INTO memory_exclusions VALUES (?,?,?,?)",
                (kind, entry, key, operation if kind == "live" else None),
            )
            _delete_edits(conn, kind, entry, key)
            _delete_candidates(conn, key)
            if kind == "history":
                _delete_history(conn, row)
            else:
                conn.execute("DELETE FROM memory_index WHERE rowid=?", (entry,))
    return True
