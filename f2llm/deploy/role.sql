-- A login for the catalog-search service that can only use mytruyen_search. Run once as the database owner, then
-- set a password and put the DSN in CATALOG_SEARCH_DSN.
DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='catalog_search') THEN
        CREATE ROLE catalog_search LOGIN;
    END IF;
END $$;
GRANT USAGE ON SCHEMA mytruyen_search TO catalog_search;
GRANT SELECT ON mytruyen_search.search_book, mytruyen_search.source_books TO catalog_search;
GRANT SELECT, INSERT, UPDATE ON mytruyen_search.book_embedding TO catalog_search;
GRANT SELECT, DELETE ON mytruyen_search.embedding_outbox TO catalog_search;
