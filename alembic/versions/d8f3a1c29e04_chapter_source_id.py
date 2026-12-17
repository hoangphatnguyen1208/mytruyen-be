"""Add source_id to chapter for mapping original source chapter IDs."""

import sqlalchemy as sa
from alembic import op

revision = "d8f3a1c29e04"
down_revision = "c4e81a7d52b6"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("chapter", sa.Column("source_id", sa.BigInteger(), nullable=True))


def downgrade():
    op.drop_column("chapter", "source_id")
