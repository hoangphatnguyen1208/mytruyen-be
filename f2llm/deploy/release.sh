# Executed from the uploaded release directory by GitHub Actions.
set -euo pipefail
service=${1:?}
sha=${2:?}
run=${3:?}
[[ "$sha" =~ ^[0-9a-f]{40}$ && "$run" =~ ^[0-9]+$ ]]
case "$service" in
  mytruyen-be) key=MYTRUYEN_API_IMAGE; prefix="" ;;
  catalog-search) key=CATALOG_SEARCH_IMAGE; prefix=catalog-search- ;;
  *) exit 2 ;;
esac
release=$PWD
image="hoangphat120805/mytruyen-be:$prefix$sha"
cd "$HOME/mytruyen-be"
docker pull "$image"
test "$(docker image inspect -f '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$image")" = "$sha"
exec 8>.release.lock
flock 8
last=$(cat ".$service.run" 2>/dev/null || echo 0)
if (( run < last )); then echo "A newer release is active"; exit 0; fi
backup=$(mktemp -d)
trap 'rm -f "$backup/env" "$backup/compose"; rmdir "$backup"' EXIT
cp -p .env "$backup/env"
cp -p docker-compose.yaml "$backup/compose"
compose_run=$(cat .compose.run 2>/dev/null || echo 0)
rollback() {
  trap - ERR
  cp -p "$backup/env" .env
  cp -p "$backup/compose" docker-compose.yaml
  docker compose -f docker-compose.yaml up -d --no-deps --no-build --pull never "$service"
  exit 1
}
trap rollback ERR
if (( run >= compose_run )); then
  install -m 600 "$release/docker-compose.yaml" .compose.next
  mv .compose.next docker-compose.yaml
fi
python3 - "$key" "$image" <<'PY'
from pathlib import Path
import os, sys
key, image = sys.argv[1:]
path = Path(".env")
rows = [r for r in path.read_bytes().splitlines(keepends=True) if not r.startswith((key+"=").encode())]
tmp = Path(".env.release")
with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as out:
    out.write(b"".join(rows).rstrip(b"\r\n") + b"\n" + f"{key}={image}\n".encode())
os.replace(tmp, path)
PY
compose=(docker compose -f docker-compose.yaml)
"${compose[@]}" config --quiet
"${compose[@]}" up --wait --wait-timeout 120 -d --no-deps --no-build --pull never "$service"
id=$("${compose[@]}" ps -q "$service")
test "$(docker inspect -f '{{.Image}}' "$id")" = "$(docker image inspect -f '{{.Id}}' "$image")"
for _ in $(seq 1 30); do
  if curl -fsS --max-time 5 'http://127.0.0.1:8000/api/v1/search/embedding?query=truyen&limit=1' -o /dev/null; then break; fi
  sleep 2
done
python3 "$release/f2llm/deploy/probe.py" https://backend.mytruyen.online 1
echo "$run" > ".$service.run"
if (( run >= compose_run )); then echo "$run" > .compose.run; fi
trap - ERR
