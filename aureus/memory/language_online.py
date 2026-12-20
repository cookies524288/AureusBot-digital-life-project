"""记忆子系统的会话内语言候选、来源和分阶段推断记录。"""

import json
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from itertools import groupby
from sqlite3 import Connection, Row

from aureus.memory.language_matching import JargonStatus, LanguageEntry, normalize
from aureus.memory.learning_workbench_ids import identify as identify_workbench_ids

INFERENCE_THRESHOLDS = (4, 8, 25, 100)
ONLINE_BATCH_SIZE = 16
ONLINE_SCHEMA = """
CREATE TABLE IF NOT EXISTS language_extractions (
    kind TEXT NOT NULL,
    source_key TEXT NOT NULL REFERENCES language_observations(source_key),
    PRIMARY KEY(kind, source_key)
);
CREATE TABLE IF NOT EXISTS language_online_terms (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    scope TEXT NOT NULL,
    text_key TEXT NOT NULL,
    detail TEXT NOT NULL,
    text TEXT NOT NULL,
    UNIQUE(kind, scope, text_key, detail)
);
CREATE TABLE IF NOT EXISTS language_online_evidence (
    term_id INTEGER NOT NULL REFERENCES language_online_terms(id),
    source_key TEXT NOT NULL REFERENCES language_observations(source_key),
    fragment TEXT NOT NULL,
    PRIMARY KEY(term_id, source_key)
);
CREATE TABLE IF NOT EXISTS language_jargon_decisions (
    term_id INTEGER NOT NULL REFERENCES language_online_terms(id),
    evidence_count INTEGER NOT NULL,
    outcome TEXT NOT NULL,
    meaning TEXT NOT NULL,
    PRIMARY KEY(term_id, evidence_count)
);
CREATE TABLE IF NOT EXISTS language_jargon_support (
    term_id INTEGER NOT NULL,
    evidence_count INTEGER NOT NULL,
    source_keys TEXT NOT NULL,
    PRIMARY KEY(term_id, evidence_count),
    FOREIGN KEY(term_id, evidence_count)
        REFERENCES language_jargon_decisions(term_id, evidence_count)
);
"""

type EvidenceCheck = Callable[[str, str, int, Connection], bool]
type ObservationCheck = Callable[[str, int, Connection], bool]


def observed_support(connection: Connection, entry_key: str, check: ObservationCheck) -> int:
    """Count only current originals for a selected historical observation."""
    rows = connection.execute(
        """SELECT source_key, record_id FROM language_evidence
           JOIN language_observations USING(source_key) WHERE entry_id=?""",
        (json.loads(entry_key)[1],),
    )
    return sum(check(key, number, connection) for key, number in rows)


@dataclass(frozen=True)
class JargonInference:
    """一次达到门槛的词条快照，包含此前真实展示过的会话证据。"""

    term_id: int
    text: str
    evidence_count: int
    evidence: tuple[str, ...]
    previous_meaning: str
    source_keys: tuple[str, ...]


def save_online_term(
    connection: Connection,
    kind: str,
    scope: str,
    text: str,
    detail: str,
    sources: Iterable[tuple[str, str]],
    check: EvidenceCheck | None = None,
) -> int | None:
    """按可信会话分别保存候选和本轮展示的来源前缀。"""
    term_id, added = _append_sources(connection, kind, scope, text, detail, dict(sources), check)
    return term_id if added else None


def save_jargon_group(
    connection: Connection,
    scope: str,
    detail: str,
    sources: Mapping[str, tuple[str, str]],
    check: EvidenceCheck | None,
) -> tuple[int, str] | None:
    """Keep the first spelling for storage and the last admitted spelling for inference."""
    spellings = [text for text, _ in sources.values()]
    fragments = {key: fragment for key, (_, fragment) in sources.items()}
    term_id, added = _append_sources(
        connection, "jargon", scope, spellings[0], detail, fragments, check
    )
    if added:
        return term_id, spellings[added - 1]
    # Only freshly extracted matches reach this point. A full set cannot gain another
    # source, but it can still be waiting for a decision after a failed model call.
    judged = connection.execute(
        """SELECT 1 FROM language_jargon_decisions WHERE term_id = ? AND evidence_count = (
               SELECT count(*) FROM language_online_evidence WHERE term_id = ?
           )""",
        (term_id, term_id),
    ).fetchone()
    return None if judged else (term_id, spellings[0])


def _append_sources(
    connection: Connection,
    kind: str,
    scope: str,
    text: str,
    detail: str,
    sources: Mapping[str, str],
    check: EvidenceCheck | None,
) -> tuple[int, int]:
    key = (kind, scope, normalize(text), detail)
    connection.execute(
        "INSERT OR IGNORE INTO language_online_terms VALUES (NULL, ?, ?, ?, ?, ?)",
        (*key, text),
    )
    term_id = connection.execute(
        "SELECT id FROM language_online_terms WHERE (kind, scope, text_key, detail) = (?, ?, ?, ?)",
        key,
    ).fetchone()["id"]
    identify_workbench_ids(connection, kind, (f"online:{term_id}",))
    limit = INFERENCE_THRESHOLDS[-1]
    if check is not None:
        total = connection.execute(
            "SELECT count(*) FROM language_online_evidence WHERE term_id = ?", (term_id,)
        ).fetchone()[0]
        if total + len(sources) > limit:
            # Keep old samples for audit, but let new examples fill vacated places.
            limit += total - len(_current(connection, _evidence(connection, term_id), check))
        if total >= limit:
            return term_id, 0
    added = connection.executemany(
        """INSERT OR IGNORE INTO language_online_evidence
           SELECT ?, ?, ?
           WHERE (SELECT count(*) FROM language_online_evidence WHERE term_id = ?) < ?""",
        ((term_id, key, fragment, term_id, limit) for key, fragment in sources.items()),
    )
    return term_id, added.rowcount


def _current(connection: Connection, rows: Sequence[Row], check: EvidenceCheck | None) -> list[Row]:
    return [
        row
        for row in rows
        if check is None or check(row["scope"], row["source_key"], row["record_id"], connection)
    ]


def support_count(source_keys: str | None, current: set[str], total: int, count: int) -> int:
    """D401. Legacy decisions have no keys and require all originals to remain available."""
    if source_keys is None:
        return count if len(current) == total else 0
    required = set(json.loads(source_keys))
    return len(required) if required <= current else 0


def ready_inferences(
    connection: Connection, terms: Mapping[int, str], check: EvidenceCheck | None
) -> list[JargonInference]:
    """Advance by live examples, using the historical count as an append-only decision ID."""
    attempts: list[JargonInference] = []
    for term_id, text in terms.items():
        rows = _evidence(connection, term_id)
        current = _current(connection, rows, check)
        keys = tuple(row["source_key"] for row in current)
        latest = _latest_decision(connection, term_id, confirmed_only=False)
        previous = _supported(latest, keys, len(rows))
        if not any(previous < threshold <= len(current) for threshold in INFERENCE_THRESHOLDS):
            continue
        confirmed = _latest_decision(connection, term_id)
        meaning = ""
        if confirmed is not None and _supported(confirmed, keys, len(rows)):
            meaning = confirmed["meaning"]
        fragments = tuple(row["fragment"] for row in current[-ONLINE_BATCH_SIZE:])
        attempts.append(JargonInference(term_id, text, len(rows), fragments, meaning, keys))
    return attempts


def _supported(decision: Row | None, keys: Sequence[str], total: int) -> int:
    if decision is None:
        return 0
    return support_count(decision["source_keys"], set(keys), total, decision["evidence_count"])


def _latest_decision(
    connection: Connection, term_id: int, *, confirmed_only: bool = True
) -> Row | None:
    return connection.execute(
        """SELECT evidence_count, outcome, meaning, source_keys FROM language_jargon_decisions
           LEFT JOIN language_jargon_support USING (term_id, evidence_count)
           WHERE term_id = ? AND (NOT ? OR outcome IN ('accepted', 'similar'))
           ORDER BY evidence_count DESC LIMIT 1""",
        (term_id, confirmed_only),
    ).fetchone()


def _evidence(connection: Connection, term_id: int) -> Sequence[Row]:
    return connection.execute(
        """SELECT scope, fragment, record_id, source_key FROM language_online_evidence
           JOIN language_online_terms ON id = term_id
           JOIN language_observations USING (source_key) WHERE term_id = ? ORDER BY record_id""",
        (term_id,),
    ).fetchall()


def jargon_support(
    connection: Connection, term_id: int, check: EvidenceCheck | None
) -> tuple[int, bool]:
    """Return the current count and publication support without loading fragments."""
    rows = connection.execute(
        """SELECT scope, record_id, source_key FROM language_online_evidence
           JOIN language_online_terms ON id = term_id
           JOIN language_observations USING (source_key) WHERE term_id = ?""",
        (term_id,),
    ).fetchall()
    keys = [row["source_key"] for row in _current(connection, rows, check)]
    return len(keys), bool(_supported(_latest_decision(connection, term_id), keys, len(rows)))


def online_entries(
    connection: Connection, kind: str, check: EvidenceCheck | None
) -> Iterator[LanguageEntry]:
    """提供在线候选及可回查的证据；来源会话仅作标签。"""
    rows = connection.execute(
        """SELECT term.id, term.text, term.scope, term.detail, evidence.fragment,
                  observation.source_key, observation.record_id, observation.speaker
           FROM language_online_terms AS term
           JOIN language_online_evidence AS evidence ON evidence.term_id = term.id
           JOIN language_observations AS observation USING (source_key)
           WHERE term.kind = ? ORDER BY term.id, observation.record_id""",
        (kind,),
    )
    current = cache(check) if check else None
    for term_id, group in groupby(rows, key=lambda row: row["id"]):
        originals = list(group)
        first = originals[0]
        # Each online expression is proposed for a single original. Jargon meanings
        # depend on the entire support recorded at inference time (D401, D415).
        evidence = _current(connection, originals, current)
        detail = first["detail"]
        status = None
        if kind == "jargon":
            decision = _latest_decision(connection, term_id)
            if not _supported(decision, [row["source_key"] for row in evidence], len(originals)):
                decision = None
            detail = decision["meaning"] if decision is not None else ""
            status = (
                JargonStatus.CANDIDATE
                if decision is None
                else JargonStatus.CONFIRMED
                if decision["outcome"] == "accepted"
                else JargonStatus.NON_JARGON
            )
        yield LanguageEntry(
            first["text"],
            detail,
            evidence[0]["fragment"] if evidence else "",
            len(evidence),
            tuple(row["record_id"] for row in evidence),
            frozenset(row["speaker"] for row in evidence),
            entry_key=f"online:{term_id}",
            learning_source=first["scope"],
            jargon_status=status,
        )
