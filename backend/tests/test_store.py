"""The Store port's contract, run on both adapters: InMemoryStore and DynamoStore (on moto)."""

import threading
import time
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from shaadi import dynamo_store as dynamo
from shaadi.dynamo_store import TABLES, TTL_ATTRIBUTE, DynamoStore, create_tables, plain, to_dynamo
from shaadi.memory_store import InMemoryStore
from shaadi.models import Event, Guest, Rule, Table, load_event
from shaadi.ports import ConflictError

# Uses a store, the workflow runners, AWS mocks or HTTP: run with -m integration.
pytestmark = pytest.mark.integration

SAMPLE = Path(__file__).resolve().parents[2] / "data" / "sample_event.json"
TEMPLATE = Path(__file__).resolve().parents[1] / "template.yaml"


@pytest.fixture(scope="module")
def sample() -> Event:
    return load_event(SAMPLE)


@pytest.fixture(params=["memory", "dynamodb"])
def store(request):
    if request.param == "memory":
        yield InMemoryStore()
    else:
        db = request.getfixturevalue("dynamodb")
        s = dynamo.dynamo_store(db)
        s.page_size = 50  # several pages for 400 guests
        yield s


def _small_event(guest_count: int = 3, rules: int = 1) -> Event:
    guests = [Guest(id=f"G{i:03d}", name=f"Guest {i}", party_id="P001", age=30 + i) for i in range(1, guest_count + 1)]
    tables = [Table(id="T01", capacity=10, zone="warm", accessible=True, x=1.5, y=2.25)]
    rule_list = [Rule(guest_ids=("G001", "G002"))] * rules
    return Event(guests=guests, tables=tables, rules=rule_list)


def _plan(score: int = 100, **extra) -> dict:
    return {
        "kind": "solve",
        "status": "solved",
        "score": score,
        "parentVersion": None,
        "metrics": {"split_distance_m": 12.5, "occupancy": {"10": 6, "9": 30}},
        "reasons": [],
        "assignments": {"G001": "T01"},
        **extra,
    }


# ---- events ----


def test_an_event_reads_back_exactly_as_stored(store, sample):
    assert store.load_event("demo") is None
    assert store.replace_event("demo", sample) == 0
    assert store.load_event("demo") == sample  # same guests, tables and rules, in the same order
    assert store.load_event("other") is None


def test_replacing_an_event_deletes_what_it_no_longer_has_and_its_plans(store, sample):
    store.replace_event("demo", sample)
    store.save_plan("demo", _plan())
    store.save_plan("demo", _plan())
    deleted = store.replace_event("demo", _small_event(guest_count=3, rules=0))
    # 397 guests, 45 tables, 1 rule and 2 plans are gone
    assert deleted == 397 + 45 + 1 + 2
    assert store.load_event("demo") == _small_event(guest_count=3, rules=0)
    assert store.latest_plan("demo") is None


def test_events_are_kept_apart(store):
    store.replace_event("a", _small_event(2))
    store.replace_event("b", _small_event(3))
    store.save_plan("a", _plan())
    assert len(store.load_event("a").guests) == 2 and len(store.load_event("b").guests) == 3
    assert store.latest_plan("b") is None


# ---- plans ----


def test_plan_versions_count_up_and_latest_is_the_highest(store):
    store.replace_event("demo", _small_event())
    assert [store.save_plan("demo", _plan(score=s)) for s in (300, 200, 100)] == [1, 2, 3]
    for v in range(4, 12):
        store.save_plan("demo", _plan(score=v))
    latest = store.latest_plan("demo")
    assert latest["version"] == 11 and latest["eventId"] == "demo"  # numeric order: 11 after 9, not "11" < "9"
    plan = store.get_plan("demo", 2)
    assert plan == {**_plan(score=200), "eventId": "demo", "version": 2}
    assert store.get_plan("demo", 99) is None


def test_records_keep_floats_nulls_and_nesting(store):
    store.replace_event("demo", _small_event())
    record = _plan(stage="solve", diff=None, metrics={"pct": 97.3, "seconds": 5.0, "nested": [{"a": 1.25}]})
    store.save_plan("demo", record)
    plan = store.latest_plan("demo")
    assert plan["metrics"] == {"pct": 97.3, "seconds": 5, "nested": [{"a": 1.25}]}
    assert plan["diff"] is None and plan["parentVersion"] is None


def test_a_taken_version_is_a_conflict_and_writes_nothing(store):
    store.replace_event("demo", _small_event())
    store.save_plan("demo", _plan(score=1), version=1)
    with pytest.raises(ConflictError):
        store.save_plan("demo", _plan(score=2), version=1)
    assert store.latest_plan("demo")["score"] == 1


def test_a_late_party_is_saved_with_its_plan_in_one_write(store):
    store.replace_event("demo", _small_event(3))
    store.save_plan("demo", _plan(), version=1)
    party = [Guest(id=f"G{i:03d}", name=f"Late {i}", party_id="P002", age=72) for i in (4, 5)]
    record = _plan(kind="rsvp", parentVersion=1)
    assert store.save_plan("demo", record, version=2, new_guests=party, first_position=3) == 2
    event = store.load_event("demo")
    assert [g.id for g in event.guests] == ["G001", "G002", "G003", "G004", "G005"]
    assert event.guests[3] == party[0]


def test_a_failed_rsvp_write_leaves_guests_and_plans_unchanged(store):
    store.replace_event("demo", _small_event(3))
    store.save_plan("demo", _plan(), version=1)
    store.save_plan("demo", _plan(), version=2)
    party = [Guest(id="G004", name="Late", party_id="P002", age=40)]
    with pytest.raises(ConflictError):  # version 2 is taken
        store.save_plan("demo", _plan(parentVersion=1), version=2, new_guests=party, first_position=3)
    with pytest.raises(ConflictError):  # G001 exists
        clash = [Guest(id="G001", name="Clash", party_id="P002", age=40)]
        store.save_plan("demo", _plan(parentVersion=2), version=3, new_guests=clash, first_position=3)
    with pytest.raises(ConflictError):  # the plan it builds on is gone
        store.save_plan("demo", _plan(parentVersion=7), version=3)
    assert [g.id for g in store.load_event("demo").guests] == ["G001", "G002", "G003"]
    assert store.latest_plan("demo")["version"] == 2


# ---- attempts and executions ----


def test_attempts_list_in_order_per_execution(store):
    for i in (2, 0, 1):
        store.put_attempt("solve-x", i, {"seed": 10 + i, "score": 100 - i, "metrics": {"s": 0.5}})
    store.put_attempt("solve-y", 0, {"seed": 1})
    attempts = store.list_attempts("solve-x")
    assert [a["attempt"] for a in attempts] == [0, 1, 2]
    assert attempts[1] == {"attempt": 1, "seed": 11, "score": 99, "metrics": {"s": 0.5}}
    assert store.list_attempts("nothing") == []


def test_executions_are_created_replaced_and_read(store):
    record = {"executionId": "solve-1", "eventId": "demo", "status": "RUNNING", "result": None, "error": None}
    store.put_execution(record)
    assert store.get_execution("solve-1") == record
    store.put_execution({**record, "status": "SUCCEEDED", "result": {"version": 1, "pct": 97.5}})
    assert store.get_execution("solve-1")["result"] == {"version": 1, "pct": 97.5}
    assert store.get_execution("solve-2") is None
    assert store.list_attempts("solve-1") == []  # the execution record is not an attempt


def test_returned_records_are_copies(store):
    store.replace_event("demo", _small_event())
    store.save_plan("demo", _plan())
    store.latest_plan("demo")["assignments"]["G001"] = "T99"
    assert store.latest_plan("demo")["assignments"] == {"G001": "T01"}
    store.load_event("demo").guests.clear()
    assert len(store.load_event("demo").guests) == 3


# ---- InMemoryStore only ----


def test_memory_store_versions_stay_unique_under_concurrent_saves():
    store = InMemoryStore()
    store.replace_event("demo", _small_event())
    versions: list[int] = []

    def save() -> None:
        for _ in range(20):
            versions.append(store.save_plan("demo", _plan()))

    threads = [threading.Thread(target=save) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(versions) == list(range(1, 101))


def test_memory_store_refuses_records_that_are_not_plain_json():
    store = InMemoryStore()
    with pytest.raises(TypeError):
        store.put_execution({"executionId": "solve-1", "when": object()})
    with pytest.raises(ValueError):
        store.put_attempt("solve-1", 0, {"score": float("nan")})


def test_memory_store_cannot_add_guests_to_a_missing_event():
    with pytest.raises(ConflictError):
        InMemoryStore().save_plan("nope", _plan(), version=1, new_guests=[Guest(id="G1", name="A", party_id="P", age=3)])


# ---- DynamoStore only ----


def _count_queries(db) -> list[str]:
    calls: list[str] = []
    db.meta.client.meta.events.register("before-call.dynamodb.Query", lambda **kw: calls.append("q"))
    return calls


def test_dynamo_store_follows_query_pages(dynamodb, sample):
    store = dynamo.dynamo_store(dynamodb)
    store.page_size = 7
    store.replace_event("demo", sample)
    calls = _count_queries(dynamodb)
    assert store.load_event("demo") == sample
    assert len(calls) > 400 // 7  # 400 guests, 46 tables and a rule came back in many pages


def test_dynamo_store_keeps_attempts_and_executions_for_seven_days(dynamodb):
    store = dynamo.dynamo_store(dynamodb)
    before = int(time.time())
    store.put_attempt("solve-x", 3, {"seed": 4})
    store.put_execution({"executionId": "solve-x", "status": "RUNNING"})
    table = dynamodb.Table(dynamo.table_names()["ATTEMPTS_TABLE"])
    attempt = table.get_item(Key={"executionId": "solve-x", "attemptId": "attempt-003"})["Item"]
    execution = table.get_item(Key={"executionId": "solve-x", "attemptId": "execution"})["Item"]
    week = 7 * 24 * 3600
    for item in (attempt, execution):
        assert before + week <= int(item[TTL_ATTRIBUTE]) <= int(time.time()) + week
    ttl = dynamodb.meta.client.describe_time_to_live(TableName=dynamo.table_names()["ATTEMPTS_TABLE"])["TimeToLiveDescription"]
    assert ttl["AttributeName"] == TTL_ATTRIBUTE and ttl["TimeToLiveStatus"] == "ENABLED"


def test_dynamo_store_takes_the_next_version_when_another_writer_wins(dynamodb, monkeypatch):
    store = dynamo.dynamo_store(dynamodb)
    store.save_plan("demo", _plan())
    real_latest = store.latest_plan
    stale = iter([None])  # the first look misses version 1, as if another writer just saved it
    monkeypatch.setattr(store, "latest_plan", lambda e: next(stale, None) or real_latest(e))
    assert store.save_plan("demo", _plan()) == 2

    monkeypatch.setattr(store, "latest_plan", lambda e: None)  # always stale: give up after a few tries
    with pytest.raises(ConflictError):
        store.save_plan("demo", _plan())


def test_dynamo_store_passes_other_errors_through(dynamodb):
    missing = dynamodb.Table("no-such-table")
    store = DynamoStore(missing, missing, missing, missing, missing)
    with pytest.raises(Exception, match="ResourceNotFound|non-existent|not found"):
        store.save_plan("demo", _plan(), version=1)
    with pytest.raises(Exception, match="ResourceNotFound|non-existent|not found"):
        store.save_plan("demo", _plan(parentVersion=1), version=2)
    with pytest.raises(RuntimeError, match="attempts table"):
        DynamoStore(missing, missing, missing, missing).get_execution("solve-1")


def test_dynamo_tables_match_template_yaml():
    class Loader(yaml.SafeLoader):
        pass

    def any_tag(loader, suffix, node):  # !Ref X -> "X", and the like
        if isinstance(node, yaml.ScalarNode):
            return loader.construct_scalar(node)
        if isinstance(node, yaml.SequenceNode):
            return loader.construct_sequence(node)
        return loader.construct_mapping(node)

    Loader.add_multi_constructor("!", any_tag)
    template = yaml.load(TEMPLATE.read_text(), Loader=Loader)
    variables = template["Globals"]["Function"]["Environment"]["Variables"]
    for env, (name, partition, sort, sort_type) in TABLES.items():
        props = template["Resources"][variables[env]]["Properties"]
        assert props["TableName"] == name
        assert props["BillingMode"] == "PAY_PER_REQUEST"
        assert props["KeySchema"] == [
            {"AttributeName": partition, "KeyType": "HASH"},
            {"AttributeName": sort, "KeyType": "RANGE"},
        ]
        types = {d["AttributeName"]: d["AttributeType"] for d in props["AttributeDefinitions"]}
        assert types == {partition: "S", sort: sort_type}
        # Every table: attempts and executions expire after 7 days, a demo session's items after its TTL.
        assert props["TimeToLiveSpecification"] == {"AttributeName": TTL_ATTRIBUTE, "Enabled": True}


def test_table_names_and_endpoint_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("PLANS_TABLE", "my-plans")
    names = dynamo.table_names()
    assert names["PLANS_TABLE"] == "my-plans" and names["GUESTS_TABLE"] == "shaadi-guests"
    assert dynamo.endpoint_url() is None
    monkeypatch.setenv("AWS_ENDPOINT_URL", "http://localhost:8000")
    assert dynamo.endpoint_url() == "http://localhost:8000"
    monkeypatch.setenv("AWS_ENDPOINT_URL_DYNAMODB", "http://localhost:8001")
    assert dynamo.endpoint_url() == "http://localhost:8001"
    assert dynamo.dynamodb_resource().meta.client.meta.endpoint_url == "http://localhost:8001"


def test_create_tables_uses_the_names_from_the_environment(monkeypatch):
    import boto3
    from moto import mock_aws

    monkeypatch.setenv("GUESTS_TABLE", "local-guests")
    with mock_aws():
        db = boto3.resource("dynamodb", region_name="ap-south-1")
        assert create_tables(db)[0] == "local-guests"
        assert "local-guests" in db.meta.client.list_tables()["TableNames"]


def test_plain_and_to_dynamo_convert_numbers():
    assert plain({"a": Decimal("3"), "b": Decimal("2.5"), "c": [Decimal("1")], "d": {"x"}}) == {
        "a": 3,
        "b": 2.5,
        "c": [1],
        "d": ["x"],
    }
    assert to_dynamo({"a": 2.5, "b": [0.1, 1], "c": (True, None)}) == {
        "a": Decimal("2.5"),
        "b": [Decimal("0.1"), 1],
        "c": [True, None],
    }
    with pytest.raises(ValueError):
        to_dynamo(float("inf"))
