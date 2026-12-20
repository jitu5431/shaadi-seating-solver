"""End to end over HTTP, against a running API. Skipped unless SHAADI_API_URL is set, e.g.:

    scripts/local_aws_up.sh && scripts/sam_local_api.sh       # sam local + DynamoDB Local
    SHAADI_API_URL=http://127.0.0.1:3000 .venv/bin/python -m pytest tests/test_e2e_http.py -v

or against the dev server (python scripts/dev_server.py, port 8787). It seeds its own event,
solves it, seats a late family, and checks the plans, the diff and the errors.
"""

import json
import os
import time
import urllib.error
import urllib.request
import uuid

import pytest

API = os.environ.get("SHAADI_API_URL", "").rstrip("/")
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not API, reason="set SHAADI_API_URL to run the end-to-end API test"),
]
TIMEOUT = 180  # seconds to wait for an execution


def call(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(API + path, data=data, method=method, headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"null")


def wait(execution_id: str) -> dict:
    deadline = time.monotonic() + TIMEOUT
    while True:
        status, record = call("GET", f"/executions/{execution_id}")
        assert status == 200, record
        if record["status"] != "RUNNING" or time.monotonic() > deadline:
            return record
        time.sleep(1)


@pytest.fixture(scope="module")
def event_id() -> str:
    return f"e2e-{uuid.uuid4().hex[:8]}"


def test_health():
    status, body = call("GET", "/health")
    assert status == 200 and body["status"] == "ok"
    print("health:", body)


def test_solve_then_seat_a_late_family(event_id):
    status, body = call("POST", f"/events/{event_id}/seed")
    assert status == 200 and body["counts"]["guests"] == 400

    status, body = call("GET", f"/events/{event_id}")
    assert status == 200 and len(body["guests"]) == 400 and len(body["tables"]) == 46

    # The API's default seconds (5) and seed (1); 2 attempts instead of 4 keeps sam local quick.
    status, started = call("POST", f"/events/{event_id}/solve", {"attempts": 2, "seconds": 5, "seed": 1})
    assert status == 202 and started["executionId"].startswith("solve-")
    solved = wait(started["executionId"])
    assert solved["status"] == "SUCCEEDED", solved
    assert solved["result"]["version"] == 1 and len(solved["result"]["attempts"]) == 2

    status, plan = call("GET", f"/events/{event_id}/plans/latest")
    assert status == 200 and plan["version"] == 1 and len(plan["assignments"]) == 400
    assert plan["metrics"]["hard_violations"] == 0
    print(f"solve: version 1, penalty {plan['score']}, hard violations 0")

    rsvp = {"party": "Sharma family", "size": 5, "ages": [72, 45, 43, 12, 9], "wheelchair": 1}  # API defaults
    status, started = call("POST", f"/events/{event_id}/rsvp", rsvp)
    assert status == 202 and started["executionId"].startswith("rsvp-")
    seated = wait(started["executionId"])
    assert seated["status"] == "SUCCEEDED", seated
    result = seated["result"]
    assert result["version"] == 2 and result["protectedMoved"] == 0 and result["movedCount"] <= 6

    status, plan = call("GET", f"/events/{event_id}/plans/latest")
    assert status == 200 and len(plan["assignments"]) == 405 and plan["metrics"]["hard_violations"] == 0
    # One table or two close ones when that moves at most 6 guests (together_rank 0 or 1);
    # otherwise the repair's fallback, which moves the fewest guests.
    tables, rank = plan["metrics"]["new_party_tables"], plan["metrics"]["together_rank"]
    assert (rank <= 1) == (len(tables) <= 2 and result["movedCount"] <= 6)

    status, body = call("GET", f"/events/{event_id}/diff?from=1&to=2")
    assert status == 200 and len(body["diff"]["added"]) == 5 and body["diff"]["moved_count"] == result["movedCount"]
    print(
        f"rsvp: version 2, Sharma family at {', '.join(tables)} ({result['stage']}), "
        f"{result['movedCount']} moved, {result['protectedMoved']} elders or wheelchair users moved, hard violations 0"
    )


def test_errors_are_readable(event_id):
    status, body = call("GET", "/executions/solve-" + "0" * 32)
    assert status == 404 and body["error"]["code"] == "not_found"
    status, body = call("POST", "/events/no-such-event/solve", {})
    assert status == 404 and "seed" in body["error"]["message"]
    status, body = call("POST", f"/events/{event_id}/rsvp", {"party": "", "size": 2})
    assert status == 400 and body["error"]["code"] == "invalid_request"
