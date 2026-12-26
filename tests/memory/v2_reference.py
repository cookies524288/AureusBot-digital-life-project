"""Offline component adapters, no upstream imports or live host.

MaiBot 1.4.8 (GPL-3.0), src/config/official_configs.py,
src/services/memory_flow_service.py and src/maisaka/memory/heuristic_injector.py.
A_Memorix 2.0.0 (AGPL-3.0), src/A_memorix/core/retrieval/sparse_bm25.py and
src/A_memorix/core/utils/summary_importer.py. See the 3.276 inventory for digests.
"""

import json
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime

import jieba

from tests.memory.v2_cases import (
    CHANGE,
    CHARS,
    FIRST,
    LAST,
    ORIGINALS,
    PROBES,
    START,
    Evidence,
    Message,
    windows,
)


@dataclass(frozen=True)
class Defaults:
    enabled: bool = False
    summary: int = 36
    window: int = 20
    interval: int = 180
    new: int = 60
    ttl: int = 300
    limit: int = 3
    chars: int = 900


NATIVE = Defaults()


def can_trigger(last_count: int, last_at: float, count: int, now: float) -> bool:
    if last_count <= 0:
        return True
    if NATIVE.interval > 0 and now - last_at < NATIVE.interval:
        return False
    return count - last_count >= NATIVE.new


def parse_fact_items(raw: str) -> list[dict[str, str]]:
    """_parse_fact_items restricted to the scripted JSON object array."""
    payload = json.loads(raw)
    if not isinstance(payload, list):
        raise ValueError("Expected a fact array")
    items = []
    seen = set()
    for item in payload:
        fact = str(item.get("fact", "")).strip()
        if len(fact) < 4 or fact in seen:
            continue
        seen.add(fact)
        items.append(item)
    return items[:5]


def normalize_summary_facts(raw: list[dict[str, str]]) -> list[tuple[str, str]]:
    """_normalize_summary_facts for text-only inputs."""
    seen: set[str] = set()
    facts = []
    for row in raw:
        key, text = row["fact_id"].strip(), row["text"].strip()
        if not key or not text or key in seen:
            raise ValueError("Invalid or repeated fact")
        seen.add(key)
        facts.append((key, text))
    return facts


def tokenize(text: str) -> list[str]:
    """SparseBM25Index._tokenize in the default Jieba mode."""
    tokens = [t.strip().lower() for t in jieba.cut_for_search(text) if t.strip()]
    tokens.extend(t.lower() for t in re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]{2,}", text))
    return list(dict.fromkeys(tokens))


def match_query(text: str) -> str:
    normalized = tokenize(text)
    informative = [t for t in normalized if not re.fullmatch(r"[\u4e00-\u9fff]", t)]
    tokens = informative or normalized
    return " OR ".join('"' + token.replace('"', '""') + '"' for token in tokens[:64])


@dataclass
class ComponentUsage:
    person: int = 0
    summary: int = 0
    impressions: int = 0
    input_chars: int = 0
    output_chars: int = 0
    written: int = 0


def _write(conn: sqlite3.Connection, item: Evidence, kind: str) -> None:
    assert item.observed is not None
    conn.execute(
        "INSERT INTO docs VALUES (?,?,?,?,?,?)",
        (
            " ".join(tokenize(item.text)),
            item.key,
            item.actor,
            item.observed.isoformat(),
            item.text,
            kind,
        ),
    )


def _ingest(
    conn: sqlite3.Connection, window: tuple[Message, ...], when: datetime, usage: ComponentUsage
) -> None:
    """Confirmed, explicitly targeted replies and one non-overlapping summary per full window."""
    records = {m.key: m for m in window if m.actor != "100" and not m.forwarded}
    for position, reply in enumerate(window):
        if not reply.key.startswith("a-") or reply.target not in records:
            continue
        target = records[reply.target]
        event = ORIGINALS[target.key]
        context = window[max(0, position - 8) : position]
        if event.question and not any(m.key == "q-" + event.key for m in context):
            continue
        usage.person += 1
        usage.input_chars += sum(len(m.text) for m in context) + len(reply.text)
        raw = json.dumps(
            [
                {
                    "fact": event.claim,
                    "evidence_quote": target.text,
                    "evidence_message_id": target.key,
                }
            ],
            ensure_ascii=False,
        )
        usage.output_chars += len(raw)
        for item in parse_fact_items(raw):
            source = records[item["evidence_message_id"]]
            if source.actor == target.actor and item["evidence_quote"] in source.text:
                _write(conn, Evidence(source.key, source.actor, item["fact"], when), "person")
    if len(window) < NATIVE.summary:
        return
    usage.summary += 1
    usage.input_chars += sum(len(m.text) for m in window)
    proposals = [
        {"fact_id": m.key, "text": ORIGINALS[m.key].claim}
        for m in window
        if m.key in ORIGINALS and m.key in records
    ]
    usage.output_chars += len(json.dumps(proposals, ensure_ascii=False))
    for key, text in normalize_summary_facts(proposals):
        _write(conn, Evidence(key, records[key].actor, text, when), "chat")


def reference(
    *, seeded: bool, enabled: bool, limit: int
) -> tuple[dict[str, list[Evidence]], ComponentUsage]:
    """One cold probe per independent question. A scripted impression repeats the query."""
    usage = ComponentUsage()
    result: dict[str, list[Evidence]] = {}
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.execute("""CREATE VIRTUAL TABLE docs USING fts5(
            tokens, key UNINDEXED, actor UNINDEXED, observed UNINDEXED,
            content UNINDEXED, kind UNINDEXED)""")
        transcript: list[Message] = []
        private: list[Message] = []
        for when, at in ((START, FIRST), (CHANGE, LAST)):
            for event in ORIGINALS.values():
                if event.observed != when or event.forwarded:
                    continue
                if event.imported or seeded:
                    _write(
                        conn,
                        Evidence(event.key, event.actor, event.claim, event.observed),
                        "episode" if event.imported else "person",
                    )
                    if event.excluded:
                        conn.execute("DELETE FROM docs WHERE key=?", (event.key,))
                    if event.replaces:
                        conn.execute("DELETE FROM docs WHERE key=?", (event.replaces,))
            for window in windows(when):
                (transcript if len(window) == NATIVE.summary else private).extend(window)
                if not seeded:
                    _ingest(conn, window, when, usage)
            for probe in PROBES:
                if at != probe.at:
                    continue
                hits: list[Evidence] = []
                result[probe.label] = hits
                chat = private if probe.actor == "202" else transcript
                count = len(chat) + 1
                if (
                    not enabled
                    or count < NATIVE.window
                    or not can_trigger(0, 0, count, at.timestamp())
                ):
                    continue
                recent = chat[-(NATIVE.window - 1) :]
                active = {probe.actor, *(m.actor for m in recent)}
                usage.impressions += 1
                usage.input_chars += sum(len(m.text) for m in recent) + len(probe.query)
                usage.output_chars += len(probe.query)
                rows = conn.execute(
                    """SELECT key,actor,content,observed,kind FROM docs
                       WHERE docs MATCH ? ORDER BY bm25(docs),rowid LIMIT ?""",
                    (match_query(probe.query), min(20, limit * 4)),
                )
                seen: set[str] = set()
                for key, actor, text, observed, kind in rows:
                    # Session-less episodes cannot satisfy the injector's chat scope test.
                    if (
                        kind == "episode"
                        or (kind == "person" and actor not in active)
                        or key in seen
                    ):
                        continue
                    seen.add(key)
                    hits.append(Evidence(key, actor, text, datetime.fromisoformat(observed)))
                    if len(hits) >= limit:
                        break
                assert sum(len(hit.text) + 4 for hit in hits) + 180 < CHARS
        if not seeded:
            usage.written = conn.execute(
                "SELECT count(DISTINCT key) FROM docs WHERE kind != 'episode'"
            ).fetchone()[0]
    return result, usage
