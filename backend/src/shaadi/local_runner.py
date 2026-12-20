"""LocalWorkflowRunner: the solve and RSVP workflows on this machine, for the dev
server, sam local and the tests. It runs the same steps, in the same order, as the
Step Functions state machines (backend/statemachines/*.asl.json; see workflow.py):

    ValidateAndPrepare -> SolveAttempts (RunAttempt x N, up to 8 at once) -> SelectBest -> SavePlan

Like the state machines, each attempt's full plan goes to the attempts table and only
its summary moves on to SelectBest. The attempts run in worker processes, because
the solver is CPU-bound and threads would share one core under the GIL. Where processes cannot start (AWS Lambda has no
/dev/shm for multiprocessing's locks), or with ``processes=0``, the attempts run one
after another in this process; the results are the same, only slower.

Executions are stored through the Store port, so GET /executions/{id} reads them
the same way whichever runner started them: status RUNNING, then SUCCEEDED with a
result, or FAILED with a readable error.

``background=True`` (the default) runs each workflow in a thread and returns at
once, as Step Functions does. Use ``background=False`` inside Lambda, where threads
stop when the handler returns.
"""

from __future__ import annotations

import logging
import multiprocessing
import os
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import Executor, ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from typing import Any

from . import workflow
from .ports import Item, Store, new_execution, now_iso
from .workflow import WorkflowError

LOG = logging.getLogger(__name__)

MAX_PROCESSES = 8


def default_processes() -> int:
    return max(1, min(MAX_PROCESSES, os.cpu_count() or 1))


class LocalWorkflowRunner:
    name = "local"

    def __init__(
        self,
        store: Store,
        *,
        processes: int | None = None,
        background: bool = True,
        iterations_per_second: int | None = None,
    ) -> None:
        """``processes``: worker processes for the attempts (None: one per CPU, up to 8;
        0: none, run attempts in this process). ``iterations_per_second`` overrides the
        solver's planned iterations per second of budget, for quick tests."""
        self.store = store
        self.processes = default_processes() if processes is None else processes
        self.background = background
        self.iterations_per_second = iterations_per_second
        self._lock = threading.Lock()
        self._pool: Executor | None = None
        self._pool_failed = False
        self._threads: dict[str, threading.Thread] = {}

    # ---- the WorkflowRunner port ----

    def start_solve(self, event_id: str, options: Item) -> Item:
        return self._start("solve", event_id, options)

    def start_rsvp(self, event_id: str, request: Item) -> Item:
        return self._start("rsvp", event_id, request)

    def describe(self, execution_id: str) -> Item | None:
        return self.store.get_execution(execution_id)

    # ---- local extras ----

    def wait(self, execution_id: str, timeout: float | None = None) -> Item | None:
        """Wait for a background execution to finish, and return its record."""
        with self._lock:
            thread = self._threads.get(execution_id)
        if thread is not None:
            thread.join(timeout)
        return self.describe(execution_id)

    def close(self) -> None:
        """Stop the worker processes."""
        with self._lock:
            pool, self._pool = self._pool, None
        if pool is not None:
            pool.shutdown(wait=True, cancel_futures=True)

    # ---- running ----

    def _start(self, kind: str, event_id: str, params: Item) -> Item:
        record = new_execution(kind, event_id, params)
        self.store.put_execution(record)
        if self.background:
            thread = threading.Thread(target=self._run, args=(record,), name=record["executionId"], daemon=True)
            with self._lock:
                self._threads[record["executionId"]] = thread
            thread.start()
        else:
            self._run(record)
        return record

    def _run(self, record: Item) -> None:
        kind = record["kind"]
        final = dict(record)
        try:
            final.update(status="SUCCEEDED", result=self._execute(record))
        except WorkflowError as exc:
            final.update(status="FAILED", error=str(exc))
        except Exception as exc:
            LOG.exception("Execution %s failed", record["executionId"])
            final.update(
                status="FAILED",
                error=f"The {kind} workflow stopped on an unexpected error ({type(exc).__name__}: {exc}).",
            )
        final["finishedAt"] = now_iso()
        try:
            self.store.put_execution(final)
        except Exception:
            LOG.exception("Could not save the final state of execution %s", record["executionId"])
        finally:
            with self._lock:
                self._threads.pop(record["executionId"], None)

    def _execute(self, record: Item) -> Item:
        """The state machine's steps, in its order (workflow.STEPS). Returns SavePlan's result."""
        steps: dict[str, Callable[[Item], Item]] = {
            "ValidateAndPrepare": lambda state: workflow.validate_and_prepare(
                self.store, state, self.iterations_per_second
            ),
            "SolveAttempts": self._solve_attempts,
            "SelectBest": lambda state: workflow.select_best(self.store, state),
            "SavePlan": lambda state: workflow.save_plan(self.store, state),
        }
        state: Item = {k: record[k] for k in ("executionId", "eventId", "kind", "input")}
        for name in workflow.STEPS:
            LOG.debug("Execution %s: %s", record["executionId"], name)
            state = steps[name](state)
        return state

    def _solve_attempts(self, state: Item) -> Item:
        """SolveAttempts: RunAttempt for every item, in the worker processes. The inputs are the
        same for every attempt, so they are read once."""
        items = workflow.attempt_items(state)
        inputs = workflow.attempt_inputs(self.store, items[0]) if items else ()
        records = self._map(workflow.attempt_record, [(item["kind"], inputs, item["spec"]) for item in items])
        results = []
        for record in records:
            LOG.debug("Execution %s: %s %s", state["executionId"], workflow.ATTEMPT_STEP, record["attempt"])
            results.append(workflow.finish_attempt(self.store, state["executionId"], record))
        return {**state, "results": results}

    def _map(self, fn: Callable[..., Item], calls: Sequence[tuple[Any, ...]]) -> list[Item]:
        """fn(*args) for every call: in the worker processes when there are any."""
        pool = self._get_pool() if len(calls) > 1 else None
        if pool is None:
            return [fn(*args) for args in calls]
        try:
            futures = [pool.submit(fn, *args) for args in calls]
            return [f.result() for f in futures]
        except BrokenProcessPool:
            with self._lock:  # start a fresh pool next time
                if self._pool is pool:
                    self._pool = None
            raise WorkflowError("A solver worker process stopped unexpectedly (out of memory?). Try again.") from None

    def _get_pool(self) -> Executor | None:
        with self._lock:
            if self.processes <= 0 or self._pool_failed:
                return None
            if self._pool is None:
                try:
                    # spawn, not fork: forking a process that has threads running is unsafe.
                    context = multiprocessing.get_context("spawn")
                    self._pool = ProcessPoolExecutor(max_workers=self.processes, mp_context=context)
                except (OSError, ImportError, NotImplementedError) as exc:
                    LOG.warning("Cannot start worker processes (%s); attempts will run one after another.", exc)
                    self._pool_failed = True
                    return None
            return self._pool
