"""Index unpublished books for exact catalog ranking."""
from alembic import op

revision = "fc3496b18a90"
down_revision = "e31f7721a008"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE INDEX ix_book_hidden_id ON public.book (id) WHERE published IS NOT TRUE")


def downgrade():
    op.drop_index("ix_book_hidden_id", table_name="book", schema="public")
