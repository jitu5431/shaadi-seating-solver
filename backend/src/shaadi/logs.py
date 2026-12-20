"""Structured logs: one JSON object per line, for CloudWatch and the local servers.

    from .logs import log_event
    log_event(LOG, "request finished", route="POST /events/{eventId}/solve", status=202, duration_ms=41)

writes::

    {"timestamp": "2026-12-20T04:31:07.512Z", "level": "INFO", "logger": "shaadi.api",
     "message": "request finished", "route": "POST /events/{eventId}/solve", "status": 202,
     "duration_ms": 41}

``configure()`` gives the root logger this format, in Lambda (replacing the runtime's text
format, and adding its request id) and in the local servers. CloudWatch Logs Insights then
finds every field without parsing.

Only the fields in FIELDS are ever written: ids, counts, durations, scores, statuses and
error categories. Anything else passed to log_event is dropped, so a request body, a guest
or party name, an age or a wheelchair flag cannot reach the logs by accident. Event ids
are logged (chosen by the organiser or the API, never personal data), except that a demo
session's id, which works like a private link, keeps only its last 4 digits. Client
addresses are not logged.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

FIELDS = frozenset(
    {
        "request_id",  # the Lambda invocation
        "api_request_id",  # the API Gateway request
        "function",  # the Lambda function, on AWS
        "operation",  # what ran: a route key, a workflow step, a script action
        "route",
        "method",
        "http_status",
        "error_code",  # the API's error code (invalid_request, not_found, ...)
        "error_category",  # input, infeasible, no_plan, conflict, storage, unavailable, internal, ...
        "error_type",  # an exception's class name, never its message
        "event_id",
        "execution_id",
        "kind",  # solve or rsvp
        "stage",  # a workflow step: ValidateAndPrepare, SolveAttempts, SelectBest, SavePlan
        "status",  # a workflow or attempt status
        "duration_ms",
        "attempts",
        "attempt",
        "seconds_budget",
        "score",
        "hard_violations",
        "moved",
        "guests",
        "version",
        "retry_after_s",
    }
)
# A demo session's event id works like a private link, so logs keep only its last 4 digits.
_SESSION_ID = re.compile(r"session-[0-9a-f]{20}([0-9a-f]{4})")

# LogRecord attributes that are not fields: the formatter skips them.
_RECORD_ATTRIBUTES = frozenset(logging.makeLogRecord({}).__dict__) | {"message", "asctime", "aws_request_id"}


def fields(values: Mapping[str, Any]) -> dict[str, Any]:
    """The allowed, non-empty fields of ``values``, with demo session ids shortened."""
    kept = {k: v for k, v in values.items() if k in FIELDS and v is not None}
    event_id = kept.get("event_id")
    if isinstance(event_id, str):
        found = _SESSION_ID.fullmatch(event_id)
        if found:
            kept["event_id"] = f"session-...{found[1]}"
    return kept


def log_event(logger: logging.Logger, message: str, *, level: int = logging.INFO, **values: Any) -> None:
    """Log ``message`` with the allowed fields of ``values`` (see FIELDS)."""
    if logger.isEnabledFor(level):
        logger.log(level, message, extra=fields(values))


class JsonFormatter(logging.Formatter):
    """A log record as one line of JSON: timestamp, level, logger, message, then the fields."""

    def format(self, record: logging.LogRecord) -> str:
        moment = datetime.fromtimestamp(record.created, UTC)
        data: dict[str, Any] = {
            "timestamp": moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z",
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        request_id = getattr(record, "aws_request_id", None)  # set by the Lambda runtime's log filter
        if request_id and request_id != "None":
            data["request_id"] = request_id
        function = os.environ.get("AWS_LAMBDA_FUNCTION_NAME")
        if function:
            data["function"] = function
        for key, value in record.__dict__.items():
            if key in FIELDS and key not in _RECORD_ATTRIBUTES and value is not None:
                data[key] = value
        if record.exc_info and record.exc_info[0] is not None:
            data["error_type"] = record.exc_info[0].__name__
            # The traceback stays in the server's logs; responses never carry it.
            data["exception"] = self.formatException(record.exc_info)
        return json.dumps(data, ensure_ascii=False, default=str)


QUIET_LOGGERS = ("boto3", "botocore", "urllib3")


def configure(level: int = logging.INFO) -> None:
    """Write the root logger's records as JSON lines, at ``level`` and above. In Lambda this
    replaces the runtime's text format on its handlers; elsewhere it adds a handler on stderr.
    Safe to call again."""
    root = logging.getLogger()
    if not root.handlers:
        root.addHandler(logging.StreamHandler(sys.stderr))
    for handler in root.handlers:
        if not isinstance(handler.formatter, JsonFormatter):
            handler.setFormatter(JsonFormatter())
    root.setLevel(level)
    # The AWS SDK's own INFO lines (where it found credentials, each retry) are noise here.
    for name in QUIET_LOGGERS:
        logging.getLogger(name).setLevel(max(level, logging.WARNING))


def configure_for_lambda() -> None:
    """configure() when running in AWS Lambda (or sam local); nothing elsewhere, so tests and
    other programs keep their own logging set-up."""
    if os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
        configure()
