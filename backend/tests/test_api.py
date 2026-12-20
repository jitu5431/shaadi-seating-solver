import copy
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from shaadi import api
from shaadi.models import Event, load_event
from shaadi.dynamo_store import DynamoStore, plain

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "data" / "sample_event.json"
PACKAGED_SAMPLE = ROOT / "backend" / "src" / "shaadi" / "data" / "sample_event.json"


def _to_dynamo(value: Any) -> Any:
    """What DynamoDB hands back: numbers as Decimal."""
    if isinstance(value, bool) or not isinstance(value, (int, dict, list)):
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, dict):
        return {k: _to_dynamo(v) for k, v in value.items()}
    return [_to_dynamo(v) for v in value]


def _refuse_floats(value: Any) -> None:
    if isinstance(value, float):
        raise TypeError("Float types are not supported. Use Decimal types instead.")  # as boto3 says
    for v in value.values() if isinstance(value, dict) else value if isinstance(value, list) else ():
        _refuse_floats(v)


class FakeTable:
    """Enough of a boto3 DynamoDB Table for the store: query by event id (sorted by sort
    key, in pages) and a batch writer."""

    def __init__(self, sort_key: str, page_size: int = 64) -> None:
        self.sort_key = sort_key
        self.page_size = page_size
        self.items: dict[tuple[str, Any], dict[str, Any]] = {}
        self.queries = 0

    def query(
        self,
        KeyConditionExpression: str,
        ExpressionAttributeValues: dict[str, Any],
        ScanIndexForward: bool = True,
        Limit: int | None = None,
        ExclusiveStartKey: dict[str, Any] | None = None,
        ProjectionExpression: str | None = None,
        ExpressionAttributeNames: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        assert KeyConditionExpression == "eventId = :e"
        self.queries += 1
        event_id = ExpressionAttributeValues[":e"]
        rows = sorted(((k[1], item) for k, item in self.items.items() if k[0] == event_id), key=lambda r: r[0])
        if not ScanIndexForward:
            rows.reverse()
        start = 0
        if ExclusiveStartKey is not None:
            start = [key for key, _ in rows].index(ExclusiveStartKey[self.sort_key]) + 1
        size = min(Limit or self.page_size, self.page_size)
        page = [item for _, item in rows[start : start + size]]
        if ProjectionExpression:
            names = [(ExpressionAttributeNames or {}).get(p.strip(), p.strip()) for p in ProjectionExpression.split(",")]
            page = [{n: item[n] for n in names if n in item} for item in page]
        response: dict[str, Any] = {"Items": [_to_dynamo(copy.deepcopy(item)) for item in page]}
        if start + size < len(rows):
            response["LastEvaluatedKey"] = {"eventId": event_id, self.sort_key: rows[start + size - 1][0]}
        return response

    def batch_writer(self) -> "FakeBatch":
        return FakeBatch(self)


class FakeBatch:
    def __init__(self, table: FakeTable) -> None:
        self.table = table

    def __enter__(self) -> "FakeBatch":
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def put_item(self, Item: dict[str, Any]) -> None:
        _refuse_floats(Item)
        self.table.items[(Item["eventId"], Item[self.table.sort_key])] = copy.deepcopy(Item)

    def delete_item(self, Key: dict[str, Any]) -> None:
        self.table.items.pop((Key["eventId"], Key[self.table.sort_key]), None)


@pytest.fixture()
def tables() -> dict[str, FakeTable]:
    return {
        "guests": FakeTable("guestId"),
        "tables": FakeTable("tableId"),
        "rules": FakeTable("ruleId"),
        "plans": FakeTable("version"),
    }


@pytest.fixture(autouse=True)
def store(tables):
    store = DynamoStore(tables["guests"], tables["tables"], tables["rules"], tables["plans"])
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
    assert tables["guests"].queries > 2  # 400 guests came back over several pages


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
    assert len(tables["guests"].items) == 800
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


def test_plain_turns_dynamodb_numbers_into_json_numbers():
    assert plain({"a": Decimal("3"), "b": Decimal("2.5"), "c": [Decimal("1")], "d": {"x"}}) == {
        "a": 3,
        "b": 2.5,
        "c": [1],
        "d": ["x"],
    }
