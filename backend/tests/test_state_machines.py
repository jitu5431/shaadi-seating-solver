"""The state machines (backend/statemachines/*.asl.json), the template that wires them, and the
local runner all describe the same workflow: ValidateAndPrepare -> SolveAttempts -> SelectBest -> SavePlan.

run_machine() below follows the ASL itself, for the few constructs it uses, and calls the Lambda
handler the template names for each Task. That runs the real definitions and handlers end to end
on this machine, and checks every payload against Step Functions' 256 KB limit.
"""

import importlib
import json
import logging
import re
import traceback
from pathlib import Path
from typing import Any

import pytest
import yaml

from shaadi import api, desk_api, services, workflow
from shaadi.local_runner import LocalWorkflowRunner
from shaadi.memory_store import InMemoryStore
from shaadi.models import load_event
from shaadi.ports import new_execution_id
from shaadi.services import Services
from shaadi.sfn_runner import error_text

# Uses a store, the workflow runners, AWS mocks or HTTP: run with -m integration.
pytestmark = pytest.mark.integration

BACKEND = Path(__file__).resolve().parents[1]
SAMPLE = BACKEND.parent / "data" / "sample_event.json"
MACHINES = {"solve": "solve.asl.json", "rsvp": "repair.asl.json"}
STATE_MACHINE_RESOURCES = {"solve": "SolveStateMachine", "rsvp": "RepairStateMachine"}
PAYLOAD_LIMIT = 256 * 1024  # bytes, Step Functions' limit for a state's input or output
LAMBDA_RETRYABLE = {
    "Lambda.ServiceException",
    "Lambda.AWSLambdaException",
    "Lambda.SdkClientException",
    "Lambda.TooManyRequestsException",
}


class _CfnLoader(yaml.SafeLoader):
    """Reads CloudFormation's short tags (!Ref, !GetAtt, !Sub) as their long forms."""


def _cfn_tag(loader: yaml.SafeLoader, suffix: str, node: yaml.Node) -> dict[str, Any]:
    if isinstance(node, yaml.ScalarNode):
        value: Any = loader.construct_scalar(node)
    elif isinstance(node, yaml.SequenceNode):
        value = loader.construct_sequence(node, deep=True)
    else:
        value = loader.construct_mapping(node, deep=True)  # type: ignore[arg-type]
    if suffix == "GetAtt" and isinstance(value, str):
        value = value.split(".", 1)
    return {"Ref" if suffix == "Ref" else f"Fn::{suffix}": value}


_CfnLoader.add_multi_constructor("!", _cfn_tag)


@pytest.fixture(scope="module")
def template() -> dict[str, Any]:
    return yaml.load((BACKEND / "template.yaml").read_text(), Loader=_CfnLoader)


def machine(kind: str) -> dict[str, Any]:
    return json.loads((BACKEND / "statemachines" / MACHINES[kind]).read_text())


def main_path(definition: dict[str, Any]) -> list[str]:
    """The states from StartAt, following Next until End (Catch targets left out)."""
    names, name = [], definition["StartAt"]
    while True:
        names.append(name)
        state = definition["States"][name]
        if state.get("End"):
            return names
        name = state["Next"]


def tasks(definition: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Every Task state, including the one inside the Map."""
    found = {}
    for name, state in definition["States"].items():
        if state["Type"] == "Task":
            found[name] = state
        elif state["Type"] == "Map":
            found.update(tasks(state["ItemProcessor"]))
    return found


def handler_for(template: dict[str, Any], kind: str, task: dict[str, Any]) -> str:
    """The Handler of the Lambda function a Task invokes, through the template's DefinitionSubstitutions."""
    placeholder = re.fullmatch(r"\$\{(\w+)\}", task["Parameters"]["FunctionName"]).group(1)
    props = template["Resources"][STATE_MACHINE_RESOURCES[kind]]["Properties"]
    function = props["DefinitionSubstitutions"][placeholder]["Fn::GetAtt"]
    assert function[1] == "Arn"
    return template["Resources"][function[0]]["Properties"]["Handler"]


# ---- the definitions ----


@pytest.mark.parametrize("kind", ["solve", "rsvp"])
def test_the_state_machine_has_the_local_runners_steps_in_order(kind):
    definition = machine(kind)
    assert main_path(definition) == list(workflow.STEPS)
    attempts = definition["States"]["SolveAttempts"]
    assert attempts["Type"] == "Map" and attempts["MaxConcurrency"] == 8
    assert attempts["ItemsPath"] == "$.attempts" and attempts["ResultPath"] == "$.results"
    assert attempts["ItemProcessor"]["StartAt"] == workflow.ATTEMPT_STEP
    assert list(attempts["ItemProcessor"]["States"]) == [workflow.ATTEMPT_STEP]
    # The map builds each item as workflow.attempt_items does.
    state = {"kind": kind, "executionId": "x", "eventId": "e", "attempts": [{"attempt": 0}]}
    if kind == "rsvp":
        state.update(baseVersion=1, party={"name": "p", "guests": []})
    assert {k.removesuffix(".$") for k in attempts["ItemSelector"]} == set(workflow.attempt_items(state)[0])


@pytest.mark.parametrize("kind", ["solve", "rsvp"])
def test_every_step_retries_lambda_errors_and_fails_with_a_readable_cause(kind):
    definition = machine(kind)
    failed = definition["States"]["WorkflowFailed"]
    assert failed == {**failed, "Type": "Fail", "ErrorPath": "$.error.Error", "CausePath": "$.error.Cause"}
    for name in workflow.STEPS:
        catch = definition["States"][name]["Catch"]
        assert catch == [{"ErrorEquals": ["States.ALL"], "ResultPath": "$.error", "Next": "WorkflowFailed"}]
    for name, task in tasks(definition).items():
        assert task["Resource"] == "arn:aws:states:::lambda:invoke" and task["OutputPath"] == "$.Payload"
        assert set(task["Retry"][0]["ErrorEquals"]) == LAMBDA_RETRYABLE, name


@pytest.mark.parametrize("kind", ["solve", "rsvp"])
def test_each_task_runs_the_handler_for_its_step(template, kind):
    expected = {
        "ValidateAndPrepare": "shaadi.step_handlers.validate_and_prepare",
        "RunAttempt": "shaadi.step_handlers.run_attempt",
        "SelectBest": "shaadi.step_handlers.select_best",
        "SavePlan": "shaadi.step_handlers.save_plan",
    }
    found = {name: handler_for(template, kind, task) for name, task in tasks(machine(kind)).items()}
    assert found == expected
    props = template["Resources"][STATE_MACHINE_RESOURCES[kind]]["Properties"]
    assert props["Type"] == "STANDARD" and props["DefinitionUri"] == f"statemachines/{MACHINES[kind]}"
    placeholders = set(re.findall(r"\$\{(\w+)\}", json.dumps(machine(kind))))
    assert placeholders == set(props["DefinitionSubstitutions"])


def test_every_api_route_has_its_own_function(template):
    wired = {}
    for name, resource in template["Resources"].items():
        if resource["Type"] != "AWS::Serverless::Function":
            continue
        for event in resource["Properties"].get("Events", {}).values():
            route_key = f"{event['Properties']['Method']} {event['Properties']['Path']}"
            wired[route_key] = resource["Properties"]["Handler"]
    # One function serves all of the seating desk's routes.
    assert wired == {
        key: "shaadi.api.route" if handler.__name__ in vars(desk_api) else f"shaadi.api.{handler.__name__}"
        for key, handler in api.ROUTES.items()
    }


def test_iam_statements_name_their_actions_and_resources(template):
    for name, resource in template["Resources"].items():
        for policy in resource.get("Properties", {}).get("Policies", []):
            assert "DynamoDBCrudPolicy" not in policy, name
            for statement in policy.get("Statement", []):
                actions = statement["Action"] if isinstance(statement["Action"], list) else [statement["Action"]]
                assert all("*" not in a for a in actions), name
                assert statement["Resource"] != "*", name


# ---- the local runner runs the same steps ----


def test_the_local_runner_runs_the_steps_in_the_state_machines_order(caplog):
    store = InMemoryStore()
    store.replace_event("demo", load_event(SAMPLE))
    runner = LocalWorkflowRunner(store, processes=0, background=False, iterations_per_second=20_000)
    with caplog.at_level(logging.INFO, logger="shaadi.local_runner"):
        solve = runner.start_solve("demo", {"attempts": 2, "seconds": 1, "seed": 1})
        rsvp = runner.start_rsvp(
            "demo", {"party": "Sharma family", "size": 5, "ages": [72, 45, 43, 12, 9], "wheelchair": 1, "attempts": 2, "seconds": 1, "seed": 1}
        )
    for record in (solve, rsvp):
        steps = [
            r.stage
            for r in caplog.records
            if r.getMessage() == "workflow step finished" and r.execution_id == record["executionId"]
        ]
        assert [s for s in steps if s != workflow.ATTEMPT_STEP] == list(workflow.STEPS)
        assert steps.count(workflow.ATTEMPT_STEP) == 2
        assert runner.describe(record["executionId"])["status"] == "SUCCEEDED"


# ---- the definitions, run with the real handlers ----


class Failed(Exception):
    def __init__(self, error: str, cause: str) -> None:
        super().__init__(error)
        self.error, self.cause = error, cause


def _lambda(template: dict[str, Any], kind: str, task: dict[str, Any], payload: Any, sizes: list[int]) -> Any:
    """Invoke the handler like Lambda: JSON in, JSON out, an exception becomes {Error, Cause}."""
    module, _, function = handler_for(template, kind, task).rpartition(".")
    handler = getattr(importlib.import_module(module), function)
    body = json.dumps(payload)
    sizes.append(len(body.encode()))
    try:
        result = handler(json.loads(body), None)
    except Exception as exc:
        cause = {"errorMessage": str(exc), "errorType": type(exc).__name__, "stackTrace": traceback.format_tb(exc.__traceback__)}
        raise Failed(type(exc).__name__, json.dumps(cause)) from exc
    out = json.dumps(result)
    sizes.append(len(out.encode()))
    return json.loads(out)


def run_machine(template: dict[str, Any], kind: str, execution_input: dict[str, Any], sizes: list[int]) -> dict[str, Any]:
    """Run the ASL: {"status": "SUCCEEDED", "output": ...} or {"status": "FAILED", "error", "cause"}."""
    definition = machine(kind)
    state, name = execution_input, definition["StartAt"]
    while True:
        spec = definition["States"][name]
        try:
            if spec["Type"] == "Fail":
                return {"status": "FAILED", "error": state["error"]["Error"], "cause": state["error"]["Cause"]}
            if spec["Type"] == "Task":
                output = _lambda(template, kind, spec, state, sizes)
            else:  # the Map: ItemSelector for each item, then its one Task
                inner = spec["ItemProcessor"]["States"][spec["ItemProcessor"]["StartAt"]]
                items = []
                for value in state[spec["ItemsPath"].removeprefix("$.")]:
                    items.append(
                        {
                            key.removesuffix(".$"): value if path == "$$.Map.Item.Value" else state[path.removeprefix("$.")]
                            for key, path in spec["ItemSelector"].items()
                        }
                    )
                output = {**state, spec["ResultPath"].removeprefix("$."): [_lambda(template, kind, inner, i, sizes) for i in items]}
        except Failed as exc:
            catch = spec["Catch"][0]
            state, name = {**state, catch["ResultPath"].removeprefix("$."): {"Error": exc.error, "Cause": exc.cause}}, catch["Next"]
            continue
        if spec.get("End"):
            return {"status": "SUCCEEDED", "output": output}
        state, name = output, spec["Next"]


@pytest.fixture()
def sample_store():
    store = InMemoryStore()
    store.replace_event("demo", load_event(SAMPLE))
    services.use(Services(store=store, runner=LocalWorkflowRunner(store, processes=0, background=False)))
    yield store
    services.use(None)


def _input(kind: str, params: dict[str, Any], event_id: str = "demo") -> dict[str, Any]:
    return {"executionId": new_execution_id(kind), "eventId": event_id, "kind": kind, "input": params}


def test_the_definitions_run_end_to_end_with_the_real_handlers(template, sample_store):
    sizes: list[int] = []
    solve = run_machine(template, "solve", _input("solve", {"attempts": 3, "seconds": 0.5, "seed": 1}), sizes)
    assert solve["status"] == "SUCCEEDED"
    assert solve["output"]["version"] == 1 and len(solve["output"]["attempts"]) == 3
    assert sample_store.latest_plan("demo")["score"] == solve["output"]["score"]

    params = {"party": "Sharma family", "size": 5, "ages": [72, 45, 43, 12, 9], "wheelchair": 1, "attempts": 2, "seconds": 0.5, "seed": 1}
    rsvp = run_machine(template, "rsvp", _input("rsvp", params), sizes)
    assert rsvp["status"] == "SUCCEEDED"
    assert rsvp["output"]["version"] == 2 and rsvp["output"]["protectedMoved"] == 0
    assert len(sample_store.load_event("demo").guests) == 405
    # Plans never travel between states: 400 guests stay far below the 256 KB limit.
    assert max(sizes) < PAYLOAD_LIMIT / 10
    print(f"largest state payload: {max(sizes)} bytes")


def test_an_attempt_returns_only_its_id_score_and_metrics(template, sample_store):
    prepared = workflow.validate_and_prepare(sample_store, _input("solve", {"attempts": 1, "seconds": 0.2, "seed": 3}))
    item = workflow.attempt_items(prepared)[0]
    summary = _lambda(template, "solve", tasks(machine("solve"))["RunAttempt"], item, [])
    assert set(summary) == {"attemptId", "score", "metrics"} and summary["attemptId"] == "attempt-000"
    stored = sample_store.list_attempts(prepared["executionId"])
    assert len(stored) == 1 and len(stored[0]["assignments"]) == 400


@pytest.mark.parametrize(
    ("kind", "event_id", "params", "message"),
    [
        ("solve", "nope", {"attempts": 1, "seconds": 0.1, "seed": 1}, "There is no event 'nope'. Create it with POST /events/nope/seed."),
        (
            "rsvp",
            "demo",
            {"party": "Late", "size": 2, "attempts": 1, "seconds": 0.1, "seed": 1},
            "Event 'demo' has no seating plan yet. Solve it first with POST /events/demo/solve.",
        ),
    ],
)
def test_a_failed_step_ends_in_workflow_failed_with_a_readable_error(template, sample_store, kind, event_id, params, message):
    result = run_machine(template, kind, _input(kind, params, event_id), [])
    assert result["status"] == "FAILED" and result["error"] == "WorkflowError"
    assert error_text({"status": "FAILED", "cause": result["cause"]}) == message


def test_an_unexpected_error_in_a_step_becomes_a_readable_workflow_error(template, sample_store, monkeypatch):
    def broken(*args, **kwargs):
        raise KeyError("attempts")

    monkeypatch.setattr(workflow, "prepare_solve", broken)
    result = run_machine(template, "solve", _input("solve", {"attempts": 1, "seconds": 0.1, "seed": 1}), [])
    assert result["status"] == "FAILED"
    assert error_text({"status": "FAILED", "cause": result["cause"]}) == (
        "The solve workflow stopped on an unexpected error before saving anything. The previous plan is unchanged. The details are in the server logs."
    )
    assert "attempts" not in result["cause"]  # the exception's text stays in the logs
