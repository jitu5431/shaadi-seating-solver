"""HTTP API handlers for AWS Lambda (API Gateway HTTP API, payload format 2.0).

    GET  /health                           the API is up; which adapters and access mode it uses
    POST /sessions                         a visitor's own copy of the sample event (201), for 7 days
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

The page's own routes (venue, guests, seat requests) are in desk_api.py.

The handlers are thin: they check the input, then call the Store and WorkflowRunner
ports (services.py picks the adapters). Every response is JSON with CORS headers.
Errors look like {"error": {"code": "not_found", "message": "..."}}, with the codes

    invalid_request      400  the request is wrong; the message says how
    forbidden            403  not allowed on the public demo (DEMO_ACCESS=sessions)
    not_found            404
    conflict             409  e.g. an RSVP before the event has a plan
    payload_too_large    413  a body over 16 KB (128 KB for a venue or a guest list)
    internal_error       500  a bug, or a database or workflow error that a retry will not fix
    service_unavailable  503  DynamoDB or Step Functions busy or unreachable: retry after Retry-After seconds

429 comes from throttling, before any handler runs: API Gateway's own {"message": "Too Many
Requests"} on AWS, and {"error": {"code": "rate_limited", ...}} from the local dev server.
A message never carries an exception's text, a stack trace or a file path: those go to the
logs, which get one JSON line per request (logs.py), never with the request's body.

Access (DEMO_ACCESS, see services.py):

    open      any event can be seeded, solved and given late RSVPs: local runs and tests.
    sessions  the public demo on AWS. Each visitor works on an own copy of the sample
              (POST /sessions), under an unguessable id, and its data expires after 7 days.
              Seeding needs the organiser's IAM credentials (the route's AWS_IAM authorizer,
              checked here again), and every other event is read-only.
"""

from __future__ import annotations

import base64
import json
import logging
import math
import re
import time
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib import resources
from typing import Any

from . import logs, services
from .aws_errors import is_aws_error, is_transient
from .logs import log_event
from .models import Event
from .ports import EXECUTION_ID, SESSION_ID, SESSION_TTL_DAYS, new_session_id, now_iso, session_expiry
from .services import Services
from .workflow import compare_plans

LOG = logging.getLogger(__name__)
logs.configure_for_lambda()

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
MAX_AGE = 120
# Not allowed in a party name: control characters (C0, DEL and C1), lone surrogates, and line
# and paragraph separators. Format characters (Cf) are allowed: Indic scripts need ZWJ and ZWNJ.
FORBIDDEN_IN_NAMES = frozenset({"Cc", "Cs", "Zl", "Zp"})
# How long a client should wait after a 503 before trying again, in seconds.
RETRY_AFTER_S = 2
# What a 503 means for the request that got it: whether something may have changed.
UNAVAILABLE = {
    "POST /sessions": (
        "The database is busy or could not be reached, so your copy of the sample was not made. "
        "Try again in a moment."
    ),
    "POST /events/{eventId}/seed": (
        "The database is busy or could not be reached, so the sample may be only partly loaded. "
        "Loading it again is safe."
    ),
    "POST /events/{eventId}/solve": (
        "The database or the workflow service is busy or could not be reached, so it is not known "
        "whether the solve started. Check the latest plan in a moment before you try again."
    ),
    "POST /events/{eventId}/rsvp": (
        "The database or the workflow service is busy or could not be reached, so it is not known "
        "whether the RSVP started. Check the latest plan in a moment before you try again."
    ),
}
UNAVAILABLE_WRITE = (
    "The database is busy or could not be reached, so it is not known whether this was saved. "
    "Reload the page to check before you try again."
)
UNAVAILABLE_READ = "The database or the workflow service is busy or could not be reached. Try again in a moment."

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


def _forbidden(message: str) -> ApiError:
    return ApiError(403, "forbidden", message)


def _not_found(message: str) -> ApiError:
    return ApiError(404, "not_found", message)


def _too_large(limit: int) -> ApiError:
    return ApiError(413, "payload_too_large", f"The request body is larger than {limit // 1024} KB.")


@dataclass
class Request:
    path: Mapping[str, str] = field(default_factory=dict)
    query: Mapping[str, str] = field(default_factory=dict)
    body: str | None = None
    # API Gateway's requestContext. For a request signed with IAM credentials it names the
    # caller in authorizer.iam (never logged: that holds an access key id).
    context: Mapping[str, Any] = field(default_factory=dict)


def allowed_origin(setting: str, origin: str | None) -> str | None:
    """The Access-Control-Allow-Origin for a request from ``origin``. ``setting``
    (CORS_ALLOW_ORIGIN) is "*" or a comma-separated list of exact origins. A listed origin
    is sent back; any other gets None: no CORS headers, so the browser blocks the response.
    A request without an Origin header (curl, tests) gets the first listed origin."""
    allowed = [o.strip() for o in setting.split(",") if o.strip()] or ["*"]
    if "*" in allowed:
        return "*"
    if not origin:
        return allowed[0]
    return origin if origin in allowed else None


def cors_headers(origin: str | None = "*") -> dict[str, str]:
    if origin is None:
        return {"vary": "origin"}
    headers = {
        "access-control-allow-origin": origin,
        "access-control-allow-methods": "GET,POST,OPTIONS",
        "access-control-allow-headers": "content-type",
        "access-control-max-age": "600",
    }
    if origin != "*":
        headers["vary"] = "origin"  # the answer depends on the request's origin
    return headers


def respond(status: int, body: Any, origin: str | None = "*", headers: Mapping[str, str] | None = None) -> Response:
    return {
        "statusCode": status,
        "headers": {
            "content-type": "application/json",
            "cache-control": "no-store",
            **cors_headers(origin),
            **(headers or {}),
        },
        "body": json.dumps(body, ensure_ascii=False),
        "isBase64Encoded": False,
    }


def error(
    status: int, code: str, message: str, origin: str | None = "*", headers: Mapping[str, str] | None = None
) -> Response:
    return respond(status, {"error": {"code": code, "message": message}}, origin, headers)


def header(event: LambdaEvent, name: str) -> str | None:
    """A request header, whatever the case of its name (API Gateway sends them in lower case)."""
    headers = event.get("headers")
    if isinstance(headers, Mapping):
        for key, value in headers.items():
            if isinstance(key, str) and key.lower() == name and isinstance(value, str):
                return value
    return None


def _request(event: LambdaEvent, limit: int = MAX_BODY_BYTES) -> Request:
    body = event.get("body")
    if body is not None and not isinstance(body, str):
        raise _invalid("The request body must be text.")
    if body is not None and event.get("isBase64Encoded"):
        if len(body) > 4 * math.ceil(limit / 3):  # refused before decoding anything
            raise _too_large(limit)
        try:
            body = base64.b64decode(body, validate=True).decode("utf-8")
        except ValueError:  # bad base64 (binascii.Error), non-ASCII text, or not UTF-8 inside
            raise _invalid("The request body is not valid base64-encoded UTF-8 text.") from None
    # Every character takes at least one byte, so the cheap check goes first.
    if body is not None and (
        len(body) > limit or len(body.encode("utf-8", "surrogatepass")) > limit
    ):
        raise _too_large(limit)
    context = event.get("requestContext")
    return Request(
        path=event.get("pathParameters") or {},
        query=event.get("queryStringParameters") or {},
        body=body,
        context=context if isinstance(context, Mapping) else {},
    )


def _log_ids(event: LambdaEvent, body: Any) -> dict[str, Any]:
    """The ids for a request's log line: only values in the API's own formats, never raw input."""
    path = event.get("pathParameters")
    path = path if isinstance(path, Mapping) else {}
    answer = body if isinstance(body, Mapping) else {}
    ids: dict[str, Any] = {}
    event_id = path.get("eventId") or answer.get("eventId")
    if isinstance(event_id, str) and EVENT_ID.fullmatch(event_id):
        ids["event_id"] = event_id
    execution_id = path.get("executionId") or answer.get("executionId")
    if isinstance(execution_id, str) and EXECUTION_ID.fullmatch(execution_id):
        ids["execution_id"] = execution_id
    context = event.get("requestContext")
    if isinstance(context, Mapping) and isinstance(context.get("requestId"), str):
        ids["api_request_id"] = context["requestId"][:64]
    return ids


def endpoint(
    route_key: str, *, max_body: int = MAX_BODY_BYTES
) -> Callable[[Callable[[Request, Services], tuple[int, Any]]], Handler]:
    """Make a Lambda handler for a route: parse the request, call the route's function,
    and answer errors in the common format. Unexpected errors become a 500, or a 503 when
    DynamoDB or Step Functions was busy or unreachable; their details stay in the logs.
    Every request writes one JSON log line: route, status, duration and ids."""

    def decorate(fn: Callable[[Request, Services], tuple[int, Any]]) -> Handler:
        def handler(event: LambdaEvent, context: Any) -> Response:
            started = time.perf_counter()
            origin: str | None = "*"
            body: Any = None
            error_code: str | None = None
            category: str | None = None
            try:
                svc = services.get()
                origin = allowed_origin(svc.cors_origin, header(event, "origin"))
                status, body = fn(_request(event, max_body), svc)
                response = respond(status, body, origin)
            except ApiError as exc:
                error_code = exc.code
                response = error(exc.status, exc.code, exc.message, origin)
            except Exception as exc:
                category = "storage" if is_aws_error(exc) else "internal"
                if is_transient(exc):
                    error_code, category = "service_unavailable", "unavailable"
                    message = UNAVAILABLE.get(
                        route_key, UNAVAILABLE_WRITE if route_key.startswith("POST ") else UNAVAILABLE_READ
                    )
                    response = error(503, error_code, message, origin, {"retry-after": str(RETRY_AFTER_S)})
                else:
                    error_code = "internal_error"
                    message = (
                        "The server's database or workflow service refused the request. The details are in the server logs."
                        if category == "storage"
                        else "Something went wrong on the server. The details are in its logs."
                    )
                    response = error(500, error_code, message, origin)
                LOG.exception(
                    "request failed",
                    extra=logs.fields({"route": route_key, "error_code": error_code, "error_category": category, **_log_ids(event, None)}),
                )
            status_code = int(response["statusCode"])
            log_event(
                LOG,
                "request finished",
                level=logging.WARNING if status_code >= 500 else logging.INFO,
                route=route_key,
                http_status=status_code,
                duration_ms=round((time.perf_counter() - started) * 1000),
                error_code=error_code,
                error_category=category,
                **_log_ids(event, body),
            )
            return response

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
        return error(404, "not_found", f"There is no route {key[:80]!r}.")
    return handler(event, context)


# ---- input ----


def _event_id(req: Request) -> str:
    event_id = req.path.get("eventId", "")
    if not isinstance(event_id, str) or not EVENT_ID.fullmatch(event_id):
        raise _invalid("eventId must be 1 to 64 letters, digits, '-' or '_'.")
    return event_id


def _short(text: str, limit: int = 40) -> str:
    return text if len(text) <= limit else text[:limit] + "..."


def _object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """A JSON object, refused if it names a field twice (json.loads would keep the last)."""
    data: dict[str, Any] = {}
    for key, value in pairs:
        if key in data:
            raise _invalid(f"The request body gives the field {_short(key)!r} more than once.")
        data[key] = value
    return data


def _no_constant(name: str) -> Any:
    raise _invalid(f"The request body must be standard JSON: {name} is not a JSON number.")


def _body(req: Request, allowed: Sequence[str]) -> dict[str, Any]:
    """The JSON object in the body ({} if there is no body), with only the allowed fields."""
    if req.body is None or not req.body.strip():
        return {}
    try:
        data = json.loads(req.body, object_pairs_hook=_object, parse_constant=_no_constant)
    except RecursionError:
        raise _invalid("The request body is nested too deeply.") from None
    except ValueError:
        raise _invalid("The request body must be JSON.") from None
    if not isinstance(data, dict):
        raise _invalid("The request body must be a JSON object.")
    unknown = sorted(set(data) - set(allowed))
    if unknown:
        known = f" Allowed: {', '.join(allowed)}." if allowed else " This request takes no fields."
        names = ", ".join(_short(name) for name in unknown[:5]) + (", ..." if len(unknown) > 5 else "")
        raise _invalid(f"Unknown field{'s' if len(unknown) > 1 else ''}: {names}.{known}")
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


def _party_name(value: Any) -> str:
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value.strip()) > MAX_PARTY_NAME
        or any(unicodedata.category(c) in FORBIDDEN_IN_NAMES for c in value)
    ):
        raise _invalid(
            f"party is required: the party's name, 1 to {MAX_PARTY_NAME} characters, without control characters or line breaks."
        )
    return value.strip()


def _version(req: Request, name: str) -> int | None:
    raw = req.query.get(name)
    if raw is None or raw == "":
        return None
    if not isinstance(raw, str) or not VERSION.fullmatch(raw) or int(raw) < 1:
        raise _invalid(f"{name} must be a plan version: a whole number from 1.")
    return int(raw)


# ---- access ----


def _signed_by_iam(req: Request) -> bool:
    """Whether API Gateway's IAM authorizer let the request in: it names the caller in
    requestContext.authorizer.iam."""
    authorizer = req.context.get("authorizer")
    iam = authorizer.get("iam") if isinstance(authorizer, Mapping) else None
    return isinstance(iam, Mapping) and bool(iam.get("userArn") or iam.get("userId"))


def _start_a_session() -> str:
    return "Start your own copy of the sample with POST /sessions"


def _writable(svc: Services, event_id: str) -> None:
    """On the public demo, visitors change only their own copies (session events)."""
    if svc.access == "sessions" and not SESSION_ID.fullmatch(event_id):
        raise _forbidden(f"Event {event_id!r} is read-only on this public demo. {_start_a_session()} and try it there.")


def _no_event(svc: Services, event_id: str) -> ApiError:
    if svc.access == "sessions":
        expired = f" Demo copies are deleted {SESSION_TTL_DAYS} days after they are made." if SESSION_ID.fullmatch(event_id) else ""
        return _not_found(f"There is no event {event_id!r}.{expired} {_start_a_session()}.")
    return _not_found(f"There is no event {event_id!r}. Create it with POST /events/{event_id}/seed.")


def _require_event(svc: Services, event_id: str) -> Event:
    event = svc.store.load_event(event_id)
    if event is None:
        raise _no_event(svc, event_id)
    return event


def _no_plan(svc: Services, event_id: str, message: str) -> ApiError:
    """404 for a plan that is not there, or for the event itself if that does not exist
    either. The event is read only on this error path."""
    return _no_event(svc, event_id) if svc.store.load_event(event_id) is None else _not_found(message)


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


def _iso(seconds: int) -> str:
    return datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---- routes ----


@endpoint("GET /health")
def health(req: Request, svc: Services) -> tuple[int, Any]:
    """GET /health: the API is up. Reads nothing from storage."""
    return 200, {
        "status": "ok",
        "service": "shaadi-seating-solver",
        "store": svc.store_backend,
        "workflow": svc.runner.name,
        "access": svc.access,
        "time": now_iso(),
    }


@endpoint("POST /sessions")
def create_session(req: Request, svc: Services) -> tuple[int, Any]:
    """POST /sessions: a new copy of the sample event for one visitor, under an unguessable id.
    Its data expires SESSION_TTL_DAYS days later (DynamoDB TTL)."""
    _body(req, ())
    event_id = new_session_id()
    event = sample_event()
    expires_at = session_expiry(event_id)
    assert expires_at is not None
    svc.store.replace_event(event_id, event, expires_at=expires_at)
    return 201, {"eventId": event_id, "seeded": True, "counts": _counts(event), "expiresAt": _iso(expires_at)}


@endpoint("POST /events/{eventId}/seed")
def seed_event(req: Request, svc: Services) -> tuple[int, Any]:
    """POST /events/{eventId}/seed: load the sample event, replacing the event's guests, tables, rules and plans.
    On the public demo only the organiser can, with IAM credentials."""
    event_id = _event_id(req)
    if svc.access == "sessions" and not _signed_by_iam(req):
        raise _forbidden(
            "Only the organiser can load the sample into an event on this demo: it needs their AWS credentials. "
            f"{_start_a_session()} instead."
        )
    _body(req, ())
    event = sample_event()
    deleted = svc.store.replace_event(event_id, event, expires_at=session_expiry(event_id))
    return 200, {"eventId": event_id, "seeded": True, "counts": _counts(event), "replacedItems": deleted}


@endpoint("GET /events/{eventId}")
def get_event(req: Request, svc: Services) -> tuple[int, Any]:
    """GET /events/{eventId}: the event's guests, tables and rules."""
    event_id = _event_id(req)
    event = _require_event(svc, event_id)
    return 200, {"eventId": event_id, "counts": _counts(event), **event.to_dict()}


@endpoint("GET /events/{eventId}/plans/latest")
def get_latest_plan(req: Request, svc: Services) -> tuple[int, Any]:
    """GET /events/{eventId}/plans/latest: the saved plan with the highest version."""
    event_id = _event_id(req)
    plan = svc.store.latest_plan(event_id)
    if plan is None:
        raise _no_plan(svc, event_id, f"No plan has been saved for event {event_id!r} yet.")
    return 200, plan


@endpoint("POST /events/{eventId}/solve")
def start_solve(req: Request, svc: Services) -> tuple[int, Any]:
    """POST /events/{eventId}/solve: start seating the event. Answers 202 with the execution to poll."""
    event_id = _event_id(req)
    _writable(svc, event_id)
    body = _body(req, ("attempts", "seconds", "seed", "keepGroups", "allowStanding"))
    options = {
        "attempts": _int(body, "attempts", 4, 1, MAX_ATTEMPTS),
        "seconds": _number(body, "seconds", 5, 0, MAX_SECONDS),
        "seed": _int(body, "seed", 1, 0, MAX_SEED),
    }
    if not isinstance(body.get("keepGroups", False), bool):
        raise _invalid("keepGroups must be true or false.")
    if body.get("keepGroups"):
        options["keepGroups"] = True
    # Too few seats: seat people by priority and let the rest stand, instead of failing.
    if not isinstance(body.get("allowStanding", False), bool):
        raise _invalid("allowStanding must be true or false.")
    if body.get("allowStanding"):
        options["allowStanding"] = True
    _require_event(svc, event_id)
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
    _writable(svc, event_id)
    body = _body(req, ("party", "size", "ages", "wheelchair", "attempts", "seconds", "seed"))
    name = _party_name(body.get("party"))
    size = _int(body, "size", None, 1, MAX_PARTY_SIZE)
    ages = body.get("ages")
    if ages is not None and (
        not isinstance(ages, list)
        or len(ages) != size
        or any(isinstance(a, bool) or not isinstance(a, int) or not 0 <= a <= MAX_AGE for a in ages)
    ):
        raise _invalid(f"ages must list {size} whole numbers from 0 to {MAX_AGE}, one per guest, or be left out.")
    request = {
        "party": name,
        "size": size,
        "ages": ages,
        "wheelchair": _int(body, "wheelchair", 0, 0, size),
        "attempts": _int(body, "attempts", 2, 1, MAX_ATTEMPTS),
        "seconds": _number(body, "seconds", 3, 0, MAX_SECONDS),
        "seed": _int(body, "seed", 1, 0, MAX_SEED),
    }
    _require_event(svc, event_id)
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
            raise _no_plan(svc, event_id, f"No plan has been saved for event {event_id!r} yet.")
        to_version = int(to_plan["version"])
    else:
        to_plan = svc.store.get_plan(event_id, to_version)
        if to_plan is None:
            raise _no_plan(svc, event_id, f"Event {event_id!r} has no plan version {to_version}.")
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


from . import desk_api  # noqa: E402, F401  # adds its routes to ROUTES; it imports this module
