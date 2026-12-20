"""scripts/check_demo_records.py: a recorded demo run against the items in DynamoDB Local.

The tables are moto's mock, or DynamoDB Local in integration mode (conftest.dynamodb)."""

import json
from pathlib import Path

import pytest

import check_demo_records
import reset_demo
from shaadi import dynamo_store
from shaadi.models import Guest, load_event

pytestmark = pytest.mark.integration

SAMPLE = Path(__file__).resolve().parents[2] / "data" / "sample_event.json"
LOCAL = "http://127.0.0.1:8000"
SOLVE, RSVP, REFUSED = "solve-" + "1" * 32, "rsvp-" + "2" * 32, "rsvp-" + "3" * 32
PARTY = ["G401", "G402", "G403", "G404", "G405"]
MOVED = [{"guest": "G199", "from_table": "T07", "to_table": "T17"}]


@pytest.fixture()
def recorded(dynamodb, tmp_path):
    """A demo run's records, as the API saved them, and the run's own JSON file."""
    store = dynamo_store.dynamo_store(dynamodb)
    sample = load_event(SAMPLE)
    store.replace_event("demo", sample)
    before = {g.id: "T01" for g in sample.guests}
    after = {**before, "G199": "T17", **{g: "T07" for g in PARTY}}
    store.save_plan("demo", {"kind": "solve", "executionId": SOLVE, "score": 104, "metrics": {"hard_violations": 0}, "assignments": before})
    late = [Guest(id=g, name=f"Late guest {i}", party_id="P111", age=40) for i, g in enumerate(PARTY)]
    plan2 = {
        "kind": "rsvp",
        "executionId": RSVP,
        "parentVersion": 1,
        "score": 208,
        "metrics": {"hard_violations": 0},
        "party": {"name": "Sharma family", "partyId": "P111", "guestIds": PARTY},
        "diff": {"added": [], "moved": MOVED, "moved_count": 1},
        "assignments": after,
    }
    store.save_plan("demo", plan2, version=2, new_guests=late, first_position=400)
    for execution_id, kind, status in ((SOLVE, "solve", "SUCCEEDED"), (RSVP, "rsvp", "SUCCEEDED"), (REFUSED, "rsvp", "FAILED")):
        store.put_execution({"executionId": execution_id, "eventId": "demo", "kind": kind, "status": status})
        store.put_attempt(execution_id, 0, {"attempt": 0, "status": "solved", "score": 104, "assignments": {}})
    run = {
        "event": "demo",
        "executions": [SOLVE, RSVP, REFUSED],
        "plan1": {"score": 104, "digest": check_demo_records.digest(before)},
        "plan2": {"score": 208, "digest": check_demo_records.digest(after), "partyGuestIds": PARTY, "moved": MOVED, "finalGuests": 405},
    }
    path = tmp_path / "run.json"
    path.write_text(json.dumps(run))
    return path


def check(dynamodb, path: Path, endpoint: str = LOCAL) -> int:
    return check_demo_records.main(["--endpoint-url", endpoint, str(path)], connect=lambda _: dynamodb)


def test_matching_records_pass_and_are_added_to_the_run(dynamodb, recorded, capsys):
    assert check(dynamodb, recorded) == reset_demo.DONE
    found = json.loads(recorded.read_text())["dynamodb"]
    assert found["ok"] and found["planVersions"] == [1, 2] and found["guests"] == 405
    assert [e["status"] for e in found["executions"]] == ["SUCCEEDED", "SUCCEEDED", "FAILED"]
    assert "DynamoDB Local matches the run" in capsys.readouterr().out


def test_a_plan_that_differs_from_what_the_run_saw_fails(dynamodb, recorded, capsys):
    run = json.loads(recorded.read_text())
    run["plan2"]["digest"] = check_demo_records.digest({"G001": "T02"})
    recorded.write_text(json.dumps(run))
    assert check(dynamodb, recorded) == reset_demo.FAILED
    assert "FAIL plan 2: seating fingerprint" in capsys.readouterr().out


def test_an_extra_guest_in_the_table_fails(dynamodb, recorded, capsys):
    store = dynamo_store.dynamo_store(dynamodb)
    store.guests.put_item(Item={"eventId": "demo", "guestId": "G406", "position": 405, "name": "Refused guest", "partyId": "P112", "age": 40})
    assert check(dynamodb, recorded) == reset_demo.FAILED
    assert "FAIL guests in the guests table" in capsys.readouterr().out


def test_only_dynamodb_local_is_read(dynamodb, recorded, capsys):
    assert check(dynamodb, recorded, "https://dynamodb.ap-south-1.amazonaws.com") == reset_demo.REFUSED
    assert "AWS itself" in capsys.readouterr().err
