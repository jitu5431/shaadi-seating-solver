"""Late RSVP repair: seat a new party in an existing plan, moving as few seated guests as possible.

Valid repaired plans are compared lexicographically by

    (elders and wheelchair users moved, guests moved, total soft penalty)

"Moved" counts only previously seated guests whose table changes; the new guests
never count. Elders and wheelchair users are moved only when there is no other way.

The stages run in order, and the first that seats everyone gives the result:

1. Direct insertion. Nobody already seated moves. Each new guest (the most
   restricted first) takes the free seat where they cost least, which keeps the
   party together where a table has room. Then simulated annealing, limited to the
   new guests, picks the lowest-cost free seats for them.
2. Local repair. Only guests at a few tables may move: the tables that can most
   easily make room for the new guest who could not be seated directly, then their
   nearest neighbours; 3 tables, then 6, then 12. A displacement step frees the
   seats (each displaced guest goes to the free seat where they cost least, which
   may be anywhere in the hall). Then the solver's simulated annealing runs with a
   move penalty of Weights.moved_guest (25) for each seated guest it moves, and
   keeps the best plan by the order above.
3. Wider re-optimisation: the same with every table.

Elders and wheelchair users stay where they are in all of these. Only if none
works do the local and wider stages run again with them allowed to move. If even
the last of these cannot seat the new guests by displacing guests one step, it
starts from a fresh greedy plan for everyone, and the annealing (with the move
penalty) pulls guests back towards their previous tables.

If the event with the new party fails the capacity checks, or no stage finds a
valid plan, the result says why and keeps the previous plan unchanged.
"""

from __future__ import annotations

import random
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from .config import DEFAULT_WEIGHTS, Weights
from .evaluate import plan_metrics, verify_plan
from .models import WHEELCHAIR_SEATS, Event, Guest
from .solver import ITERATIONS_PER_SECOND, TIME_RESERVE_S, TIME_SAFETY, Plan, _Search
from .validation import check_feasibility, validate_event

# Local repair neighbourhoods, in tables. The wider re-optimisation uses every table.
NEIGHBOURHOOD_TABLES = (3, 6, 12)
# Age given to new guests when none is given (an adult, not an elder).
DEFAULT_AGE = 35


@dataclass
class RepairResult:
    """A repair result. ``status`` is "repaired", "infeasible" (the event with the new
    party fails the capacity checks) or "no_plan_found" (the search found no valid plan).
    Unless repaired, ``plan`` and ``event`` are the previous ones, unchanged, and
    ``reasons`` says why."""

    status: str
    plan: Plan
    event: Event
    diff: dict[str, Any]
    reasons: list[str] = field(default_factory=list)
    stage: str = ""

    @property
    def repaired(self) -> bool:
        return self.status == "repaired"

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "stage": self.stage,
            "reasons": list(self.reasons),
            "diff": self.diff,
            "plan": self.plan.to_dict(),
        }


def make_party(
    event: Event, name: str, size: int, ages: Sequence[int] | None = None, wheelchair: int = 0
) -> list[Guest]:
    """Guests for a late party, with new ids that follow the event's (G401, ..., party P111).

    Members are named "<name> #1", "<name> #2", ... (just "<name>" for one guest). Without
    ``ages`` everyone is DEFAULT_AGE. The first ``wheelchair`` members use wheelchairs.
    """
    if not name.strip():
        raise ValueError("The party needs a name.")
    if size < 1:
        raise ValueError("A party needs at least one guest.")
    ages = [DEFAULT_AGE] * size if ages is None else list(ages)
    if len(ages) != size:
        raise ValueError(f"Give one age per guest: the party has {size} guests but {len(ages)} ages were given.")
    if not 0 <= wheelchair <= size:
        raise ValueError(f"The number of wheelchair users must be from 0 to {size}, got {wheelchair}.")
    guest_ids = _fresh_ids({g.id for g in event.guests}, "G", size)
    party_id = _fresh_ids({g.party_id for g in event.guests}, "P", 1)[0]
    names = [name] if size == 1 else [f"{name} #{i}" for i in range(1, size + 1)]
    return [
        Guest(id=gid, name=n, party_id=party_id, age=age, uses_wheelchair=i < wheelchair)
        for i, (gid, n, age) in enumerate(zip(guest_ids, names, ages))
    ]


def _fresh_ids(existing: set[str], prefix: str, count: int) -> list[str]:
    """``count`` unused ids after the highest <prefix><digits> id, zero-padded like it."""
    pattern = re.compile(re.escape(prefix) + r"(\d+)")
    found = [m.group(1) for i in existing if (m := pattern.fullmatch(i))]
    n = max((int(d) for d in found), default=0)
    width = max((len(d) for d in found), default=3)
    ids: list[str] = []
    while len(ids) < count:
        n += 1
        candidate = f"{prefix}{n:0{width}d}"
        if candidate not in existing:
            ids.append(candidate)
    return ids


def make_diff(previous: Mapping[str, str], new_ids: Sequence[str], assignments: Mapping[str, str]) -> dict[str, Any]:
    """What a repair changed: the new guests' tables, and every previously seated guest
    whose table changed."""
    added = [{"guest": gid, "table": assignments[gid]} for gid in new_ids]
    moved = [
        {"guest": gid, "from_table": table, "to_table": assignments[gid]}
        for gid, table in previous.items()
        if gid in assignments and assignments[gid] != table
    ]
    return {"added": added, "moved": moved, "moved_count": len(moved)}


def repair(
    plan: Plan,
    event: Event,
    new_party: Sequence[Guest],
    *,
    seed: int = 0,
    time_budget_s: float = 5.0,
    iterations: int | None = None,
    weights: Weights = DEFAULT_WEIGHTS,
) -> RepairResult:
    """Seat ``new_party`` in ``plan``, a solved plan for ``event``, moving as few seated guests as possible.

    ``iterations`` (annealing iterations for the stage that succeeds) defaults to
    ``time_budget_s * ITERATIONS_PER_SECOND``; the time budget always caps the run. The
    same inputs and seed give the same result. Raises ValueError if the inputs do not
    fit together (an invalid previous plan, or new guest ids already in the event).
    """
    started = time.perf_counter()
    budget = max(0.0, time_budget_s)
    deadline = started + max(0.0, min(budget * TIME_SAFETY, budget - TIME_RESERVE_S))
    party = list(new_party)
    merged = _merged_event(plan, event, party)
    unchanged = make_diff({}, [], {})

    report = check_feasibility(merged)
    if not report.ok:
        return RepairResult("infeasible", plan, event, unchanged, reasons=list(report.errors))

    search = _Search(merged, weights)
    search.load_previous(plan.assignments, weights.moved_guest)
    first_new = len(event.guests)
    new = list(range(first_new, search.G))
    planned = max(0, iterations if iterations is not None else int(budget * ITERATIONS_PER_SECOND))
    rng = random.Random(seed)

    blocked = -1  # the first new guest that direct insertion could not seat
    ranked: list[int] = []
    for label, tables, keep_protected in _stages(search.T):
        search.seat_previous()
        movable = [g >= first_new for g in range(search.G)]
        if tables:
            if not ranked:
                ranked = search.room_order(blocked)
            near = set(ranked[:tables])
            for g in range(first_new):
                if search.prev[g] in near and not (keep_protected and search.protected[g]):
                    movable[g] = True
        failed = search.insert(new, movable)
        if failed >= 0 and blocked < 0:
            blocked = failed
        if failed >= 0 and tables == search.T and not keep_protected:
            # Last resort, for repairs that need longer chains of moves: a fresh greedy plan
            # for everyone, from which the annealing pulls guests back to their previous tables.
            search.clear()
            if search.greedy():
                failed = -1
                label += ", from a fresh plan"
        if failed >= 0:
            continue
        search.set_movable(movable)
        stats = search.anneal(planned, deadline, rng)
        return _result(search, plan, event, merged, party, label, stats, planned, seed, time_budget_s, started)

    return RepairResult("no_plan_found", plan, event, unchanged, reasons=[_no_plan_reason(merged, search, blocked)])


def _merged_event(plan: Plan, event: Event, party: list[Guest]) -> Event:
    """The event with the new party added, after checking that the inputs fit together."""
    if not party:
        raise ValueError("The new party has no guests.")
    if not plan.solved:
        raise ValueError(f"The previous plan is not a solved plan (status {plan.status!r}); solve the event first.")
    problems = verify_plan(event, plan.assignments)
    if problems:
        raise ValueError("The previous plan is not a valid plan for this event: " + " ".join(problems[:3]))
    merged = Event(guests=[*event.guests, *party], tables=list(event.tables), rules=list(event.rules))
    report = validate_event(merged)
    if not report.ok:
        raise ValueError("The new party cannot be added: " + " ".join(report.errors))
    return merged


def _stages(table_count: int) -> list[tuple[str, int, bool]]:
    """(label, tables whose guests may move (0: nobody), keep elders and wheelchair users in place)."""
    stages = [("direct insertion", 0, True)]
    for keep_protected in (True, False):
        extra = "" if keep_protected else "; elders and wheelchair users allowed to move"
        for n in NEIGHBOURHOOD_TABLES:
            if n < table_count:
                stages.append((f"local repair ({n} tables{extra})", n, keep_protected))
        stages.append((f"wider re-optimisation (all {table_count} tables{extra})", table_count, keep_protected))
    return stages


def _result(
    search: _Search,
    plan: Plan,
    event: Event,
    merged: Event,
    party: list[Guest],
    stage: str,
    stats: dict[str, Any],
    planned: int,
    seed: int,
    time_budget_s: float,
    started: float,
) -> RepairResult:
    weights = search.weights
    unchanged = make_diff({}, [], {})
    assignments = search.assignments()
    problems = verify_plan(merged, assignments)
    if problems:  # never expected: every step keeps the hard rules
        reasons = ["Internal error: the repair produced a plan that breaks hard rules."] + problems
        return RepairResult("no_plan_found", plan, event, unchanged, reasons=reasons)

    metrics = plan_metrics(merged, assignments, weights)
    soft = search.cost - weights.moved_guest * search.moved
    diff = make_diff(plan.assignments, [g.id for g in party], assignments)
    if metrics["score"] != soft or diff["moved_count"] != search.moved:
        raise RuntimeError(
            f"Repair bookkeeping (penalty {soft}, {search.moved} moved) disagrees with the independent check "
            f"(penalty {metrics['score']}, {diff['moved_count']} moved)."
        )
    guests = merged.guest_by_id()
    protected_moved = sum(
        1 for m in diff["moved"] if guests[m["guest"]].is_elder or guests[m["guest"]].uses_wheelchair
    )
    metrics.update(
        previous_score=plan.score,
        moved_count=diff["moved_count"],
        protected_moved=protected_moved,
        repair_stage=stage,
        seed=seed,
        time_budget_s=time_budget_s,
        planned_iterations=planned,
        iterations=stats["iterations"],
        accepted_moves=stats["accepted"],
        stopped_by=stats["stopped_by"],
        solve_seconds=round(time.perf_counter() - started, 3),
    )
    new_plan = Plan(status="solved", assignments=assignments, score=metrics["score"], metrics=metrics)
    return RepairResult("repaired", new_plan, merged, diff, stage=stage)


def _no_plan_reason(merged: Event, search: _Search, blocked: int) -> str:
    guest = merged.guests[blocked]
    if guest.uses_wheelchair:
        fix = (
            f"Free space at an accessible table (a wheelchair user needs {WHEELCHAIR_SEATS} seat-equivalents) "
            "or make another table accessible."
        )
    elif guest.is_elder:
        fix = "Free a seat at a table away from the draught."
    else:
        fix = "Add a table or more seats."
    return (
        f"Could not seat {search.guest_labels[blocked]} without breaking a hard rule, even after letting every "
        f"seated guest move, elders and wheelchair users included. {fix}"
    )
