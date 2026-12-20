"""The solve and late-RSVP workflows, as steps that a runner strings together.

    solve:  prepare_solve -> solve_attempt  x N (in parallel) -> pick_best -> save_solve
    rsvp:   prepare_rsvp  -> rsvp_attempt   x N (in parallel) -> pick_best -> save_rsvp

LocalWorkflowRunner (local_runner.py) runs these steps on this machine, with the
attempts in worker processes. The Step Functions state machine runs the same steps
in Lambda functions, with a Map state for the attempts. The attempt steps are pure
functions of JSON-ready input, so they can run in another process or another
Lambda function.

Each attempt is an independent seeded run: attempt i uses seed + i, so a workflow
gives the same plan for the same input. The best attempt wins:

* solve: lowest total penalty, then the tie-breakers in CLAUDE.md: fewer split
  families, more wheelchair-using elders at warm tables, more elders at warm
  tables, a shorter split distance, and the attempt number last.
* rsvp: fewest elders and wheelchair users moved, then the late party kept at one
  table, else at two close tables (within 6 moved guests; see repair.py), then
  fewest guests moved, then the lowest total penalty, then the same tie-breakers.

The save steps check the winning plan with the independent validator in
evaluate.py before saving it. An invalid plan is never saved.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .evaluate import verify_plan
from .models import Event, Guest
from .ports import ConflictError, Item, Store, now_iso
from .repair import make_diff, make_party, repair
from .solver import Plan, solve
from .validation import check_feasibility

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


class WorkflowError(Exception):
    """An expected failure. Its message is a sentence for the organiser, and becomes
    the execution's error."""


def attempt_specs(options: Mapping[str, Any], iterations_per_second: int | None = None) -> list[Item]:
    """One spec per attempt: its number, seed and time budget. ``iterations_per_second``
    overrides the solver's planned iterations (for quick tests); None keeps them."""
    seconds = float(options["seconds"])
    iterations = None if iterations_per_second is None else int(seconds * iterations_per_second)
    return [
        {"attempt": i, "seed": int(options["seed"]) + i, "seconds": seconds, "iterations": iterations}
        for i in range(int(options["attempts"]))
    ]


def _load_event(store: Store, event_id: str) -> Event:
    event = store.load_event(event_id)
    if event is None:
        raise WorkflowError(f"There is no event {event_id!r}. Create it with POST /events/{event_id}/seed.")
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


def _tie_breakers(attempt: Mapping[str, Any]) -> tuple[Any, ...]:
    m = attempt["metrics"]
    return (
        m["families_split"],
        -m["wheelchair_elders_at_warm"],
        -m["elders_at_warm"],
        m["split_distance_m"],
        attempt["attempt"],
    )


def pick_best(kind: str, attempts: Sequence[Mapping[str, Any]]) -> Mapping[str, Any]:
    """The winning attempt (see the module docstring). Raises WorkflowError if none found a plan."""
    if kind == "solve":
        ok = [a for a in attempts if a["status"] == "solved"]
        ranked = sorted(ok, key=lambda a: (a["score"], *_tie_breakers(a)))
    else:
        ok = [a for a in attempts if a["status"] == "repaired"]
        ranked = sorted(
            ok,
            key=lambda a: (
                a["metrics"]["protected_moved"],
                a["metrics"].get("together_rank", 2),
                a["metrics"]["moved_count"],
                a["score"],
                *_tie_breakers(a),
            ),
        )
    if ranked:
        return ranked[0]
    reasons: list[str] = []
    for a in attempts:
        for reason in a.get("reasons") or []:
            if reason not in reasons:
                reasons.append(reason)
    what = "seat the event" if kind == "solve" else "seat the late party"
    detail = " ".join(reasons) if reasons else "No attempt found a valid plan."
    raise WorkflowError(f"Could not {what}: {detail}")


# ---- solve ----


def prepare_solve(
    store: Store, event_id: str, options: Mapping[str, Any], iterations_per_second: int | None = None
) -> tuple[Event, list[Item]]:
    """Load the event, check it can be seated at all, and plan the attempts."""
    event = _load_event(store, event_id)
    report = check_feasibility(event)
    if not report.ok:
        raise WorkflowError("The event cannot be seated without breaking a hard rule: " + " ".join(report.errors))
    return event, attempt_specs(options, iterations_per_second)


def solve_attempt(event_data: Mapping[str, Any], spec: Mapping[str, Any]) -> Item:
    """One seeded solver run. Pure: the event comes in as Event.to_dict() data."""
    plan = solve(
        Event.from_dict(event_data), seed=spec["seed"], time_budget_s=spec["seconds"], iterations=spec.get("iterations")
    )
    return {
        "attempt": spec["attempt"],
        "seed": spec["seed"],
        "status": plan.status,
        "score": plan.score,
        "metrics": plan.metrics,
        "reasons": plan.reasons,
        "assignments": plan.assignments,
    }


def save_solve(
    store: Store, event_id: str, execution_id: str, best: Mapping[str, Any], attempts: Sequence[Mapping[str, Any]]
) -> Item:
    """Check the winning plan against the event as stored now, save it as the next
    version, and return the execution's result."""
    event = _load_event(store, event_id)
    problems = verify_plan(event, best["assignments"])
    if problems:
        raise WorkflowError(
            "The event changed while it was being solved (was it seeded again?), so the plan no longer fits "
            f"it: {problems[0]} Solve it again."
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
    }
    version = store.save_plan(event_id, record)
    return {
        "version": version,
        "score": best["score"],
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
        raise WorkflowError(f"Event {event_id!r} has no seating plan yet. Solve it first with POST /events/{event_id}/solve.")
    if set(base["assignments"]) != {g.id for g in event.guests}:
        raise WorkflowError("The event changed while this RSVP was being prepared. Send it again.")
    try:
        party = make_party(event, request["party"], request["size"], request.get("ages"), request.get("wheelchair", 0))
    except ValueError as exc:
        raise WorkflowError(str(exc)) from None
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
        raise WorkflowError("The repaired plan breaks a hard rule, so it was not saved: " + " ".join(problems[:3]))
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
            "The previous plan is unchanged. Send the RSVP again."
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


def compare_plans(before: Mapping[str, str], after: Mapping[str, str]) -> Item:
    """What changed between two seatings: guests added, moved and removed."""
    added = [{"guest": g, "table": t} for g, t in after.items() if g not in before]
    moved = [
        {"guest": g, "from_table": t, "to_table": after[g]} for g, t in before.items() if g in after and after[g] != t
    ]
    removed = [{"guest": g, "table": t} for g, t in before.items() if g not in after]
    return {"added": added, "moved": moved, "removed": removed, "moved_count": len(moved)}
