"""Remember when a refresh token was rotated, so a quick retry is not treated as theft."""

import sqlalchemy as sa
from alembic import op

revision = "f3c8a2d61e47"
down_revision = "b6e40c2d9a13"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "refresh_tokens", sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("refresh_tokens", "rotated_at")
