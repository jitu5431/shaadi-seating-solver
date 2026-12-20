#!/usr/bin/env bash
# Start DynamoDB Local (docker-compose.local.yml) and create the stack's five tables in it,
# as backend/template.yaml defines them. Safe to run again: existing tables are kept.
#
#   scripts/local_aws_up.sh
#   AWS_ENDPOINT_URL=http://localhost:8000 backend/.venv/bin/python -m pytest backend/tests   # integration tests
#   scripts/sam_local_api.sh                                                                   # the API in sam local
#
# Nothing here calls AWS: the endpoint is DynamoDB Local on this machine, and the
# credentials are dummies that DynamoDB Local accepts.
set -euo pipefail
cd "$(dirname "$0")/.."

docker compose -f docker-compose.local.yml up -d dynamodb-local

unset AWS_PROFILE AWS_DEFAULT_PROFILE AWS_SESSION_TOKEN
export AWS_ENDPOINT_URL=http://localhost:8000 AWS_ACCESS_KEY_ID=local AWS_SECRET_ACCESS_KEY=local \
  AWS_DEFAULT_REGION=ap-south-1 AWS_CONFIG_FILE=/dev/null AWS_SHARED_CREDENTIALS_FILE=/dev/null

backend/.venv/bin/python - <<'PY'
import time

from shaadi.dynamo_store import create_tables, dynamodb_resource, table_names

db = dynamodb_resource()
for _ in range(60):
    try:
        existing = set(db.meta.client.list_tables()["TableNames"])
        break
    except Exception:
        time.sleep(0.5)
else:
    raise SystemExit("DynamoDB Local did not answer on http://localhost:8000.")

wanted = set(table_names().values())
if wanted <= existing:
    print("Tables already in DynamoDB Local:", ", ".join(sorted(wanted)))
else:
    for name in sorted(wanted & existing):  # a partial set: start again
        db.Table(name).delete()
    print("Created in DynamoDB Local:", ", ".join(create_tables(db)))
PY
