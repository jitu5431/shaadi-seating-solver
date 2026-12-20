"""Choosing the adapters from the environment."""

import boto3
import pytest
from moto import mock_aws

from shaadi import services
from shaadi.dynamo_store import DynamoStore
from shaadi.local_runner import LocalWorkflowRunner
from shaadi.memory_store import InMemoryStore
from shaadi.sfn_runner import StepFunctionsRunner

# Uses a store, the workflow runners, AWS mocks or HTTP: run with -m integration.
pytestmark = pytest.mark.integration


def test_the_defaults_are_memory_and_local():
    s = services.from_env({})
    assert isinstance(s.store, InMemoryStore) and s.store_backend == "memory"
    assert isinstance(s.runner, LocalWorkflowRunner) and s.runner.background
    assert s.runner.store is s.store and s.cors_origin == "*"


def test_inside_lambda_the_defaults_are_dynamodb_and_a_local_runner_that_finishes_first():
    s = services.from_env({"AWS_LAMBDA_FUNCTION_NAME": "shaadi-solve"})
    assert isinstance(s.store, DynamoStore) and s.store_backend == "dynamodb"
    assert isinstance(s.runner, LocalWorkflowRunner) and not s.runner.background


def test_step_functions_and_cors_from_the_environment(monkeypatch):
    with mock_aws():
        client = boto3.client("stepfunctions", region_name="ap-south-1")
        role = "arn:aws:iam::123456789012:role/shaadi-workflows"
        definition = '{"StartAt": "A", "States": {"A": {"Type": "Pass", "End": true}}}'
        arn = client.create_state_machine(name="shaadi-solve", definition=definition, roleArn=role)["stateMachineArn"]
        monkeypatch.setenv("SOLVE_STATE_MACHINE_ARN", arn)
        monkeypatch.setenv("RSVP_STATE_MACHINE_ARN", arn.replace("solve", "rsvp"))
        s = services.from_env(
            {"STORE_BACKEND": "DynamoDB", "WORKFLOW_BACKEND": "aws", "CORS_ALLOW_ORIGIN": "https://example.org"}
        )
    assert isinstance(s.runner, StepFunctionsRunner) and s.runner.name == "aws"
    assert s.cors_origin == "https://example.org"


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({"STORE_BACKEND": "s3"}, "STORE_BACKEND must be memory or dynamodb"),
        ({"WORKFLOW_BACKEND": "cron"}, "WORKFLOW_BACKEND must be local or aws"),
    ],
)
def test_unknown_backends_are_refused(env, message):
    with pytest.raises(ValueError, match=message):
        services.from_env(env)


def test_get_makes_the_services_once_and_use_replaces_them(monkeypatch):
    services.use(None)
    try:
        first = services.get()
        assert services.get() is first
        mine = services.Services(InMemoryStore(), first.runner)
        services.use(mine)
        assert services.get() is mine
    finally:
        services.use(None)
