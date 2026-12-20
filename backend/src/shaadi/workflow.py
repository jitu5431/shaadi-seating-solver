"""The solve and late-RSVP workflows, as the steps of a state machine.

    ValidateAndPrepare -> SolveAttempts (RunAttempt for each attempt, up to 8 at once)
                       -> SelectBest -> SavePlan

On AWS, backend/statemachines/solve.asl.json and repair.asl.json run these steps as
Step Functions Standard workflows, one Lambda function per step (step_handlers.py),
with a Map state for SolveAttempts. LocalWorkflowRunner (local_runner.py) runs the
same steps in the same order on this machine, with the attempts in worker
processes. STEPS lists them; a test checks that the state machines match it.

Each step takes and returns a JSON-ready state. Step Functions passes at most
256 KB between states, so a plan never travels in it: each attempt writes its full
plan to the attempts table and returns only {attemptId, score, metrics}.

    ValidateAndPrepare  {executionId, eventId, kind, input}
                        -> {executionId, eventId, kind, attempts: [spec, ...]}
                           (an RSVP adds baseVersion and party: the late guests, new ids)
    RunAttempt          {kind, executionId, eventId, spec (, baseVersion, party)}
                        -> {attemptId, score, metrics}; score is null if it found no plan
    SolveAttempts       -> the state + results: [RunAttempt summary, ...]
    SelectBest          -> the state + bestAttemptId
    SavePlan            -> the execution's result: version, score, bestAttempt, attempts, ...

Each attempt is an independent seeded run: attempt i uses seed + i, so a workflow
gives the same plan for the same input. The best attempt wins:

* solve: lowest total penalty, then the tie-breakers in docs/DESIGN.md: fewer split
  families, more wheelchair-using elders at warm tables, more elders at warm
  tables, a shorter split distance, and the attempt number last.
* rsvp: fewest elders and wheelchair users moved, then the late party kept at one
  table, else at two close tables (within 6 moved guests; see repair.py), then
  fewest guests moved, then the lowest total penalty, then the same tie-breakers.

SavePlan checks the winning plan with the independent validator in evaluate.py
before saving it. An invalid plan is never saved.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .aws_errors import is_aws_error, is_transient
from .config import DEFAULT_WEIGHTS, KEEP_GROUPS_WEIGHTS
from .evaluate import verify_plan
from .models import Event, Guest
from .ports import ConflictError, Item, Store, attempt_id, attempt_number, now_iso
from .repair import make_diff, make_party, repair
from .solver import Plan, solve
from .validation import check_feasibility
from .desk import choose_standing, seated_part

# Metrics kept in each attempt's summary in the execution result.
SUMMARY_METRICS = (
    "hard_violations",
    "families_split",
    "elders_at_warm",
    "wheelchair_elders_at_warm",
    "split_distance_m",
    "moved_count",
    "protected_moved",
    "together_rank",
    "new_party_tables",
    "iterations",
    "stopped_by",
    "solve_seconds",
)


# The steps of both workflows, in order: the state names in backend/statemachines/*.asl.json.
STEPS = ("ValidateAndPrepare", "SolveAttempts", "SelectBest", "SavePlan")
# The state inside the SolveAttempts map: one attempt.
ATTEMPT_STEP = "RunAttempt"


class WorkflowError(Exception):
    """An expected failure. Its message is a sentence for the organiser, and becomes
    the execution's error. ``category`` says what kind of failure it was, for the logs:

        input        the request cannot be met as asked (e.g. a party too large)
        not_found    no such event, or no plan to build on
        infeasible   proven: the event cannot be seated without breaking a hard rule
        no_plan      no attempt found a valid plan (not a proof that none exists)
        conflict     the event or its plans changed meanwhile; nothing was saved
        invalid_plan the independent validator refused a plan; it was not saved
        storage      the database failed; see the message for whether anything was saved
        internal     an unexpected error
    """

    def __init__(self, message: str, category: str = "internal") -> None:
        super().__init__(message)
        self.category = category


def failure(kind: str, stage: str, exc: BaseException) -> WorkflowError:
    """The WorkflowError for an unexpected exception in a step. The message never carries the
    exception's own text (it can name tables or files); the logs do. Before SavePlan nothing
    has been saved; in SavePlan the save may or may not have happened, and the message says so."""
    saving = stage == "SavePlan"
    if is_aws_error(exc):
        if saving:
            return WorkflowError(
                "The database did not confirm the save, so it is not known whether the new plan was saved. "
                "Reload the latest plan to check before trying again.",
                "storage",
            )
        if is_transient(exc):
            problem, then = "was busy or could not be reached", "Try again in a moment."
        else:
            problem, then = "refused a request", "The details are in the server logs."
        return WorkflowError(
            f"The database {problem}, so the {kind} stopped before saving anything. "
            f"The previous plan is unchanged. {then}",
            "storage",
        )
    if saving:
        return WorkflowError(
            f"The {kind} stopped on an unexpected error while saving, so it is not known whether the new plan "
            "was saved. Reload the latest plan to check. The details are in the server logs.",
            "internal",
        )
    return WorkflowError(
        f"The {kind} workflow stopped on an unexpected error before saving anything. The previous plan is "
        "unchanged. The details are in the server logs.",
        "internal",
    )


def step_fields(stage: str, out: Mapping[str, Any]) -> Item:
    """Numbers from a step's output for the logs: counts, scores and versions, never names."""
    if stage == "ValidateAndPrepare":
        return {"attempts": len(out.get("attempts") or [])}
    if stage in ("SolveAttempts", ATTEMPT_STEP):
        results = out.get("results") if stage == "SolveAttempts" else [out]
        scores = [r["score"] for r in results or [] if r.get("score") is not None]
        best = min(scores) if scores else None
        fields: Item = {"attempts": len(results or []), "score": best}
        if stage == ATTEMPT_STEP:
            fields["attempt"] = attempt_number(out["attemptId"]) if out.get("attemptId") else None
            fields["hard_violations"] = (out.get("metrics") or {}).get("hard_violations")
        return fields
    if stage == "SelectBest":
        best_id = out.get("bestAttemptId")
        return {"attempt": attempt_number(best_id) if best_id else None}
    if stage == "SavePlan":
        return {"version": out.get("version"), "score": out.get("score"), "moved": out.get("movedCount")}
    return {}


def attempt_specs(options: Mapping[str, Any], iterations_per_second: int | None = None) -> list[Item]:
    """One spec per attempt: its number, seed and time budget. ``iterations_per_second``
    overrides the solver's planned iterations (for quick tests); None keeps them."""
    seconds = float(options["seconds"])
    iterations = None if iterations_per_second is None else int(seconds * iterations_per_second)
    extra = {"keepGroups": True} if options.get("keepGroups") else {}
    return [
        {"attempt": i, "seed": int(options["seed"]) + i, "seconds": seconds, "iterations": iterations, **extra}
        for i in range(int(options["attempts"]))
    ]


def _load_event(store: Store, event_id: str) -> Event:
    event = store.load_event(event_id)
    if event is None:
        raise WorkflowError(f"There is no event {event_id!r}. Create it with POST /events/{event_id}/seed.", "not_found")
    return event


def summary(attempt: Mapping[str, Any]) -> Item:
    """An attempt without its seating, for the execution result."""
    metrics = attempt.get("metrics") or {}
    result = {
        "attempt": attempt["attempt"],
        "seed": attempt["seed"],
        "status": attempt["status"],
        "score": attempt.get("score"),
        "reasons": list(attempt.get("reasons") or []),
        "metrics": {k: metrics[k] for k in SUMMARY_METRICS if k in metrics},
    }
    if "stage" in attempt:
        result["stage"] = attempt["stage"]
    return result


def attempt_summary(record: Mapping[str, Any]) -> Item:
    """What RunAttempt returns: only {attemptId, score, metrics}. The full plan stays in the
    attempts table, because Step Functions passes at most 256 KB between states."""
    metrics = record.get("metrics") or {}
    return {
        "attemptId": attempt_id(int(record["attempt"])),
        "score": record.get("score"),
        "metrics": {k: metrics[k] for k in SUMMARY_METRICS if k in metrics},
    }


def _rank(kind: str, result: Mapping[str, Any]) -> tuple[Any, ...]:
    m = result["metrics"]
    ties = (
        m["families_split"],
        -m["wheelchair_elders_at_warm"],
        -m["elders_at_warm"],
        m["split_distance_m"],
        attempt_number(result["attemptId"]),
    )
    if kind == "solve":
        return (result["score"], *ties)
    return (m["protected_moved"], m.get("together_rank", 2), m["moved_count"], result["score"], *ties)


def pick_best(
    kind: str, results: Sequence[Mapping[str, Any]], reasons: Sequence[str] = (), category: str = "no_plan"
) -> Mapping[str, Any]:
    """The winning attempt among RunAttempt summaries (see the module docstring). An attempt
    whose score is null found no plan. Raises WorkflowError, with ``reasons``, if none did:
    ``category`` "infeasible" when every attempt proved it, else "no_plan"."""
    ok = [r for r in results if r.get("score") is not None]
    if ok:
        return min(ok, key=lambda r: _rank(kind, r))
    what = "seat the event" if kind == "solve" else "seat the late party"
    unique = list(dict.fromkeys(reasons))
    detail = " ".join(unique) if unique else "No attempt found a valid plan."
    raise WorkflowError(f"Could not {what}: {detail}", category)


# ---- solve ----


def prepare_solve(
    store: Store, event_id: str, options: Mapping[str, Any], iterations_per_second: int | None = None
) -> tuple[Event, list[Item]]:
    """Load the event, check it can be seated at all, and plan the attempts."""
    event = _load_event(store, event_id)
    report = check_feasibility(event)
    standing: list[str] = []
    if not report.ok and options.get("allowStanding"):
        # Too few seats: seat whoever comes first by priority; the rest stand (desk.choose_standing).
        standing = choose_standing(event)
        seated = seated_part(event, standing)
        if seated.guests:
            report = check_feasibility(seated)
    if not report.ok:
        raise WorkflowError(
            "The event cannot be seated without breaking a hard rule: " + " ".join(report.errors), "infeasible"
        )
    specs = attempt_specs(options, iterations_per_second)
    if standing:
        for spec in specs:
            spec["standing"] = standing
    return event, specs


def solve_attempt(event_data: Mapping[str, Any], spec: Mapping[str, Any]) -> Item:
    """One seeded solver run. Pure: the event comes in as Event.to_dict() data."""
    standing = list(spec.get("standing") or [])
    plan = solve(
        seated_part(Event.from_dict(event_data), standing),
        seed=spec["seed"],
        time_budget_s=spec["seconds"],
        iterations=spec.get("iterations"),
        weights=KEEP_GROUPS_WEIGHTS if spec.get("keepGroups") else DEFAULT_WEIGHTS,
    )
    return {
        "attempt": spec["attempt"],
        "seed": spec["seed"],
        "status": plan.status,
        "score": plan.score,
        "metrics": plan.metrics,
        "reasons": plan.reasons,
        "assignments": plan.assignments,
        "standing": standing,
    }


def save_solve(
    store: Store, event_id: str, execution_id: str, best: Mapping[str, Any], attempts: Sequence[Mapping[str, Any]]
) -> Item:
    """Check the winning plan against the event as stored now, save it as the next
    version, and return the execution's result."""
    standing = list(best.get("standing") or [])
    event = seated_part(_load_event(store, event_id), standing)
    problems = verify_plan(event, best["assignments"])
    if problems:
        raise WorkflowError(
            "The event changed while it was being solved (was it seeded again?), so the plan no longer fits "
            f"it: {problems[0]} Solve it again.",
            "conflict",
        )
    record = {
        "kind": "solve",
        "createdAt": now_iso(),
        "executionId": execution_id,
        "parentVersion": None,
        "stage": "solve",
        "attempt": best["attempt"],
        "party": None,
        "diff": None,
        "status": best["status"],
        "score": best["score"],
        "metrics": best["metrics"],
        "reasons": best["reasons"],
        "assignments": best["assignments"],
        "standing": standing,
    }
    latest = store.latest_plan(event_id)
    if latest is not None and latest.get("executionId") == execution_id:
        # A retried SavePlan whose first try did save the plan: report that version, never save it twice.
        version = int(latest["version"])
    else:
        version = store.save_plan(event_id, record)
    return {
        "version": version,
        "score": best["score"],
        "standing": len(standing),
        "bestAttempt": best["attempt"],
        "attempts": [summary(a) for a in attempts],
    }


# ---- late RSVP ----


@dataclass
class RsvpJob:
    """What the RSVP attempts work on: the event, the plan it builds on, and the late party."""

    event: Event
    base: Item
    name: str
    party: list[Guest]
    specs: list[Item]

    @property
    def base_version(self) -> int:
        return int(self.base["version"])


def prepare_rsvp(
    store: Store, event_id: str, request: Mapping[str, Any], iterations_per_second: int | None = None
) -> RsvpJob:
    """Load the event and its latest plan, and make the late party's guests (new ids)."""
    event = _load_event(store, event_id)
    base = store.latest_plan(event_id)
    if base is None:
        raise WorkflowError(
            f"Event {event_id!r} has no seating plan yet. Solve it first with POST /events/{event_id}/solve.", "not_found"
        )
    if set(base["assignments"]) != {g.id for g in event.guests}:
        raise WorkflowError("The event changed while this RSVP was being prepared. Send it again.", "conflict")
    try:
        party = make_party(event, request["party"], request["size"], request.get("ages"), request.get("wheelchair", 0))
    except ValueError as exc:
        raise WorkflowError(str(exc), "input") from None
    return RsvpJob(event, base, request["party"], party, attempt_specs(request, iterations_per_second))


def rsvp_attempt(
    event_data: Mapping[str, Any], plan_data: Mapping[str, Any], party_data: Sequence[Mapping[str, Any]], spec: Mapping[str, Any]
) -> Item:
    """One seeded repair run. Pure: the event, the plan and the party come in as plain data."""
    result = repair(
        Plan.from_dict(plan_data),
        Event.from_dict(event_data),
        [Guest.from_dict(g) for g in party_data],
        seed=spec["seed"],
        time_budget_s=spec["seconds"],
        iterations=spec.get("iterations"),
    )
    repaired = result.repaired
    return {
        "attempt": spec["attempt"],
        "seed": spec["seed"],
        "status": result.status,
        "stage": result.stage,
        "score": result.plan.score if repaired else None,
        "metrics": result.plan.metrics if repaired else {},
        "reasons": result.reasons,
        "assignments": result.plan.assignments if repaired else {},
        "diff": result.diff,
    }


def save_rsvp(
    store: Store, event_id: str, execution_id: str, job: RsvpJob, best: Mapping[str, Any], attempts: Sequence[Mapping[str, Any]]
) -> Item:
    """Check the winning plan, then save it as version base + 1 together with the new
    guests, in one write that fails if anything changed meanwhile."""
    merged = Event(guests=[*job.event.guests, *job.party], tables=list(job.event.tables), rules=list(job.event.rules))
    problems = verify_plan(merged, best["assignments"])
    if problems:  # never expected: repair checks its plan too
        raise WorkflowError(
            "The repaired plan breaks a hard rule, so it was not saved: " + " ".join(problems[:3]), "invalid_plan"
        )
    diff = make_diff(job.base["assignments"], [g.id for g in job.party], best["assignments"])
    party = {"name": job.name, "partyId": job.party[0].party_id, "guestIds": [g.id for g in job.party]}
    record = {
        "kind": "rsvp",
        "createdAt": now_iso(),
        "executionId": execution_id,
        "parentVersion": job.base_version,
        "stage": best["stage"],
        "attempt": best["attempt"],
        "party": party,
        "diff": diff,
        "status": "solved",
        "score": best["score"],
        "metrics": best["metrics"],
        "reasons": best["reasons"],
        "assignments": best["assignments"],
    }
    try:
        version = store.save_plan(
            event_id,
            record,
            version=job.base_version + 1,
            new_guests=job.party,
            first_position=len(job.event.guests),
        )
    except ConflictError:
        raise WorkflowError(
            "Another change to this event was saved while the RSVP was being seated, so it was not saved. "
            "The previous plan is unchanged. Send the RSVP again.",
            "conflict",
        ) from None
    return {
        "version": version,
        "parentVersion": job.base_version,
        "score": best["score"],
        "movedCount": diff["moved_count"],
        "protectedMoved": best["metrics"]["protected_moved"],
        "stage": best["stage"],
        "party": party,
        "bestAttempt": best["attempt"],
        "attempts": [summary(a) for a in attempts],
    }


# ---- the state machine steps ----


def validate_and_prepare(
    store: Store, state: Mapping[str, Any], iterations_per_second: int | None = None
) -> Item:
    """ValidateAndPrepare: check the event can be seated (for an RSVP, that it has a plan, and
    make the late party's guests with new ids), and plan one attempt per seed."""
    kind, event_id = state["kind"], state["eventId"]
    out: Item = {"executionId": state["executionId"], "eventId": event_id, "kind": kind}
    if kind == "solve":
        _, specs = prepare_solve(store, event_id, state["input"], iterations_per_second)
        out["attempts"] = specs
        return out
    if kind != "rsvp":
        raise WorkflowError(f"Unknown workflow kind {kind!r}.", "input")
    job = prepare_rsvp(store, event_id, state["input"], iterations_per_second)
    out.update(
        attempts=job.specs,
        baseVersion=job.base_version,
        party={"name": job.name, "guests": [g.to_dict() for g in job.party]},
    )
    return out


def attempt_items(state: Mapping[str, Any]) -> list[Item]:
    """The SolveAttempts map's items, as its ItemSelector builds them: the shared fields and one spec each."""
    shared = {k: state[k] for k in ("kind", "executionId", "eventId", "baseVersion", "party") if k in state}
    return [{**shared, "spec": spec} for spec in state["attempts"]]


def run_attempt(store: Store, item: Mapping[str, Any]) -> Item:
    """RunAttempt, one item of the SolveAttempts map: run one seeded attempt, write its full plan
    to the attempts table, and return only {attemptId, score, metrics}."""
    record = attempt_record(item["kind"], attempt_inputs(store, item), item["spec"])
    return finish_attempt(store, item["executionId"], record)


def attempt_inputs(store: Store, item: Mapping[str, Any]) -> tuple[Any, ...]:
    """What an attempt works on, read from the store: the event as data and, for an RSVP, the
    plan it builds on and the late party's guests."""
    event = _load_event(store, item["eventId"])
    if item["kind"] == "solve":
        return (event.to_dict(),)
    base = store.get_plan(item["eventId"], int(item["baseVersion"]))
    if base is None or set(base["assignments"]) != {g.id for g in event.guests}:
        raise WorkflowError("The event changed while this RSVP was being seated. Send it again.", "conflict")
    return (event.to_dict(), base, list(item["party"]["guests"]))


def attempt_record(kind: str, inputs: Sequence[Any], spec: Mapping[str, Any]) -> Item:
    """One attempt's full record. Pure, so it can run in a worker process."""
    if kind == "solve":
        return solve_attempt(*inputs, spec)
    return rsvp_attempt(*inputs, spec)


def finish_attempt(store: Store, execution_id: str, record: Mapping[str, Any]) -> Item:
    """Write an attempt's full record to the attempts table and return its summary."""
    store.put_attempt(execution_id, int(record["attempt"]), dict(record))
    return attempt_summary(record)


def select_best(store: Store, state: Mapping[str, Any]) -> Item:
    """SelectBest: the winning attempt, from the RunAttempt summaries. If no attempt found a
    plan, fails with their reasons, read from the attempts table."""
    results = state["results"]
    reasons: list[str] = []
    category = "no_plan"
    if all(r.get("score") is None for r in results):
        records = store.list_attempts(state["executionId"])
        for record in records:
            reasons.extend(record.get("reasons") or [])
        if records and all(record.get("status") == "infeasible" for record in records):
            category = "infeasible"
    best = pick_best(state["kind"], results, reasons, category)
    return {**state, "bestAttemptId": best["attemptId"]}


def save_plan(store: Store, state: Mapping[str, Any]) -> Item:
    """SavePlan: check the winning attempt's plan (read from the attempts table) and save it as
    the event's next plan version. Returns the execution's result."""
    execution_id, event_id = state["executionId"], state["eventId"]
    attempts = store.list_attempts(execution_id)
    number = attempt_number(state["bestAttemptId"])
    best = next((a for a in attempts if int(a["attempt"]) == number), None)
    if best is None:
        raise WorkflowError(
            "The winning attempt's plan is missing from the attempts table, so nothing was saved. Try again.", "storage"
        )
    if state["kind"] == "solve":
        return save_solve(store, event_id, execution_id, best, attempts)
    event = _load_event(store, event_id)
    base = store.get_plan(event_id, int(state["baseVersion"]))
    if base is None:
        raise WorkflowError("The event changed while this RSVP was being seated. Send it again.", "conflict")
    party = [Guest.from_dict(g) for g in state["party"]["guests"]]
    job = RsvpJob(event, base, state["party"]["name"], party, list(state["attempts"]))
    return save_rsvp(store, event_id, execution_id, job, best, attempts)


def compare_plans(before: Mapping[str, str], after: Mapping[str, str]) -> Item:
    """What changed between two seatings: guests added, moved and removed."""
    added = [{"guest": g, "table": t} for g, t in after.items() if g not in before]
    moved = [
        {"guest": g, "from_table": t, "to_table": after[g]} for g, t in before.items() if g in after and after[g] != t
    ]
    removed = [{"guest": g, "table": t} for g, t in before.items() if g not in after]
    return {"added": added, "moved": moved, "removed": removed, "moved_count": len(moved)}
