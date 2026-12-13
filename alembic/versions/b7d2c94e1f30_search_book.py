"""Keep the catalog fields that search needs inside mytruyen_search."""
from alembic import op

revision = "b7d2c94e1f30"
down_revision = "fc3496b18a90"
branch_labels = None
depends_on = None

COPY_BOOKS = """
    INSERT INTO mytruyen_search.search_book(book_id,name,slug,author,synopsis,published)
    SELECT b.id, b.name, b.slug, coalesce(a.name,''), coalesce(b.synopsis,''), b.published
    FROM public.book b LEFT JOIN public.author a ON a.id=b.author_id
"""


def upgrade():
    op.execute("""
        CREATE TABLE mytruyen_search.search_book (
            book_id integer PRIMARY KEY REFERENCES public.book(id) ON DELETE CASCADE,
            name text NOT NULL,
            slug text NOT NULL,
            author text NOT NULL,
            synopsis text NOT NULL,
            published boolean NOT NULL
        )
    """)
    # Block writes, not reads, so no change slips between the triggers and the copy.
    op.execute("LOCK TABLE public.book, public.author IN SHARE ROW EXCLUSIVE MODE")
    op.execute("""
        CREATE OR REPLACE FUNCTION mytruyen_search.enqueue_book() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP <> 'DELETE' THEN
                INSERT INTO mytruyen_search.search_book(book_id,name,slug,author,synopsis,published)
                VALUES (NEW.id, NEW.name, NEW.slug,
                        coalesce((SELECT name FROM public.author WHERE id=NEW.author_id),''),
                        coalesce(NEW.synopsis,''), NEW.published)
                ON CONFLICT (book_id) DO UPDATE
                SET name=excluded.name, slug=excluded.slug, author=excluded.author,
                    synopsis=excluded.synopsis, published=excluded.published;
            END IF;
            -- The search service also needs to hear about hidden and deleted books.
            IF TG_OP <> 'INSERT' OR NEW.published THEN
                INSERT INTO mytruyen_search.embedding_outbox(book_id) VALUES (coalesce(NEW.id,OLD.id));
            END IF;
            RETURN NULL;
        END $$
    """)
    op.execute("""
        CREATE OR REPLACE TRIGGER embedding_book_insert AFTER INSERT ON public.book
        FOR EACH ROW EXECUTE FUNCTION mytruyen_search.enqueue_book()
    """)
    op.execute("""
        CREATE OR REPLACE TRIGGER embedding_book_change
        AFTER UPDATE OF published,name,slug,author_id,synopsis ON public.book
        FOR EACH ROW WHEN (ROW(OLD.published,OLD.name,OLD.slug,OLD.author_id,OLD.synopsis)
            IS DISTINCT FROM ROW(NEW.published,NEW.name,NEW.slug,NEW.author_id,NEW.synopsis))
        EXECUTE FUNCTION mytruyen_search.enqueue_book()
    """)
    op.execute("""
        CREATE TRIGGER embedding_book_delete AFTER DELETE ON public.book
        FOR EACH ROW EXECUTE FUNCTION mytruyen_search.enqueue_book()
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION mytruyen_search.enqueue_author_books() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            UPDATE mytruyen_search.search_book s SET author=NEW.name
            FROM public.book b WHERE b.id=s.book_id AND b.author_id=NEW.id;
            INSERT INTO mytruyen_search.embedding_outbox(book_id)
            SELECT id FROM public.book WHERE author_id=NEW.id AND published;
            RETURN NULL;
        END $$
    """)
    op.execute(COPY_BOOKS)
    # Same text as before, so existing embeddings keep their content hash.
    op.execute("""
        CREATE OR REPLACE VIEW mytruyen_search.source_books AS
        SELECT book_id AS id, name || ' ' || author || ' ' || synopsis AS document
        FROM mytruyen_search.search_book WHERE published
    """)


def downgrade():
    op.execute("""
        CREATE OR REPLACE VIEW mytruyen_search.source_books AS
        SELECT b.id, b.name || ' ' || coalesce(a.name,'') || ' ' || coalesce(b.synopsis,'') AS document
        FROM public.book b LEFT JOIN public.author a ON a.id=b.author_id WHERE b.published
    """)
    op.execute("DROP TRIGGER embedding_book_delete ON public.book")
    op.execute("""
        CREATE OR REPLACE FUNCTION mytruyen_search.enqueue_book() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            INSERT INTO mytruyen_search.embedding_outbox(book_id) VALUES (NEW.id);
            RETURN NULL;
        END $$
    """)
    op.execute("""
        CREATE OR REPLACE TRIGGER embedding_book_insert AFTER INSERT ON public.book
        FOR EACH ROW WHEN (NEW.published)
        EXECUTE FUNCTION mytruyen_search.enqueue_book()
    """)
    op.execute("""
        CREATE OR REPLACE TRIGGER embedding_book_change
        AFTER UPDATE OF published,name,author_id,synopsis ON public.book
        FOR EACH ROW WHEN (NEW.published AND
            ROW(OLD.published,OLD.name,OLD.author_id,OLD.synopsis)
            IS DISTINCT FROM ROW(NEW.published,NEW.name,NEW.author_id,NEW.synopsis))
        EXECUTE FUNCTION mytruyen_search.enqueue_book()
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION mytruyen_search.enqueue_author_books() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            INSERT INTO mytruyen_search.embedding_outbox(book_id)
            SELECT id FROM public.book WHERE author_id=NEW.id AND published;
            RETURN NULL;
        END $$
    """)
    op.execute("DROP TABLE mytruyen_search.search_book")
