"""Lambda handlers for the steps of the solve and repair state machines
(backend/statemachines/solve.asl.json and repair.asl.json).

    ValidateAndPrepare  shaadi.step_handlers.validate_and_prepare
    RunAttempt          shaadi.step_handlers.run_attempt  (inside the SolveAttempts map)
    SelectBest          shaadi.step_handlers.select_best
    SavePlan            shaadi.step_handlers.save_plan

Each is a thin wrapper around the step of the same name in workflow.py, with the
store chosen from the environment (DynamoDB inside Lambda). Every step takes and
returns a small JSON state: plans stay in DynamoDB.

A WorkflowError ends the invocation with a Lambda error whose message is a readable
sentence; the state machine catches it and fails the execution with it as the
cause (sfn_runner.error_text reads it back). Any other exception is logged, with
its traceback, and becomes a WorkflowError with the sentence the local runner uses
(workflow.failure), which never carries the exception's own text.

Each invocation writes one JSON log line (logs.py): the step, the execution and
event ids, how long it took, and its numbers (attempts, score, version, guests
moved), or the failure's category.
"""

from __future__ import annotations

import functools
import logging
import time
from collections.abc import Callable, Mapping
from typing import Any

from . import logs, services, workflow
from .aws_errors import is_aws_error
from .logs import log_event
from .ports import Item, Store
from .workflow import WorkflowError

LOG = logging.getLogger(__name__)
logs.configure_for_lambda()


def _step(stage: str, fn: Callable[[Store, Mapping[str, Any]], Item]) -> Callable[[Mapping[str, Any], Any], Item]:
    @functools.wraps(fn)
    def handler(event: Mapping[str, Any], context: Any) -> Item:
        started = time.perf_counter()
        kind = str(event.get("kind") or "workflow")
        ids = {
            "operation": "workflow step",
            "stage": stage,
            "execution_id": event.get("executionId"),
            "event_id": event.get("eventId"),
            "kind": kind,
            "request_id": getattr(context, "aws_request_id", None),
        }

        def elapsed() -> int:
            return round((time.perf_counter() - started) * 1000)

        try:
            out = fn(services.get_store(), event)
        except WorkflowError as exc:
            log_event(LOG, "workflow step failed", level=logging.WARNING, duration_ms=elapsed(), error_category=exc.category, **ids)
            raise
        except Exception as exc:
            category = "storage" if is_aws_error(exc) else "internal"
            LOG.exception("workflow step failed unexpectedly", extra=logs.fields({**ids, "duration_ms": elapsed(), "error_category": category}))
            raise workflow.failure(kind, stage, exc) from exc
        log_event(LOG, "workflow step finished", duration_ms=elapsed(), **ids, **workflow.step_fields(stage, out))
        return out

    return handler


validate_and_prepare = _step("ValidateAndPrepare", workflow.validate_and_prepare)
run_attempt = _step(workflow.ATTEMPT_STEP, workflow.run_attempt)
select_best = _step("SelectBest", workflow.select_best)
save_plan = _step("SavePlan", workflow.save_plan)
