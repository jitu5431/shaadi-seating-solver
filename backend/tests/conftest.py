"""Shared test setup.

The tests never touch a real AWS account. boto3 gets fake credentials, a fixed region,
no profile and no custom endpoint, and every AWS call runs inside moto's mock.

Integration mode: with AWS_ENDPOINT_URL pointing at DynamoDB Local on this machine
(scripts/local_aws_up.sh starts it on http://localhost:8000), the tests that use the
``dynamodb`` fixture run against DynamoDB Local instead of moto:

    AWS_ENDPOINT_URL=http://localhost:8000 .venv/bin/python -m pytest
"""

import os
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import pytest

DYNAMODB_LOCAL = os.environ.get("AWS_ENDPOINT_URL", "")
if DYNAMODB_LOCAL and urlsplit(DYNAMODB_LOCAL).hostname not in ("localhost", "127.0.0.1"):
    raise RuntimeError(
        f"AWS_ENDPOINT_URL={DYNAMODB_LOCAL} is not on this machine. The tests only run against "
        "moto or DynamoDB Local (http://localhost:8000), never against AWS."
    )

for _name in (
    "AWS_PROFILE",
    "AWS_DEFAULT_PROFILE",
    "AWS_ENDPOINT_URL",
    "AWS_ENDPOINT_URL_DYNAMODB",
    "AWS_ENDPOINT_URL_SFN",
    "AWS_LAMBDA_FUNCTION_NAME",
    "STORE_BACKEND",
    "WORKFLOW_BACKEND",
    "SOLVE_STATE_MACHINE_ARN",
    "RSVP_STATE_MACHINE_ARN",
    "CORS_ALLOW_ORIGIN",
    "GUESTS_TABLE",
    "TABLES_TABLE",
    "RULES_TABLE",
    "PLANS_TABLE",
    "ATTEMPTS_TABLE",
    "DESK_TABLE",
    "MAIL_FROM",
):
    os.environ.pop(_name, None)
os.environ.update(
    {
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "AWS_SESSION_TOKEN": "testing",
        "AWS_DEFAULT_REGION": "ap-south-1",
        "AWS_REGION": "ap-south-1",
        "AWS_CONFIG_FILE": os.devnull,
        "AWS_SHARED_CREDENTIALS_FILE": os.devnull,
        "AWS_EC2_METADATA_DISABLED": "true",
    }
)

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "data" / "sample_event.json"


@pytest.fixture()
def dynamodb(monkeypatch):
    """The stack's tables: in moto's mock, or in integration mode in DynamoDB Local,
    as fresh tables with names of their own that are deleted afterwards."""
    import boto3

    from shaadi.dynamo_store import TABLES, create_tables

    if not DYNAMODB_LOCAL:
        from moto import mock_aws

        with mock_aws():
            db = boto3.resource("dynamodb", region_name="ap-south-1")
            create_tables(db)
            yield db
        return

    prefix = f"test-{uuid.uuid4().hex[:8]}-"
    for env, (default, *_) in TABLES.items():
        monkeypatch.setenv(env, prefix + default)
    db = boto3.resource("dynamodb", region_name="ap-south-1", endpoint_url=DYNAMODB_LOCAL)
    names = create_tables(db)
    try:
        yield db
    finally:
        for name in names:
            db.Table(name).delete()
