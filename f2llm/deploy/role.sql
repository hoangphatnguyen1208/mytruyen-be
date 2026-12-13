-- A login for f2-ranker that can only use mytruyen_search. Run once as the database owner, then
-- set a password and put the DSN in F2_CATALOG_DSN.
DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='f2_ranker') THEN
        CREATE ROLE f2_ranker LOGIN;
    END IF;
END $$;
GRANT USAGE ON SCHEMA mytruyen_search TO f2_ranker;
GRANT SELECT ON mytruyen_search.search_book, mytruyen_search.source_books TO f2_ranker;
GRANT SELECT, INSERT, UPDATE ON mytruyen_search.book_embedding TO f2_ranker;
GRANT SELECT, DELETE ON mytruyen_search.embedding_outbox TO f2_ranker;
