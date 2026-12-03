"""表情目录统计读模型。"""

import sqlite3

from .common import join_revisions, table_digest

_REVIEW = """coalesce((SELECT verdict FROM emoji_reviews
    WHERE emoji_reviews.digest = emoji_assets.digest), 'unreviewed')"""
_SENDABLE = f"""is_registered AND NOT is_banned AND {_REVIEW} <> 'rejected' AND NOT EXISTS (
    SELECT 1 FROM emoji_removed WHERE entry_key = 'asset:' || digest)"""
_CATALOG = f"""WITH entries AS (
    SELECT emoji_assets.*, (SELECT min(source_key) FROM emoji_sources source
        WHERE source.digest = emoji_assets.digest) AS source, {_REVIEW} AS review
    FROM emoji_assets
    UNION ALL
    SELECT NULL, coalesce(json_extract(original, '$.description'), ''), '[]',
        coalesce(json_extract(original, '$.is_registered') IN (1, '1', 'True'), 0),
        coalesce(json_extract(original, '$.is_banned') IN (1, '1', 'True'), 0),
        1, max(0, coalesce(CAST(json_extract(original, '$.query_count') AS INTEGER), 0)),
        NULL, NULL, '[]', '[]', NULL, source_key, 'unreviewed'
    FROM emoji_sources WHERE digest IS NULL
), catalog AS (
    SELECT *, EXISTS (SELECT 1 FROM emoji_removed WHERE entry_key =
        coalesce('asset:' || digest, 'source:' || source)) AS is_removed
    FROM entries
)"""


class EmojiStatsReadModel:
    """统计表情目录；口径与 EmojiStore.catalog_counts 一致。"""

    name = "emoji_stats"
    version = 1

    def source_revision(self, conn: sqlite3.Connection) -> str:
        """目录内容或审核/移除状态变化都会改变版本。"""
        return join_revisions(
            table_digest(
                conn,
                "emoji_assets",
                "digest, description, tags, is_registered, is_banned, "
                "collection_count, use_count, first_collected_at, last_used_at, media_type",
            ),
            table_digest(conn, "emoji_sources", "source_key, digest, original"),
            table_digest(conn, "emoji_removed", "entry_key"),
            table_digest(conn, "emoji_reviews", "digest, verdict"),
            table_digest(conn, "emoji_registration_versions", "digest, version"),
        )

    def build(self, conn: sqlite3.Connection, now: float) -> object:
        """只读表情目录表，不打开附件或向量。"""
        del now
        counts = conn.execute(
            f"""{_CATALOG}
            SELECT count(*) AS total,
                count(CASE WHEN is_removed THEN 1 END) AS removed,
                count(CASE WHEN NOT is_removed AND is_banned THEN 1 END) AS banned,
                count(CASE WHEN NOT is_removed AND NOT is_banned AND is_registered
                    THEN 1 END) AS registered,
                count(CASE WHEN NOT is_removed AND NOT is_banned AND NOT is_registered
                    THEN 1 END) AS unregistered
            FROM catalog"""
        ).fetchone()
        assert counts is not None
        formats = conn.execute(
            f"""{_CATALOG}
            SELECT media_type, count(*) AS total FROM catalog
            WHERE media_type IS NOT NULL
            GROUP BY media_type"""
        ).fetchall()
        candidate_count = conn.execute(
            f"""SELECT count(*) FROM emoji_assets
                WHERE {_SENDABLE} AND media_type IS NOT NULL"""
        ).fetchone()
        assert candidate_count is not None
        return {
            "total": int(counts["total"]),
            "removed": int(counts["removed"]),
            "banned": int(counts["banned"]),
            "registered": int(counts["registered"]),
            "unregistered": int(counts["unregistered"]),
            "formats": dict(
                sorted(
                    (str(row["media_type"]).removeprefix("image/"), int(row["total"]))
                    for row in formats
                )
            ),
            "candidate_count": int(candidate_count[0]),
        }
