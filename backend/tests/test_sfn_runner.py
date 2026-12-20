"""StepFunctionsRunner on moto's Step Functions mock, and on a stub client for the end states."""

import json
from datetime import datetime, timezone

import boto3
import pytest
from moto import mock_aws

from shaadi.ports import EXECUTION_ID
from shaadi.sfn_runner import StepFunctionsRunner, error_text, execution_arn

# Uses a store, the workflow runners, AWS mocks or HTTP: run with -m integration.
pytestmark = pytest.mark.integration

ROLE = "arn:aws:iam::123456789012:role/shaadi-workflows"
PASS = json.dumps({"StartAt": "Done", "States": {"Done": {"Type": "Pass", "End": True}}})
OPTIONS = {"attempts": 4, "seconds": 5, "seed": 1}


@pytest.fixture()
def sfn():
    with mock_aws():
        client = boto3.client("stepfunctions", region_name="ap-south-1")
        solve = client.create_state_machine(name="shaadi-solve", definition=PASS, roleArn=ROLE)["stateMachineArn"]
        rsvp = client.create_state_machine(name="shaadi-rsvp", definition=PASS, roleArn=ROLE)["stateMachineArn"]
        yield client, solve, rsvp


def test_start_names_the_execution_after_its_id_and_passes_the_input(sfn):
    client, solve_arn, rsvp_arn = sfn
    runner = StepFunctionsRunner(client, solve_arn, rsvp_arn)
    record = runner.start_solve("demo", OPTIONS)
    assert EXECUTION_ID.fullmatch(record["executionId"]) and record["executionId"].startswith("solve-")
    assert record["status"] == "RUNNING" and record["startedAt"].endswith("Z")
    arn = execution_arn(solve_arn, record["executionId"])
    sent = json.loads(client.describe_execution(executionArn=arn)["input"])
    assert sent == {"executionId": record["executionId"], "eventId": "demo", "kind": "solve", "input": OPTIONS}

    described = runner.describe(record["executionId"])
    assert described["eventId"] == "demo" and described["kind"] == "solve" and described["input"] == OPTIONS
    assert described["status"] in ("RUNNING", "SUCCEEDED")


def test_rsvp_executions_go_to_the_rsvp_state_machine(sfn):
    client, solve_arn, rsvp_arn = sfn
    runner = StepFunctionsRunner(client, solve_arn, rsvp_arn)
    record = runner.start_rsvp("demo", {"party": "Sharma family", "size": 5})
    executions = client.list_executions(stateMachineArn=rsvp_arn)["executions"]
    assert [e["name"] for e in executions] == [record["executionId"]]


def test_a_stopped_execution_is_failed_with_a_readable_error(sfn):
    client, solve_arn, rsvp_arn = sfn
    runner = StepFunctionsRunner(client, solve_arn, rsvp_arn)
    record = runner.start_solve("demo", OPTIONS)
    client.stop_execution(executionArn=execution_arn(solve_arn, record["executionId"]))
    described = runner.describe(record["executionId"])
    assert described["status"] == "FAILED" and described["result"] is None
    assert described["error"] == "The workflow was stopped before it finished."
    assert described["finishedAt"].endswith("Z")


def test_unknown_and_malformed_execution_ids_are_not_found(sfn):
    runner = StepFunctionsRunner(*sfn)
    assert runner.describe("solve-" + "0" * 32) is None
    assert runner.describe("rsvp-" + "f" * 32) is None
    assert runner.describe("solve-123") is None
    assert runner.describe("../etc/passwd") is None


def test_from_env_reads_the_state_machine_arns(sfn, monkeypatch):
    _, solve_arn, rsvp_arn = sfn
    monkeypatch.delenv("SOLVE_STATE_MACHINE_ARN", raising=False)
    with pytest.raises(RuntimeError, match="SOLVE_STATE_MACHINE_ARN"):
        StepFunctionsRunner.from_env()
    monkeypatch.setenv("SOLVE_STATE_MACHINE_ARN", solve_arn)
    monkeypatch.setenv("RSVP_STATE_MACHINE_ARN", rsvp_arn)
    runner = StepFunctionsRunner.from_env()
    assert runner.describe(runner.start_solve("demo", OPTIONS)["executionId"]) is not None


def test_execution_arns_follow_the_state_machine_arn():
    assert (
        execution_arn("arn:aws:states:ap-south-1:123456789012:stateMachine:shaadi-solve", "solve-1")
        == "arn:aws:states:ap-south-1:123456789012:execution:shaadi-solve:solve-1"
    )


class StubClient:
    """DescribeExecution answers for end states moto does not produce."""

    def __init__(self, **description):
        self.description = description

    def describe_execution(self, executionArn):
        when = datetime(2026, 12, 19, 17, 2, 11, tzinfo=timezone.utc)
        return {"startDate": when, "stopDate": when, "input": json.dumps({"eventId": "demo", "input": OPTIONS}), **self.description}


def _describe(**description):
    runner = StepFunctionsRunner(StubClient(**description), "arn:aws:states:r:1:stateMachine:s", "arn:aws:states:r:1:stateMachine:r")
    return runner.describe("solve-" + "a" * 32)


def test_a_succeeded_execution_returns_the_state_machine_output():
    record = _describe(status="SUCCEEDED", output=json.dumps({"version": 3, "score": 104}))
    assert record == {
        "executionId": "solve-" + "a" * 32,
        "eventId": "demo",
        "kind": "solve",
        "status": "SUCCEEDED",
        "startedAt": "2026-12-19T17:02:11Z",
        "finishedAt": "2026-12-19T17:02:11Z",
        "input": OPTIONS,
        "result": {"version": 3, "score": 104},
        "error": None,
    }


@pytest.mark.parametrize(
    ("description", "error"),
    [
        (
            {"status": "FAILED", "error": "WorkflowError", "cause": json.dumps({"errorMessage": "There is no event 'demo'.", "errorType": "WorkflowError", "stackTrace": ["..."]})},
            "There is no event 'demo'.",
        ),
        ({"status": "FAILED", "error": "States.Runtime", "cause": "An error occurred while executing the state 'Pick'."}, "An error occurred while executing the state 'Pick'."),
        ({"status": "FAILED", "cause": json.dumps(["not", "an", "object"])}, '["not", "an", "object"]'),
        ({"status": "FAILED", "error": "States.TaskFailed"}, "The workflow failed (States.TaskFailed)."),
        ({"status": "FAILED"}, "The workflow failed."),
        ({"status": "TIMED_OUT"}, "The workflow ran out of time before it finished."),
        ({"status": "PENDING_REDRIVE", "error": "States.TaskFailed"}, "The workflow failed (States.TaskFailed)."),
    ],
)
def test_failed_executions_carry_a_readable_error(description, error):
    record = _describe(**description)
    assert record["status"] == "FAILED" and record["result"] is None
    assert record["error"] == error == error_text(description)


def test_a_running_execution_has_no_result_or_error():
    record = _describe(status="RUNNING", stopDate=None)
    assert record["status"] == "RUNNING" and record["finishedAt"] is None
    assert record["result"] is None and record["error"] is None


def test_other_step_functions_errors_are_not_hidden():
    class Denied:
        def describe_execution(self, executionArn):
            error = Exception("AccessDenied")
            error.response = {"Error": {"Code": "AccessDeniedException"}}
            raise error

    runner = StepFunctionsRunner(Denied(), "arn:aws:states:r:1:stateMachine:s", "arn:aws:states:r:1:stateMachine:r")
    with pytest.raises(Exception, match="AccessDenied"):
        runner.describe("solve-" + "b" * 32)


def test_a_failure_without_error_or_cause_is_read_from_the_last_history_event():
    cause = json.dumps({"errorMessage": "There is no event 'nope'.", "errorType": "WorkflowError", "stackTrace": []})

    class LocalStyle(StubClient):  # Step Functions Local's DescribeExecution has no error or cause
        def get_execution_history(self, executionArn, reverseOrder, maxResults):
            assert executionArn.endswith(":execution:s:solve-" + "a" * 32) and reverseOrder and maxResults == 1
            return {"events": [{"type": "ExecutionFailed", "executionFailedEventDetails": {"error": "WorkflowError", "cause": cause}}]}

    runner = StepFunctionsRunner(LocalStyle(status="FAILED"), "arn:aws:states:r:1:stateMachine:s", "arn:aws:states:r:1:stateMachine:r")
    assert runner.describe("solve-" + "a" * 32)["error"] == "There is no event 'nope'."
