#!/usr/bin/env bash
# Serve the HTTP API on http://127.0.0.1:3000 with the real Lambda handlers in sam local
# (Docker), against DynamoDB Local. Start DynamoDB Local first: scripts/local_aws_up.sh.
#
# backend/env.local.json points every function at DynamoDB Local and its tables (sam local
# turns !Ref GuestsTable into the logical id, not the table name), and runs the workflows
# with the local runner inside the function (Step Functions itself only runs on AWS).
# Nothing here calls AWS: the credentials are dummies and SAM CLI telemetry is off.
set -euo pipefail
cd "$(dirname "$0")/../backend"

unset AWS_PROFILE AWS_DEFAULT_PROFILE AWS_SESSION_TOKEN
export SAM_CLI_TELEMETRY=0 AWS_ACCESS_KEY_ID=local AWS_SECRET_ACCESS_KEY=local \
  AWS_DEFAULT_REGION=ap-south-1 AWS_REGION=ap-south-1 AWS_CONFIG_FILE=/dev/null \
  AWS_SHARED_CREDENTIALS_FILE=/dev/null AWS_EC2_METADATA_DISABLED=true PYTHONWARNINGS=ignore

# SAM CLI finds Docker through DOCKER_HOST; Docker Desktop names its socket only in the
# docker CLI's context.
if [[ -z "${DOCKER_HOST:-}" ]]; then
  DOCKER_HOST="$(docker context inspect --format '{{.Endpoints.docker.Host}}')"
  export DOCKER_HOST
fi

# --template template.yaml: the source template and code (src/), never an old sam build.
exec sam local start-api --template template.yaml --env-vars env.local.json --docker-network shaadi-local \
  --host 127.0.0.1 --port 3000 --warm-containers LAZY "$@"
