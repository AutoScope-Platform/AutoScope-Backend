"""When a tow company first saw an offered job, so the customer can see who is looking."""

import sqlalchemy as sa
from alembic import op

revision = "a71c4e9b2d05"
down_revision = "f3c8a2d61e47"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("job_offers", sa.Column("seen_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("job_offers", "seen_at")
