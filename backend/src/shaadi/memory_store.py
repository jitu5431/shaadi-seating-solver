"""In-memory adapter for the Store port: for tests and the local dev server.

It keeps the same rules as DynamoStore: records must be JSON-ready, plan
versions are written only if they are new, and an RSVP's plan and guests are
saved together or not at all. Records go in and come out as copies, so callers
cannot change what is stored. Thread-safe; data lives only as long as the process.
"""

from __future__ import annotations

import copy
import json
import threading
from collections.abc import Sequence

from .models import Event, Guest
from .ports import ConflictError, Item


def _json_copy(record: Item) -> Item:
    """A deep copy that only JSON-ready data survives (as in DynamoDB, a record must be plain data)."""
    return json.loads(json.dumps(record, allow_nan=False))


class InMemoryStore:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._events: dict[str, Event] = {}
        self._plans: dict[str, dict[int, Item]] = {}
        self._attempts: dict[str, dict[int, Item]] = {}
        self._executions: dict[str, Item] = {}
        self._desk: dict[str, dict[str, Item]] = {}

    def replace_event(self, event_id: str, event: Event, *, expires_at: int | None = None) -> int:
        # expires_at is ignored: everything here lasts only as long as the process.
        with self._lock:
            old = self._events.get(event_id)
            deleted = 0
            if old is not None:
                for before, after, key in (
                    (old.guests, event.guests, lambda g: g.id),
                    (old.tables, event.tables, lambda t: t.id),
                    (old.rules, event.rules, None),
                ):
                    if key is None:  # rules are keyed by position, like DynamoStore's R001, R002, ...
                        deleted += max(0, len(before) - len(after))
                    else:
                        keep = {key(x) for x in after}
                        deleted += sum(1 for x in before if key(x) not in keep)
            deleted += len(self._plans.pop(event_id, {}))
            self._events[event_id] = copy.deepcopy(event)
            return deleted

    def load_event(self, event_id: str) -> Event | None:
        with self._lock:
            event = self._events.get(event_id)
            return copy.deepcopy(event) if event is not None else None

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
        stored = _json_copy(record)
        with self._lock:
            plans = self._plans.setdefault(event_id, {})
            if version is None:
                version = max(plans, default=0) + 1
            if version in plans:
                if record.get("executionId") and plans[version].get("executionId") == record["executionId"]:
                    return version  # a retry of this execution's own save, which went through (as in DynamoStore)
                raise ConflictError(f"Plan version {version} of event {event_id!r} already exists.")
            parent = stored.get("parentVersion")
            if parent is not None and parent not in plans:
                raise ConflictError(f"Plan version {parent} of event {event_id!r}, which this plan builds on, is gone.")
            event = self._events.get(event_id)
            if new_guests or removed_guests:
                if event is None:
                    raise ConflictError(f"There is no event {event_id!r} to add guests to.")
                if not set(removed_guests) <= {g.id for g in event.guests}:
                    raise ConflictError("A guest to remove is already gone.")
                taken = {g.id for g in event.guests} & {g.id for g in new_guests}
                if taken:
                    raise ConflictError(f"Guest ids already exist: {', '.join(sorted(taken))}.")
                guests = [g for g in event.guests if g.id not in removed_guests]
                guests[first_position:first_position] = list(new_guests)
                self._events[event_id] = Event(guests=guests, tables=list(event.tables), rules=list(event.rules))
            stored.pop("eventId", None)
            stored.pop("version", None)
            plans[version] = {"eventId": event_id, "version": version, **stored}
            return version

    def latest_plan(self, event_id: str) -> Item | None:
        with self._lock:
            plans = self._plans.get(event_id)
            return copy.deepcopy(plans[max(plans)]) if plans else None

    def get_plan(self, event_id: str, version: int) -> Item | None:
        with self._lock:
            plan = self._plans.get(event_id, {}).get(version)
            return copy.deepcopy(plan) if plan is not None else None

    def put_desk(self, key: str, item_id: str, record: Item, expires_at: int | None = None) -> None:
        stored = _json_copy(record)
        with self._lock:
            self._desk.setdefault(key, {})[item_id] = stored

    def get_desk(self, key: str, item_id: str) -> Item | None:
        with self._lock:
            return copy.deepcopy(self._desk.get(key, {}).get(item_id))

    def list_desk(self, key: str, prefix: str) -> list[Item]:
        with self._lock:
            items = self._desk.get(key, {})
            return [copy.deepcopy(items[i]) for i in sorted(items) if i.startswith(prefix)]

    def delete_desk(self, key: str, item_id: str) -> None:
        with self._lock:
            self._desk.get(key, {}).pop(item_id, None)

    def put_attempt(self, execution_id: str, attempt: int, record: Item) -> None:
        stored = _json_copy(record)
        with self._lock:
            self._attempts.setdefault(execution_id, {})[attempt] = {**stored, "attempt": attempt}

    def list_attempts(self, execution_id: str) -> list[Item]:
        with self._lock:
            attempts = self._attempts.get(execution_id, {})
            return [copy.deepcopy(attempts[i]) for i in sorted(attempts)]

    def put_execution(self, record: Item) -> None:
        stored = _json_copy(record)
        with self._lock:
            self._executions[stored["executionId"]] = stored

    def get_execution(self, execution_id: str) -> Item | None:
        with self._lock:
            record = self._executions.get(execution_id)
            return copy.deepcopy(record) if record is not None else None
