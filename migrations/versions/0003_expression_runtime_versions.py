"""Add versioned expression index snapshots and the active-version pointer (D284).

The legacy ``expression_runtime_vectors`` table is intentionally kept.  Existing
rows are copied into version 1 so a migrated database keeps its current index;
new code only writes the version tables.
"""

from alembic import op

revision = "0003_expression_runtime_versions"
down_revision = "0002_background_jobs_read_models"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create version storage and seed the current legacy rows as version 1."""
    op.execute(
        """
        CREATE TABLE expression_runtime_versions (
            space TEXT NOT NULL,
            version INTEGER NOT NULL,
            base_version INTEGER,
            state TEXT NOT NULL CHECK (state IN ('staging', 'published')),
            dimension INTEGER,
            PRIMARY KEY (space, version)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE expression_runtime_version_vectors (
            space TEXT NOT NULL,
            version INTEGER NOT NULL,
            entry_key TEXT NOT NULL,
            fingerprint TEXT NOT NULL,
            vector TEXT NOT NULL,
            dimension INTEGER NOT NULL,
            cluster INTEGER NOT NULL,
            PRIMARY KEY (space, version, entry_key)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE expression_runtime_version_deletions (
            space TEXT NOT NULL,
            version INTEGER NOT NULL,
            entry_key TEXT NOT NULL,
            PRIMARY KEY (space, version, entry_key)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE expression_runtime_active_versions (
            space TEXT PRIMARY KEY,
            version INTEGER NOT NULL
        )
        """
    )
    op.execute(
        """
        INSERT OR IGNORE INTO expression_runtime_versions
            (space, version, base_version, state, dimension)
        SELECT space, 1, NULL, 'published', MAX(dimension)
        FROM expression_runtime_vectors
        GROUP BY space
        """
    )
    op.execute(
        """
        INSERT OR IGNORE INTO expression_runtime_version_vectors
            (space, version, entry_key, fingerprint, vector, dimension, cluster)
        SELECT space, 1, entry_key, fingerprint, vector, dimension, cluster
        FROM expression_runtime_vectors
        """
    )
    op.execute(
        """
        INSERT OR IGNORE INTO expression_runtime_active_versions (space, version)
        SELECT space, 1
        FROM expression_runtime_versions
        WHERE version = 1 AND state = 'published'
        """
    )


def downgrade() -> None:
    """The version tables are derived data, but downgrading is not supported."""
    raise RuntimeError("expression_runtime_versions 不支持降级")
