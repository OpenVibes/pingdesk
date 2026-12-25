#!/bin/bash
# Copy the project to a server over SSH, build, run tests inside the image, then (re)start it.
# Usage: server/deploy.sh [ssh-host]   (default: $PINGDESK_HOST or "my-server")
set -euo pipefail
cd "$(dirname "$0")/.."
HOST="${1:-${PINGDESK_HOST:-my-server}}"
DIR="${PINGDESK_DIR:-Desktop/pingdesk}"
ssh "$HOST" "mkdir -p '$DIR/server'"
rsync -az --delete --exclude .git --exclude .venv --exclude __pycache__ --exclude '*.egg-info' --exclude .pytest_cache \
  --exclude server/.env --exclude site/ --exclude brand/ --exclude node_modules/ --exclude dist/ ./ "$HOST:$DIR/"
# Your settings replace the server's; without a local server/.env the server keeps its own.
if [ -f server/.env ]; then ssh "$HOST" "umask 077; cat > '$DIR/server/.env'" < server/.env; fi
ssh "$HOST" bash -s -- "$DIR" "${PINGDESK_PORT:-8650}" <<'REMOTE'
set -euo pipefail
cd ~/"$1/server"
if [ -f .env ]; then set -a; . ./.env; set +a
else echo "No server/.env: running with the defaults (UTC, open to every network the server is in)."; fi
PORT="${PINGDESK_PORT:-$2}"
ADDR="${PINGDESK_BIND:-0.0.0.0}"; [ "$ADDR" != 0.0.0.0 ] || ADDR=127.0.0.1
docker compose build -q
if ! docker run --rm --network none --entrypoint python pingdesk-api -m pytest -q -n 4 -p no:cacheprovider /src/tests > /tmp/pingdesk-tests.log 2>&1; then
  tail -15 /tmp/pingdesk-tests.log; echo "Tests failed, not restarting. See /tmp/pingdesk-tests.log on the server."; exit 1
fi
tail -1 /tmp/pingdesk-tests.log
docker compose up -d 2>&1 | tail -1
want=$(docker image inspect -f '{{.Id}}' pingdesk-api); got=$(docker inspect -f '{{.Image}}' pingdesk-api-1)
[ "$want" = "$got" ] || { echo "The running container isn't the new build."; exit 1; }
for _ in $(seq 1 20); do
  h=$(curl -fsS -m 3 "http://$ADDR:$PORT/api/v1/health" 2>/dev/null || true)
  case "$h" in *pingdesk*) echo "$h"; exit 0;; esac
  sleep 2
done
echo "Pingdesk isn't answering on $ADDR:$PORT (got: $h). See: docker logs pingdesk-api-1"; exit 1
REMOTE
