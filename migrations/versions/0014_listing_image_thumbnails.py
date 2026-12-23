"""Add a card-size thumbnail to listing photos."""

import sqlalchemy as sa
from alembic import op

revision = "b6e40c2d9a13"
down_revision = "e2b7c51a9d04"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("listing_images", sa.Column("thumb_key", sa.String(300), nullable=True))


def downgrade() -> None:
    op.drop_column("listing_images", "thumb_key")
