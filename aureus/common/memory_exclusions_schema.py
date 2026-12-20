"""Identifiers retained after permanent text memory removal (D457)."""

EXCLUSIONS_SCHEMA = """CREATE TABLE memory_exclusions (
    kind TEXT NOT NULL,
    entry_id INTEGER NOT NULL,
    source_key TEXT NOT NULL,
    operation_id INTEGER,
    PRIMARY KEY (kind, entry_id),
    UNIQUE (kind, source_key, entry_id)
)"""

DISABLE_LEGACY = """UPDATE memory_edits SET is_enabled=0, is_removed=0
    WHERE is_removed=1 AND kind IN ('live','summary','summary_delta','history')
    AND (kind!='history' OR EXISTS (
        SELECT 1 FROM memory_history h WHERE h.id=entry_id
        AND json_extract(h.source_key,'$[2]') IN ('paragraphs','fact_claims','episodes')
    ))"""
