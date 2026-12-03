"""Publish committed catalog changes through a transactional outbox."""
from alembic import op

revision = "e31f7721a008"
down_revision = "a41452f28000"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE mytruyen_search.embedding_outbox (
            event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            book_id integer NOT NULL,
            priority smallint NOT NULL DEFAULT 1
        )
    """)
    op.execute("""
        CREATE INDEX embedding_outbox_dispatch_idx
        ON mytruyen_search.embedding_outbox(priority DESC, event_id)
    """)
    op.execute("""
        CREATE FUNCTION mytruyen_search.enqueue_book() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            INSERT INTO mytruyen_search.embedding_outbox(book_id) VALUES (NEW.id);
            RETURN NULL;
        END $$
    """)
    op.execute("""
        CREATE TRIGGER embedding_book_insert AFTER INSERT ON public.book
        FOR EACH ROW WHEN (NEW.published)
        EXECUTE FUNCTION mytruyen_search.enqueue_book()
    """)
    op.execute("""
        CREATE TRIGGER embedding_book_change
        AFTER UPDATE OF published,name,author_id,synopsis ON public.book
        FOR EACH ROW WHEN (NEW.published AND
            ROW(OLD.published,OLD.name,OLD.author_id,OLD.synopsis)
            IS DISTINCT FROM ROW(NEW.published,NEW.name,NEW.author_id,NEW.synopsis))
        EXECUTE FUNCTION mytruyen_search.enqueue_book()
    """)
    op.execute("""
        CREATE FUNCTION mytruyen_search.enqueue_author_books() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            INSERT INTO mytruyen_search.embedding_outbox(book_id)
            SELECT id FROM public.book WHERE author_id=NEW.id AND published;
            RETURN NULL;
        END $$
    """)
    op.execute("""
        CREATE TRIGGER embedding_author_change AFTER UPDATE OF name ON public.author
        FOR EACH ROW WHEN (OLD.name IS DISTINCT FROM NEW.name)
        EXECUTE FUNCTION mytruyen_search.enqueue_author_books()
    """)
    op.execute("""
        INSERT INTO mytruyen_search.embedding_outbox(book_id,priority)
        SELECT s.id,0 FROM mytruyen_search.source_books s
        LEFT JOIN mytruyen_search.book_embedding e ON e.book_id=s.id
        WHERE e.content_hash IS DISTINCT FROM md5(s.document)
    """)


def downgrade():
    op.execute("DROP TRIGGER embedding_author_change ON public.author")
    op.execute("DROP TRIGGER embedding_book_change ON public.book")
    op.execute("DROP TRIGGER embedding_book_insert ON public.book")
    op.execute("DROP FUNCTION mytruyen_search.enqueue_author_books()")
    op.execute("DROP FUNCTION mytruyen_search.enqueue_book()")
    op.execute("DROP TABLE mytruyen_search.embedding_outbox")
