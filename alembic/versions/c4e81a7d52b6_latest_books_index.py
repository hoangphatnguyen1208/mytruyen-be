"""Read the latest updated books without sorting the whole catalog."""
from alembic import op

revision = "c4e81a7d52b6"
down_revision = "b7d2c94e1f30"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE INDEX ix_book_latest ON public.book (new_chap_at DESC, id DESC) WHERE published")


def downgrade():
    op.drop_index("ix_book_latest", table_name="book", schema="public")
