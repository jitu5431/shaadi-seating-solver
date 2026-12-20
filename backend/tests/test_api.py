import json
from pathlib import Path
from typing import Any

import pytest

from shaadi import api
from shaadi.models import Event, load_event
from shaadi.dynamo_store import dynamo_store

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "data" / "sample_event.json"
PACKAGED_SAMPLE = ROOT / "backend" / "src" / "shaadi" / "data" / "sample_event.json"


@pytest.fixture()
def tables(moto_db) -> dict[str, Any]:
    return {name: moto_db.Table(f"shaadi-{name}") for name in ("guests", "tables", "rules", "plans", "attempts")}


@pytest.fixture(autouse=True)
def store(moto_db):
    store = dynamo_store(moto_db)
    api.use_store(store)
    yield store
    api.use_store(None)


def call(handler, event_id: str | None) -> tuple[int, Any]:
    request: dict[str, Any] = {"version": "2.0"}
    if event_id is not None:
        request["pathParameters"] = {"eventId": event_id}
    response = handler(request, None)
    assert response["headers"]["content-type"] == "application/json"
    return response["statusCode"], json.loads(response["body"])


def test_the_packaged_sample_is_the_repo_sample():
    assert PACKAGED_SAMPLE.read_bytes() == SAMPLE.read_bytes()


def test_seed_then_get_event_returns_the_sample_exactly(tables):
    status, body = call(api.seed_event, "demo")
    assert status == 200
    assert body == {
        "eventId": "demo",
        "seeded": True,
        "counts": {"guests": 400, "parties": 110, "tables": 46, "rules": 1, "seatsNeeded": 410, "seats": 460},
        "replacedItems": 0,
    }
    status, body = call(api.get_event, "demo")
    assert status == 200
    assert body["eventId"] == "demo" and body["counts"]["guests"] == 400
    assert Event.from_dict(body) == load_event(SAMPLE)  # same guests, tables and rules, in the same order


def test_seeding_again_replaces_what_the_event_had(tables):
    call(api.seed_event, "demo")
    with tables["guests"].batch_writer() as batch:
        batch.put_item(Item={"eventId": "demo", "guestId": "G999", "position": 400, "name": "Late", "partyId": "P999", "age": 30})
    with tables["rules"].batch_writer() as batch:
        batch.put_item(Item={"eventId": "demo", "ruleId": "R002", "position": 1, "type": "apart", "guestIds": ["G001", "G002"]})
    status, body = call(api.seed_event, "demo")
    assert status == 200 and body["replacedItems"] == 2
    _, event = call(api.get_event, "demo")
    assert event["counts"]["guests"] == 400 and event["counts"]["rules"] == 1


def test_events_are_stored_separately(tables):
    call(api.seed_event, "wedding-a")
    call(api.seed_event, "wedding_b")
    assert tables["guests"].scan(Select="COUNT")["Count"] == 800
    assert call(api.get_event, "wedding-a")[0] == 200
    status, body = call(api.get_event, "nobody")
    assert status == 404
    assert "POST /events/nobody/seed" in body["error"]


@pytest.mark.parametrize("event_id", [None, "", "../etc", "a b", "x" * 65, "demo?x=1"])
def test_bad_event_ids_are_rejected(event_id):
    for handler in (api.seed_event, api.get_event, api.get_latest_plan):
        status, body = call(handler, event_id)
        assert status == 400 and "eventId" in body["error"]


def test_latest_plan_is_the_highest_version(tables):
    status, body = call(api.get_latest_plan, "demo")
    assert status == 404 and "No plan" in body["error"]
    with tables["plans"].batch_writer() as batch:
        for version in (2, 10, 1):  # numeric order, not text order
            batch.put_item(Item={"eventId": "demo", "version": version, "score": 100 + version, "assignments": {"G001": "T01"}})
    status, body = call(api.get_latest_plan, "demo")
    assert status == 200
    assert body == {"eventId": "demo", "version": 10, "score": 110, "assignments": {"G001": "T01"}}


def test_unexpected_errors_become_a_500_without_details():
    class Broken:
        def load_event(self, event_id: str) -> Event:
            raise RuntimeError("secret internal detail")

    api.use_store(Broken())  # type: ignore[arg-type]
    status, body = call(api.get_event, "demo")
    assert status == 500
    assert "secret" not in body["error"] and "CloudWatch" in body["error"]
