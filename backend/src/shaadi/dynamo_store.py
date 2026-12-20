"""DynamoDB adapter for the Store port (ports.Store).

Items (the keys are defined in backend/template.yaml; TABLES below matches it):

    shaadi-guests    eventId, guestId  + position, name, partyId, age, isElder, usesWheelchair
    shaadi-tables    eventId, tableId  + position, capacity, zone, accessible, x, y
    shaadi-rules     eventId, ruleId   + position, type, guestIds
    shaadi-plans     eventId, version (a number) + the plan record's fields
    shaadi-attempts  executionId, attemptId + expiresAt (TTL, 7 days):
                       attemptId "attempt-000", "attempt-001", ...: one solver attempt
                       attemptId "execution": the execution record
    shaadi-desk      eventId, itemId (desk_api.py):
                       itemId "wedding": the wedding's name, join code and venue
                       itemId "request#...": one seat request
                       eventId "join-...", itemId "link": the event a join code opens

Every table has TTL on ``expiresAt``. A demo session's items (event ids session-...,
POST /sessions) carry it, so a visitor's copy of the sample disappears after
SESSION_TTL_DAYS; other events' items never expire.

``position`` keeps each list in its original order, so an event read back is exactly
the event that was stored; the solver's results depend on that order. ``isElder`` is
stored for people browsing the table and ignored on reading: the model derives it
from the age.

New plan versions are written with a condition (the version must not exist), and a
late RSVP's plan and new guests go in one transaction. Both are idempotent: if a retried
write finds its version already saved by the same execution, that earlier write was its
own, and it succeeds instead of saving the plan twice. The transaction also carries a
ClientRequestToken, so DynamoDB itself ignores a repeat within 10 minutes.

The client has short timeouts and retries throttling and transient errors a few times,
with exponential backoff and jitter (botocore's "standard" mode). Floats are stored as Decimal
and read back as int or float (``plain``). Every attribute name in an expression is
aliased (#k), because DynamoDB reserves words such as ``version`` and ``status``.

Set AWS_ENDPOINT_URL (or AWS_ENDPOINT_URL_DYNAMODB) to use DynamoDB Local, and the
*_TABLE variables to change table names.
"""

from __future__ import annotations

import hashlib
import math
import os
import time
import uuid
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from .models import Event, Guest, Rule, Table
from .ports import ATTEMPT_PREFIX, ConflictError, Item, attempt_id, session_expiry

# Environment variable -> (default table name, partition key, sort key, sort key type).
TABLES: dict[str, tuple[str, str, str, str]] = {
    "GUESTS_TABLE": ("shaadi-guests", "eventId", "guestId", "S"),
    "TABLES_TABLE": ("shaadi-tables", "eventId", "tableId", "S"),
    "RULES_TABLE": ("shaadi-rules", "eventId", "ruleId", "S"),
    "PLANS_TABLE": ("shaadi-plans", "eventId", "version", "N"),
    "ATTEMPTS_TABLE": ("shaadi-attempts", "executionId", "attemptId", "S"),
    "DESK_TABLE": ("shaadi-desk", "eventId", "itemId", "S"),
}
TTL_ATTRIBUTE = "expiresAt"
TTL_DAYS = 7
EXECUTION_KEY = "execution"
# Tries to take the next plan version when another writer takes it first.
SAVE_TRIES = 5
# Client timeouts (seconds) and tries per call. The API functions have 29 s; three tries of
# at most 2 + 6 s, with backoff, fit inside it.
CONNECT_TIMEOUT_S = 2
READ_TIMEOUT_S = 6
MAX_ATTEMPTS = 3


def client_config() -> Any:
    """botocore settings for every AWS client of the app: short timeouts, and standard retries
    (exponential backoff with jitter) for throttling, 5xx answers and lost connections."""
    from botocore.config import Config  # pyright: ignore[reportMissingImports]

    return Config(
        connect_timeout=CONNECT_TIMEOUT_S,
        read_timeout=READ_TIMEOUT_S,
        retries={"mode": "standard", "max_attempts": MAX_ATTEMPTS},
    )


def _with_expiry(item: Item, expires_at: int | None) -> Item:
    return {**item, TTL_ATTRIBUTE: expires_at} if expires_at is not None else item


def guest_item(event_id: str, position: int, g: Guest) -> Item:
    return {
        "eventId": event_id,
        "guestId": g.id,
        "position": position,
        "name": g.name,
        "partyId": g.party_id,
        "age": g.age,
        "isElder": g.is_elder,
        "usesWheelchair": g.uses_wheelchair,
    }


def guest_from_item(item: Item) -> Guest:
    return Guest(
        id=item["guestId"],
        name=item["name"],
        party_id=item["partyId"],
        age=int(item["age"]),
        uses_wheelchair=bool(item.get("usesWheelchair", False)),
    )


def table_item(event_id: str, position: int, t: Table) -> Item:
    return {
        "eventId": event_id,
        "tableId": t.id,
        "position": position,
        "capacity": t.capacity,
        "zone": t.zone,
        "accessible": t.accessible,
        "x": Decimal(str(t.x)),  # DynamoDB takes Decimal, not float
        "y": Decimal(str(t.y)),
    }


def table_from_item(item: Item) -> Table:
    return Table(
        id=item["tableId"],
        capacity=int(item["capacity"]),
        zone=item["zone"],
        accessible=bool(item["accessible"]),
        x=float(item["x"]),
        y=float(item["y"]),
    )


def rule_item(event_id: str, position: int, r: Rule) -> Item:
    return {
        "eventId": event_id,
        "ruleId": f"R{position + 1:03d}",
        "position": position,
        "type": r.type,
        "guestIds": list(r.guest_ids),
    }


def rule_from_item(item: Item) -> Rule:
    return Rule(type=item["type"], guest_ids=tuple(item["guestIds"]))


def plain(value: Any) -> Any:
    """A DynamoDB value as plain JSON-ready Python: Decimal to int or float, sets to sorted lists."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted(plain(v) for v in value)
    return value


def to_dynamo(value: Any) -> Any:
    """Plain Python as a DynamoDB value: floats become Decimal (DynamoDB refuses floats)."""
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"DynamoDB cannot store the number {value}.")
        return Decimal(str(value))
    if isinstance(value, dict):
        return {k: to_dynamo(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_dynamo(v) for v in value]
    return value


def _by_position(item: Item) -> int:
    return int(item["position"])


def _error_code(exc: Exception) -> str:
    response = getattr(exc, "response", None) or {}
    return str(response.get("Error", {}).get("Code", ""))


class DynamoStore:
    """A Store on boto3 DynamoDB Table resources.

    ``page_size`` limits each query page (for tests of paging); None lets DynamoDB choose.
    """

    def __init__(
        self,
        guests: Any,
        tables: Any,
        rules: Any,
        plans: Any,
        attempts: Any = None,
        desk: Any = None,
        *,
        page_size: int | None = None,
    ) -> None:
        self.guests = guests
        self.tables = tables
        self.rules = rules
        self.plans = plans
        self.attempts = attempts
        self.desk = desk
        self.page_size = page_size

    # ---- events ----

    def replace_event(self, event_id: str, event: Event, *, expires_at: int | None = None) -> int:
        """Store the event's guests, tables and rules, and delete any others stored under
        the same event id, and the event's plans. Returns how many old items were deleted.
        ``expires_at`` (Unix seconds) goes on every item, for DynamoDB TTL."""
        ttl = expires_at
        parts = [
            (self.guests, "guestId", [_with_expiry(guest_item(event_id, i, g), ttl) for i, g in enumerate(event.guests)]),
            (self.tables, "tableId", [_with_expiry(table_item(event_id, i, t), ttl) for i, t in enumerate(event.tables)]),
            (self.rules, "ruleId", [_with_expiry(rule_item(event_id, i, r), ttl) for i, r in enumerate(event.rules)]),
            (self.plans, "version", []),  # plans of the old event no longer fit: a reseed starts afresh
        ]
        deleted = 0
        for table, sort_key, items in parts:
            keep = {item[sort_key] for item in items}
            stale = [key for key in self._sort_keys(table, event_id, sort_key) if key not in keep]
            with table.batch_writer() as batch:
                for key in stale:
                    batch.delete_item(Key={"eventId": event_id, sort_key: key})
                for item in items:
                    batch.put_item(Item=item)
            deleted += len(stale)
        return deleted

    def load_event(self, event_id: str) -> Event | None:
        """The stored event, in its original order; None if nothing is stored for it."""
        guests = self._event_items(self.guests, event_id)
        tables = self._event_items(self.tables, event_id)
        if not guests and not tables:
            return None
        rules = self._event_items(self.rules, event_id)
        return Event(
            guests=[guest_from_item(i) for i in sorted(guests, key=_by_position)],
            tables=[table_from_item(i) for i in sorted(tables, key=_by_position)],
            rules=[rule_from_item(i) for i in sorted(rules, key=_by_position)],
        )

    # ---- plans ----

    def save_plan(
        self,
        event_id: str,
        record: Item,
        *,
        version: int | None = None,
        new_guests: Sequence[Guest] = (),
        first_position: int = 0,
        removed_guests: Sequence[str] = (),
    ) -> int:
        """Save a new plan version (see ports.Store.save_plan) and return its number."""
        if version is not None:
            self._write_plan(event_id, record, version, new_guests, first_position, removed_guests)
            return version
        for attempt in range(SAVE_TRIES):
            latest = self.latest_plan(event_id)
            version = (int(latest["version"]) if latest else 0) + 1
            try:
                self._write_plan(event_id, record, version, new_guests, first_position, removed_guests)
                return version
            except ConflictError:
                if attempt == SAVE_TRIES - 1:
                    raise
        raise AssertionError("unreachable")  # pragma: no cover

    def _write_plan(
        self,
        event_id: str,
        record: Item,
        version: int,
        new_guests: Sequence[Guest],
        first_position: int,
        removed_guests: Sequence[str],
    ) -> None:
        expires_at = session_expiry(event_id)
        item = to_dynamo(_with_expiry({**record, "eventId": event_id, "version": version}, expires_at))
        parent = record.get("parentVersion")
        if parent is None and not new_guests and not removed_guests:
            try:
                self.plans.put_item(
                    Item=item,
                    ConditionExpression="attribute_not_exists(#v)",
                    ExpressionAttributeNames={"#v": "version"},
                )
            except Exception as exc:
                if _error_code(exc) == "ConditionalCheckFailedException":
                    if self._saved_by(event_id, version, record):
                        return  # a retry of this execution's own write, which went through
                    raise ConflictError(f"Plan version {version} of event {event_id!r} already exists.") from None
                raise
            return

        actions: list[Item] = [
            {
                "Put": {
                    "TableName": self.plans.name,
                    "Item": item,
                    "ConditionExpression": "attribute_not_exists(#v)",
                    "ExpressionAttributeNames": {"#v": "version"},
                }
            }
        ]
        if parent is not None:
            actions.append(
                {
                    "ConditionCheck": {
                        "TableName": self.plans.name,
                        "Key": {"eventId": event_id, "version": int(parent)},
                        "ConditionExpression": "attribute_exists(#v)",
                        "ExpressionAttributeNames": {"#v": "version"},
                    }
                }
            )
        for i, guest in enumerate(new_guests):
            actions.append(
                {
                    "Put": {
                        "TableName": self.guests.name,
                        "Item": _with_expiry(guest_item(event_id, first_position + i, guest), expires_at),
                        "ConditionExpression": "attribute_not_exists(#g)",
                        "ExpressionAttributeNames": {"#g": "guestId"},
                    }
                }
            )
        for guest_id in removed_guests:
            actions.append(
                {
                    "Delete": {
                        "TableName": self.guests.name,
                        "Key": {"eventId": event_id, "guestId": guest_id},
                        "ConditionExpression": "attribute_exists(#g)",
                        "ExpressionAttributeNames": {"#g": "guestId"},
                    }
                }
            )
        # A desk change has no execution id. Its token must still be its own: two different
        # changes racing for one version have to conflict, not look like a repeat.
        owner = record.get("executionId") or uuid.uuid4().hex
        token = hashlib.sha256(f"{event_id}\n{version}\n{owner}".encode()).hexdigest()[:36]
        try:
            # The client of a boto3 resource converts plain Python values, as the Table methods do.
            self.plans.meta.client.transact_write_items(TransactItems=actions, ClientRequestToken=token)
        except Exception as exc:
            if _error_code(exc) in ("TransactionCanceledException", "TransactionConflictException"):
                if self._saved_by(event_id, version, record):
                    return  # a retry of this execution's own transaction, which went through
                raise ConflictError(
                    f"Could not save plan version {version} of event {event_id!r}: the version already exists, "
                    "the plan it builds on is gone, or a new guest id is taken."
                ) from None
            raise

    def latest_plan(self, event_id: str) -> Item | None:
        """The plan with the highest version for the event, or None."""
        response = self.plans.query(
            KeyConditionExpression="#e = :e",
            ExpressionAttributeNames={"#e": "eventId"},
            ExpressionAttributeValues={":e": event_id},
            ScanIndexForward=False,
            Limit=1,
            ConsistentRead=True,
        )
        items = response.get("Items", [])
        return _plan_record(items[0]) if items else None

    def get_plan(self, event_id: str, version: int) -> Item | None:
        response = self.plans.get_item(Key={"eventId": event_id, "version": version})
        item = response.get("Item")
        return _plan_record(item) if item else None

    def _saved_by(self, event_id: str, version: int, record: Item) -> bool:
        """Whether plan ``version`` exists and was saved by the execution saving ``record``."""
        execution_id = record.get("executionId")
        if not execution_id:
            return False
        saved = self.plans.get_item(
            Key={"eventId": event_id, "version": version}, ConsistentRead=True, ProjectionExpression="executionId"
        ).get("Item")
        return bool(saved) and saved.get("executionId") == execution_id

    # ---- attempts and executions ----

    def put_attempt(self, execution_id: str, attempt: int, record: Item) -> None:
        self._attempts_table().put_item(
            Item=to_dynamo(
                {
                    **record,
                    "attempt": attempt,
                    "executionId": execution_id,
                    "attemptId": attempt_id(attempt),
                    TTL_ATTRIBUTE: _expiry(),
                }
            )
        )

    def list_attempts(self, execution_id: str) -> list[Item]:
        items = self._query(
            self._attempts_table(),
            "#x = :x AND begins_with(#a, :p)",
            {":x": execution_id, ":p": ATTEMPT_PREFIX},
            {"#x": "executionId", "#a": "attemptId"},
        )
        records = []
        for item in items:  # sorted by attemptId, so in attempt order
            record = plain(item)
            for key in ("executionId", "attemptId", TTL_ATTRIBUTE):
                record.pop(key, None)
            records.append(record)
        return records

    def put_execution(self, record: Item) -> None:
        self._attempts_table().put_item(
            Item=to_dynamo({**record, "attemptId": EXECUTION_KEY, TTL_ATTRIBUTE: _expiry()})
        )

    def get_execution(self, execution_id: str) -> Item | None:
        response = self._attempts_table().get_item(Key={"executionId": execution_id, "attemptId": EXECUTION_KEY})
        item = response.get("Item")
        if not item:
            return None
        record = plain(item)
        record.pop("attemptId", None)
        record.pop(TTL_ATTRIBUTE, None)
        return record

    # ---- the seating desk ----

    def put_desk(self, key: str, item_id: str, record: Item, expires_at: int | None = None) -> None:
        item = _with_expiry({**record, "eventId": key, "itemId": item_id}, expires_at)
        self.desk.put_item(Item=to_dynamo(item))

    def get_desk(self, key: str, item_id: str) -> Item | None:
        item = self.desk.get_item(Key={"eventId": key, "itemId": item_id}, ConsistentRead=True).get("Item")
        return _desk_record(item) if item else None

    def list_desk(self, key: str, prefix: str) -> list[Item]:
        items = self._query(
            self.desk,
            "#e = :e AND begins_with(#i, :p)",
            {":e": key, ":p": prefix},
            {"#e": "eventId", "#i": "itemId"},
            ConsistentRead=True,
        )
        return [_desk_record(item) for item in items]

    def delete_desk(self, key: str, item_id: str) -> None:
        self.desk.delete_item(Key={"eventId": key, "itemId": item_id})

    # ---- queries ----

    def _attempts_table(self) -> Any:
        if self.attempts is None:
            raise RuntimeError("This DynamoStore has no attempts table.")
        return self.attempts

    def _query(
        self, table: Any, condition: str, values: dict[str, Any], names: dict[str, str], **extra: Any
    ) -> list[Item]:
        """Every item that matches, following DynamoDB's pages."""
        kwargs: dict[str, Any] = {
            "KeyConditionExpression": condition,
            "ExpressionAttributeValues": values,
            "ExpressionAttributeNames": names,
            **extra,
        }
        if self.page_size is not None:
            kwargs["Limit"] = self.page_size
        items: list[Item] = []
        while True:
            response = table.query(**kwargs)
            items.extend(response.get("Items", []))
            last = response.get("LastEvaluatedKey")
            if not last:
                return items
            kwargs["ExclusiveStartKey"] = last

    def _event_items(self, table: Any, event_id: str) -> list[Item]:
        return self._query(table, "#e = :e", {":e": event_id}, {"#e": "eventId"}, ConsistentRead=True)

    def _sort_keys(self, table: Any, event_id: str, sort_key: str) -> list[Any]:
        items = self._query(
            table, "#e = :e", {":e": event_id}, {"#e": "eventId", "#k": sort_key}, ProjectionExpression="#k"
        )
        return [item[sort_key] for item in items]


def _expiry() -> int:
    return int(time.time()) + TTL_DAYS * 24 * 3600


def _desk_record(item: Item) -> Item:
    return {k: plain(v) for k, v in item.items() if k not in ("eventId", "itemId", TTL_ATTRIBUTE)}


def _plan_record(item: Item) -> Item:
    record = plain(item)
    record.pop(TTL_ATTRIBUTE, None)
    return record


def table_names() -> dict[str, str]:
    """Table names by environment variable (GUESTS_TABLE, ...), defaulting to the template's names."""
    return {env: os.environ.get(env) or default for env, (default, *_) in TABLES.items()}


def endpoint_url() -> str | None:
    """AWS_ENDPOINT_URL_DYNAMODB or AWS_ENDPOINT_URL (e.g. DynamoDB Local), or None for AWS itself."""
    return os.environ.get("AWS_ENDPOINT_URL_DYNAMODB") or os.environ.get("AWS_ENDPOINT_URL") or None


def dynamodb_resource() -> Any:
    import boto3  # pyright: ignore[reportMissingImports]  # in the Lambda runtime; a dev dependency locally

    return boto3.resource("dynamodb", endpoint_url=endpoint_url(), config=client_config())


def dynamo_store(db: Any = None) -> DynamoStore:
    """The store for the deployed stack (or DynamoDB Local). Table names come from the environment."""
    db = db if db is not None else dynamodb_resource()
    names = table_names()
    return DynamoStore(
        db.Table(names["GUESTS_TABLE"]),
        db.Table(names["TABLES_TABLE"]),
        db.Table(names["RULES_TABLE"]),
        db.Table(names["PLANS_TABLE"]),
        db.Table(names["ATTEMPTS_TABLE"]),
        db.Table(names["DESK_TABLE"]),
    )


def create_tables(db: Any = None) -> list[str]:
    """Create the tables as template.yaml defines them, for moto and DynamoDB Local.
    Never used against AWS itself: there, the SAM stack owns the tables."""
    db = db if db is not None else dynamodb_resource()
    created = []
    for env, (default, partition, sort, sort_type) in TABLES.items():
        name = os.environ.get(env) or default
        table = db.create_table(
            TableName=name,
            BillingMode="PAY_PER_REQUEST",
            AttributeDefinitions=[
                {"AttributeName": partition, "AttributeType": "S"},
                {"AttributeName": sort, "AttributeType": sort_type},
            ],
            KeySchema=[
                {"AttributeName": partition, "KeyType": "HASH"},
                {"AttributeName": sort, "KeyType": "RANGE"},
            ],
        )
        table.wait_until_exists()
        db.meta.client.update_time_to_live(
            TableName=name, TimeToLiveSpecification={"Enabled": True, "AttributeName": TTL_ATTRIBUTE}
        )
        created.append(name)
    return created
