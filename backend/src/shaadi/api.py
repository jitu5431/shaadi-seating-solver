"""HTTP API handlers for AWS Lambda (API Gateway HTTP API, payload format 2.0).

    GET  /health                           the API is up; which adapters it uses
    POST /events/{eventId}/seed            load the sample event, replacing the event and its plans
    GET  /events/{eventId}                 the event's guests, tables and rules
    GET  /events/{eventId}/plans/latest    the newest plan
    POST /events/{eventId}/solve           start a solve (202); poll GET /executions/{executionId}
    GET  /executions/{executionId}         a solve or RSVP run: RUNNING, SUCCEEDED or FAILED
    POST /events/{eventId}/rsvp            seat a late party in the latest plan (202), moving few guests
    GET  /events/{eventId}/diff            what changed between two plan versions

docs/api.md describes every route with examples, and a test checks these handlers
against them. Each route has its own handler, for one Lambda function per route;
``route`` dispatches on the route key, for one function behind every route and for
the local dev server (scripts/dev_server.py).

The handlers are thin: they check the input, then call the Store and WorkflowRunner
ports (services.py picks the adapters). Every response is JSON with CORS headers.
Errors look like {"error": {"code": "not_found", "message": "..."}}, with the codes
invalid_request (400), not_found (404), conflict (409), payload_too_large (413) and
internal_error (500).
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from importlib import resources
from typing import Any

from . import services
from .models import Event
from .ports import EXECUTION_ID, Store, now_iso
from .services import Services
from .workflow import compare_plans

LOG = logging.getLogger(__name__)

# The Lambda package holds only backend/src, so the sample event ships inside this
# package. A test keeps the copy identical to the repo's data/sample_event.json.
SAMPLE_EVENT = ("data", "sample_event.json")

EVENT_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
VERSION = re.compile(r"[0-9]{1,9}")
MAX_BODY_BYTES = 16 * 1024
MAX_ATTEMPTS = 8
MAX_SECONDS = 60
MAX_SEED = 2**31 - 1
MAX_PARTY_SIZE = 20
MAX_PARTY_NAME = 80

Response = dict[str, Any]
LambdaEvent = Mapping[str, Any]
Handler = Callable[[LambdaEvent, Any], Response]

ROUTES: dict[str, Handler] = {}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def _invalid(message: str) -> ApiError:
    return ApiError(400, "invalid_request", message)


def _not_found(message: str) -> ApiError:
    return ApiError(404, "not_found", message)


@dataclass
class Request:
    path: Mapping[str, str] = field(default_factory=dict)
    query: Mapping[str, str] = field(default_factory=dict)
    body: str | None = None


def cors_headers(origin: str = "*") -> dict[str, str]:
    return {
        "access-control-allow-origin": origin,
        "access-control-allow-methods": "GET,POST,OPTIONS",
        "access-control-allow-headers": "content-type",
        "access-control-max-age": "600",
    }


def respond(status: int, body: Any, origin: str = "*") -> Response:
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json", "cache-control": "no-store", **cors_headers(origin)},
        "body": json.dumps(body, ensure_ascii=False),
        "isBase64Encoded": False,
    }


def error(status: int, code: str, message: str, origin: str = "*") -> Response:
    return respond(status, {"error": {"code": code, "message": message}}, origin)


def _request(event: LambdaEvent) -> Request:
    body = event.get("body")
    if body is not None and event.get("isBase64Encoded"):
        try:
            body = base64.b64decode(body, validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError):
            raise _invalid("The request body is not valid base64-encoded UTF-8 text.") from None
    if body is not None and len(body.encode("utf-8")) > MAX_BODY_BYTES:
        raise ApiError(413, "payload_too_large", f"The request body is larger than {MAX_BODY_BYTES // 1024} KB.")
    return Request(path=event.get("pathParameters") or {}, query=event.get("queryStringParameters") or {}, body=body)


def endpoint(route_key: str) -> Callable[[Callable[[Request, Services], tuple[int, Any]]], Handler]:
    """Make a Lambda handler for a route: parse the request, call the route's function,
    and answer errors in the common format. Unexpected errors become a 500 whose
    details stay in the logs."""

    def decorate(fn: Callable[[Request, Services], tuple[int, Any]]) -> Handler:
        def handler(event: LambdaEvent, context: Any) -> Response:
            origin = "*"
            try:
                svc = services.get()
                origin = svc.cors_origin
                status, body = fn(_request(event), svc)
                return respond(status, body, origin)
            except ApiError as exc:
                return error(exc.status, exc.code, exc.message, origin)
            except Exception:
                LOG.exception("%s failed", route_key)
                return error(500, "internal_error", "Something went wrong on the server. The details are in its logs.", origin)

        handler.__name__ = fn.__name__
        handler.__doc__ = fn.__doc__
        ROUTES[route_key] = handler
        return handler

    return decorate


def route(event: LambdaEvent, context: Any) -> Response:
    """One handler for every route: dispatch on the event's routeKey, e.g. "GET /health"."""
    key = str(event.get("routeKey") or "")
    handler = ROUTES.get(key)
    if handler is None:
        return error(404, "not_found", f"There is no route {key!r}.")
    return handler(event, context)


# ---- input ----


def _event_id(req: Request) -> str:
    event_id = req.path.get("eventId", "")
    if not isinstance(event_id, str) or not EVENT_ID.fullmatch(event_id):
        raise _invalid("eventId must be 1 to 64 letters, digits, '-' or '_'.")
    return event_id


def _body(req: Request, allowed: Sequence[str]) -> dict[str, Any]:
    """The JSON object in the body ({} if there is no body), with only the allowed fields."""
    if req.body is None or not req.body.strip():
        return {}
    try:
        data = json.loads(req.body)
    except ValueError:
        raise _invalid("The request body must be JSON.") from None
    if not isinstance(data, dict):
        raise _invalid("The request body must be a JSON object.")
    unknown = sorted(set(data) - set(allowed))
    if unknown:
        known = f" Allowed: {', '.join(allowed)}." if allowed else " This request takes no fields."
        raise _invalid(f"Unknown field{'s' if len(unknown) > 1 else ''}: {', '.join(unknown)}.{known}")
    return data


def _int(data: Mapping[str, Any], name: str, default: int | None, low: int, high: int) -> int:
    value = data.get(name, default)
    if value is None:
        raise _invalid(f"{name} is required: a whole number from {low} to {high}.")
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise _invalid(f"{name} must be a whole number from {low} to {high}.")
    return value


def _number(data: Mapping[str, Any], name: str, default: float, low: float, high: float) -> float:
    value = data.get(name, default)
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or not low <= value <= high
    ):
        raise _invalid(f"{name} must be a number from {low:g} to {high:g}.")
    return value


def _version(req: Request, name: str) -> int | None:
    raw = req.query.get(name)
    if raw is None or raw == "":
        return None
    if not VERSION.fullmatch(raw) or int(raw) < 1:
        raise _invalid(f"{name} must be a plan version: a whole number from 1.")
    return int(raw)


def _no_event(event_id: str) -> ApiError:
    return _not_found(f"There is no event {event_id!r}. Create it with POST /events/{event_id}/seed.")


def _require_event(store: Store, event_id: str) -> Event:
    event = store.load_event(event_id)
    if event is None:
        raise _no_event(event_id)
    return event


def _no_plan(store: Store, event_id: str, message: str) -> ApiError:
    """404 for a plan that is not there, or for the event itself if that does not exist
    either. The event is read only on this error path."""
    return _no_event(event_id) if store.load_event(event_id) is None else _not_found(message)


def sample_event() -> Event:
    text = resources.files("shaadi").joinpath(*SAMPLE_EVENT).read_text(encoding="utf-8")
    return Event.from_dict(json.loads(text))


def _counts(event: Event) -> dict[str, int]:
    return {
        "guests": len(event.guests),
        "parties": len(event.parties()),
        "tables": len(event.tables),
        "rules": len(event.rules),
        "seatsNeeded": event.seats_needed,
        "seats": event.total_seats,
    }


# ---- routes ----


@endpoint("GET /health")
def health(req: Request, svc: Services) -> tuple[int, Any]:
    """GET /health: the API is up. Reads nothing from storage."""
    return 200, {
        "status": "ok",
        "service": "shaadi-seating-solver",
        "store": svc.store_backend,
        "workflow": svc.runner.name,
        "time": now_iso(),
    }


@endpoint("POST /events/{eventId}/seed")
def seed_event(req: Request, svc: Services) -> tuple[int, Any]:
    """POST /events/{eventId}/seed: load the sample event, replacing the event's guests, tables, rules and plans."""
    event_id = _event_id(req)
    _body(req, ())
    event = sample_event()
    deleted = svc.store.replace_event(event_id, event)
    return 200, {"eventId": event_id, "seeded": True, "counts": _counts(event), "replacedItems": deleted}


@endpoint("GET /events/{eventId}")
def get_event(req: Request, svc: Services) -> tuple[int, Any]:
    """GET /events/{eventId}: the event's guests, tables and rules."""
    event_id = _event_id(req)
    event = _require_event(svc.store, event_id)
    return 200, {"eventId": event_id, "counts": _counts(event), **event.to_dict()}


@endpoint("GET /events/{eventId}/plans/latest")
def get_latest_plan(req: Request, svc: Services) -> tuple[int, Any]:
    """GET /events/{eventId}/plans/latest: the saved plan with the highest version."""
    event_id = _event_id(req)
    plan = svc.store.latest_plan(event_id)
    if plan is None:
        raise _no_plan(svc.store, event_id, f"No plan has been saved for event {event_id!r} yet.")
    return 200, plan


@endpoint("POST /events/{eventId}/solve")
def start_solve(req: Request, svc: Services) -> tuple[int, Any]:
    """POST /events/{eventId}/solve: start seating the event. Answers 202 with the execution to poll."""
    event_id = _event_id(req)
    body = _body(req, ("attempts", "seconds", "seed"))
    options = {
        "attempts": _int(body, "attempts", 4, 1, MAX_ATTEMPTS),
        "seconds": _number(body, "seconds", 5, 0, MAX_SECONDS),
        "seed": _int(body, "seed", 1, 0, MAX_SEED),
    }
    _require_event(svc.store, event_id)
    return 202, svc.runner.start_solve(event_id, options)


@endpoint("GET /executions/{executionId}")
def get_execution(req: Request, svc: Services) -> tuple[int, Any]:
    """GET /executions/{executionId}: a solve or RSVP run."""
    execution_id = req.path.get("executionId", "")
    if not isinstance(execution_id, str) or not EXECUTION_ID.fullmatch(execution_id):
        raise _invalid(
            "executionId must be an id that POST .../solve or .../rsvp returned: solve- or rsvp- and 32 hex digits."
        )
    record = svc.runner.describe(execution_id)
    if record is None:
        raise _not_found(f"There is no execution {execution_id!r}.")
    return 200, record


@endpoint("POST /events/{eventId}/rsvp")
def start_rsvp(req: Request, svc: Services) -> tuple[int, Any]:
    """POST /events/{eventId}/rsvp: seat a late party in the latest plan. Answers 202 with the execution to poll."""
    event_id = _event_id(req)
    body = _body(req, ("party", "size", "ages", "wheelchair", "attempts", "seconds", "seed"))
    name = body.get("party")
    if (
        not isinstance(name, str)
        or not name.strip()
        or len(name.strip()) > MAX_PARTY_NAME
        or any(ord(c) < 32 for c in name)
    ):
        raise _invalid(f"party is required: the party's name, 1 to {MAX_PARTY_NAME} characters.")
    size = _int(body, "size", None, 1, MAX_PARTY_SIZE)
    ages = body.get("ages")
    if ages is not None and (
        not isinstance(ages, list)
        or len(ages) != size
        or any(isinstance(a, bool) or not isinstance(a, int) or not 0 <= a <= 120 for a in ages)
    ):
        raise _invalid(f"ages must list {size} whole numbers from 0 to 120, one per guest, or be left out.")
    request = {
        "party": name.strip(),
        "size": size,
        "ages": ages,
        "wheelchair": _int(body, "wheelchair", 0, 0, size),
        "attempts": _int(body, "attempts", 2, 1, MAX_ATTEMPTS),
        "seconds": _number(body, "seconds", 3, 0, MAX_SECONDS),
        "seed": _int(body, "seed", 1, 0, MAX_SEED),
    }
    _require_event(svc.store, event_id)
    if svc.store.latest_plan(event_id) is None:
        raise ApiError(
            409,
            "conflict",
            f"Event {event_id!r} has no seating plan yet. Solve it first with POST /events/{event_id}/solve.",
        )
    return 202, svc.runner.start_rsvp(event_id, request)


@endpoint("GET /events/{eventId}/diff")
def get_diff(req: Request, svc: Services) -> tuple[int, Any]:
    """GET /events/{eventId}/diff?from=1&to=2: guests added, moved and removed between two plan versions.
    ``to`` defaults to the latest plan, ``from`` to the plan ``to`` was built on (or the version before)."""
    event_id = _event_id(req)
    to_version, from_version = _version(req, "to"), _version(req, "from")
    if to_version is None:
        to_plan = svc.store.latest_plan(event_id)
        if to_plan is None:
            raise _no_plan(svc.store, event_id, f"No plan has been saved for event {event_id!r} yet.")
        to_version = int(to_plan["version"])
    else:
        to_plan = svc.store.get_plan(event_id, to_version)
        if to_plan is None:
            raise _no_plan(svc.store, event_id, f"Event {event_id!r} has no plan version {to_version}.")
    if from_version is None:
        from_version = int(to_plan.get("parentVersion") or to_version - 1)
        if from_version < 1:
            raise _not_found(
                f"Plan version {to_version} is the first plan of event {event_id!r}: there is nothing to compare it with."
            )
    from_plan = svc.store.get_plan(event_id, from_version)
    if from_plan is None:
        raise _not_found(f"Event {event_id!r} has no plan version {from_version}.")
    diff = compare_plans(from_plan["assignments"], to_plan["assignments"])
    return 200, {"eventId": event_id, "from": from_version, "to": to_version, "diff": diff}
