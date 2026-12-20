"""Which adapters the API uses, chosen from the environment.

    STORE_BACKEND     memory | dynamodb    default: dynamodb inside AWS Lambda, memory elsewhere
    WORKFLOW_BACKEND  local | aws          default: local
    CORS_ALLOW_ORIGIN                      default: *

DynamoDB settings (table names, AWS_ENDPOINT_URL) are in dynamo_store.py, and the
Step Functions settings (state machine ARNs) in sfn_runner.py.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

from .ports import Store, WorkflowRunner


@dataclass
class Services:
    store: Store
    runner: WorkflowRunner
    store_backend: str = "memory"
    cors_origin: str = "*"


def from_env(env: Mapping[str, str] | None = None) -> Services:
    env = os.environ if env is None else env
    in_lambda = bool(env.get("AWS_LAMBDA_FUNCTION_NAME"))

    store_backend = (env.get("STORE_BACKEND") or ("dynamodb" if in_lambda else "memory")).lower()
    store: Store
    if store_backend == "memory":
        from .memory_store import InMemoryStore

        store = InMemoryStore()
    elif store_backend == "dynamodb":
        from .dynamo_store import dynamo_store

        store = dynamo_store()
    else:
        raise ValueError(f"STORE_BACKEND must be memory or dynamodb, not {store_backend!r}.")

    workflow_backend = (env.get("WORKFLOW_BACKEND") or "local").lower()
    runner: WorkflowRunner
    if workflow_backend == "local":
        from .local_runner import LocalWorkflowRunner

        # Lambda freezes a function when its handler returns, so there a workflow runs to the end first.
        runner = LocalWorkflowRunner(store, background=not in_lambda)
    elif workflow_backend == "aws":
        from .sfn_runner import StepFunctionsRunner

        runner = StepFunctionsRunner.from_env()
    else:
        raise ValueError(f"WORKFLOW_BACKEND must be local or aws, not {workflow_backend!r}.")

    return Services(store, runner, store_backend=store_backend, cors_origin=env.get("CORS_ALLOW_ORIGIN") or "*")


_current: Services | None = None


def get() -> Services:
    """The services for this process, made from the environment on first use."""
    global _current
    if _current is None:
        _current = from_env()
    return _current


def use(services: Services | None) -> None:
    """Use these services (tests, the dev server). None goes back to the environment's."""
    global _current
    _current = services
