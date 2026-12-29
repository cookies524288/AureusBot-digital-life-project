"""人物自动画像的不可变版本、发布指针与审核记录（D301）。"""

from alembic import op

from aureus.core.migration_schema import POST_BASELINE_OBJECTS

revision = "0009_profile_refresh"
down_revision = "0008_qzone_and_qq_like"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """登记生成版本及最近生效的发布和审核状态。"""
    for key in (
        ("table", "people_profile_refresh_versions"),
        ("table", "people_profile_refresh_events"),
        ("index", "ix_profile_refresh_events_person"),
    ):
        op.execute(POST_BASELINE_OBJECTS[key])


def downgrade() -> None:
    """移除 D301 生成的派生版本与审核记录。"""
    op.execute("DROP TABLE people_profile_refresh_events")
    op.execute("DROP TABLE people_profile_refresh_versions")
