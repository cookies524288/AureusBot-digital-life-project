"""QQ response identity shared by FeedbackStore and migration 0031."""

FEEDBACK_RESPONSE_SCHEMA = """CREATE TABLE feedback_responses (
    reply_id INTEGER NOT NULL,
    inbox_id INTEGER NOT NULL,
    feedback_id INTEGER NOT NULL UNIQUE REFERENCES feedback_records(id),
    duplicate_of INTEGER REFERENCES feedback_records(id),
    PRIMARY KEY (reply_id, inbox_id, feedback_id)
) WITHOUT ROWID"""
