"""HTTP API handlers for AWS Lambda (API Gateway HTTP API, payload format 2.0).

    POST /events/{eventId}/seed           load the sample event, replacing what the event had
    GET  /events/{eventId}                the event's guests, tables and rules
    GET  /events/{eventId}/plans/latest   the newest saved plan

Every response is JSON. GET /events/{eventId} returns the event in the same shape as
data/sample_event.json, so the solver can read it with Event.from_dict. CORS and
throttling are set on the HTTP API in backend/template.yaml.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from importlib import resources
from typing import Any

from .dynamo_store import dynamo_store
from .models import Event
from .ports import Store

LOG = logging.getLogger(__name__)

# The Lambda package holds only backend/src, so the sample event ships inside this
# package. A test keeps the copy identical to the repo's data/sample_event.json.
SAMPLE_EVENT = ("data", "sample_event.json")

EVENT_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")

Response = dict[str, Any]
Handler = Callable[[dict[str, Any], Any], Response]

_store: Store | None = None


def use_store(store: Store | None) -> None:
    """Use this store instead of DynamoDB (for tests). None goes back to DynamoDB."""
    global _store
    _store = store


def _current_store() -> Store:
    global _store
    if _store is None:
        _store = dynamo_store()
    return _store


def sample_event() -> Event:
    text = resources.files("shaadi").joinpath(*SAMPLE_EVENT).read_text(encoding="utf-8")
    return Event.from_dict(json.loads(text))


def _json(status: int, body: Any) -> Response:
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json"},
        "body": json.dumps(body, ensure_ascii=False),
    }


def _counts(event: Event) -> dict[str, int]:
    return {
        "guests": len(event.guests),
        "parties": len(event.parties()),
        "tables": len(event.tables),
        "rules": len(event.rules),
        "seatsNeeded": event.seats_needed,
        "seats": event.total_seats,
    }


def _route(fn: Callable[[str, Store], Response]) -> Handler:
    """Make a Lambda handler for an /events/{eventId} route: check the event id, and
    answer unexpected errors with a 500 that keeps the details in the logs."""

    def handler(event: dict[str, Any], context: Any) -> Response:
        event_id = (event.get("pathParameters") or {}).get("eventId", "")
        if not EVENT_ID.fullmatch(event_id):
            return _json(400, {"error": "eventId must be 1 to 64 letters, digits, '-' or '_'."})
        try:
            return fn(event_id, _current_store())
        except Exception:
            LOG.exception("Request for event %s failed", event_id)
            return _json(500, {"error": "Something went wrong. The details are in the function's CloudWatch logs."})

    handler.__name__ = fn.__name__
    handler.__doc__ = fn.__doc__
    return handler


@_route
def seed_event(event_id: str, store: Store) -> Response:
    """POST /events/{eventId}/seed: load the sample event, replacing the event's guests, tables and rules."""
    event = sample_event()
    deleted = store.replace_event(event_id, event)
    return _json(200, {"eventId": event_id, "seeded": True, "counts": _counts(event), "replacedItems": deleted})


@_route
def get_event(event_id: str, store: Store) -> Response:
    """GET /events/{eventId}: the event's guests, tables and rules."""
    event = store.load_event(event_id)
    if event is None:
        return _json(404, {"error": f"There is no event {event_id!r}. Create it with POST /events/{event_id}/seed."})
    return _json(200, {"eventId": event_id, "counts": _counts(event), **event.to_dict()})


@_route
def get_latest_plan(event_id: str, store: Store) -> Response:
    """GET /events/{eventId}/plans/latest: the saved plan with the highest version."""
    plan = store.latest_plan(event_id)
    if plan is None:
        return _json(404, {"error": f"No plan has been saved for event {event_id!r} yet."})
    return _json(200, plan)
