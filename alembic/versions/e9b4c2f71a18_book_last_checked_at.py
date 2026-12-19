"""Add last_checked_at to book to track when a story was last scanned."""

import sqlalchemy as sa
from alembic import op

revision = "e9b4c2f71a18"
down_revision = "d8f3a1c29e04"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "book",
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade():
    op.drop_column("book", "last_checked_at")
