"""Hardening: strict request parsing, honest error answers, the public demo's access rules,
structured logs without personal data, and saves that a retry cannot repeat."""

import base64
import json
import logging
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from shaadi import api, dynamo_store, logs, services, workflow
from shaadi.dynamo_store import TTL_ATTRIBUTE
from shaadi.local_runner import LocalWorkflowRunner
from shaadi.memory_store import InMemoryStore
from shaadi.models import Guest, load_event
from shaadi.ports import SESSION_ID, ConflictError, new_session_id, session_expiry
from shaadi.services import Services, from_env

# Uses a store, the workflow runners, AWS mocks or HTTP: run with -m integration.
pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "data" / "sample_event.json"
FIXTURES = Path(__file__).parent / "fixtures" / "events"
NAME_RULE = "party is required: the party's name, 1 to 80 characters, without control characters or line breaks."
SEVEN_DAYS = 7 * 24 * 3600


def event_for(
    name: str,
    *,
    path: dict | None = None,
    body: Any = ...,
    raw_body: str | None = None,
    encoded_body: str | None = None,
    context: dict | None = None,
) -> dict:
    """An API Gateway event from tests/fixtures/events, with its path, body or requestContext changed."""
    event = json.loads((FIXTURES / f"{name}.json").read_text())
    if path is not None:
        event["pathParameters"] = {**event.get("pathParameters", {}), **path}
    if body is not ...:
        event["body"], event["isBase64Encoded"] = json.dumps(body), False
    if raw_body is not None:
        event["body"], event["isBase64Encoded"] = raw_body, False
    if encoded_body is not None:
        event["body"], event["isBase64Encoded"] = encoded_body, True
    if context is not None:
        event["requestContext"] = {**event["requestContext"], **context}
    return event


def answer(event: dict) -> tuple[int, dict, dict]:
    response = api.route(event, None)
    return response["statusCode"], json.loads(response["body"]), response["headers"]


class StubRunner:
    """Records what the handlers start, and runs nothing."""

    name = "stub"

    def __init__(self) -> None:
        self.started: list[tuple[str, str, dict]] = []

    def start_solve(self, event_id: str, options: dict) -> dict:
        self.started.append(("solve", event_id, options))
        return {"executionId": "solve-" + "0" * 32, "status": "RUNNING"}

    def start_rsvp(self, event_id: str, request: dict) -> dict:
        self.started.append(("rsvp", event_id, request))
        return {"executionId": "rsvp-" + "0" * 32, "status": "RUNNING"}

    def describe(self, execution_id: str) -> None:
        return None


@pytest.fixture(autouse=True)
def svc():
    store = InMemoryStore()
    store.replace_event("demo", load_event(SAMPLE))
    s = Services(store, StubRunner())
    services.use(s)
    yield s
    services.use(None)


@pytest.fixture()
def planned(svc):
    svc.store.save_plan("demo", {"kind": "solve", "status": "solved", "score": 0, "assignments": {}})
    return svc


@pytest.fixture()
def public(svc):
    """The public demo's rules, as the AWS stack sets them."""
    svc.access = "sessions"
    return svc


def client_error(code: str, http_status: int = 400) -> Exception:
    from botocore.exceptions import ClientError

    return ClientError(
        {
            "Error": {"Code": code, "Message": "arn:aws:dynamodb:ap-south-1:123456789012:table/shaadi-guests secret"},
            "ResponseMetadata": {"HTTPStatusCode": http_status},
        },
        "Query",
    )


# ---- request parsing ----


@pytest.mark.parametrize(
    "raw, message",
    [
        ('{"attempts": 9, "attempts": 1}', "The request body gives the field 'attempts' more than once."),
        ('{"seconds": NaN}', "The request body must be standard JSON: NaN is not a JSON number."),
        ('{"seconds": Infinity}', "The request body must be standard JSON: Infinity is not a JSON number."),
        ('{"seconds": -Infinity}', "The request body must be standard JSON: -Infinity is not a JSON number."),
        ('{"seconds": 1e400}', "seconds must be a number from 0 to 60."),
    ],
)
def test_json_that_python_would_quietly_bend_is_refused(svc, raw, message):
    # json.loads alone would keep the last "attempts" (1) and accept NaN: neither may slip through.
    status, body, _ = answer(event_for("start_solve", raw_body=raw))
    assert (status, body["error"]["code"], body["error"]["message"]) == (400, "invalid_request", message)
    assert svc.runner.started == []


def test_deeply_nested_json_is_a_400_not_a_crash(svc):
    raw = '{"seed": ' + "[" * 8000 + "]" * 8000 + "}"
    assert len(raw.encode()) <= api.MAX_BODY_BYTES
    status, body, _ = answer(event_for("start_solve", raw_body=raw))
    assert status == 400 and body["error"]["code"] == "invalid_request"


def test_an_oversized_base64_body_is_refused_before_it_is_decoded(svc, monkeypatch):
    def never(*args, **kwargs):
        raise AssertionError("decoded a body that was already too large")

    monkeypatch.setattr(api.base64, "b64decode", never)
    encoded = "A" * (4 * api.MAX_BODY_BYTES + 4)
    status, body, _ = answer(event_for("start_solve", encoded_body=encoded))
    assert (status, body["error"]["code"]) == (413, "payload_too_large")


def test_the_size_limit_counts_the_decoded_bytes(svc):
    exact = '{"seed": 1}' + " " * (api.MAX_BODY_BYTES - 11)
    assert len(exact.encode()) == api.MAX_BODY_BYTES
    ok = answer(event_for("start_solve", encoded_body=base64.b64encode(exact.encode()).decode()))
    assert ok[0] == 202
    over = answer(event_for("start_solve", encoded_body=base64.b64encode((exact + " ").encode()).decode()))
    assert over[0] == 413
    # Multi-byte characters count as their UTF-8 bytes: 6,000 "₹" are 18,000 bytes.
    rupees = '{"seed": 1, "x": "' + "₹" * 6000 + '"}'
    assert answer(event_for("start_solve", raw_body=rupees))[0] == 413


@pytest.mark.parametrize("encoded", ["e30=\u00e9", base64.b64encode(b"\xff\xfe{}").decode(), "e30"])
def test_bodies_that_are_not_base64_utf8_are_refused(svc, encoded):
    status, body, _ = answer(event_for("start_solve", encoded_body=encoded))
    assert status == 400
    assert body["error"]["message"] == "The request body is not valid base64-encoded UTF-8 text."


@pytest.mark.parametrize(
    "raw_name",
    [
        '"Sharma\\u007ffamily"',  # DEL
        '"Sharma\\u0085family"',  # a C1 control character (next line)
        '"Sharma\\u2028family"',  # line separator
        '"Sharma\\tfamily"',
        '"\\ud800"',  # a lone surrogate, which no UTF-8 store or log can hold
    ],
)
def test_party_names_without_control_characters_or_line_breaks(planned, raw_name):
    status, body, _ = answer(event_for("start_rsvp", raw_body='{"party": ' + raw_name + ', "size": 1}'))
    assert (status, body["error"]["message"]) == (400, NAME_RULE)
    assert planned.runner.started == []


def test_indic_names_with_zero_width_joiners_are_accepted(planned):
    name = "श्री\u200dमती क्ष\u200cत्रिय परिवार"
    status, _, _ = answer(event_for("start_rsvp", body={"party": name, "size": 2}))
    assert status == 202
    assert planned.runner.started[-1][2]["party"] == name


@pytest.mark.parametrize(
    "change",
    [
        {"ages": [121, 40]},
        {"ages": [-1, 40]},
        {"ages": [70.5, 40]},
        {"ages": [True, 40]},
        {"size": 2.0},
        {"size": True},
        {"wheelchair": 3},
        {"wheelchair": -1},
        {"attempts": 0},
        {"attempts": 9},
        {"seconds": -0.5},
        {"seed": 2**31},
        {"seed": "1"},
    ],
)
def test_rsvp_numbers_out_of_range_or_of_the_wrong_type_are_refused(planned, change):
    status, body, _ = answer(event_for("start_rsvp", body={"party": "Rao family", "size": 2, **change}))
    assert (status, body["error"]["code"]) == (400, "invalid_request"), body
    assert planned.runner.started == []


# ---- errors: what failed, and never the details ----


@pytest.mark.parametrize(
    "fixture_name, expected",
    [
        ("get_event", "The database or the workflow service is busy or could not be reached. Try again in a moment."),
        ("start_solve", "it is not known whether the solve started. Check the latest plan in a moment"),
        ("seed_event", "the sample may be only partly loaded. Loading it again is safe."),
        ("create_session", "your copy of the sample was not made. Try again in a moment."),
    ],
)
def test_a_busy_database_answers_503_with_retry_after(svc, monkeypatch, fixture_name, expected):
    def busy(*args, **kwargs):
        raise client_error("ProvisionedThroughputExceededException")

    monkeypatch.setattr(svc.store, "load_event", busy)
    monkeypatch.setattr(svc.store, "replace_event", busy)
    status, body, headers = answer(event_for(fixture_name))
    assert (status, body["error"]["code"]) == (503, "service_unavailable")
    assert headers["retry-after"] == str(api.RETRY_AFTER_S)
    assert expected in body["error"]["message"]
    assert "arn:aws" not in json.dumps(body) and "secret" not in json.dumps(body)


def test_an_unreachable_database_answers_503(svc, monkeypatch):
    from botocore.exceptions import EndpointConnectionError

    def unreachable(*args, **kwargs):
        raise EndpointConnectionError(endpoint_url="http://127.0.0.1:8000")

    monkeypatch.setattr(svc.store, "load_event", unreachable)
    status, body, _ = answer(event_for("get_event"))
    assert (status, body["error"]["code"]) == (503, "service_unavailable")
    assert "127.0.0.1" not in json.dumps(body)


def test_a_refused_database_call_is_a_500_without_its_details(svc, monkeypatch, caplog):
    def denied(*args, **kwargs):
        raise client_error("AccessDeniedException")

    monkeypatch.setattr(svc.store, "load_event", denied)
    with caplog.at_level(logging.ERROR, logger="shaadi.api"):
        status, body, headers = answer(event_for("get_event"))
    assert (status, body["error"]["code"]) == (500, "internal_error")
    assert body["error"]["message"] == (
        "The server's database or workflow service refused the request. The details are in the server logs."
    )
    assert "retry-after" not in headers
    assert "arn:aws" not in json.dumps(body)
    assert "AccessDeniedException" in caplog.text  # the details are in the logs


def test_a_bug_is_a_500_without_a_stack_trace_or_path(svc, monkeypatch):
    def bug(*args, **kwargs):
        raise RuntimeError("broken at /Users/someone/shadi-solver/backend/src/shaadi/models.py line 3")

    monkeypatch.setattr(svc.store, "load_event", bug)
    status, body, _ = answer(event_for("get_event"))
    assert (status, body) == (
        500,
        {"error": {"code": "internal_error", "message": "Something went wrong on the server. The details are in its logs."}},
    )


# ---- logs ----


def json_lines(caplog, logger: str) -> list[dict]:
    formatter = logs.JsonFormatter()
    return [json.loads(formatter.format(r)) for r in caplog.records if r.name == logger]


def test_each_request_writes_one_json_line_without_the_body(planned, caplog):
    body = {"party": "Kapoor family", "size": 2, "ages": [71, 40], "wheelchair": 1}
    with caplog.at_level(logging.INFO, logger="shaadi.api"):
        status, _, _ = answer(event_for("start_rsvp", body=body))
    assert status == 202
    [line] = json_lines(caplog, "shaadi.api")
    assert line["message"] == "request finished" and line["level"] == "INFO"
    assert line["route"] == "POST /events/{eventId}/rsvp" and line["http_status"] == 202
    assert line["event_id"] == "demo" and line["execution_id"] == "rsvp-" + "0" * 32
    assert isinstance(line["duration_ms"], int) and line["api_request_id"]
    text = json.dumps(line)
    for private in ("Kapoor", "ages", "wheelchair", "party", "203.0.113.10", "Mozilla"):
        assert private not in text


def test_a_failed_request_logs_its_error_code_and_type_not_its_input(svc, monkeypatch, caplog):
    def busy(*args, **kwargs):
        raise client_error("ThrottlingException")

    monkeypatch.setattr(svc.store, "load_event", busy)
    with caplog.at_level(logging.INFO, logger="shaadi.api"):
        answer(event_for("get_event"))
    failed, finished = json_lines(caplog, "shaadi.api")
    assert failed["message"] == "request failed" and failed["error_type"] == "ClientError"
    assert finished["http_status"] == 503 and finished["error_code"] == "service_unavailable"
    assert finished["error_category"] == "unavailable" and finished["level"] == "WARNING"


def test_log_fields_are_an_allow_list_and_session_ids_are_shortened():
    assert logs.fields({"event_id": "demo", "guest_name": "Asha", "body": "{}", "status": None}) == {"event_id": "demo"}
    assert logs.fields({"event_id": "session-0123456789abcdef01234567"}) == {"event_id": "session-...4567"}


def test_the_formatter_writes_one_json_object_per_line():
    record = logging.LogRecord("shaadi.x", logging.INFO, __file__, 1, "done", None, None)
    record.__dict__.update(logs.fields({"route": "GET /health", "http_status": 200}))
    record.aws_request_id = "req-1"
    line = logs.JsonFormatter().format(record)
    assert "\n" not in line
    data = json.loads(line)
    assert data["message"] == "done" and data["request_id"] == "req-1"
    assert data["route"] == "GET /health" and data["timestamp"].endswith("Z")


def test_configure_writes_json_and_quietens_the_aws_sdk():
    root = logging.getLogger()
    saved = (root.level, list(root.handlers), [h.formatter for h in root.handlers])
    quiet = {name: logging.getLogger(name).level for name in logs.QUIET_LOGGERS}
    try:
        logs.configure()
        assert root.level == logging.INFO
        assert all(isinstance(h.formatter, logs.JsonFormatter) for h in root.handlers)
        assert all(logging.getLogger(name).level == logging.WARNING for name in logs.QUIET_LOGGERS)
    finally:
        root.setLevel(saved[0])
        root.handlers[:] = saved[1]
        for handler, formatter in zip(saved[1], saved[2]):
            handler.setFormatter(formatter)
        for name, level in quiet.items():
            logging.getLogger(name).setLevel(level)


# ---- the public demo: sessions, read-only shared events, IAM-only seeding ----


def test_health_says_which_access_rules_apply(svc):
    assert answer(event_for("health"))[1]["access"] == "open"
    svc.access = "sessions"
    assert answer(event_for("health"))[1]["access"] == "sessions"


def test_a_session_is_a_fresh_copy_of_the_sample_that_expires(svc):
    status, created, _ = answer(event_for("create_session"))
    assert status == 201 and SESSION_ID.fullmatch(created["eventId"])
    assert created["seeded"] is True
    assert created["counts"] == {"guests": 400, "parties": 110, "tables": 46, "rules": 1, "seatsNeeded": 410, "seats": 460}
    expires = datetime.strptime(created["expiresAt"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).timestamp()
    assert abs(expires - (time.time() + SEVEN_DAYS)) < 60
    assert svc.store.load_event(created["eventId"]) == svc.store.load_event("demo")
    others = {answer(event_for("create_session"))[1]["eventId"] for _ in range(5)}
    assert len(others | {created["eventId"]}) == 6  # a new id every time


def test_a_session_takes_no_body(svc):
    status, body, _ = answer(event_for("create_session", body={"eventId": "mine"}))
    assert (status, body["error"]["code"]) == (400, "invalid_request")


def test_visitors_cannot_seed_the_public_demo(public):
    before = public.store.load_event("demo")
    status, body, _ = answer(event_for("seed_event", path={"eventId": "someone-elses"}))
    assert (status, body["error"]["code"]) == (403, "forbidden")
    assert "POST /sessions" in body["error"]["message"]
    assert public.store.load_event("someone-elses") is None and public.store.load_event("demo") == before


def test_the_organiser_seeds_with_iam_credentials(public):
    # API Gateway's IAM authorizer names the caller; these values are made up.
    caller = {"accountId": "123456789012", "userArn": "arn:aws:iam::123456789012:user/organiser", "userId": "organiser"}
    status, body, _ = answer(event_for("seed_event", context={"authorizer": {"iam": caller}}))
    assert status == 200 and body["seeded"] is True


def test_visitors_change_only_their_own_copy(public):
    for name, body in (("start_solve", {}), ("start_rsvp", {"party": "Rao family", "size": 2})):
        status, answer_body, _ = answer(event_for(name, body=body))
        assert (status, answer_body["error"]["code"]) == (403, "forbidden")
        assert answer_body["error"]["message"] == (
            "Event 'demo' is read-only on this public demo. "
            "Start your own copy of the sample with POST /sessions and try it there."
        )
    assert public.runner.started == []
    # Reading the shared event is fine.
    assert answer(event_for("get_event"))[0] == 200
    # The visitor's own copy can be solved.
    session = answer(event_for("create_session"))[1]["eventId"]
    status, _, _ = answer(event_for("start_solve", path={"eventId": session}, body={}))
    assert status == 202 and public.runner.started == [("solve", session, {"attempts": 4, "seconds": 5, "seed": 1})]


def test_an_expired_session_says_how_to_start_again(public):
    gone = new_session_id()
    status, body, _ = answer(event_for("get_event", path={"eventId": gone}))
    assert status == 404
    assert body["error"]["message"] == (
        f"There is no event {gone!r}. Demo copies are deleted 7 days after they are made. "
        "Start your own copy of the sample with POST /sessions."
    )


def test_the_access_mode_comes_from_the_environment():
    assert from_env({"STORE_BACKEND": "memory"}).access == "open"
    assert from_env({"STORE_BACKEND": "memory", "DEMO_ACCESS": "Sessions"}).access == "sessions"
    with pytest.raises(ValueError, match="DEMO_ACCESS must be open or sessions"):
        from_env({"STORE_BACKEND": "memory", "DEMO_ACCESS": "everyone"})


def test_session_ids_and_their_expiry():
    a, b = new_session_id(), new_session_id()
    assert a != b and SESSION_ID.fullmatch(a) and SESSION_ID.fullmatch(b)
    assert session_expiry(a, now=1_000) == 1_000 + SEVEN_DAYS
    assert session_expiry("demo", now=1_000) is None
    assert session_expiry("session-short", now=1_000) is None


# ---- storage: expiry, and saves that a retry cannot repeat ----


@pytest.fixture()
def dynamo(dynamodb):
    return dynamo_store.dynamo_store(dynamodb)


def _expiries(dynamodb, table_env: str, event_id: str) -> set:
    from boto3.dynamodb.conditions import Key

    table = dynamodb.Table(dynamo_store.table_names()[table_env])
    items = table.query(KeyConditionExpression=Key("eventId").eq(event_id))["Items"]
    return {item.get(TTL_ATTRIBUTE) for item in items}


def test_a_session_copy_expires_in_dynamodb_and_other_events_do_not(dynamo, dynamodb):
    sample = load_event(SAMPLE)
    session = new_session_id()
    expires = session_expiry(session)
    dynamo.replace_event(session, sample, expires_at=expires)
    dynamo.replace_event("demo", sample)
    for table in ("GUESTS_TABLE", "TABLES_TABLE", "RULES_TABLE"):
        assert _expiries(dynamodb, table, session) == {expires}
        assert _expiries(dynamodb, table, "demo") == {None}
    # A session's plans expire too, but the API never shows the attribute.
    dynamo.save_plan(session, {"kind": "solve", "executionId": "solve-" + "1" * 32, "assignments": {}})
    dynamo.save_plan("demo", {"kind": "solve", "executionId": "solve-" + "2" * 32, "assignments": {}})
    [plan_expiry] = _expiries(dynamodb, "PLANS_TABLE", session)
    assert abs(int(plan_expiry) - (time.time() + SEVEN_DAYS)) < 60
    assert _expiries(dynamodb, "PLANS_TABLE", "demo") == {None}
    assert TTL_ATTRIBUTE not in dynamo.latest_plan(session)
    assert TTL_ATTRIBUTE not in dynamo.get_plan(session, 1)


@pytest.fixture(params=["memory", "dynamodb"])
def any_store(request):
    if request.param == "memory":
        return InMemoryStore()
    return dynamo_store.dynamo_store(request.getfixturevalue("dynamodb"))


def test_a_retried_save_by_the_same_execution_is_not_a_conflict(any_store):
    any_store.replace_event("demo", load_event(SAMPLE))
    first = {"kind": "solve", "executionId": "solve-" + "a" * 32, "assignments": {}}
    assert any_store.save_plan("demo", first, version=1) == 1
    assert any_store.save_plan("demo", first, version=1) == 1  # a retry after a lost answer
    with pytest.raises(ConflictError):
        any_store.save_plan("demo", {**first, "executionId": "solve-" + "b" * 32}, version=1)
    # An RSVP's save (the plan and its new guests together) is safe to retry in the same way.
    guest = Guest(id="G401", name="Late #1", party_id="P111", age=30, uses_wheelchair=False)
    rsvp = {"kind": "rsvp", "executionId": "rsvp-" + "c" * 32, "parentVersion": 1, "assignments": {}}
    assert any_store.save_plan("demo", rsvp, version=2, new_guests=[guest], first_position=400) == 2
    assert any_store.save_plan("demo", rsvp, version=2, new_guests=[guest], first_position=400) == 2
    with pytest.raises(ConflictError):
        any_store.save_plan("demo", {**rsvp, "executionId": "rsvp-" + "d" * 32}, version=2, new_guests=[guest])
    assert len(any_store.load_event("demo").guests) == 401


def test_a_retried_save_step_does_not_save_the_plan_twice():
    store = InMemoryStore()
    store.replace_event("demo", load_event(SAMPLE))
    runner = LocalWorkflowRunner(store, processes=0, background=False, iterations_per_second=20_000)
    done = runner.describe(runner.start_solve("demo", {"attempts": 1, "seconds": 0.2, "seed": 1})["executionId"])
    assert done["status"] == "SUCCEEDED" and done["result"]["version"] == 1
    # Step Functions retries SavePlan on some Lambda service errors, which can follow a save that went through.
    state = {"executionId": done["executionId"], "eventId": "demo", "kind": "solve", "bestAttemptId": "attempt-000"}
    again = workflow.save_plan(store, state)
    assert again["version"] == 1 and store.latest_plan("demo")["version"] == 1
    assert store.get_plan("demo", 2) is None


def test_aws_clients_have_short_timeouts_and_bounded_retries():
    config = dynamo_store.client_config()
    assert (config.connect_timeout, config.read_timeout) == (2, 6)
    assert config.retries == {"mode": "standard", "max_attempts": 3}


@pytest.mark.parametrize(
    "stage, error, category, message",
    [
        (
            "SavePlan",
            client_error("ThrottlingException"),
            "storage",
            "The database did not confirm the save, so it is not known whether the new plan was saved. "
            "Reload the latest plan to check before trying again.",
        ),
        (
            "ValidateAndPrepare",
            client_error("ProvisionedThroughputExceededException"),
            "storage",
            "The database was busy or could not be reached, so the solve stopped before saving anything. "
            "The previous plan is unchanged. Try again in a moment.",
        ),
        (
            "SelectBest",
            client_error("AccessDeniedException"),
            "storage",
            "The database refused a request, so the solve stopped before saving anything. "
            "The previous plan is unchanged. The details are in the server logs.",
        ),
        (
            "SavePlan",
            KeyError("assignments"),
            "internal",
            "The solve stopped on an unexpected error while saving, so it is not known whether the new plan "
            "was saved. Reload the latest plan to check. The details are in the server logs.",
        ),
        (
            "RunAttempt",
            MemoryError(),
            "internal",
            "The solve workflow stopped on an unexpected error before saving anything. The previous plan is "
            "unchanged. The details are in the server logs.",
        ),
    ],
)
def test_a_workflow_failure_says_what_happened_to_the_data(stage, error, category, message):
    # Never "nothing was saved" when the save itself may have gone through; never the exception's text.
    failed = workflow.failure("solve", stage, error)
    assert (failed.category, str(failed)) == (category, message)
    assert "arn:aws" not in str(failed) and "assignments" not in str(failed)
