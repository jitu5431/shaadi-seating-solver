"""DynamoDB storage for events and plans.

Items (the keys are defined in backend/template.yaml):

    shaadi-guests   eventId, guestId  + position, name, partyId, age, isElder, usesWheelchair
    shaadi-tables   eventId, tableId  + position, capacity, zone, accessible, x, y
    shaadi-rules    eventId, ruleId   + position, type, guestIds
    shaadi-plans    eventId, version (a number) + the plan's own fields

``position`` keeps each list in its original order, so an event read back is exactly
the event that was stored; the solver's results depend on that order. ``isElder`` is
stored for people browsing the table and ignored on reading: the model derives it
from the age.
"""

from __future__ import annotations

import os
from decimal import Decimal
from typing import Any, Protocol

from .models import Event, Guest, Rule, Table

Item = dict[str, Any]


class Store(Protocol):
    def replace_event(self, event_id: str, event: Event) -> int: ...

    def load_event(self, event_id: str) -> Event | None: ...

    def latest_plan(self, event_id: str) -> Item | None: ...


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


def _by_position(item: Item) -> int:
    return int(item["position"])


class DynamoStore:
    """A Store on boto3 DynamoDB Table resources (or anything with the same query and batch_writer)."""

    def __init__(self, guests: Any, tables: Any, rules: Any, plans: Any) -> None:
        self.guests = guests
        self.tables = tables
        self.rules = rules
        self.plans = plans

    def replace_event(self, event_id: str, event: Event) -> int:
        """Store the event's guests, tables and rules, and delete any others stored under
        the same event id. Returns how many old items were deleted."""
        parts = [
            (self.guests, "guestId", [guest_item(event_id, i, g) for i, g in enumerate(event.guests)]),
            (self.tables, "tableId", [table_item(event_id, i, t) for i, t in enumerate(event.tables)]),
            (self.rules, "ruleId", [rule_item(event_id, i, r) for i, r in enumerate(event.rules)]),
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
        guests = self._query(self.guests, event_id)
        tables = self._query(self.tables, event_id)
        if not guests and not tables:
            return None
        rules = self._query(self.rules, event_id)
        return Event(
            guests=[guest_from_item(i) for i in sorted(guests, key=_by_position)],
            tables=[table_from_item(i) for i in sorted(tables, key=_by_position)],
            rules=[rule_from_item(i) for i in sorted(rules, key=_by_position)],
        )

    def latest_plan(self, event_id: str) -> Item | None:
        """The plan with the highest version for the event, or None."""
        response = self.plans.query(
            KeyConditionExpression="eventId = :e",
            ExpressionAttributeValues={":e": event_id},
            ScanIndexForward=False,
            Limit=1,
        )
        items = response.get("Items", [])
        return plain(items[0]) if items else None

    def _query(self, table: Any, event_id: str, **extra: Any) -> list[Item]:
        """Every item for the event, following DynamoDB's pages."""
        kwargs: dict[str, Any] = {
            "KeyConditionExpression": "eventId = :e",
            "ExpressionAttributeValues": {":e": event_id},
            **extra,
        }
        items: list[Item] = []
        while True:
            response = table.query(**kwargs)
            items.extend(response.get("Items", []))
            last = response.get("LastEvaluatedKey")
            if not last:
                return items
            kwargs["ExclusiveStartKey"] = last

    def _sort_keys(self, table: Any, event_id: str, sort_key: str) -> list[Any]:
        items = self._query(table, event_id, ProjectionExpression="#k", ExpressionAttributeNames={"#k": sort_key})
        return [item[sort_key] for item in items]


def dynamo_store() -> DynamoStore:
    """The store for the deployed stack. Table names come from the function's environment."""
    import boto3  # pyright: ignore[reportMissingImports]  # provided by the Lambda runtime

    db = boto3.resource("dynamodb")
    env = os.environ
    return DynamoStore(
        db.Table(env["GUESTS_TABLE"]),
        db.Table(env["TABLES_TABLE"]),
        db.Table(env["RULES_TABLE"]),
        db.Table(env["PLANS_TABLE"]),
    )
