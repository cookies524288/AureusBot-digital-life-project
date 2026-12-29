"""为身体样本增加社交电量、昼夜活力和全局无聊值（D338）。"""

from alembic import op

revision = "0012_body_vital_signs"
down_revision = "0011_session_learning_switch"
branch_labels = None
depends_on = None

_COLUMNS = ("social_battery", "circadian_vitality", "global_boredom")


def upgrade() -> None:
    """新增可空读数列，历史样本保持原样。"""
    for column in _COLUMNS:
        op.execute(f"ALTER TABLE body_samples ADD COLUMN {column} REAL")


def downgrade() -> None:
    """移除 D338 新增的三列。"""
    for column in reversed(_COLUMNS):
        op.execute(f"ALTER TABLE body_samples DROP COLUMN {column}")
