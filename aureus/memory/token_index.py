"""Port of A_Memorix core/retrieval/sparse_bm25.py, AGPL-3.0.

Use _tokenize_char_ngram with positional bigrams. Preserve separators for exact
phrases. Hex keeps all user characters out of the SQLite MATCH grammar.
"""

import json
import sqlite3
from dataclasses import dataclass
from hashlib import sha256
from unicodedata import normalize

from aureus.common.memory_token_schema import TOKEN_OBJECTS
from aureus.memory.message_boundary import LIVED_SQL, is_knowledge_source, is_non_memory_event

TOKENIZER_REVISION = "d518-v4"
REBUILD_BATCH = 32
_TABLES = {
    "summary": (
        "memory_summary_facts",
        "text",
        "s.superseded_by IS NULL OR (s.superseded_by<>s.id AND EXISTS(SELECT 1 "
        "FROM memory_fact_versions v WHERE v.fact_id=s.id AND v.valid_to IS NOT NULL))",
    ),
    "summary_delta": ("memory_summary_deltas", "summary", "s.summary <> ''"),
    "history": (
        "memory_history",
        "content",
        is_knowledge_source("s.source_key") + " AND s.status='active'",
    ),
    "live": ("memory_index", "content", f"NOT ({is_non_memory_event('event.event_type')})"),
    "candidate": ("memory_candidates", "content", "s.kind IN ('fact','preference')"),
}


@dataclass(frozen=True)
class TokenCoverage:
    """Count processed source rows, including revisions excluded by the effective-text rules."""

    revision: str
    indexed: int
    pending: int
    complete: bool


def normalize_term(text: str) -> str:
    """Use identical NFKC folding for positional postings and queries."""
    return normalize("NFKC", text).casefold()


def graph_initial(character: str) -> str:
    """Reserve a separate namespace for relation seeds, including one-character names."""
    return "g" + character.encode().hex()


def graph_name(name: str) -> str:
    """Keep imported names separate from summary and body text postings."""
    return "n" + name[:2].encode().hex()


def graph_endpoint(key: str) -> str:
    """Find incident relations by their exact endpoint identity, independently of names."""
    return "e" + sha256(key.encode()).hexdigest()


def episode_link(key: str) -> str:
    """Resolve a linked paragraph to its imported episodes without a reverse JSON scan."""
    return "p" + sha256(key.encode()).hexdigest()


def _episode_markers(conn: sqlite3.Connection, entry: int) -> set[str]:
    row = conn.execute(
        """SELECT evidence FROM memory_history
        WHERE id=? AND source_key->>2='episodes'""",
        (entry,),
    ).fetchone()
    if not row:
        return set()
    markers = set()
    for binding in json.loads(row[0]):
        source = binding.get("source")
        if binding.get("kind") == "paragraph" and source and source["table"] == "paragraphs":
            key = [source[k] for k in ("instance", "role", "table", "key")]
            markers.add(episode_link(json.dumps(key, ensure_ascii=False, separators=(",", ":"))))
    return markers


def _graph_markers(conn: sqlite3.Connection, entry: int) -> set[str]:
    if not conn.execute(
        "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='memory_graph_sources'"
    ).fetchone():
        return set()
    row = conn.execute(
        """SELECT g.kind,g.name,g.subject_source,g.object_source
           FROM memory_history h JOIN memory_graph_sources g USING(source_key)
           WHERE h.id=? AND g.status='active'""",
        (entry,),
    ).fetchone()
    if not row:
        return set()
    if row[0] == "entity":
        return {graph_name(normalize_term(row[1].strip()))} if row[1].strip() else set()
    return {graph_endpoint(key) for key in row[2:] if key}


def bigrams(text: str) -> str:
    """Encode exact overlapping pairs as ASCII tokens for the positional index."""
    text = normalize_term(text)
    return " ".join(text[i : i + 2].encode().hex() for i in range(len(text) - 1))


def open_token_index(conn: sqlite3.Connection) -> None:
    """Capture only upper bounds. No source content is read while opening a home."""
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = dict(
            conn.execute(
                "SELECT name, sql FROM sqlite_schema WHERE name IN ('memory_token_fts', "
                "'memory_token_documents','memory_token_coverage','ix_memory_token_generation')"
            )
        )
        for (_, name), sql in TOKEN_OBJECTS.items():
            if name not in existing:
                conn.execute(sql)
        active = dict(conn.execute("SELECT kind, tokenizer FROM memory_token_coverage"))
        if len(existing) == len(TOKEN_OBJECTS) and active == dict.fromkeys(
            _TABLES, TOKENIZER_REVISION
        ):
            return
        generation = conn.execute(
            "SELECT 1+coalesce(max(generation),0) FROM memory_token_documents"
        ).fetchone()[0]
        conn.execute("DELETE FROM memory_token_coverage")
        for kind, (table, _, _) in _TABLES.items():
            upper = conn.execute(
                f"SELECT rowid FROM {table} ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
            conn.execute(
                "INSERT INTO memory_token_coverage VALUES(?,?,?,0,?)",
                (kind, TOKENIZER_REVISION, generation, upper[0] if upper else 0),
            )


def drop_tokens(conn: sqlite3.Connection, kind: str, entry: int) -> None:
    """Withdraw the derived row together with the effective source or its edit."""
    deleted = conn.execute(
        "DELETE FROM memory_token_documents WHERE kind=? AND entry_id=? RETURNING id", (kind, entry)
    ).fetchone()
    if deleted:
        conn.execute("DELETE FROM memory_token_fts WHERE rowid=?", (deleted[0],))


def _effective(conn: sqlite3.Connection, kind: str, entry: int) -> str | None:
    table, content, eligible = _TABLES[kind]
    join = ""
    label = "''"
    if kind == "live":
        join = "JOIN timeline event ON event.id=s.record_id"
        label = (
            f"CASE WHEN edit.edited_content IS NOT NULL AND {LIVED_SQL} "
            "THEN s.actor_label ELSE '' END"
        )
    row = conn.execute(
        f"""SELECT CASE WHEN ({eligible}) AND coalesce(edit.is_enabled,1)
            AND NOT coalesce(edit.is_removed,0) AND NOT coalesce(edit.is_bundle_removed,0)
            THEN coalesce(edit.edited_content,s.{content}) ELSE '' END, {label}
            FROM {table} s {join}
            LEFT JOIN memory_edits edit ON edit.kind=? AND edit.entry_id=s.rowid
            WHERE s.rowid=?""",
        (kind, entry),
    ).fetchone()
    if row is None:
        return None
    text, label = row
    return text + " " + label if text and label else text


def refresh_tokens(conn: sqlite3.Connection, kind: str, entry: int) -> None:
    """Read and publish a revision under the same write lock as the original."""
    if not conn.in_transaction:
        raise RuntimeError("记忆分词投影必须在原件写入事务内更新")
    text = _effective(conn, kind, entry)
    if text is None:
        drop_tokens(conn, kind, entry)
        return
    markers: set[str] = set()
    if kind == "history":
        markers = _episode_markers(conn, entry) if text else _graph_markers(conn, entry)
    if kind == "summary_delta":
        relations = conn.execute(
            "SELECT relations FROM memory_summary_deltas WHERE id=?", (entry,)
        ).fetchone()[0]
        for edge in json.loads(relations):
            for endpoint in (edge["subject"], edge["object"]):
                if name := normalize_term(endpoint.strip()):
                    markers.add(graph_initial(name[0]))
    suffix = " ".join(sorted(markers))
    revision = sha256((text + "\x00" + suffix).encode()).hexdigest()
    generation = conn.execute(
        "SELECT generation FROM memory_token_coverage WHERE kind=?", (kind,)
    ).fetchone()[0]
    old = conn.execute(
        "SELECT text_revision,generation FROM memory_token_documents WHERE kind=? AND entry_id=?",
        (kind, entry),
    ).fetchone()
    if old and tuple(old) == (revision, generation):
        return
    if old:
        drop_tokens(conn, kind, entry)
    identifier = conn.execute(
        "INSERT INTO memory_token_documents(kind,entry_id,text_revision,generation) "
        "VALUES(?,?,?,?)",
        (kind, entry, revision, generation),
    ).lastrowid
    if tokens := (bigrams(text) + " " + suffix).strip():
        conn.execute(
            "INSERT OR REPLACE INTO memory_token_fts(rowid,terms) VALUES(?,?)", (identifier, tokens)
        )


def rebuild_tokens(conn: sqlite3.Connection, limit: int = REBUILD_BATCH) -> int:
    """Resume the bounded background pass, including turns without new timeline rows."""
    remaining = max(0, min(limit, REBUILD_BATCH))
    processed = 0
    for kind, through, upper in conn.execute(
        "SELECT kind,through_id,upper_id FROM memory_token_coverage WHERE through_id<upper_id"
    ).fetchall():
        if not remaining:
            break
        table = _TABLES[kind][0]
        batch = conn.execute(
            f"SELECT rowid FROM {table} WHERE rowid>? AND rowid<=? ORDER BY rowid LIMIT ?",
            (through, upper, remaining),
        ).fetchall()
        for (entry,) in batch:
            refresh_tokens(conn, kind, entry)
        marker = upper if len(batch) < remaining else batch[-1][0]
        conn.execute("UPDATE memory_token_coverage SET through_id=? WHERE kind=?", (marker, kind))
        processed += len(batch)
        remaining -= len(batch)
    if remaining:
        stale = conn.execute(
            """SELECT kind,entry_id FROM memory_token_documents
                WHERE generation < (SELECT generation FROM memory_token_coverage LIMIT 1)
                LIMIT ?""",
            (remaining,),
        ).fetchall()
        for kind, entry in stale:
            drop_tokens(conn, kind, entry)
    return processed


def token_coverage(conn: sqlite3.Connection) -> TokenCoverage:
    """Inspect coverage on demand. Search and startup do not count the legacy backlog."""
    generation = conn.execute("SELECT generation FROM memory_token_coverage LIMIT 1").fetchone()[0]
    indexed = conn.execute(
        "SELECT count(*) FROM memory_token_documents WHERE generation=?", (generation,)
    ).fetchone()[0]
    pending = 0
    for kind, through, upper in conn.execute(
        "SELECT kind,through_id,upper_id FROM memory_token_coverage WHERE through_id<upper_id"
    ):
        table = _TABLES[kind][0]
        pending += conn.execute(
            f"""SELECT count(*) FROM {table} s WHERE rowid>? AND rowid<=?
                AND NOT EXISTS(SELECT 1 FROM memory_token_documents d
                    WHERE d.kind=? AND d.entry_id=s.rowid AND d.generation=?)""",
            (through, upper, kind, generation),
        ).fetchone()[0]
    return TokenCoverage(TOKENIZER_REVISION, indexed, pending, pending == 0)
