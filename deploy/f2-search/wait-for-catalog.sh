set -euo pipefail
r="$HOME/f2-search-20261203"
while true; do
 pending=$(docker exec -i mytruyen-db sh -c 'psql -X -A -t -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
SELECT count(*) FROM mytruyen_search.source_books s LEFT JOIN mytruyen_search.book_embedding e ON e.book_id=s.id WHERE e.content_hash IS DISTINCT FROM md5(s.document);
SQL
 )
 if [ "$pending" = 0 ]; then exec bash "$r/app/cutover.sh"; fi
 sleep 45
done
