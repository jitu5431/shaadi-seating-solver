#!/usr/bin/env bash
# Every check in the repository, in order, then a one-screen summary:
#
#   1. Backend unit tests (pytest -m "not integration"): the solver, repair, scoring, validation,
#      models and CLI. Fails under 85% coverage of those modules.
#   2. Backend integration tests (pytest -m integration): the API handlers, the in-memory store,
#      DynamoDB and Step Functions on moto, the workflow runners and the local HTTP server.
#      Fails under 85% coverage of the whole backend package, unit and integration tests together.
#   3. Template and state machines: cfn-lint, sam validate --lint and asl-validator (scripts/validate_infra.sh).
#   4. Frontend unit tests (Vitest), then the type-check and the production build.
#   5. End-to-end tests (Playwright, Chromium) against the local API.
#
#   scripts/test_all.sh              # quiet: a line per step, the summary, and the end of any failing log
#   scripts/test_all.sh --verbose    # also stream every step's output (CI uses this)
#
# Every step runs even after another fails, so the summary shows them all. The exit status is
# non-zero if any step failed. Each step's full output is in test-results/test_all/<step>.log.
# Nothing here calls AWS: the AWS parts run on moto and offline validators, with dummy credentials.
#
# Needs: backend/.venv on Python 3.12 (python3.12 -m venv backend/.venv, then
# backend/.venv/bin/pip install -r backend/requirements-dev.txt from backend/), the SAM CLI, Node.js
# 22.12 or later with frontend/node_modules (npm ci), and Chromium for Playwright
# (cd frontend && npx playwright install chromium).
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LOGS="$ROOT/test-results/test_all"
VERBOSE=0
case "${1:-}" in
  -v | --verbose) VERBOSE=1 ;;
  "") ;;
  *) echo "usage: scripts/test_all.sh [--verbose]" >&2; exit 2 ;;
esac

rm -rf "$LOGS"
mkdir -p "$LOGS"
# Same coverage scope as the unit tests are responsible for (step 1).
DOMAIN_COVERAGE="--cov=shaadi.models --cov=shaadi.config --cov=shaadi.evaluate --cov=shaadi.validation --cov=shaadi.solver --cov=shaadi.repair --cov=shaadi.cli"

# ---- the steps ----

need_backend() {
  if [ ! -x "$ROOT/backend/.venv/bin/python" ]; then
    echo "backend/.venv is missing. From backend/: python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt"
    return 1
  fi
  "$ROOT/backend/.venv/bin/python" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))' || {
    echo "backend/.venv is not Python 3.12 (the Lambda runtime). Recreate it with python3.12 -m venv .venv"
    return 1
  }
}

need_frontend() {
  command -v npm >/dev/null || { echo "Node.js is missing: install Node.js 22.12 or later (frontend/.nvmrc)."; return 1; }
  [ -d "$ROOT/frontend/node_modules" ] || { echo "frontend/node_modules is missing. Run: cd frontend && npm ci"; return 1; }
}

backend_unit() {
  need_backend || return 1
  cd "$ROOT/backend" || return 1
  # shellcheck disable=SC2086  # DOMAIN_COVERAGE is a list of options
  .venv/bin/python -m pytest -m "not integration" $DOMAIN_COVERAGE --cov-report=term --cov-fail-under=85
}

backend_integration() {
  need_backend || return 1
  cd "$ROOT/backend" || return 1
  # --cov-append adds the unit tests' data, so the figure is for both together.
  .venv/bin/python -m pytest -m integration --cov=shaadi --cov-append --cov-report=term-missing --cov-fail-under=85
}

infrastructure() {
  need_backend || return 1
  command -v sam >/dev/null || { echo "The SAM CLI is missing: https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html"; return 1; }
  command -v npx >/dev/null || { echo "Node.js (npx) is missing; asl-validator runs with npx."; return 1; }
  "$ROOT/scripts/validate_infra.sh"
}

frontend_unit() {
  need_frontend || return 1
  cd "$ROOT/frontend" || return 1
  npm test && npm run build
}

end_to_end() {
  need_backend || return 1
  need_frontend || return 1
  cd "$ROOT/frontend" || return 1
  npm run test:e2e
}

# ---- running them ----

STEPS="backend_unit backend_integration infrastructure frontend_unit end_to_end"
title() {
  case "$1" in
    backend_unit) echo "Backend unit tests" ;;
    backend_integration) echo "Backend integration tests" ;;
    infrastructure) echo "Template and state machines" ;;
    frontend_unit) echo "Frontend unit tests and build" ;;
    end_to_end) echo "End-to-end tests (Chromium)" ;;
  esac
}

plain() { sed $'s/\x1b\\[[0-9;]*[A-Za-z]//g' "$1"; }  # the log without colour codes

duration() {
  if [ "$1" -ge 60 ]; then printf '%d min %02d s' $(($1 / 60)) $(($1 % 60)); else printf '%d s' "$1"; fi
}

# What a passing or failing step amounts to, from its log. A step that failed before it
# printed a summary shows the last line of its log instead.
details() {
  local step="$1" log="$LOGS/$1.log" counts coverage scope built last
  last=$(plain "$log" | grep -v '^[[:space:]]*$' | tail -n 1 | sed 's/^[[:space:]]*//' | cut -c 1-160)
  if [ "$2" = FAIL ] && ! plain "$log" | grep -Eq '[0-9]+ (passed|failed)'; then
    echo "${last:-no output}"
    return
  fi
  case "$step" in
    backend_unit | backend_integration)
      counts=$(plain "$log" | grep -E '[0-9]+ (passed|failed)' | tail -n 1 | grep -Eo '[0-9]+ (passed|failed|skipped|errors?)' | paste -sd ',' - | sed 's/,/, /g')
      coverage=$(plain "$log" | grep -Eo 'Total coverage: [0-9.]+%' | tail -n 1 | grep -Eo '[0-9.]+%')
      if [ "$step" = backend_unit ]; then scope="of the solver, repair, scoring, validation and CLI"; else scope="of the whole backend"; fi
      echo "${counts:-no test summary}; coverage ${coverage:-unknown} $scope (minimum 85%)"
      ;;
    infrastructure)
      if [ "$2" = PASS ]; then echo "cfn-lint, sam validate --lint and asl-validator: no findings"; else echo "$last"; fi
      ;;
    frontend_unit)
      counts=$(plain "$log" | grep -E '^ +Tests +' | tail -n 1 | grep -Eo '[0-9]+ (passed|failed|skipped)' | paste -sd ',' - | sed 's/,/, /g')
      if plain "$log" | grep -q 'built in'; then built="type-check and build OK"; else built="no build"; fi
      echo "${counts:-no test summary}; $built"
      ;;
    end_to_end)
      counts=$(plain "$log" | grep -E '^ +[0-9]+ (passed|failed|skipped|flaky|did not run)' | sed -E 's/^ +//; s/ \(.*\)$//')
      counts=$({ echo "$counts" | grep passed; echo "$counts" | grep -v passed; } | grep . | paste -sd ',' - | sed 's/,/, /g')
      echo "${counts:-no test summary}"
      ;;
  esac
}

STARTED=$SECONDS
RESULTS=""
FAILED=0
n=0
for step in $STEPS; do
  n=$((n + 1))
  log="$LOGS/$step.log"
  printf '\n==> %d. %s\n' "$n" "$(title "$step")"
  begin=$SECONDS
  if [ "$VERBOSE" = 1 ]; then
    ( "$step" ) 2>&1 | tee "$log"
    status=${PIPESTATUS[0]}
  else
    ( "$step" ) >"$log" 2>&1
    status=$?
  fi
  took=$((SECONDS - begin))
  if [ "$status" -eq 0 ]; then result=PASS; else result=FAIL; FAILED=$((FAILED + 1)); fi
  printf '    %s in %s\n' "$result" "$(duration "$took")"
  if [ "$result" = FAIL ] && [ "$VERBOSE" = 0 ]; then
    echo "    The end of its log ($log):"
    plain "$log" | tail -n 30 | sed 's/^/    | /'
  fi
  RESULTS="$RESULTS$result|$n. $(title "$step")|$(details "$step" "$result")|$(duration "$took")
"
done

# ---- the summary ----

python_version=$("$ROOT/backend/.venv/bin/python" -c 'import platform; print(platform.python_version())' 2>/dev/null || echo "?")
node_version=$(node --version 2>/dev/null || echo "?")
sam_version=$(sam --version 2>/dev/null | grep -Eo '[0-9]+\.[0-9]+\.[0-9]+' || echo "?")
line=$(printf '%.0s-' $(seq 1 100))
echo
echo "$line"
echo "Shaadi Seating Solver: every check    Python $python_version, Node $node_version, SAM CLI $sam_version"
echo "$line"
printf '%s' "$RESULTS" | while IFS='|' read -r result name detail took; do
  printf ' %-4s  %-60s %12s\n' "$result" "$name" "$took"
  printf '       %s\n' "$detail"
done
echo "$line"
total=$(duration $((SECONDS - STARTED)))
if [ "$FAILED" -eq 0 ]; then
  echo "All 5 steps passed in $total. Logs: test-results/test_all/"
else
  echo "$FAILED of 5 steps FAILED ($total). Logs: test-results/test_all/"
fi
exit $((FAILED > 0))
