CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS mytruyen_search;
CREATE TABLE IF NOT EXISTS mytruyen_search.book_embedding (
 book_id integer PRIMARY KEY REFERENCES public.book(id) ON DELETE CASCADE,
 content_hash text NOT NULL,
 embedding vector(320) NOT NULL
);
COMMENT ON TABLE mytruyen_search.book_embedding IS 'F2LLM-v2-80M ONNX INT8, normalized final EOS, 3072 tokens';
CREATE OR REPLACE VIEW mytruyen_search.source_books AS
 SELECT b.id, b.name || ' ' || coalesce(a.name,'') || ' ' || coalesce(b.synopsis,'') AS document
 FROM public.book b LEFT JOIN public.author a ON a.id=b.author_id WHERE b.published;
