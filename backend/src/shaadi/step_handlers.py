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
cause (sfn_runner.error_text reads it back). Any other exception is logged and
becomes a WorkflowError with the sentence the local runner uses.
"""

from __future__ import annotations

import functools
import logging
from collections.abc import Callable, Mapping
from typing import Any

from . import services, workflow
from .ports import Item, Store
from .workflow import WorkflowError

LOG = logging.getLogger(__name__)
LOG.setLevel(logging.INFO)


def _step(fn: Callable[[Store, Mapping[str, Any]], Item]) -> Callable[[Mapping[str, Any], Any], Item]:
    @functools.wraps(fn)
    def handler(event: Mapping[str, Any], context: Any) -> Item:
        try:
            return fn(services.get_store(), event)
        except WorkflowError:
            raise
        except Exception as exc:
            LOG.exception("Step %s failed", fn.__name__)
            kind = event.get("kind") or "workflow"
            raise WorkflowError(
                f"The {kind} workflow stopped on an unexpected error ({type(exc).__name__}: {exc})."
            ) from exc

    return handler


validate_and_prepare = _step(workflow.validate_and_prepare)
run_attempt = _step(workflow.run_attempt)
select_best = _step(workflow.select_best)
save_plan = _step(workflow.save_plan)
