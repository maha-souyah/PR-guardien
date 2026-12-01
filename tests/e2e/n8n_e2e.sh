#!/bin/sh
# End-to-end test of the n8n workflow, 100% offline: no GitHub token, no Gemini key.
#   - starts the fake GitHub + Gemini APIs (tests/e2e/mock_services.py)
#   - starts a throw-away n8n in Docker, imports the workflow + 2 fake credentials, publishes it
#   - sends 8 signed webhooks and checks the results (tests/e2e/n8n_e2e_check.py)
# Usage: ./tests/e2e/n8n_e2e.sh          (needs Docker and Python 3.11+)
#        KEEP=1 ./tests/e2e/n8n_e2e.sh   keep n8n running afterwards (http://localhost:5679) to inspect executions
set -e
HERE="$(cd "$(dirname "$0")/../.." && pwd)"   # pr-guardian/
PORT="${N8N_PORT:-5679}"
MOCK_PORT="${MOCK_PORT:-8787}"
NAME=prg-n8n-e2e
IMAGE="${N8N_IMAGE:-docker.n8n.io/n8nio/n8n:latest}"
SECRET=e2e-secret
WORK="$(mktemp -d)"

cleanup() {
  [ -n "$MOCK_PID" ] && kill "$MOCK_PID" 2>/dev/null || true
  if [ -z "$KEEP" ]; then docker rm -f "$NAME" >/dev/null 2>&1 || true; fi
  rm -rf "$WORK"
}
trap cleanup EXIT

echo "1/5 Fake GitHub + Gemini APIs on port $MOCK_PORT"
python3 "$HERE/tests/e2e/mock_services.py" --port "$MOCK_PORT" >/dev/null 2>&1 &
MOCK_PID=$!

echo "2/5 Test copy of the workflow (APIs -> mock, webhook secret set)"
python3 - "$HERE/n8n/pr-guardian.workflow.json" "$WORK" "$MOCK_PORT" "$SECRET" <<'PY'
import json, sys
src, work, port, secret = sys.argv[1:]
w = json.load(open(src))
w["id"] = "PrGuardianE2E001"
for n in w["nodes"]:
    if n["name"] == "Settings":
        for a in n["parameters"]["assignments"]["assignments"]:
            if a["name"] == "github_api":
                a["value"] = f"http://host.docker.internal:{port}"
            if a["name"] == "gemini_api":
                a["value"] = f"http://host.docker.internal:{port}/v1beta"
            if a["name"] == "webhook_secret":
                a["value"] = secret
json.dump(w, open(f"{work}/workflow.json", "w"))
json.dump([
    {"id": "PrgGitHubToken01", "name": "GitHub token (PR Guardian)", "type": "httpHeaderAuth",
     "data": {"name": "Authorization", "value": "Bearer fake-github-token"}},
    {"id": "PrgGeminiApiKey1", "name": "Gemini API key (PR Guardian)", "type": "httpHeaderAuth",
     "data": {"name": "x-goog-api-key", "value": "fake-gemini-key"}},
], open(f"{work}/credentials.json", "w"))
PY

echo "3/5 n8n in Docker on port $PORT"
docker rm -f "$NAME" >/dev/null 2>&1 || true
docker run -d --name "$NAME" -p "$PORT:5678" \
  --add-host=host.docker.internal:host-gateway \
  -e NODE_FUNCTION_ALLOW_BUILTIN=crypto -e N8N_ENCRYPTION_KEY=e2e-only-key -e GENERIC_TIMEZONE=UTC \
  -v "$WORK:/import" "$IMAGE" >/dev/null
wait_ready() {
  i=0
  until curl -sf "http://localhost:$PORT/healthz" >/dev/null 2>&1; do
    i=$((i + 1)); [ $i -gt 90 ] && { echo "n8n did not start"; docker logs "$NAME" | tail -20; exit 1; }
    sleep 1
  done
}
wait_ready

echo "4/5 Import credentials + workflow, publish"
# n8n answers /healthz before its first-start setup is finished: retry each CLI step.
n8n_cli() {
  for attempt in 1 2 3 4 5; do
    out="$(docker exec "$NAME" n8n "$@" 2>&1)" && case "$out" in *rror*) ;; *) echo "    $(echo "$out" | tail -1)"; return 0 ;; esac
    sleep 3
  done
  echo "    n8n $1 failed:"; echo "$out" | tail -5; docker logs "$NAME" 2>&1 | tail -15; exit 1
}
n8n_cli import:credentials --input=/import/credentials.json
n8n_cli import:workflow --input=/import/workflow.json
n8n_cli publish:workflow --id=PrGuardianE2E001
docker restart "$NAME" >/dev/null
wait_ready
# n8n activates published workflows a few seconds after start: wait until the webhook exists (not 404)
i=0
until [ "$(curl -s -o /dev/null -w '%{http_code}' -X POST -H 'Content-Type: application/json' -d '{}' \
        "http://localhost:$PORT/webhook/pr-guardian")" != "404" ]; do
  i=$((i + 1)); [ $i -gt 60 ] && { echo "webhook never registered"; docker logs "$NAME" | tail -20; exit 1; }
  sleep 1
done

echo "5/5 Scenarios"
python3 "$HERE/tests/e2e/n8n_e2e_check.py" --url "http://localhost:$PORT/webhook/pr-guardian" --secret "$SECRET"
status=$?
[ -n "$KEEP" ] && echo "n8n kept running: http://localhost:$PORT (docker rm -f $NAME to stop)"
exit $status
