"""The Lambda handlers, called with API Gateway HTTP API (payload 2.0) events from tests/fixtures/events."""

import base64
import json
import logging
from pathlib import Path
from typing import Any

import pytest

from shaadi import api, desk_api, services
from shaadi.local_runner import LocalWorkflowRunner
from shaadi.memory_store import InMemoryStore
from shaadi.models import Event, load_event
from shaadi.services import Services

# Uses a store, the workflow runners, AWS mocks or HTTP: run with -m integration.
pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "data" / "sample_event.json"
PACKAGED_SAMPLE = ROOT / "backend" / "src" / "shaadi" / "data" / "sample_event.json"
FIXTURES = Path(__file__).parent / "fixtures" / "events"


def fixture(
    name: str,
    *,
    path: dict | None = None,
    query: dict | None = None,
    body: Any = ...,
    raw_body: str | None = None,
    headers: dict | None = None,
) -> dict:
    """A fixture event, with path parameters, query parameters, headers or the body changed."""
    event = json.loads((FIXTURES / f"{name}.json").read_text())
    if headers is not None:
        event["headers"] = {**event.get("headers", {}), **headers}
    if path is not None:
        event["pathParameters"] = {**event.get("pathParameters", {}), **path}
    if query is not None:
        event["queryStringParameters"] = query
    if body is not ...:
        event["body"] = json.dumps(body)
        event["isBase64Encoded"] = False
    if raw_body is not None:
        event["body"] = raw_body
        event["isBase64Encoded"] = False
    return event


def call(event: dict) -> tuple[int, Any]:
    response = api.route(event, None)
    assert response["headers"]["content-type"] == "application/json"
    assert response["headers"]["access-control-allow-origin"] == services.get().cors_origin
    assert response["isBase64Encoded"] is False
    return response["statusCode"], json.loads(response["body"])


def error_of(event: dict) -> tuple[int, str, str]:
    status, body = call(event)
    assert set(body) == {"error"} and set(body["error"]) == {"code", "message"}
    return status, body["error"]["code"], body["error"]["message"]


class StubRunner:
    """Records what the handlers ask for, and starts nothing."""

    name = "stub"

    def __init__(self) -> None:
        self.started: list[tuple[str, str, dict]] = []

    def start_solve(self, event_id: str, options: dict) -> dict:
        self.started.append(("solve", event_id, options))
        return {"executionId": "solve-" + "0" * 32, "status": "RUNNING", "input": options}

    def start_rsvp(self, event_id: str, request: dict) -> dict:
        self.started.append(("rsvp", event_id, request))
        return {"executionId": "rsvp-" + "0" * 32, "status": "RUNNING", "input": request}

    def describe(self, execution_id: str) -> None:
        return None


@pytest.fixture(autouse=True)
def svc():
    store = InMemoryStore()
    runner = LocalWorkflowRunner(store, processes=0, background=False, iterations_per_second=20_000)
    s = Services(store, runner)
    services.use(s)
    yield s
    services.use(None)


@pytest.fixture()
def stub(svc) -> StubRunner:
    runner = StubRunner()
    svc.runner = runner
    return runner


def seeded() -> None:
    assert call(fixture("seed_event"))[0] == 200


def solved() -> dict:
    seeded()
    status, started = call(fixture("start_solve"))
    assert status == 202
    status, done = call(fixture("get_execution", path={"executionId": started["executionId"]}))
    assert status == 200 and done["status"] == "SUCCEEDED", done
    return done


def planned(svc) -> None:
    """A seeded event with a plan, saved straight to the store (for tests with the stub runner)."""
    seeded()
    svc.store.save_plan("demo", {"kind": "solve", "status": "solved", "score": 0, "assignments": {}})


# ---- health, seed, event ----


def test_the_packaged_sample_is_the_repo_sample():
    assert PACKAGED_SAMPLE.read_bytes() == SAMPLE.read_bytes()


def test_every_fixture_has_a_route():
    keys = {json.loads(f.read_text())["routeKey"] for f in FIXTURES.glob("*.json")}
    # The seating desk's routes are tested in test_desk.py, without fixtures.
    desk_routes = {key for key, handler in api.ROUTES.items() if handler.__name__ in vars(desk_api)}
    assert keys == set(api.ROUTES) - desk_routes


def test_health_names_the_adapters_and_reads_nothing(svc):
    status, body = call(fixture("health"))
    assert status == 200
    assert body["status"] == "ok" and body["store"] == "memory" and body["workflow"] == "local"
    assert body["time"].endswith("Z")


def test_seed_then_get_event_returns_the_sample_exactly():
    status, body = call(fixture("seed_event"))
    assert status == 200
    assert body == {
        "eventId": "demo",
        "seeded": True,
        "counts": {"guests": 400, "parties": 110, "tables": 46, "rules": 1, "seatsNeeded": 410, "seats": 460},
        "replacedItems": 0,
    }
    status, body = call(fixture("get_event"))
    assert status == 200
    assert body["eventId"] == "demo" and body["counts"]["guests"] == 400
    assert Event.from_dict(body) == load_event(SAMPLE)  # same guests, tables and rules, in the same order


def test_seeding_again_resets_the_event_and_its_plans():
    solved()
    status, body = call(fixture("seed_event"))
    assert status == 200 and body["replacedItems"] == 1  # the plan
    assert error_of(fixture("get_latest_plan"))[:2] == (404, "not_found")


def test_seed_takes_no_fields():
    status, code, message = error_of(fixture("seed_event", body={"guests": []}))
    assert (status, code) == (400, "invalid_request") and "takes no fields" in message


def test_events_are_kept_apart():
    call(fixture("seed_event", path={"eventId": "wedding-a"}))
    assert call(fixture("get_event", path={"eventId": "wedding-a"}))[0] == 200
    status, code, message = error_of(fixture("get_event", path={"eventId": "wedding_b"}))
    assert (status, code) == (404, "not_found")
    assert message == "There is no event 'wedding_b'. Create it with POST /events/wedding_b/seed."


@pytest.mark.parametrize("event_id", [None, "", "../etc", "a b", "x" * 65, "demo?x=1"])
@pytest.mark.parametrize("name", ["seed_event", "get_event", "get_latest_plan", "start_solve", "start_rsvp", "get_diff"])
def test_bad_event_ids_are_rejected(name, event_id):
    event = fixture(name)
    event["pathParameters"] = {} if event_id is None else {"eventId": event_id}
    status, code, message = error_of(event)
    assert (status, code) == (400, "invalid_request") and "eventId" in message


# ---- solve and executions ----


def test_solve_starts_an_execution_that_saves_a_plan():
    seeded()
    status, started = call(fixture("start_solve"))
    assert status == 202
    assert started["status"] == "RUNNING" and started["eventId"] == "demo" and started["kind"] == "solve"
    assert started["input"] == {"attempts": 2, "seconds": 0.5, "seed": 7}
    status, done = call(fixture("get_execution", path={"executionId": started["executionId"]}))
    assert status == 200 and done["status"] == "SUCCEEDED" and done["result"]["version"] == 1
    status, plan = call(fixture("get_latest_plan"))
    assert status == 200 and plan["version"] == 1 and plan["metrics"]["hard_violations"] == 0
    assert len(plan["assignments"]) == 400


def test_solve_defaults(svc, stub):
    seeded()
    for body in (..., None, {}):
        event = fixture("start_solve")
        if body is not ...:
            event["body"] = None if body is None else json.dumps(body)
        assert call(event)[0] == 202
    assert [s[2] for s in stub.started] == [{"attempts": 2, "seconds": 0.5, "seed": 7}] + [{"attempts": 4, "seconds": 5, "seed": 1}] * 2


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"attempts": 0}, "attempts must be a whole number from 1 to 8."),
        ({"attempts": 9}, "attempts must be a whole number from 1 to 8."),
        ({"attempts": "4"}, "attempts must be a whole number from 1 to 8."),
        ({"attempts": True}, "attempts must be a whole number from 1 to 8."),
        ({"attempts": 2.5}, "attempts must be a whole number from 1 to 8."),
        ({"seconds": -1}, "seconds must be a number from 0 to 60."),
        ({"seconds": 61}, "seconds must be a number from 0 to 60."),
        ({"seconds": "5"}, "seconds must be a number from 0 to 60."),
        ({"seed": -1}, "seed must be a whole number from 0 to 2147483647."),
        ({"attempt": 2}, "Unknown field: attempt. Allowed: attempts, seconds, seed, keepGroups, allowStanding."),
        ({"x": 1, "y": 2}, "Unknown fields: x, y. Allowed: attempts, seconds, seed, keepGroups, allowStanding."),
        ([1, 2], "The request body must be a JSON object."),
    ],
)
def test_solve_rejects_bad_input(stub, body, message):
    seeded()
    assert error_of(fixture("start_solve", body=body)) == (400, "invalid_request", message)
    assert stub.started == []


def test_solve_rejects_a_body_that_is_not_json(stub):
    seeded()
    assert error_of(fixture("start_solve", raw_body="attempts=4")) == (400, "invalid_request", "The request body must be JSON.")
    assert error_of(fixture("start_solve", raw_body='{"seconds": NaN}'))[0] == 400


def test_solve_needs_the_event(stub):
    status, code, _ = error_of(fixture("start_solve"))
    assert (status, code) == (404, "not_found") and stub.started == []


def test_a_failed_solve_has_a_readable_error(svc):
    event = load_event(SAMPLE)
    event.tables = event.tables[:10]
    svc.store.replace_event("tight", event)
    _, started = call(fixture("start_solve", path={"eventId": "tight"}))
    _, done = call(fixture("get_execution", path={"executionId": started["executionId"]}))
    assert done["status"] == "FAILED" and done["result"] is None
    assert done["error"].startswith("The event cannot be seated without breaking a hard rule: ")


@pytest.mark.parametrize("execution_id", ["", "solve-123", "solve-" + "G" * 32, "deploy-" + "0" * 32, "x" * 200])
def test_bad_execution_ids_are_rejected(execution_id):
    status, code, message = error_of(fixture("get_execution", path={"executionId": execution_id}))
    assert (status, code) == (400, "invalid_request") and "executionId" in message


def test_unknown_executions_are_not_found():
    status, code, message = error_of(fixture("get_execution"))
    assert (status, code) == (404, "not_found")
    assert message == "There is no execution 'solve-0123456789abcdef0123456789abcdef'."


# ---- late RSVP ----


def test_rsvp_needs_a_plan_first():
    seeded()
    status, code, message = error_of(fixture("start_rsvp"))
    assert (status, code) == (409, "conflict")
    assert message == "Event 'demo' has no seating plan yet. Solve it first with POST /events/demo/solve."


def test_rsvp_needs_the_event():
    assert error_of(fixture("start_rsvp"))[:2] == (404, "not_found")


def test_rsvp_seats_the_party_as_the_next_version():
    solved()
    status, started = call(fixture("start_rsvp"))
    assert status == 202 and started["kind"] == "rsvp" and started["status"] == "RUNNING"
    _, done = call(fixture("get_execution", path={"executionId": started["executionId"]}))
    assert done["status"] == "SUCCEEDED", done["error"]
    assert done["result"]["version"] == 2 and done["result"]["parentVersion"] == 1
    _, plan = call(fixture("get_latest_plan"))
    assert plan["version"] == 2 and len(plan["assignments"]) == 405 and plan["metrics"]["hard_violations"] == 0
    _, event = call(fixture("get_event"))
    assert event["counts"]["guests"] == 405 and event["guests"][-1]["name"] == "Sharma family #5"


def test_a_base64_body_is_decoded(svc, stub):
    planned(svc)
    assert call(fixture("start_rsvp_base64"))[0] == 202
    assert stub.started[0][2]["party"] == "Sharma family"
    event = fixture("start_rsvp_base64")
    event["body"] = "not base64!"
    assert error_of(event) == (400, "invalid_request", "The request body is not valid base64-encoded UTF-8 text.")
    event["body"] = base64.b64encode(b"\xff\xfe").decode()
    assert error_of(event)[0] == 400


def test_rsvp_defaults(svc, stub):
    planned(svc)
    assert call(fixture("start_rsvp", body={"party": "  Late Guest  ", "size": 1}))[0] == 202
    assert stub.started[-1][2] == {
        "party": "Late Guest",
        "size": 1,
        "ages": None,
        "wheelchair": 0,
        "attempts": 2,
        "seconds": 3,
        "seed": 1,
    }


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"party": None}, "party is required: the party's name, 1 to 80 characters, without control characters or line breaks."),
        ({"party": "   "}, "party is required: the party's name, 1 to 80 characters, without control characters or line breaks."),
        ({"party": "x" * 81}, "party is required: the party's name, 1 to 80 characters, without control characters or line breaks."),
        ({"party": "Sharma\nfamily"}, "party is required: the party's name, 1 to 80 characters, without control characters or line breaks."),
        ({"party": 5}, "party is required: the party's name, 1 to 80 characters, without control characters or line breaks."),
        ({"size": None}, "size is required: a whole number from 1 to 20."),
        ({"size": 0}, "size must be a whole number from 1 to 20."),
        ({"size": 21}, "size must be a whole number from 1 to 20."),
        ({"ages": [72, 45]}, "ages must list 5 whole numbers from 0 to 120, one per guest, or be left out."),
        ({"ages": [72, 45, 43, 12, "9"]}, "ages must list 5 whole numbers from 0 to 120, one per guest, or be left out."),
        ({"ages": [72, 45, 43, 12, 121]}, "ages must list 5 whole numbers from 0 to 120, one per guest, or be left out."),
        ({"ages": "72,45"}, "ages must list 5 whole numbers from 0 to 120, one per guest, or be left out."),
        ({"wheelchair": 6}, "wheelchair must be a whole number from 0 to 5."),
        ({"attempts": 9}, "attempts must be a whole number from 1 to 8."),
        ({"seconds": 100}, "seconds must be a number from 0 to 60."),
        ({"vip": True}, "Unknown field: vip. Allowed: party, size, ages, wheelchair, attempts, seconds, seed."),
    ],
)
def test_rsvp_rejects_bad_input(svc, stub, change, message):
    planned(svc)
    body = {"party": "Sharma family", "size": 5, "ages": [72, 45, 43, 12, 9], "wheelchair": 0}
    body.update(change)
    body = {k: v for k, v in body.items() if v is not None}
    assert error_of(fixture("start_rsvp", body=body)) == (400, "invalid_request", message)
    assert stub.started == []


def test_bodies_over_16_kb_are_refused(stub):
    seeded()
    status, code, _ = error_of(fixture("start_solve", raw_body=json.dumps({"seed": 1, "pad": "x" * 17_000})))
    assert (status, code) == (413, "payload_too_large")


# ---- diff ----


def test_diff_between_the_plan_and_the_plan_it_was_built_on():
    solved()
    status, code, message = error_of(fixture("get_diff", query={}))
    assert (status, code) == (404, "not_found")
    assert message == "Plan version 1 is the first plan of event 'demo': there is nothing to compare it with."
    call(fixture("start_rsvp"))
    for query in ({}, {"to": "2"}, {"from": "1"}, {"from": "1", "to": "2"}):
        status, body = call(fixture("get_diff", query=query))
        assert status == 200 and (body["from"], body["to"]) == (1, 2)
        assert [a["guest"] for a in body["diff"]["added"]] == ["G401", "G402", "G403", "G404", "G405"]
        assert body["diff"]["removed"] == [] and body["diff"]["moved_count"] == len(body["diff"]["moved"])
    status, body = call(fixture("get_diff", query={"from": "2", "to": "1"}))
    assert status == 200 and len(body["diff"]["removed"]) == 5 and body["diff"]["added"] == []


def test_diff_errors():
    seeded()
    assert error_of(fixture("get_diff", query={}))[:2] == (404, "not_found")
    solved()
    assert error_of(fixture("get_diff", query={"to": "7"}))[2] == "Event 'demo' has no plan version 7."
    assert error_of(fixture("get_diff", query={"from": "7", "to": "1"}))[2] == "Event 'demo' has no plan version 7."
    for bad in ("0", "-1", "one", "1.5", "9" * 10):
        status, code, message = error_of(fixture("get_diff", query={"to": bad}))
        assert (status, code) == (400, "invalid_request") and message.startswith("to must be a plan version")


# ---- routing and errors ----


def test_route_dispatches_on_the_route_key():
    event = fixture("health")
    assert api.route(event, None)["statusCode"] == 200
    event["routeKey"] = "DELETE /events/{eventId}"
    response = api.route(event, None)
    assert response["statusCode"] == 404
    assert json.loads(response["body"])["error"]["message"] == "There is no route 'DELETE /events/{eventId}'."


def test_each_route_has_its_own_lambda_handler():
    # The names template.yaml uses today, called directly as Lambda would.
    assert api.get_event(fixture("get_event"), None)["statusCode"] == 404
    assert api.seed_event(fixture("seed_event"), None)["statusCode"] == 200
    assert api.get_latest_plan(fixture("get_latest_plan"), None)["statusCode"] == 404


def test_unexpected_errors_become_a_500_without_details(svc, caplog):
    class Broken(InMemoryStore):
        def load_event(self, event_id):
            raise RuntimeError("secret internal detail")

    svc.store = Broken()
    with caplog.at_level(logging.ERROR):
        status, code, message = error_of(fixture("get_event"))
    assert (status, code) == (500, "internal_error")
    assert "secret" not in message and "logs" in message
    assert "secret internal detail" in caplog.text


def test_a_misconfigured_server_answers_500(monkeypatch, caplog):
    services.use(None)
    monkeypatch.setenv("WORKFLOW_BACKEND", "carrier-pigeon")
    with caplog.at_level(logging.ERROR):
        response = api.route(fixture("health"), None)
    assert response["statusCode"] == 500
    assert json.loads(response["body"])["error"]["code"] == "internal_error"
    assert "carrier-pigeon" in caplog.text


def test_cors_origin_comes_from_the_services(svc):
    svc.cors_origin = "https://main.d1234.amplifyapp.com"
    response = api.route(fixture("health", headers={"origin": "https://main.d1234.amplifyapp.com"}), None)
    assert response["headers"]["access-control-allow-origin"] == "https://main.d1234.amplifyapp.com"
    assert response["headers"]["access-control-allow-methods"] == "GET,POST,OPTIONS"
    assert response["headers"]["vary"] == "origin"


def test_cors_lets_only_the_listed_origins_in(svc):
    svc.cors_origin = "http://localhost:5173, http://127.0.0.1:5173"
    for origin in ("http://localhost:5173", "http://127.0.0.1:5173"):
        response = api.route(fixture("health", headers={"origin": origin}), None)
        assert response["headers"]["access-control-allow-origin"] == origin
    # Any other site gets no CORS headers, so a browser keeps the answer from it.
    response = api.route(fixture("health", headers={"origin": "https://evil.example"}), None)
    assert "access-control-allow-origin" not in response["headers"]
    assert response["statusCode"] == 200  # (CORS is the browser's rule, not authentication)
    # Without an Origin header (curl, sam local invoke) the first listed origin is named.
    assert api.allowed_origin(svc.cors_origin, None) == "http://localhost:5173"
    assert api.allowed_origin("*", "https://anywhere.example") == "*"
    assert api.allowed_origin("", "https://anywhere.example") == "*"
