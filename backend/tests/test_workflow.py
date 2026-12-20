"""The workflow steps and LocalWorkflowRunner, on small events (fast) and on the 400-guest sample."""

import logging
from concurrent.futures import Future
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

import pytest

from shaadi import local_runner, workflow
from shaadi.config import KEEP_TOGETHER_MAX_MOVES
from shaadi.dynamo_store import dynamo_store
from shaadi.evaluate import verify_plan
from shaadi.local_runner import LocalWorkflowRunner
from shaadi.memory_store import InMemoryStore
from shaadi.models import Event, Guest, Rule, Table, load_event
from shaadi.ports import ConflictError, attempt_id
from shaadi.workflow import WorkflowError, compare_plans, pick_best

# Uses a store, the workflow runners, AWS mocks or HTTP: run with -m integration.
pytestmark = pytest.mark.integration

SAMPLE = Path(__file__).resolve().parents[2] / "data" / "sample_event.json"
QUICK = 20_000  # iterations per second of budget in the small-event tests


def small_event() -> Event:
    """Three parties at four tables: an elder party, a wheelchair user's party, and two uncles who must sit apart."""
    tables = [
        Table(id="T1", capacity=6, zone="warm", accessible=True, x=0.0, y=0.0),
        Table(id="T2", capacity=6, zone="normal", x=5.0, y=0.0),
        Table(id="T3", capacity=6, zone="normal", accessible=True, x=10.0, y=0.0),
        Table(id="T4", capacity=6, zone="draughty", x=15.0, y=0.0),
    ]
    guests = [
        Guest(id="G01", name="Dadi", party_id="P1", age=82),
        Guest(id="G02", name="Dada", party_id="P1", age=85),
        Guest(id="G03", name="Asha", party_id="P1", age=50),
        Guest(id="G04", name="Ravi", party_id="P2", age=60, uses_wheelchair=True),
        Guest(id="G05", name="Meena", party_id="P2", age=58),
        Guest(id="G06", name="Uncle Rakesh", party_id="P3", age=55),
        Guest(id="G07", name="Uncle Mahesh", party_id="P4", age=57),
        Guest(id="G08", name="Kiran", party_id="P4", age=30),
    ]
    return Event(guests=guests, tables=tables, rules=[Rule(guest_ids=("G06", "G07"))])


@pytest.fixture()
def store() -> InMemoryStore:
    s = InMemoryStore()
    s.replace_event("demo", small_event())
    return s


def runner_for(store, **kwargs) -> LocalWorkflowRunner:
    kwargs.setdefault("processes", 0)
    kwargs.setdefault("background", False)
    kwargs.setdefault("iterations_per_second", QUICK)
    return LocalWorkflowRunner(store, **kwargs)


SOLVE = {"attempts": 3, "seconds": 1, "seed": 7}
RSVP = {"party": "Sharma family", "size": 2, "ages": [74, 40], "wheelchair": 0, "attempts": 2, "seconds": 1, "seed": 1}


# ---- pure steps ----


def test_attempts_get_consecutive_seeds_and_planned_iterations():
    specs = workflow.attempt_specs({"attempts": 3, "seconds": 2.5, "seed": 10}, iterations_per_second=1000)
    assert specs == [
        {"attempt": 0, "seed": 10, "seconds": 2.5, "iterations": 2500},
        {"attempt": 1, "seed": 11, "seconds": 2.5, "iterations": 2500},
        {"attempt": 2, "seed": 12, "seconds": 2.5, "iterations": 2500},
    ]
    assert workflow.attempt_specs({"attempts": 1, "seconds": 5, "seed": 1})[0]["iterations"] is None


def _attempt(i, score, **metrics):
    """A RunAttempt summary: {attemptId, score, metrics}; score None means no plan found."""
    base = {"families_split": 0, "wheelchair_elders_at_warm": 0, "elders_at_warm": 0, "split_distance_m": 0.0}
    base.update(metrics)
    return {"attemptId": attempt_id(i), "score": score, "metrics": base}


def test_the_best_solve_attempt_has_the_lowest_penalty_then_the_tie_breakers():
    attempts = [
        _attempt(0, 110),
        _attempt(1, 104, families_split=1),
        _attempt(2, 104, elders_at_warm=18),
        _attempt(3, 104, elders_at_warm=18, wheelchair_elders_at_warm=4),
        _attempt(4, None),  # found no plan
    ]
    assert pick_best("solve", attempts)["attemptId"] == "attempt-003"
    attempts[3]["metrics"]["split_distance_m"] = 5.0
    attempts.append(_attempt(5, 104, elders_at_warm=18, wheelchair_elders_at_warm=4, split_distance_m=2.0))
    assert pick_best("solve", attempts)["attemptId"] == "attempt-005"
    attempts.append(_attempt(6, 104, elders_at_warm=18, wheelchair_elders_at_warm=4, split_distance_m=2.0))
    assert pick_best("solve", attempts)["attemptId"] == "attempt-005"  # a full tie: the lower attempt number wins


def test_the_best_rsvp_attempt_moves_fewest_protected_then_keeps_the_family_together():
    attempts = [
        _attempt(0, 50, protected_moved=1, together_rank=0, moved_count=0),
        _attempt(1, 200, protected_moved=0, together_rank=0, moved_count=2),
        _attempt(2, 100, protected_moved=0, together_rank=0, moved_count=1),
        _attempt(3, 90, protected_moved=0, together_rank=0, moved_count=1),
        _attempt(4, 20, protected_moved=0, together_rank=2, moved_count=0),  # family split: ranks after
    ]
    assert pick_best("rsvp", attempts)["attemptId"] == "attempt-003"


def test_no_valid_attempt_is_a_readable_failure():
    attempts = [_attempt(0, None), _attempt(1, None)]
    reasons = ["Could not seat Ravi (G04). Add a table."] * 2
    with pytest.raises(WorkflowError, match=r"^Could not seat the late party: Could not seat Ravi \(G04\)\. Add a table\.$"):
        pick_best("rsvp", attempts, reasons)
    with pytest.raises(WorkflowError, match="No attempt found a valid plan"):
        pick_best("solve", [])


def test_compare_plans_lists_added_moved_and_removed_guests():
    before = {"G1": "T1", "G2": "T1", "G3": "T2"}
    after = {"G1": "T1", "G2": "T3", "G4": "T2"}
    assert compare_plans(before, after) == {
        "added": [{"guest": "G4", "table": "T2"}],
        "moved": [{"guest": "G2", "from_table": "T1", "to_table": "T3"}],
        "removed": [{"guest": "G3", "table": "T2"}],
        "moved_count": 1,
    }


# ---- LocalWorkflowRunner: solve ----


def test_solve_saves_the_best_valid_plan_and_records_every_attempt(store):
    runner = runner_for(store)
    started = runner.start_solve("demo", SOLVE)
    assert started["status"] == "RUNNING" and started["result"] is None and started["executionId"].startswith("solve-")
    done = runner.describe(started["executionId"])
    assert done["status"] == "SUCCEEDED" and done["error"] is None and done["finishedAt"]
    result = done["result"]
    assert result["version"] == 1 and [a["attempt"] for a in result["attempts"]] == [0, 1, 2]
    assert [a["seed"] for a in result["attempts"]] == [7, 8, 9]
    assert all("assignments" not in a for a in result["attempts"])  # summaries only
    plan = store.latest_plan("demo")
    assert plan["version"] == 1 and plan["kind"] == "solve" and plan["executionId"] == started["executionId"]
    assert verify_plan(small_event(), plan["assignments"]) == []
    assert plan["score"] == min(a["score"] for a in result["attempts"]) == result["score"]
    stored = store.list_attempts(started["executionId"])
    assert len(stored) == 3 and all(a["assignments"] for a in stored)


def test_attempts_in_worker_processes_match_attempts_in_process(store):
    in_process = runner_for(store).start_solve("demo", SOLVE)
    pooled_runner = runner_for(store, processes=2)
    try:
        pooled = pooled_runner.start_solve("demo", SOLVE)
    finally:
        pooled_runner.close()
    a = store.list_attempts(in_process["executionId"])
    b = store.list_attempts(pooled["executionId"])
    assert [x["assignments"] for x in a] == [x["assignments"] for x in b]  # seeded runs are reproducible
    assert store.latest_plan("demo")["version"] == 2


def test_background_runs_finish_and_can_be_awaited(store):
    runner = runner_for(store, background=True)
    started = runner.start_solve("demo", {"attempts": 1, "seconds": 0.5, "seed": 1})
    done = runner.wait(started["executionId"], timeout=60)
    assert done["status"] == "SUCCEEDED"
    assert runner.wait(started["executionId"])["status"] == "SUCCEEDED"  # waiting again is fine


def test_a_missing_event_fails_with_a_readable_error(store):
    started = runner_for(store).start_solve("nobody", SOLVE)
    record = store.get_execution(started["executionId"])
    assert record["status"] == "FAILED" and record["result"] is None
    assert record["error"] == "There is no event 'nobody'. Create it with POST /events/nobody/seed."


def test_an_event_that_cannot_be_seated_fails_with_the_reasons(store):
    event = small_event()
    event.tables = event.tables[:1]  # 6 seats for 9 seat-equivalents
    store.replace_event("tight", event)
    record = runner_for(store).describe(runner_for(store).start_solve("tight", SOLVE)["executionId"])
    assert record["status"] == "FAILED"
    assert record["error"].startswith("The event cannot be seated without breaking a hard rule: ")
    assert store.latest_plan("tight") is None


def test_an_unexpected_error_fails_the_execution_and_is_logged(store, monkeypatch, caplog):
    def broken(*args, **kwargs):
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(workflow, "prepare_solve", broken)
    with caplog.at_level(logging.ERROR):
        record = store.get_execution(runner_for(store).start_solve("demo", SOLVE)["executionId"])
    assert record["status"] == "FAILED"
    # The error says what happened to the data, never the exception's own text...
    assert record["error"] == "The solve workflow stopped on an unexpected error before saving anything. The previous plan is unchanged. The details are in the server logs."
    assert "disk on fire" not in record["error"]
    # ...which stays in the logs, with the step and the failure's category.
    failed = [r for r in caplog.records if r.getMessage() == "workflow step failed unexpectedly"]
    assert failed and failed[0].stage == "ValidateAndPrepare" and failed[0].error_category == "internal"
    assert "disk on fire" in caplog.text


def test_a_plan_that_no_longer_fits_the_event_is_not_saved(store):
    best = {"attempt": 0, "status": "solved", "score": 0, "metrics": {}, "reasons": [], "assignments": {"G01": "T1"}}
    with pytest.raises(WorkflowError, match="The event changed while it was being solved"):
        workflow.save_solve(store, "demo", "solve-x", best, [best])
    assert store.latest_plan("demo") is None


def test_without_worker_processes_the_attempts_run_in_this_process(store, monkeypatch, caplog):
    def no_processes(*args, **kwargs):
        raise OSError(38, "Function not implemented")  # what Lambda says

    monkeypatch.setattr(local_runner, "ProcessPoolExecutor", no_processes)
    runner = runner_for(store, processes=4)
    with caplog.at_level(logging.WARNING):
        record = runner.describe(runner.start_solve("demo", SOLVE)["executionId"])
    assert record["status"] == "SUCCEEDED"
    assert "one after another" in caplog.text
    assert runner._get_pool() is None  # it does not try again


def test_a_crashed_worker_process_fails_the_execution_and_the_pool_is_replaced(store):
    class CrashingPool:
        def submit(self, fn, *args):
            future: Future = Future()
            future.set_exception(BrokenProcessPool("killed"))
            return future

        def shutdown(self, **kwargs):
            pass

    runner = runner_for(store, processes=2)
    runner._pool = CrashingPool()
    record = runner.describe(runner.start_solve("demo", SOLVE)["executionId"])
    assert record["status"] == "FAILED" and "worker process stopped unexpectedly" in record["error"]
    assert runner._pool is None


def test_close_stops_the_worker_processes(store):
    runner = runner_for(store, processes=2)
    runner.start_solve("demo", SOLVE)
    assert runner._pool is not None
    runner.close()
    assert runner._pool is None
    runner.close()  # closing twice is fine


def test_default_processes_is_one_per_cpu_up_to_eight(monkeypatch):
    monkeypatch.setattr(local_runner.os, "cpu_count", lambda: 64)
    assert local_runner.default_processes() == 8
    monkeypatch.setattr(local_runner.os, "cpu_count", lambda: None)
    assert local_runner.default_processes() == 1


# ---- LocalWorkflowRunner: late RSVP ----


def test_rsvp_needs_a_plan_first(store):
    record = store.get_execution(runner_for(store).start_rsvp("demo", RSVP)["executionId"])
    assert record["status"] == "FAILED"
    assert record["error"] == "Event 'demo' has no seating plan yet. Solve it first with POST /events/demo/solve."


def test_rsvp_seats_the_party_and_saves_the_next_version_with_its_guests(store):
    runner = runner_for(store)
    runner.start_solve("demo", SOLVE)
    started = runner.start_rsvp("demo", RSVP)
    record = runner.describe(started["executionId"])
    assert record["status"] == "SUCCEEDED", record["error"]
    result = record["result"]
    assert result["version"] == 2 and result["parentVersion"] == 1
    assert result["party"] == {"name": "Sharma family", "partyId": "P5", "guestIds": ["G09", "G10"]}
    event = store.load_event("demo")
    assert [g.id for g in event.guests][-2:] == ["G09", "G10"] and event.guests[-2].age == 74
    plan = store.latest_plan("demo")
    assert plan["kind"] == "rsvp" and plan["parentVersion"] == 1
    assert verify_plan(event, plan["assignments"]) == []
    assert plan["diff"]["added"] == [{"guest": "G09", "table": plan["assignments"]["G09"]},
                                     {"guest": "G10", "table": plan["assignments"]["G10"]}]
    assert result["movedCount"] == plan["diff"]["moved_count"] == plan["metrics"]["moved_count"]
    assert len(store.list_attempts(started["executionId"])) == 2


def test_rsvp_with_a_bad_party_fails_with_the_reason(store):
    runner = runner_for(store)
    runner.start_solve("demo", SOLVE)
    record = runner.describe(runner.start_rsvp("demo", {**RSVP, "ages": [74]})["executionId"])
    assert record["status"] == "FAILED"
    assert record["error"] == "Give one age per guest: the party has 2 guests but 1 ages were given."


def test_rsvp_that_cannot_be_seated_keeps_the_previous_plan(store):
    runner = runner_for(store)
    runner.start_solve("demo", SOLVE)
    too_many = {**RSVP, "size": 16, "ages": None}  # 25 seat-equivalents for 24 seats
    record = runner.describe(runner.start_rsvp("demo", too_many)["executionId"])
    assert record["status"] == "FAILED" and record["error"].startswith("Could not seat the late party: ")
    assert "seat" in record["error"][len("Could not seat the late party: "):]  # the capacity check's reason
    assert store.latest_plan("demo")["version"] == 1 and len(store.load_event("demo").guests) == 8


def test_rsvp_loses_cleanly_when_another_change_was_saved_first(store, monkeypatch):
    runner = runner_for(store)
    runner.start_solve("demo", SOLVE)

    def conflict(*args, **kwargs):
        raise ConflictError("version 2 exists")

    monkeypatch.setattr(store, "save_plan", conflict)
    record = runner.describe(runner.start_rsvp("demo", RSVP)["executionId"])
    assert record["status"] == "FAILED" and record["error"].startswith("Another change to this event was saved")
    assert len(store.load_event("demo").guests) == 8


def test_rsvp_refuses_a_plan_that_does_not_match_the_event(store):
    store.save_plan("demo", {"kind": "solve", "status": "solved", "score": 0, "assignments": {"G01": "T1"}})
    with pytest.raises(WorkflowError, match="The event changed while this RSVP was being prepared"):
        workflow.prepare_rsvp(store, "demo", RSVP)


# ---- end to end on the 400-guest sample ----


@pytest.fixture(params=["memory", "dynamodb"])
def sample_store(request):
    store = InMemoryStore() if request.param == "memory" else dynamo_store(request.getfixturevalue("dynamodb"))
    store.replace_event("demo", load_event(SAMPLE))
    return store


def test_solve_then_rsvp_on_the_sample(sample_store):
    runner = LocalWorkflowRunner(sample_store, processes=4)  # the solver's own iteration plan
    try:
        solve = runner.wait(runner.start_solve("demo", {"attempts": 4, "seconds": 2, "seed": 1})["executionId"], 120)
        assert solve["status"] == "SUCCEEDED", solve["error"]
        v1 = sample_store.latest_plan("demo")
        event = sample_store.load_event("demo")
        assert verify_plan(event, v1["assignments"]) == []  # the independent validator
        assert v1["metrics"]["hard_violations"] == 0 and v1["metrics"]["guests_seated"] == 400
        assert v1["metrics"]["uncles_apart"] and v1["metrics"]["elders_at_draughty"] == 0
        print(f"\nsample solve: total soft penalty {v1['score']} (benchmark 104, gap {v1['score'] - 104})")

        request = {"party": "Sharma family", "size": 5, "ages": [72, 45, 43, 12, 9], "wheelchair": 0,
                   "attempts": 2, "seconds": 1, "seed": 1}
        rsvp = runner.wait(runner.start_rsvp("demo", request)["executionId"], 120)
        assert rsvp["status"] == "SUCCEEDED", rsvp["error"]
    finally:
        runner.close()

    v2 = sample_store.latest_plan("demo")
    event = sample_store.load_event("demo")
    assert v2["version"] == 2 and v2["parentVersion"] == 1 and len(event.guests) == 405
    assert verify_plan(event, v2["assignments"]) == []
    assert v2["metrics"]["hard_violations"] == 0 and v2["metrics"]["guests_seated"] == 405
    assert v2["diff"]["moved_count"] <= KEEP_TOGETHER_MAX_MOVES and v2["metrics"]["protected_moved"] == 0
    assert {a["guest"] for a in v2["diff"]["added"]} == {"G401", "G402", "G403", "G404", "G405"}
    print(f"sample rsvp: {v2['diff']['moved_count']} seated guests moved by {v2['stage']}, penalty {v2['score']}")


# ---- the last few failure paths ----


def test_an_rsvp_plan_that_breaks_a_hard_rule_is_never_saved(store):
    runner_for(store).start_solve("demo", SOLVE)
    job = workflow.prepare_rsvp(store, "demo", RSVP)
    best = {"attempt": 0, "stage": "direct insertion", "status": "repaired", "score": 0, "metrics": {},
            "reasons": [], "assignments": dict(job.base["assignments"])}  # the new guests have no table
    with pytest.raises(WorkflowError, match="breaks a hard rule, so it was not saved"):
        workflow.save_rsvp(store, "demo", "rsvp-x", job, best, [best])
    assert store.latest_plan("demo")["version"] == 1 and len(store.load_event("demo").guests) == 8


def test_a_lost_final_status_is_logged_and_the_run_still_ends(store, monkeypatch, caplog):
    runner = runner_for(store)
    real_put = store.put_execution

    def flaky(record):
        if record["status"] != "RUNNING":
            raise OSError("store unreachable")
        real_put(record)

    monkeypatch.setattr(store, "put_execution", flaky)
    with caplog.at_level(logging.ERROR):
        started = runner.start_solve("demo", SOLVE)
    assert "could not save the final state of an execution" in caplog.text
    assert store.get_execution(started["executionId"])["status"] == "RUNNING"  # what a poller would keep seeing
    assert runner._threads == {}


def test_execution_ids_and_times():
    from datetime import datetime

    from shaadi.ports import EXECUTION_ID, iso, new_execution_id

    assert EXECUTION_ID.fullmatch(new_execution_id("rsvp"))
    with pytest.raises(ValueError, match="Unknown workflow kind"):
        new_execution_id("deploy")
    assert iso(datetime(2026, 12, 20, 18, 30)) == "2026-12-20T18:30:00Z"  # a naive time is taken as UTC
