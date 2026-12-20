"""Run the solve state machine (backend/statemachines/solve.asl.json) in AWS Step Functions
Local, with mocked Lambda responses, to see its states and its failure path on this machine.

    backend/.venv/bin/python scripts/stepfunctions_local.py mocks   # record the mocked responses
    docker compose -f docker-compose.local.yml --profile stepfunctions up -d stepfunctions-local
    backend/.venv/bin/python scripts/stepfunctions_local.py run     # run the two test cases

"mocks" runs the real step functions (workflow.py) on the 400-guest sample in memory and
writes their outputs to local/stepfunctions/MockConfigFile.json as the mocked Lambda
responses: HappyPath (every step succeeds) and NoSuchEvent (ValidateAndPrepare fails).
"run" creates the state machine in Step Functions Local (http://localhost:8083), with the one
change it needs (for_stepfunctions_local), and runs both cases. Nothing here calls AWS: Step
Functions Local runs in Docker, the Lambda responses are mocked, and the credentials are dummies.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASL = ROOT / "backend" / "statemachines" / "solve.asl.json"
MOCKS = ROOT / "local" / "stepfunctions" / "MockConfigFile.json"
ENDPOINT = "http://localhost:8083"
ACCOUNT = "123456789012"  # Step Functions Local's default account
MACHINE = "shaadi-solve"
EXECUTION_ID = "solve-" + "0" * 31 + "1"
FUNCTIONS = {
    "PrepareFunctionArn": "shaadi-step-prepare",
    "AttemptFunctionArn": "shaadi-step-attempt",
    "SelectFunctionArn": "shaadi-step-select",
    "SaveFunctionArn": "shaadi-step-save",
}

os.environ.update(
    AWS_ACCESS_KEY_ID="local",
    AWS_SECRET_ACCESS_KEY="local",
    AWS_DEFAULT_REGION="ap-south-1",
    AWS_CONFIG_FILE=os.devnull,
    AWS_SHARED_CREDENTIALS_FILE=os.devnull,
)
for name in ("AWS_PROFILE", "AWS_SESSION_TOKEN", "AWS_ENDPOINT_URL"):
    os.environ.pop(name, None)


def _lambda_ok(payload: object) -> dict:
    return {"Return": {"StatusCode": 200, "Payload": payload}}


def record_mocks() -> None:
    from shaadi import workflow
    from shaadi.memory_store import InMemoryStore
    from shaadi.models import load_event

    store = InMemoryStore()
    store.replace_event("demo", load_event(ROOT / "data" / "sample_event.json"))
    state = {"executionId": EXECUTION_ID, "eventId": "demo", "kind": "solve", "input": {"attempts": 3, "seconds": 5, "seed": 1}}
    prepared = workflow.validate_and_prepare(store, state)
    summaries = [workflow.run_attempt(store, item) for item in workflow.attempt_items(prepared)]
    selected = workflow.select_best(store, {**prepared, "results": summaries})
    saved = workflow.save_plan(store, selected)
    no_event = "There is no event 'nope'. Create it with POST /events/nope/seed."
    config = {
        "StateMachines": {
            MACHINE: {
                "TestCases": {
                    "HappyPath": {
                        "ValidateAndPrepare": "Prepared",
                        "RunAttempt": "AttemptSummaries",
                        "SelectBest": "Selected",
                        "SavePlan": "Saved",
                    },
                    "NoSuchEvent": {"ValidateAndPrepare": "NoSuchEvent"},
                }
            }
        },
        "MockedResponses": {
            "Prepared": {"0": _lambda_ok(prepared)},
            "AttemptSummaries": {str(i): _lambda_ok(s) for i, s in enumerate(summaries)},
            "Selected": {"0": _lambda_ok(selected)},
            "Saved": {"0": _lambda_ok(saved)},
            "NoSuchEvent": {
                "0": {
                    "Throw": {
                        "Error": "WorkflowError",
                        "Cause": json.dumps({"errorMessage": no_event, "errorType": "WorkflowError", "stackTrace": []}),
                    }
                }
            },
        },
    }
    MOCKS.write_text(json.dumps(config, indent=2) + "\n")
    print(f"Wrote {MOCKS.relative_to(ROOT)}: attempt scores {[s['score'] for s in summaries]}, best {selected['bestAttemptId']}")


def for_stepfunctions_local(definition: dict) -> dict:
    """Step Functions Local (last released in May 2024) rejects the Map fields ItemProcessor
    and ItemSelector as a syntax error; it reads only their older names, Iterator and
    Parameters, which mean the same for an inline Map. AWS reads both; the repo keeps the
    current names."""
    for state in definition["States"].values():
        if state["Type"] == "Map" and "ItemProcessor" in state:
            processor = state.pop("ItemProcessor")
            processor.pop("ProcessorConfig", None)
            state["Iterator"] = processor
            if "ItemSelector" in state:
                state["Parameters"] = state.pop("ItemSelector")
    return definition


def run() -> None:
    import boto3

    from shaadi.ports import new_execution_id
    from shaadi.sfn_runner import StepFunctionsRunner

    sfn = boto3.client("stepfunctions", endpoint_url=ENDPOINT)
    definition = ASL.read_text()
    for placeholder, function in FUNCTIONS.items():
        definition = definition.replace("${%s}" % placeholder, f"arn:aws:lambda:ap-south-1:{ACCOUNT}:function:{function}")
    definition = json.dumps(for_stepfunctions_local(json.loads(definition)))
    arn = f"arn:aws:states:ap-south-1:{ACCOUNT}:stateMachine:{MACHINE}"
    if any(m["stateMachineArn"] == arn for m in sfn.list_state_machines()["stateMachines"]):
        sfn.update_state_machine(stateMachineArn=arn, definition=definition)
    else:
        sfn.create_state_machine(
            name=MACHINE, definition=definition, roleArn=f"arn:aws:iam::{ACCOUNT}:role/DummyRole", type="STANDARD"
        )
    print(f"Step Functions Local at {ENDPOINT}: state machine {MACHINE} from {ASL.relative_to(ROOT)}")
    # The runner that GET /executions/{executionId} uses on AWS, here reading Step Functions Local.
    runner = StepFunctionsRunner(sfn, arn, arn)
    for case, event_id in (("HappyPath", "demo"), ("NoSuchEvent", "nope")):
        name = new_execution_id("solve")
        payload = {"executionId": name, "eventId": event_id, "kind": "solve", "input": {"attempts": 3, "seconds": 5, "seed": 1}}
        execution = sfn.start_execution(stateMachineArn=f"{arn}#{case}", name=name, input=json.dumps(payload))["executionArn"]
        while (record := runner.describe(name))["status"] == "RUNNING":
            time.sleep(0.2)
        events = sfn.get_execution_history(executionArn=execution, maxResults=1000)["events"]
        entered = [e["stateEnteredEventDetails"]["name"] for e in events if "stateEnteredEventDetails" in e]
        print(f"\n{case} ({name}): {record['status']}")
        print("  states entered: " + " -> ".join(entered))
        if record["status"] == "SUCCEEDED":
            output = record["result"]
            print(
                f"  result: version {output['version']}, score {output['score']}, best attempt {output['bestAttempt']}, "
                f"attempt scores {[a['score'] for a in output['attempts']]}"
            )
        else:
            print(f"  error, as GET /executions/{{executionId}} would show it: {record['error']}")


if __name__ == "__main__":
    {"mocks": record_mocks, "run": run}[sys.argv[1] if len(sys.argv) > 1 else "run"]()
