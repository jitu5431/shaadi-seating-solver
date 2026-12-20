"""Ports: what the application needs from the outside world.

The handlers and workflows depend only on these interfaces. The adapters that
implement them live in their own modules, so the same code runs against
AWS and against local stand-ins:

    Store           InMemoryStore (memory_store.py), DynamoStore (dynamo_store.py)
    WorkflowRunner  LocalWorkflowRunner (local_runner.py), StepFunctionsRunner (sfn_runner.py)

Records are plain JSON-ready dicts. Fields the API adds are camelCase; the
solver's own structures inside them (``metrics``, ``diff``) keep their
snake_case keys.

Plan record, one per version of an event's seating (versions count 1, 2, ...)::

    eventId, version, kind ("solve" or "rsvp"), createdAt, executionId,
    parentVersion (the plan an RSVP started from; None for a solve), stage,
    party (the late party for an RSVP; None for a solve), diff (None for a solve),
    status, score, metrics, reasons, assignments

Execution record, one per workflow run::

    executionId, eventId, kind, status ("RUNNING", "SUCCEEDED" or "FAILED"),
    startedAt, finishedAt, input, result (when SUCCEEDED), error (a readable
    sentence, when FAILED)

Attempt record, one per solver attempt of an execution: attempt, seed, status,
score, metrics, reasons, assignments (and, for an RSVP, stage and diff).
"""

from __future__ import annotations

import re
import secrets
import time
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Protocol

from .models import Event, Guest

Item = dict[str, Any]

KINDS = ("solve", "rsvp")
STATUSES = ("RUNNING", "SUCCEEDED", "FAILED")
EXECUTION_ID = re.compile(r"(solve|rsvp)-[0-9a-f]{32}")
# Attempt ids in the attempts table and in the state machines: attempt-000, attempt-001, ...
ATTEMPT_PREFIX = "attempt-"
# A demo session is one visitor's private copy of the sample event (POST /sessions), under an
# unguessable id. Its items expire (DynamoDB TTL) SESSION_TTL_DAYS after they are written.
SESSION_PREFIX = "session-"
SESSION_ID = re.compile(r"session-[0-9a-f]{24}")
SESSION_TTL_DAYS = 7


class ConflictError(Exception):
    """A conditional write lost: the plan version (or a new guest id) already exists,
    or the plan it builds on is gone. Nothing was written."""


class Store(Protocol):
    """Storage for events (guests, tables and rules), their plans, and workflow runs."""

    def replace_event(self, event_id: str, event: Event, *, expires_at: int | None = None) -> int:
        """Store the event, replacing everything the event id had: its guests, tables,
        rules and plans. Returns how many old items were deleted. ``expires_at`` (Unix
        seconds) lets a store that can expire items (DynamoDB TTL) remove them then."""
        ...

    def load_event(self, event_id: str) -> Event | None:
        """The stored event, guests and tables in their original order; None if there is none."""
        ...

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
        """Save a new plan version, and return its number.

        ``version=None`` takes the next version after the latest. A given version must
        not exist yet, unless the same execution (``record["executionId"]``) saved it: then
        this is a retry of a save that went through, and it returns that version without
        writing again. If ``record["parentVersion"]`` is set, that plan must still exist.
        ``new_guests`` (a late party) are added to the event in the same atomic write,
        at positions from ``first_position``; their ids must be new. ``removed_guests`` (ids)
        leave the event in that write too; they must still be in it. If any condition fails, nothing is written and ConflictError is raised.
        """
        ...

    def latest_plan(self, event_id: str) -> Item | None:
        """The plan with the highest version, or None."""
        ...

    def get_plan(self, event_id: str, version: int) -> Item | None: ...

    def put_desk(self, key: str, item_id: str, record: Item, expires_at: int | None = None) -> None:
        """Create or replace a seating desk record (desk_api.py): a wedding's name and venue,
        a seat request, or a join code. ``key`` is the event id or the join code."""
        ...

    def get_desk(self, key: str, item_id: str) -> Item | None: ...

    def list_desk(self, key: str, prefix: str) -> list[Item]:
        """The key's records whose item id starts with ``prefix``, in item id order."""
        ...

    def delete_desk(self, key: str, item_id: str) -> None: ...

    def put_attempt(self, execution_id: str, attempt: int, record: Item) -> None: ...

    def list_attempts(self, execution_id: str) -> list[Item]:
        """The execution's attempts, in attempt order."""
        ...

    def put_execution(self, record: Item) -> None:
        """Create or replace the execution record ``record["executionId"]``."""
        ...

    def get_execution(self, execution_id: str) -> Item | None: ...


class WorkflowRunner(Protocol):
    """Runs the solve and late-RSVP workflows. ``start_*`` return the new execution
    record (status RUNNING); ``describe`` returns its current state."""

    name: str

    def start_solve(self, event_id: str, options: Item) -> Item: ...

    def start_rsvp(self, event_id: str, request: Item) -> Item: ...

    def describe(self, execution_id: str) -> Item | None: ...


def new_session_id() -> str:
    """A fresh demo-session event id: session- and 24 random hex digits (96 bits)."""
    return f"{SESSION_PREFIX}{secrets.token_hex(12)}"


def session_expiry(event_id: str, now: float | None = None) -> int | None:
    """When a demo session's items expire (Unix seconds), counted from ``now``; None for any
    other event, whose items never expire."""
    if not SESSION_ID.fullmatch(event_id):
        return None
    return int(time.time() if now is None else now) + SESSION_TTL_DAYS * 24 * 3600


def now_iso() -> str:
    """The current UTC time, e.g. 2026-12-19T17:02:11Z."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def iso(moment: datetime) -> str:
    """A datetime as an ISO 8601 UTC string like now_iso's."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_execution_id(kind: str) -> str:
    """A fresh execution id, e.g. solve-3f2a... (32 hex digits). Also a valid Step Functions execution name."""
    if kind not in KINDS:
        raise ValueError(f"Unknown workflow kind {kind!r}.")
    return f"{kind}-{uuid.uuid4().hex}"


def new_execution(kind: str, event_id: str, params: Item, execution_id: str | None = None) -> Item:
    """The record of an execution that has just started."""
    return {
        "executionId": execution_id or new_execution_id(kind),
        "eventId": event_id,
        "kind": kind,
        "status": "RUNNING",
        "startedAt": now_iso(),
        "finishedAt": None,
        "input": dict(params),
        "result": None,
        "error": None,
    }


def attempt_id(attempt: int) -> str:
    """The id of attempt number ``attempt``: 3 -> attempt-003."""
    return f"{ATTEMPT_PREFIX}{attempt:03d}"


def attempt_number(attempt_id: str) -> int:
    """attempt-003 -> 3."""
    if not attempt_id.startswith(ATTEMPT_PREFIX):
        raise ValueError(f"Not an attempt id: {attempt_id!r}.")
    return int(attempt_id[len(ATTEMPT_PREFIX) :])
