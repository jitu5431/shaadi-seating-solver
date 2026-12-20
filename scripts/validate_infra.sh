#!/usr/bin/env bash
# Validate the AWS side offline: the SAM template (cfn-lint, then sam validate --lint) and
# both state machine definitions (asl-validator). Nothing here calls AWS. The credentials
# are dummies, only so that tools which insist on some can start; SAM CLI telemetry is off.
#
#   scripts/validate_infra.sh
#
# Needs: backend/.venv with requirements-dev.txt (cfn-lint), the SAM CLI, and Node.js (npx).
set -euo pipefail
cd "$(dirname "$0")/../backend"

unset AWS_PROFILE AWS_DEFAULT_PROFILE AWS_SESSION_TOKEN
export SAM_CLI_TELEMETRY=0 AWS_ACCESS_KEY_ID=offline AWS_SECRET_ACCESS_KEY=offline \
  AWS_DEFAULT_REGION=ap-south-1 AWS_REGION=ap-south-1 AWS_CONFIG_FILE=/dev/null \
  AWS_SHARED_CREDENTIALS_FILE=/dev/null AWS_EC2_METADATA_DISABLED=true

echo "== cfn-lint $(.venv/bin/cfn-lint --version | awk '{print $2}') on template.yaml"
.venv/bin/cfn-lint template.yaml
echo "no findings"

echo "== $(sam --version) validate --lint"
PYTHONWARNINGS=ignore sam validate --lint 2>&1 | sed "s|$PWD/||"

echo "== asl-validator 4.0.0 on statemachines/*.asl.json"
npx --yes asl-validator@4.0.0 --json-path statemachines/solve.asl.json --json-path statemachines/repair.asl.json
