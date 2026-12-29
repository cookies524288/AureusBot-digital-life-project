"""Persistent sources for the directory's effective owner accounts (D455)."""

OWNER_GRANTS_SCHEMA = """CREATE TABLE owner_grants (
    platform TEXT NOT NULL,
    account_id TEXT NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('profile', 'verified', 'internal', 'legacy')),
    PRIMARY KEY (platform, account_id, source)
)"""

# Only on creation, before profile reconciliation. Never replay after revocation.
VERIFIED_OWNER_LINKS = """
INSERT INTO owner_grants (platform, account_id, source)
SELECT DISTINCT a.platform, a.account_id, 'verified'
FROM timeline t JOIN accounts a
  ON a.platform = json_extract(t.metadata, '$.platform')
 AND a.account_id = json_extract(t.metadata, '$.account_id')
JOIN people p ON p.id = a.person_id AND p.kind = 'user'
WHERE t.event_type = 'account_linked' AND t.actor_type = 'user'
  AND t.visibility = 'user_only' AND a.platform = 'qq'
  AND json_type(t.metadata, '$.account_id') = 'text'
"""
