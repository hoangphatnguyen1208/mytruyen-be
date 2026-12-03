set -euo pipefail
cd ~/f2-search-20261203
{
cat <<'SQL'
BEGIN;
CREATE TEMP TABLE f2_seed(id integer, digest text, embedding vector(320));
COPY f2_seed FROM STDIN WITH CSV;
SQL
gzip -dc "${1:-seed.csv.gz}"
printf '\\.\n'
cat <<'SQL'
INSERT INTO mytruyen_search.book_embedding(book_id,content_hash,embedding)
SELECT s.id,f.digest,f.embedding FROM f2_seed f JOIN mytruyen_search.source_books s ON s.id=f.id AND md5(s.document)=f.digest
ON CONFLICT(book_id) DO UPDATE SET content_hash=excluded.content_hash,embedding=excluded.embedding;
COMMIT;
ANALYZE mytruyen_search.book_embedding;
SQL
} | docker exec -i mytruyen-db sh -c 'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
