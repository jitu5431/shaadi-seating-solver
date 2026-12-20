"""API edge cases, through the Lambda handlers with API Gateway v2 events: bodies that are
too large or not JSON, events that do not exist, and two solves started at the same time."""

import base64
import json
import threading

import pytest

from shaadi import api, services
from shaadi.local_runner import LocalWorkflowRunner
from shaadi.memory_store import InMemoryStore
from shaadi.services import Services
from test_api import call, error_of, fixture

# Uses a store, the workflow runners, AWS mocks or HTTP: run with -m integration.
pytestmark = pytest.mark.integration

POSTS = ["start_solve", "start_rsvp"]
UNKNOWN = "no-such-wedding"


@pytest.fixture(autouse=True)
def runner():
    """The in-memory store and the local runner, in background threads as the dev server runs them."""
    store = InMemoryStore()
    runner = LocalWorkflowRunner(store, processes=0, background=True, iterations_per_second=20_000)
    services.use(Services(store, runner))
    yield runner
    services.use(None)
    runner.close()


def seeded_and_solved(runner: LocalWorkflowRunner) -> None:
    assert call(fixture("seed_event"))[0] == 200
    status, started = call(fixture("start_solve", body={"attempts": 1, "seconds": 1}))
    assert status == 202
    assert runner.wait(started["executionId"], timeout=120)["status"] == "SUCCEEDED"


def executions(runner: LocalWorkflowRunner) -> list[str]:
    return list(runner.store._executions)  # type: ignore[attr-defined]


# ---- bodies ----


@pytest.mark.parametrize("route", POSTS)
def test_a_body_over_16_kb_is_refused_before_anything_starts(route, runner):
    seeded_and_solved(runner)
    started_before = len(executions(runner))
    body = json.dumps({"party": "x" * api.MAX_BODY_BYTES})
    assert error_of(fixture(route, raw_body=body)) == (413, "payload_too_large", "The request body is larger than 16 KB.")
    assert len(executions(runner)) == started_before


def test_the_size_limit_counts_the_decoded_bytes():
    """9,000 'é' are 18,000 bytes in UTF-8: too large, even though they are 9,000 characters."""
    assert call(fixture("seed_event"))[0] == 200
    raw = json.dumps({"seed": 1, "pad": "é" * 9_000}, ensure_ascii=False)
    event = fixture("start_solve")
    event.update(body=base64.b64encode(raw.encode()).decode(), isBase64Encoded=True)
    assert error_of(event)[:2] == (413, "payload_too_large")


def test_a_body_of_exactly_16_kb_is_read(runner):
    assert call(fixture("seed_event"))[0] == 200
    body = '{"attempts": 1, "seconds": 1}'
    body += " " * (api.MAX_BODY_BYTES - len(body))  # JSON allows the trailing spaces
    status, started = call(fixture("start_solve", raw_body=body))
    assert status == 202 and started["input"]["attempts"] == 1
    assert runner.wait(started["executionId"], timeout=120)["status"] == "SUCCEEDED"


@pytest.mark.parametrize("route", POSTS)
@pytest.mark.parametrize(
    "raw, message",
    [
        ("attempts=4", "The request body must be JSON."),
        ('{"attempts": 4', "The request body must be JSON."),
        ("{'attempts': 4}", "The request body must be JSON."),
        ("[]", "The request body must be a JSON object."),
        ("null", "The request body must be a JSON object."),
        ('"Sharma family"', "The request body must be a JSON object."),
        ("5", "The request body must be a JSON object."),
    ],
)
def test_a_body_that_is_not_a_json_object_is_refused(route, raw, message, runner):
    seeded_and_solved(runner)
    started_before = len(executions(runner))
    assert error_of(fixture(route, raw_body=raw)) == (400, "invalid_request", message)
    assert len(executions(runner)) == started_before


@pytest.mark.parametrize("route", POSTS)
@pytest.mark.parametrize("body", ["not base64!", base64.b64encode(b"\xff\xfe{}").decode()])
def test_a_base64_body_that_does_not_decode_to_text_is_refused(route, body):
    event = fixture(route)
    event.update(body=body, isBase64Encoded=True)
    assert error_of(event) == (400, "invalid_request", "The request body is not valid base64-encoded UTF-8 text.")


# ---- an event that does not exist ----

NO_EVENT = f"There is no event {UNKNOWN!r}. Create it with POST /events/{UNKNOWN}/seed."


@pytest.mark.parametrize(
    "route, query, body",
    [
        ("get_event", None, ...),
        ("get_latest_plan", None, ...),
        ("get_diff", {}, ...),
        ("get_diff", {"from": "1", "to": "2"}, ...),
        ("get_diff", {"to": "2"}, ...),
        ("start_solve", None, {"attempts": 1}),
        ("start_rsvp", None, {"party": "Sharma family", "size": 2}),
    ],
)
def test_every_route_says_when_the_event_does_not_exist(route, query, body, runner):
    seeded_and_solved(runner)  # another event, "demo", exists and has a plan
    event = fixture(route, path={"eventId": UNKNOWN}, query=query, body=body)
    assert error_of(event) == (404, "not_found", NO_EVENT)


def test_an_event_without_plans_is_told_apart_from_an_event_that_does_not_exist():
    assert call(fixture("seed_event", path={"eventId": "new-wedding"}))[0] == 200
    status, code, message = error_of(fixture("get_latest_plan", path={"eventId": "new-wedding"}))
    assert (status, code, message) == (404, "not_found", "No plan has been saved for event 'new-wedding' yet.")
    status, code, message = error_of(fixture("get_diff", path={"eventId": "new-wedding"}, query={"to": "1"}))
    assert (status, code, message) == (404, "not_found", "Event 'new-wedding' has no plan version 1.")


# ---- two solves at once ----


def test_two_solves_started_at_the_same_time_both_finish_as_separate_versions(runner):
    assert call(fixture("seed_event"))[0] == 200
    barrier = threading.Barrier(2)
    answers: list[tuple[int, dict]] = []

    def start() -> None:
        barrier.wait()
        answers.append(call(fixture("start_solve", body={"attempts": 2, "seconds": 1})))

    threads = [threading.Thread(target=start) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)

    assert [status for status, _ in answers] == [202, 202]
    ids = {started["executionId"] for _, started in answers}
    assert len(ids) == 2
    done = {i: runner.wait(i, timeout=120) for i in ids}
    assert all(d["status"] == "SUCCEEDED" for d in done.values()), done
    versions = {d["result"]["version"]: i for i, d in done.items()}
    assert sorted(versions) == [1, 2]

    # Each saved plan names the run that saved it, and the latest is version 2.
    for version, execution_id in versions.items():
        assert runner.store.get_plan("demo", version)["executionId"] == execution_id
    status, latest = call(fixture("get_latest_plan"))
    assert status == 200 and latest["version"] == 2 and latest["executionId"] == versions[2]
    status, diff = call(fixture("get_diff", query={"from": "1", "to": "2"}))
    assert status == 200 and diff["diff"]["added"] == [] and diff["diff"]["removed"] == []
