"""Add persistent background jobs and materialized read models (3.144).

Job states:

* ``queued``: waiting for a worker; ``not_before`` is the earliest claim time.
* ``running``: claimed by ``lease_owner`` until ``lease_until``.
* ``succeeded`` / ``failed`` / ``cancelled``: terminal states.

Read model states:

* ``dirty``: the authority changed and a rebuild is pending.
* ``ready``: payload matches ``source_revision`` and ``version``.
* ``failed``: the last build failed; an older payload may still be served as stale.
"""

from alembic import op

revision = "0002_background_jobs_read_models"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the background queue and read model snapshot tables."""
    op.execute(
        """
        CREATE TABLE background_jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL,
            priority INTEGER NOT NULL CHECK (priority BETWEEN 0 AND 2),
            payload TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(payload)),
            unique_key TEXT,
            state TEXT NOT NULL CHECK (
                state IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')
            ),
            attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
            not_before REAL,
            lease_owner TEXT,
            lease_until REAL,
            created_at REAL NOT NULL,
            started_at REAL,
            finished_at REAL,
            last_error TEXT,
            CHECK (state <> 'running' OR (lease_owner IS NOT NULL AND lease_until IS NOT NULL))
        )
        """
    )
    op.execute(
        """
        CREATE UNIQUE INDEX ux_background_jobs_active_unique
        ON background_jobs(unique_key)
        WHERE unique_key IS NOT NULL AND state IN ('queued', 'running')
        """
    )
    op.execute(
        """
        CREATE INDEX ix_background_jobs_claim
        ON background_jobs(state, priority, not_before, id)
        """
    )
    op.execute(
        """
        CREATE INDEX ix_background_jobs_lease
        ON background_jobs(state, lease_until)
        """
    )
    op.execute(
        """
        CREATE TABLE read_models (
            name TEXT PRIMARY KEY,
            version INTEGER NOT NULL CHECK (version > 0),
            payload TEXT CHECK (payload IS NULL OR json_valid(payload)),
            built_at REAL,
            source_revision TEXT,
            status TEXT NOT NULL CHECK (status IN ('dirty', 'ready', 'failed')),
            error TEXT
        )
        """
    )
    op.execute(
        """
        CREATE INDEX ix_read_models_status
        ON read_models(status, name)
        """
    )


def downgrade() -> None:
    """Read models and queued work are user-visible state; do not drop them."""
    raise RuntimeError("background_jobs/read_models 不支持降级")
