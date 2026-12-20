"""LocalWorkflowRunner: the solve and RSVP workflows on this machine, for the dev
server and the tests. It performs the same steps as the Step Functions state machine
(see workflow.py):

    prepare -> N attempts in parallel -> pick the best -> save the plan

The attempts run in worker processes, because the solver is CPU-bound and threads
would share one core under the GIL. Where processes cannot start (AWS Lambda has no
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
            steps = self._solve if kind == "solve" else self._rsvp
            final.update(status="SUCCEEDED", result=steps(record))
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

    def _solve(self, record: Item) -> Item:
        execution_id, event_id = record["executionId"], record["eventId"]
        event, specs = workflow.prepare_solve(self.store, event_id, record["input"], self.iterations_per_second)
        data = event.to_dict()
        attempts = self._map(workflow.solve_attempt, [(data, spec) for spec in specs])
        for attempt in attempts:
            self.store.put_attempt(execution_id, attempt["attempt"], attempt)
        best = workflow.pick_best("solve", attempts)
        return workflow.save_solve(self.store, event_id, execution_id, best, attempts)

    def _rsvp(self, record: Item) -> Item:
        execution_id, event_id = record["executionId"], record["eventId"]
        job = workflow.prepare_rsvp(self.store, event_id, record["input"], self.iterations_per_second)
        data, party = job.event.to_dict(), [g.to_dict() for g in job.party]
        attempts = self._map(workflow.rsvp_attempt, [(data, job.base, party, spec) for spec in job.specs])
        for attempt in attempts:
            self.store.put_attempt(execution_id, attempt["attempt"], attempt)
        best = workflow.pick_best("rsvp", attempts)
        return workflow.save_rsvp(self.store, event_id, execution_id, job, best, attempts)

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
