"""Shared test setup.

The tests never touch a real AWS account. boto3 gets fake credentials, a fixed region,
no profile and no custom endpoint, and every AWS call runs inside moto's mock.
"""

import os
from pathlib import Path

import pytest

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
def moto_db():
    """A mocked DynamoDB with the stack's five tables."""
    import boto3
    from moto import mock_aws

    from shaadi.dynamo_store import create_tables

    with mock_aws():
        db = boto3.resource("dynamodb", region_name="ap-south-1")
        create_tables(db)
        yield db
