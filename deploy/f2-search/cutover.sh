set -euo pipefail
r="$HOME/f2-search-20261203"
cd "$HOME/mytruyen-be"
exec 9>"$r/cutover.lock"
flock 9
if test -e docker-compose.override.yml; then
 python3 "$r/app/probe.py" https://backend.mytruyen.online 1
 test "$(docker inspect -f '{{.State.Status}}' meilisearch)" = exited
 exit 0
fi
psql_live() {
 docker exec -i mytruyen-db sh -c 'psql -X -A -t -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
}
coverage() {
 echo 'SELECT count(*), count(*) FILTER (WHERE e.content_hash=md5(s.document)) FROM mytruyen_search.source_books s LEFT JOIN mytruyen_search.book_embedding e ON e.book_id=s.id;' | psql_live
}
read -r total covered < <(coverage | tr '|' ' ')
test "$total" -gt 0
if [[ "${1:-}" != "--while-indexing" ]]; then test "$total" -eq "$covered"; fi
test "$covered" -gt 0
python3 "$r/app/probe.py" http://127.0.0.1:18742 "$covered"
rollback() {
 set +e
 docker update --restart=always meilisearch >/dev/null
 docker start meilisearch >/dev/null
 docker compose run --no-deps --rm mytruyen-be alembic stamp bfc3254d1030
 mv docker-compose.override.yml "$r/failed-override.yml"
 docker compose -f docker-compose.yml up -d --no-deps --pull never mytruyen-be
}
install -m 600 "$r/app/override.yml" docker-compose.override.yml
trap rollback ERR
docker compose up -d --no-deps --pull never mytruyen-be
await_live() {
 for _ in $(seq 1 30); do
   if curl -fsS --max-time 7 'http://127.0.0.1:8000/api/v1/search/embedding?query=truyen&limit=1' -o /dev/null; then return 0; fi
   sleep 2
 done
 return 1
}
await_live
python3 "$r/app/probe.py" https://backend.mytruyen.online "$covered"
docker update --restart=no meilisearch
docker stop meilisearch
python3 "$r/app/probe.py" https://backend.mytruyen.online "$covered"
trap - ERR
docker stop mytruyen-f2-canary
coverage
docker inspect --format '{{.Name}} {{.State.Status}} {{.HostConfig.RestartPolicy.Name}}' meilisearch mytruyen-be mytruyen-db mytruyen-be-f2-ranker-1
docker stats --no-stream --format '{{.Name}} {{.MemUsage}}' mytruyen-be-f2-ranker-1
