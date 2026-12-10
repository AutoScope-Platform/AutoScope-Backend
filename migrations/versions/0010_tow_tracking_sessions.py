"""Add optional dispatch leases and revocable tow tracking sessions."""

import sqlalchemy as sa
from alembic import op

revision = "f1b287c044aa"
down_revision = "3c9e4a7b21d0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "provider_locations",
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("haulage_jobs", sa.Column("tracking_session_id", sa.Uuid(), nullable=True))


def downgrade() -> None:
    op.drop_column("haulage_jobs", "tracking_session_id")
    op.drop_column("provider_locations", "lease_expires_at")
