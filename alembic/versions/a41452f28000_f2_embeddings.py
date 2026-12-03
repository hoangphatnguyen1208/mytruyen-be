"""Catalog embeddings for semantic search."""
from pathlib import Path

from alembic import op

revision = "a41452f28000"
down_revision = "bfc3254d1030"
branch_labels = None
depends_on = None


def upgrade():
    sql = Path(__file__).resolve().parents[2] / "deploy/f2-search/schema.sql"
    for statement in sql.read_text(encoding="utf8").split(";"):
        if statement.strip():
            op.execute(statement)


def downgrade():
    op.execute("DROP VIEW mytruyen_search.source_books")
    op.execute("DROP TABLE mytruyen_search.book_embedding")
    op.execute("DROP SCHEMA mytruyen_search")
