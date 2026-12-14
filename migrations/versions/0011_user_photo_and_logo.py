"""Add a profile photo and a business logo to user accounts."""

import sqlalchemy as sa
from alembic import op

revision = "7d3a51c9e2b4"
down_revision = "f1b287c044aa"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("photo_key", sa.String(300), nullable=True))
    op.add_column("users", sa.Column("logo_key", sa.String(300), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "logo_key")
    op.drop_column("users", "photo_key")
