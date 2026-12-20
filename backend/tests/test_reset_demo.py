"""scripts/reset_demo.py: resets one event in DynamoDB Local to the sample, and nothing else.

The tables are moto's mock, or DynamoDB Local in integration mode (conftest.dynamodb); the
script's connection is swapped for them, so its endpoint checks run as they would."""

import time
from pathlib import Path

import pytest

import reset_demo
from shaadi import dynamo_store
from shaadi.models import Guest, load_event
from shaadi.ports import new_session_id

# Uses a store, the workflow runners, AWS mocks or HTTP: run with -m integration.
pytestmark = pytest.mark.integration

SAMPLE = Path(__file__).resolve().parents[2] / "data" / "sample_event.json"
LOCAL = "http://127.0.0.1:8000"


def iso(seconds: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


def run(dynamodb, *args: str) -> int:
    return reset_demo.main(["--endpoint-url", LOCAL, *args], connect=lambda endpoint: dynamodb)


def add_run(store, event_id: str, execution_id: str, status: str = "SUCCEEDED", started: float | None = None) -> None:
    """An execution record of the event, with two attempts, as the workflows write them."""
    store.put_execution(
        {"executionId": execution_id, "eventId": event_id, "kind": "solve", "status": status, "startedAt": iso(started or time.time())}
    )
    for attempt in range(2):
        store.put_attempt(execution_id, attempt, {"attempt": attempt, "status": "solved", "score": 104, "assignments": {}})


@pytest.fixture()
def store(dynamodb):
    """The demo event changed by a solve and a late RSVP, and another event that must stay as it is."""
    s = dynamo_store.dynamo_store(dynamodb)
    sample = load_event(SAMPLE)
    s.replace_event("demo", sample)
    s.save_plan("demo", {"kind": "solve", "executionId": "solve-" + "1" * 32, "assignments": {}})
    late = [Guest(id="G401", name="Sharma family #1", party_id="P111", age=72, uses_wheelchair=True)]
    s.save_plan("demo", {"kind": "rsvp", "executionId": "rsvp-" + "2" * 32, "parentVersion": 1, "assignments": {}}, version=2, new_guests=late, first_position=400)
    add_run(s, "demo", "solve-" + "1" * 32)
    add_run(s, "demo", "rsvp-" + "2" * 32)
    s.replace_event("other-wedding", sample)
    s.save_plan("other-wedding", {"kind": "solve", "executionId": "solve-" + "3" * 32, "assignments": {}})
    add_run(s, "other-wedding", "solve-" + "3" * 32)
    return s


def other_wedding_is_untouched(store) -> None:
    assert store.load_event("other-wedding") == load_event(SAMPLE)
    assert store.latest_plan("other-wedding")["executionId"] == "solve-" + "3" * 32
    assert store.get_execution("solve-" + "3" * 32)["eventId"] == "other-wedding"
    assert len(store.list_attempts("solve-" + "3" * 32)) == 2


def test_a_reset_restores_the_sample_and_removes_the_events_plans_and_runs(dynamodb, store, capsys):
    assert len(store.load_event("demo").guests) == 401
    assert run(dynamodb, "--event", "demo") == reset_demo.DONE
    assert store.load_event("demo") == load_event(SAMPLE)
    assert store.latest_plan("demo") is None
    for execution_id in ("solve-" + "1" * 32, "rsvp-" + "2" * 32):
        assert store.get_execution(execution_id) is None
        assert store.list_attempts(execution_id) == []
    other_wedding_is_untouched(store)
    out = capsys.readouterr().out
    assert "Restored event 'demo': 400 guests in 110 parties (20 elders, 10 wheelchair users), 46 tables (6 warm, 32 normal, 8 draughty; 5 accessible), 1 apart rule, 410 of 460 seat-equivalents needed, 0 plans." in out
    assert "Removed: 2 plan(s), 1 other old item(s), 2 execution record(s) and 4 attempt record(s)." in out
    assert "Checked: the stored event is the sample" in out


def test_a_second_reset_finds_nothing_to_remove(dynamodb, store, capsys):
    assert run(dynamodb) == reset_demo.DONE
    capsys.readouterr()
    assert run(dynamodb) == reset_demo.DONE
    assert "Removed: 0 plan(s), 0 other old item(s), 0 execution record(s) and 0 attempt record(s)." in capsys.readouterr().out
    assert store.load_event("demo") == load_event(SAMPLE)
    other_wedding_is_untouched(store)


def test_a_reset_of_an_event_that_does_not_exist_creates_it(dynamodb, store):
    assert run(dynamodb, "--event", "fresh-demo") == reset_demo.DONE
    assert store.load_event("fresh-demo") == load_event(SAMPLE)
    assert store.latest_plan("demo")["version"] == 2  # only the event asked for is reset
    other_wedding_is_untouched(store)


def test_a_dry_run_changes_nothing(dynamodb, store, capsys):
    assert run(dynamodb, "--dry-run") == reset_demo.DONE
    out = capsys.readouterr().out
    assert "Event 'demo' now: 401 guests, 46 tables, 1 rules, 2 plans." in out
    assert "Dry run: would restore the sample under 'demo', delete 2 plan(s) and 6 run item(s). Nothing was changed." in out
    assert len(store.load_event("demo").guests) == 401
    assert store.latest_plan("demo")["version"] == 2
    assert store.get_execution("solve-" + "1" * 32) is not None


@pytest.mark.parametrize("environment", [{}, {"AWS_ENDPOINT_URL": ""}])
def test_without_an_endpoint_it_refuses_and_never_connects(environment, monkeypatch, capsys):
    monkeypatch.delenv("AWS_ENDPOINT_URL_DYNAMODB", raising=False)
    monkeypatch.delenv("AWS_ENDPOINT_URL", raising=False)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)

    def never(endpoint):
        raise AssertionError("connected without a local endpoint")

    assert reset_demo.main(["--event", "demo"], connect=never) == reset_demo.REFUSED
    assert "it never falls back to AWS" in capsys.readouterr().err


@pytest.mark.parametrize(
    "endpoint, reason",
    [
        ("https://dynamodb.ap-south-1.amazonaws.com", "is AWS itself"),
        ("https://dynamodb.cn-north-1.amazonaws.com.cn", "is AWS itself"),
        ("http://10.0.0.5:8000", "is not this machine"),
        ("http://localhost.example.com:8000", "is not this machine"),
        ("http://shaadi-dynamodb-local:8000", "is not this machine"),
        ("ftp://127.0.0.1:8000", "is not an http:// endpoint"),
        ("127.0.0.1:8000", "is not an http:// endpoint"),
    ],
)
def test_it_refuses_any_endpoint_but_this_machine(endpoint, reason, capsys):
    def never(url):
        raise AssertionError("connected to a non-local endpoint")

    assert reset_demo.main(["--endpoint-url", endpoint], connect=never) == reset_demo.REFUSED
    assert reason in capsys.readouterr().err


@pytest.mark.parametrize("endpoint", ["http://localhost:8000", "http://127.0.0.1:8000", "http://127.0.0.2:8000", "http://[::1]:8000"])
def test_loopback_endpoints_are_local(endpoint):
    assert reset_demo.local_endpoint(endpoint, {}) == endpoint


def test_the_environment_can_name_the_endpoint():
    assert reset_demo.local_endpoint(None, {"AWS_ENDPOINT_URL_DYNAMODB": "http://localhost:8000"}) == "http://localhost:8000"
    assert reset_demo.local_endpoint(None, {"AWS_ENDPOINT_URL": "http://127.0.0.1:8000"}) == "http://127.0.0.1:8000"
    with pytest.raises(reset_demo.Refused):
        reset_demo.local_endpoint(None, {"AWS_ENDPOINT_URL": "https://dynamodb.ap-south-1.amazonaws.com"})


def test_it_refuses_while_a_run_of_the_event_is_going(dynamodb, store, capsys):
    add_run(store, "demo", "rsvp-" + "4" * 32, status="RUNNING", started=time.time() - 30)
    assert run(dynamodb) == reset_demo.REFUSED
    assert f"A run of event 'demo' is going (rsvp-{'4' * 32})" in capsys.readouterr().err
    assert store.latest_plan("demo")["version"] == 2  # nothing changed
    assert len(store.load_event("demo").guests) == 401


def test_a_run_of_another_event_does_not_block_the_reset(dynamodb, store):
    add_run(store, "other-wedding", "solve-" + "5" * 32, status="RUNNING")
    assert run(dynamodb) == reset_demo.DONE
    assert store.get_execution("solve-" + "5" * 32)["status"] == "RUNNING"


def test_an_abandoned_run_is_removed_with_the_rest(dynamodb, store, capsys):
    add_run(store, "demo", "solve-" + "6" * 32, status="RUNNING", started=time.time() - 3600)
    assert run(dynamodb, "--stale-after", "15") == reset_demo.DONE
    assert "3 execution record(s), 1 abandoned while RUNNING" in capsys.readouterr().out
    assert store.get_execution("solve-" + "6" * 32) is None


def test_attempts_without_an_execution_record_are_kept_and_reported(dynamodb, store, capsys):
    store.put_attempt("solve-" + "7" * 32, 0, {"attempt": 0, "status": "solved", "assignments": {}})
    assert run(dynamodb) == reset_demo.DONE
    assert "Kept: 1 attempt record(s) without an execution record, so their event is unknown" in capsys.readouterr().out
    assert len(store.list_attempts("solve-" + "7" * 32)) == 1


def test_missing_tables_are_never_created(dynamodb, store, monkeypatch, capsys):
    names = {**dynamo_store.table_names(), "PLANS_TABLE": "shaadi-plans-missing"}
    monkeypatch.setattr(dynamo_store, "table_names", lambda: names)
    assert run(dynamodb) == reset_demo.REFUSED
    assert "Missing table: shaadi-plans-missing. This script never creates or deletes tables" in capsys.readouterr().err
    assert "shaadi-plans-missing" not in dynamodb.meta.client.list_tables()["TableNames"]


def test_a_reset_that_stops_halfway_is_finished_by_the_next(dynamodb, store, monkeypatch, capsys):
    real = dynamo_store.DynamoStore.replace_event

    def interrupted(self, *args, **kwargs):
        raise ConnectionError("DynamoDB Local went away")

    monkeypatch.setattr(dynamo_store.DynamoStore, "replace_event", interrupted)
    assert run(dynamodb) == reset_demo.FAILED
    err = capsys.readouterr().err
    assert "The reset stopped: ConnectionError: DynamoDB Local went away" in err and "Run it again" in err
    monkeypatch.setattr(dynamo_store.DynamoStore, "replace_event", real)
    assert run(dynamodb) == reset_demo.DONE
    assert store.load_event("demo") == load_event(SAMPLE) and store.latest_plan("demo") is None
    other_wedding_is_untouched(store)


def test_a_failed_check_is_reported(dynamodb, store, monkeypatch, capsys):
    monkeypatch.setattr(reset_demo, "verify", lambda *args: ["guests: expected 400, found 399"])
    assert run(dynamodb) == reset_demo.FAILED
    out = capsys.readouterr().out
    assert "Check failed: guests: expected 400, found 399" in out and "Run it again." in out


def test_a_demo_copy_keeps_expiring(dynamodb, store):
    session = new_session_id()
    assert run(dynamodb, "--event", session) == reset_demo.DONE
    from boto3.dynamodb.conditions import Key

    items = dynamodb.Table(dynamo_store.table_names()["GUESTS_TABLE"]).query(KeyConditionExpression=Key("eventId").eq(session))["Items"]
    assert len(items) == 400 and all(int(i["expiresAt"]) > time.time() for i in items)


@pytest.mark.parametrize("event", ["", "a" * 65, "bad id", "demo/../x"])
def test_bad_event_ids_are_refused(event):
    def never(url):
        raise AssertionError("connected with a bad event id")

    assert reset_demo.main(["--endpoint-url", LOCAL, "--event", event], connect=never) == reset_demo.REFUSED


def test_the_sample_matches_what_the_reset_checks():
    assert {**reset_demo.summary(load_event(SAMPLE)), "plans": 0} == reset_demo.EXPECTED
