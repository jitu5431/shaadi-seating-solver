#!/usr/bin/env bash
# One recorded run of the Path A demonstration (docs/DEMO_CHECKLIST.md), against the SAM CLI's
# local API and DynamoDB Local:
#
#   1. reset the demo event in DynamoDB Local (scripts/reset_demo.py),
#   2. check the local API is up and backed by DynamoDB Local, with 400 guests and no plan,
#   3. drive the real UI through the twelve demo steps (frontend/e2e-demo, Playwright),
#   4. check the records the run left in DynamoDB Local (scripts/check_demo_records.py).
#
#   scripts/local_aws_up.sh && scripts/sam_local_api.sh    # first, in another terminal
#   scripts/demo_run.sh run-1                              # writes docs/demo-runs/run-1.json
#
# The page is served at http://localhost:5173 for the run, so nothing else may use that port.
# Touches no AWS account: the reset and the check refuse any endpoint but DynamoDB Local.
set -euo pipefail
cd "$(dirname "$0")/.."

label="${1:?usage: scripts/demo_run.sh <label>   e.g. run-1}"
api="${SHAADI_API_URL:-http://127.0.0.1:3000}"
dynamodb="${DYNAMODB_LOCAL_URL:-http://127.0.0.1:8000}"
event="${DEMO_EVENT:-demo}"
out="$PWD/docs/demo-runs/$label.json"
python=backend/.venv/bin/python
mkdir -p docs/demo-runs

echo "== 1. Reset event '$event' in DynamoDB Local ($dynamodb)"
"$python" scripts/reset_demo.py --endpoint-url "$dynamodb" --event "$event"

echo "== 2. The local API ($api)"
curl -fsS -m 60 "$api/health" | "$python" -c '
import json, sys
health = json.load(sys.stdin)
print("   health:", health["status"], "| store", health["store"], "| workflow", health["workflow"], "| access", health["access"])
if health["store"] != "dynamodb":
    sys.exit("The API is not using DynamoDB: start it with scripts/sam_local_api.sh, not the in-memory dev server.")'
curl -fsS -m 60 "$api/events/$event" | "$python" -c '
import json, sys
counts = json.load(sys.stdin)["counts"]
print("   event:", counts)
if counts["guests"] != 400:
    sys.exit("The event does not have the 400 sample guests.")'
status="$(curl -s -o /dev/null -w '%{http_code}' -m 60 "$api/events/$event/plans/latest")"
echo "   latest plan: HTTP $status (404: no plan yet)"
[[ "$status" == 404 ]] || { echo "The event already has a plan." >&2; exit 1; }

echo "== 3. The twelve demo steps in the browser"
(cd frontend && DEMO_RUN_OUT="$out" DEMO_EVENT="$event" SHAADI_API_URL="$api" \
  npx playwright test -c playwright.demo.config.ts demo-run)

echo "== 4. The records in DynamoDB Local"
"$python" scripts/check_demo_records.py --endpoint-url "$dynamodb" "$out"
echo "Run '$label' passed: $out"
