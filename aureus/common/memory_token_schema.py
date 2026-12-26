"""D517. A disposable, versioned projection of effective memory text."""

TOKEN_OBJECTS = {
    ("table", "memory_token_documents"): """CREATE TABLE memory_token_documents (
        id INTEGER PRIMARY KEY, kind TEXT NOT NULL, entry_id INTEGER NOT NULL,
        text_revision TEXT NOT NULL, generation INTEGER NOT NULL,
        UNIQUE(kind,entry_id)
    )""",
    ("index", "ix_memory_token_generation"): """CREATE INDEX ix_memory_token_generation
        ON memory_token_documents(generation)""",
    ("table", "memory_token_coverage"): """CREATE TABLE memory_token_coverage (
        kind TEXT PRIMARY KEY, tokenizer TEXT NOT NULL, generation INTEGER NOT NULL,
        through_id INTEGER NOT NULL, upper_id INTEGER NOT NULL
    )""",
    ("table", "memory_token_fts"): """CREATE VIRTUAL TABLE memory_token_fts USING fts5(
        terms, content='', contentless_delete=1, tokenize='ascii'
    )""",
}

# Contentless FTS stores the postings and positions without duplicating private text.
TOKEN_SHADOWS = {
    ("table", f"memory_token_fts_{suffix}"): f"CREATE TABLE 'memory_token_fts_{suffix}'{sql}"
    for suffix, sql in (
        ("data", "(id INTEGER PRIMARY KEY, block BLOB)"),
        ("idx", "(segid, term, pgno, PRIMARY KEY(segid, term)) WITHOUT ROWID"),
        ("docsize", "(id INTEGER PRIMARY KEY, sz BLOB, origin INTEGER)"),
        ("config", "(k PRIMARY KEY, v) WITHOUT ROWID"),
    )
}
