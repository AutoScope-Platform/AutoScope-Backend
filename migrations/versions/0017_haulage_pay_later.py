"""Tow jobs can be paid after a truck accepts (pay after) instead of before the search."""

import sqlalchemy as sa
from alembic import op

revision = "c2d94f1a7e60"
down_revision = "a71c4e9b2d05"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "haulage_jobs",
        sa.Column("pay_later", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("haulage_jobs", "pay_later")
