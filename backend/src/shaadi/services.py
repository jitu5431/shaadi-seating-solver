"""Which adapters the API uses, chosen from the environment.

    STORE_BACKEND     memory | dynamodb    default: dynamodb inside AWS Lambda, memory elsewhere
    WORKFLOW_BACKEND  local | aws          default: local
    DEMO_ACCESS       open | sessions      default: open (see api.py). The template sets sessions.
    CORS_ALLOW_ORIGIN                      default: *. Or a comma-separated list of exact origins,
                                           e.g. https://main.d1234.amplifyapp.com
    MAIL_FROM                              default: no email. An address verified in Amazon SES

DynamoDB settings (table names, AWS_ENDPOINT_URL) are in dynamo_store.py, and the
Step Functions settings (state machine ARNs) in sfn_runner.py.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field

from . import notify
from .ports import Store, WorkflowRunner


@dataclass
class Services:
    store: Store
    runner: WorkflowRunner
    store_backend: str = "memory"
    cors_origin: str = "*"
    access: str = "open"
    notifier: notify.Notifier = field(default_factory=notify.NoNotifier)


ACCESS_MODES = ("open", "sessions")


def store_from_env(env: Mapping[str, str] | None = None) -> tuple[str, Store]:
    """The store the environment asks for, and its backend name."""
    env = os.environ if env is None else env
    in_lambda = bool(env.get("AWS_LAMBDA_FUNCTION_NAME"))
    store_backend = (env.get("STORE_BACKEND") or ("dynamodb" if in_lambda else "memory")).lower()
    if store_backend == "memory":
        from .memory_store import InMemoryStore

        return store_backend, InMemoryStore()
    if store_backend == "dynamodb":
        from .dynamo_store import dynamo_store

        return store_backend, dynamo_store()
    raise ValueError(f"STORE_BACKEND must be memory or dynamodb, not {store_backend!r}.")


def from_env(env: Mapping[str, str] | None = None) -> Services:
    env = os.environ if env is None else env
    in_lambda = bool(env.get("AWS_LAMBDA_FUNCTION_NAME"))

    store_backend, store = store_from_env(env)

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

    access = (env.get("DEMO_ACCESS") or "open").lower()
    if access not in ACCESS_MODES:
        raise ValueError(f"DEMO_ACCESS must be open or sessions, not {access!r}.")

    return Services(
        store,
        runner,
        store_backend=store_backend,
        cors_origin=env.get("CORS_ALLOW_ORIGIN") or "*",
        access=access,
        notifier=notify.from_env(env),
    )


_current: Services | None = None
_store: Store | None = None


def get() -> Services:
    """The services for this process, made from the environment on first use."""
    global _current
    if _current is None:
        _current = from_env()
    return _current


def get_store() -> Store:
    """The store for this process, for the state machine steps (they need no workflow runner):
    the services' store if they are in use, else one made from the environment on first use."""
    global _store
    if _current is not None:
        return _current.store
    if _store is None:
        _store = store_from_env()[1]
    return _store


def use(services: Services | None) -> None:
    """Use these services (tests, the dev server). None goes back to the environment's."""
    global _current
    _current = services
