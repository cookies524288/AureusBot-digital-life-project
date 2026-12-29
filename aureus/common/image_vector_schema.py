"""Canonical provenance for Inbox-owned image vectors (D526)."""

from sqlite3 import Connection

from .sqlite_script import normalize_sql

IMAGE_VECTOR_OBJECTS = {
    ("table", "inbox_image_vector_meta"): """CREATE TABLE inbox_image_vector_meta (
        vector_id INTEGER PRIMARY KEY REFERENCES inbox_image_vectors(id) ON DELETE CASCADE,
        digest TEXT NOT NULL CHECK(length(digest)=64 AND digest NOT GLOB '*[^0-9a-f]*'),
        fingerprint TEXT NOT NULL CHECK(length(fingerprint)=71
            AND substr(fingerprint,1,7)='sha256:' AND substr(fingerprint,8) NOT GLOB '*[^0-9a-f]*'),
        metadata TEXT NOT NULL CHECK(json_valid(metadata) AND json_type(metadata)='object'),
        binding TEXT NOT NULL CHECK(length(binding)=64 AND binding NOT GLOB '*[^0-9a-f]*'),
        checksum TEXT NOT NULL CHECK(length(checksum)=64 AND checksum NOT GLOB '*[^0-9a-f]*')
    ) STRICT""",
    ("index", "ix_inbox_vector_digest"): """CREATE INDEX ix_inbox_vector_digest
        ON inbox_image_vector_meta(digest,fingerprint,vector_id)""",
    ("index", "ix_inbox_vector_space"): """CREATE INDEX ix_inbox_vector_space
        ON inbox_image_vector_meta(fingerprint,vector_id)""",
}


def open_image_vectors(conn: Connection, *, validate_only: bool = False) -> None:
    """Create missing objects without guessing the provenance of old rows."""
    for (kind, name), sql in IMAGE_VECTOR_OBJECTS.items():
        row = conn.execute(
            "SELECT type,sql FROM sqlite_schema WHERE name=? COLLATE NOCASE", (name,)
        ).fetchone()
        if row is None and not validate_only:
            conn.execute(sql)
        elif row is None or row[0] != kind or normalize_sql(row[1]) != normalize_sql(sql):
            raise ValueError(f"Unexpected {kind} definition for {name}")
