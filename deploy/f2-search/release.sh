# Install the two images built by CI after the initial catalog switch.
set -euo pipefail
sha=${1:?commit SHA required}
[[ "$sha" =~ ^[0-9a-f]{40}$ ]]
repo=hoangphat120805/mytruyen-be
cd "$HOME/mytruyen-be"
test -s docker-compose.override.yml
api="$repo:$sha"
ranker="$repo:f2-ranker-$sha"
docker pull "$api"
docker pull "$ranker"
for img in "$api" "$ranker"; do
 test "$(docker inspect -f '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$img")" = "$sha"
done
exec 8>.f2-deploy.lock
flock 8
dir=$(mktemp -d)
trap 'rm -f "$dir/previous" "$dir/next" "$dir/probe.py"; rmdir "$dir"' EXIT
cp docker-compose.override.yml "$dir/previous"
docker run --rm --entrypoint cat "$api" /app/deploy/f2-search/probe.py > "$dir/probe.py"
awk -v api="$api" -v ranker="$ranker" '
 /^  [^ ]+:/ {service=$1}
 /^      RABBITMQ_URL:/ && service=="f2-ranker:" {next}
 /^      CATALOG_DSN:/ && service=="f2-ranker:" {print; print "      RABBITMQ_URL: ${RABBITMQ_URL:?}"; mq++; next}
 /^    image:/ && service=="mytruyen-be:" {$0="    image: "api; a++}
 /^    image:/ && service=="f2-ranker:" {$0="    image: "ranker; r++}
 {print}
 END {if(a!=1 || r!=1 || mq!=1) exit 1}
' "$dir/previous" > "$dir/next"
docker compose -f docker-compose.yml -f "$dir/next" config --quiet
docker compose -f docker-compose.yml -f "$dir/next" run --rm -T --no-deps mytruyen-be alembic upgrade head
apply() {
 install -m 600 "$1" .f2-override.next
 mv .f2-override.next docker-compose.override.yml
 docker compose up -d --wait --wait-timeout 90 --no-deps --pull never f2-ranker || return 1
 docker compose up -d --no-deps --pull never mytruyen-be || return 1
 for _ in $(seq 1 30); do
   if curl -fsS --max-time 4 'http://127.0.0.1:8000/api/v1/search/embedding?query=truyen&limit=1' -o /dev/null; then return 0; fi
   sleep 2
 done
 return 1
}
if apply "$dir/next" && python3 "$dir/probe.py" https://backend.mytruyen.online 1; then
 test "$(docker inspect -f '{{.Image}}' mytruyen-be)" = "$(docker image inspect -f '{{.Id}}' "$api")"
else
 apply "$dir/previous"
 exit 1
fi
