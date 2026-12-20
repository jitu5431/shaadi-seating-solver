"""Which exceptions come from AWS (DynamoDB, Step Functions), and which of those are
transient: worth trying again in a moment.

The API answers a transient error with 503 and Retry-After, and the workflows turn any
AWS error into a sentence without the service's own message (which can name tables and
operations). botocore is imported lazily: the in-memory store never needs it.
"""

from __future__ import annotations

from typing import Any

# Error codes AWS returns when it is overloaded, throttling or briefly unavailable.
TRANSIENT_CODES = frozenset(
    {
        "ProvisionedThroughputExceededException",
        "RequestLimitExceeded",
        "ThrottlingException",
        "Throttling",
        "TooManyRequestsException",
        "LimitExceededException",
        "InternalServerError",
        "InternalFailure",
        "ServiceUnavailable",
        "ServiceUnavailableException",
        "TransactionInProgressException",
        "ExecutionLimitExceeded",  # Step Functions: too many open executions
    }
)


def error_code(exc: BaseException) -> str:
    """The AWS error code of a botocore ClientError ("" for anything else)."""
    response: Any = getattr(exc, "response", None) or {}
    return str(response.get("Error", {}).get("Code", "")) if isinstance(response, dict) else ""


def _botocore() -> Any:
    try:
        from botocore import exceptions  # pyright: ignore[reportMissingImports]
    except ImportError:  # pragma: no cover - botocore is in the Lambda runtime and the dev dependencies
        return None
    return exceptions


def is_aws_error(exc: BaseException) -> bool:
    """An error from an AWS call: a service error, or no answer at all."""
    errors = _botocore()
    return errors is not None and isinstance(exc, (errors.ClientError, errors.BotoCoreError))


def is_transient(exc: BaseException) -> bool:
    """An AWS error that may pass if the call is tried again: throttling, a 5xx, a timeout or
    a lost connection."""
    errors = _botocore()
    if errors is None:
        return False
    if isinstance(exc, (errors.ConnectionError, errors.HTTPClientError)):
        return True  # no answer, a timeout or a closed connection
    if isinstance(exc, errors.ClientError):
        status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
        return error_code(exc) in TRANSIENT_CODES or int(status or 0) >= 500
    return False
