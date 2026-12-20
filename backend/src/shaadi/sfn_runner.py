"""StepFunctionsRunner: the WorkflowRunner port on AWS Step Functions.

start_* calls StartExecution on the solve or RSVP state machine, naming the
execution after its execution id, and describe calls DescribeExecution (and, for a
failed run whose answer has no error or cause, GetExecutionHistory for its last event). The
state machines run the steps in workflow.py; this runner only starts them and
reports on them, in the same execution record shape as LocalWorkflowRunner:

    Step Functions status                     record status
    RUNNING                                   RUNNING
    SUCCEEDED                                 SUCCEEDED (result: the state machine's output)
    FAILED, TIMED_OUT, ABORTED,
    PENDING_REDRIVE                           FAILED (error: a readable sentence)

The state machine ARNs come from SOLVE_STATE_MACHINE_ARN and RSVP_STATE_MACHINE_ARN.
"""

from __future__ import annotations

import json
import os
from typing import Any

from .ports import EXECUTION_ID, Item, iso, new_execution

STATUS = {
    "RUNNING": "RUNNING",
    "SUCCEEDED": "SUCCEEDED",
    "FAILED": "FAILED",
    "TIMED_OUT": "FAILED",
    "ABORTED": "FAILED",
    "PENDING_REDRIVE": "FAILED",
}


def execution_arn(state_machine_arn: str, name: str) -> str:
    """arn:aws:states:REGION:ACCOUNT:stateMachine:M -> arn:aws:states:REGION:ACCOUNT:execution:M:NAME"""
    return state_machine_arn.replace(":stateMachine:", ":execution:", 1) + ":" + name


def error_text(description: dict[str, Any]) -> str:
    """A readable sentence for a run that did not succeed, from DescribeExecution's answer."""
    status = description.get("status")
    if status == "TIMED_OUT":
        return "The workflow ran out of time before it finished."
    if status == "ABORTED":
        return "The workflow was stopped before it finished."
    cause = description.get("cause")
    if cause:
        try:
            parsed = json.loads(cause)
        except ValueError:
            return str(cause)
        if isinstance(parsed, dict) and parsed.get("errorMessage"):
            return str(parsed["errorMessage"])  # a Lambda step's exception message
        return str(cause)
    error = description.get("error")
    return f"The workflow failed ({error})." if error else "The workflow failed."


def _error_code(exc: Exception) -> str:
    response = getattr(exc, "response", None) or {}
    return str(response.get("Error", {}).get("Code", ""))


class StepFunctionsRunner:
    name = "aws"

    def __init__(self, client: Any, solve_arn: str, rsvp_arn: str) -> None:
        self.client = client
        self.arns = {"solve": solve_arn, "rsvp": rsvp_arn}

    @classmethod
    def from_env(cls) -> StepFunctionsRunner:
        import boto3  # pyright: ignore[reportMissingImports]  # in the Lambda runtime; a dev dependency locally

        solve_arn = os.environ.get("SOLVE_STATE_MACHINE_ARN")
        rsvp_arn = os.environ.get("RSVP_STATE_MACHINE_ARN")
        if not solve_arn or not rsvp_arn:
            raise RuntimeError("WORKFLOW_BACKEND=aws needs SOLVE_STATE_MACHINE_ARN and RSVP_STATE_MACHINE_ARN.")
        endpoint = os.environ.get("AWS_ENDPOINT_URL_SFN") or os.environ.get("AWS_ENDPOINT_URL") or None
        from .dynamo_store import client_config

        return cls(boto3.client("stepfunctions", endpoint_url=endpoint, config=client_config()), solve_arn, rsvp_arn)

    def start_solve(self, event_id: str, options: Item) -> Item:
        return self._start("solve", event_id, options)

    def start_rsvp(self, event_id: str, request: Item) -> Item:
        return self._start("rsvp", event_id, request)

    def _start(self, kind: str, event_id: str, params: Item) -> Item:
        record = new_execution(kind, event_id, params)
        payload = {"executionId": record["executionId"], "eventId": event_id, "kind": kind, "input": params}
        response = self.client.start_execution(
            stateMachineArn=self.arns[kind], name=record["executionId"], input=json.dumps(payload)
        )
        record["startedAt"] = iso(response["startDate"])
        return record

    def describe(self, execution_id: str) -> Item | None:
        match = EXECUTION_ID.fullmatch(execution_id)
        if not match:
            return None
        kind = match.group(1)
        try:
            d = self.client.describe_execution(executionArn=execution_arn(self.arns[kind], execution_id))
        except Exception as exc:
            if _error_code(exc) == "ExecutionDoesNotExist":
                return None
            raise
        payload = json.loads(d.get("input") or "{}")
        status = STATUS.get(d["status"], "FAILED")
        if d["status"] in ("FAILED", "PENDING_REDRIVE") and not (d.get("error") or d.get("cause")):
            d = {**d, **self._failure(execution_arn(self.arns[kind], execution_id))}
        output = d.get("output")
        return {
            "executionId": execution_id,
            "eventId": payload.get("eventId"),
            "kind": kind,
            "status": status,
            "startedAt": iso(d["startDate"]),
            "finishedAt": iso(d["stopDate"]) if d.get("stopDate") else None,
            "input": payload.get("input", {}),
            "result": json.loads(output) if status == "SUCCEEDED" and output else None,
            "error": error_text(d) if status == "FAILED" else None,
        }

    def _failure(self, arn: str) -> dict[str, Any]:
        """error and cause from the execution's last history event, for a DescribeExecution
        answer without them (Step Functions Local leaves them out). Best effort: {} if the
        history cannot be read."""
        try:
            events = self.client.get_execution_history(executionArn=arn, reverseOrder=True, maxResults=1)["events"]
        except Exception:
            return {}
        details = events[0].get("executionFailedEventDetails", {}) if events else {}
        return {k: details[k] for k in ("error", "cause") if details.get(k)}
