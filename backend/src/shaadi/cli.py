"""Command line for the seating solver.

    python -m shaadi.cli solve data/sample_event.json --seed 1 --seconds 20 --out plan.json
    python -m shaadi.cli rsvp plan.json --party 'Sharma family' --size 5

solve seats the event and compares the result with the greedy-only baseline; with
--out it also writes a plan file (the event and its plan). rsvp seats a late party
in a plan file, moving as few seated guests as possible, and shows what changed.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from .evaluate import plan_metrics
from .models import load_event
from .repair import make_party, repair
from .solver import Plan, load_plan, save_plan, solve
from .validation import check_feasibility

Metrics = dict[str, Any]
Row = tuple[str, Callable[[Metrics], str]]

QUALITY_ROWS: list[Row] = [
    ("Total soft penalty (lower is better)", lambda m: f"{m['score']}"),
    ("  Elder warmth", lambda m: f"{m['elder_warmth_penalty']}"),
    ("  Family split", lambda m: f"{m['party_split_penalty']}"),
    ("  Seat imbalance", lambda m: f"{m['seat_imbalance_penalty']}"),
    ("Hard violations", lambda m: f"{m['hard_violations']}"),
    ("Guests seated", lambda m: f"{m['guests_seated']}/{m['guests_total']}"),
    ("Elders at warm tables", lambda m: f"{m['elders_at_warm']}/{m['elders_total']}"),
    ("Elders at draughty tables", lambda m: f"{m['elders_at_draughty']}"),
    ("Wheelchair-using elders at warm tables", lambda m: f"{m['wheelchair_elders_at_warm']}/{m['wheelchair_elders_total']}"),
    ("Wheelchair users at accessible tables", lambda m: f"{m['wheelchair_at_accessible']}/{m['wheelchair_total']}"),
    (
        "Apart rules kept (uncles apart)",
        lambda m: f"{m['apart_rules_satisfied']}/{m['apart_rules_total']} ({'yes' if m['uncles_apart'] else 'NO'})",
    ),
    ("Parties kept together", lambda m: f"{m['parties_kept_together_pct']}%"),
    ("Families split", lambda m: f"{m['families_split']}"),
    ("Tables used", lambda m: f"{m['tables_used']}"),
    ("Occupancy (tables at seat-equivalents)", lambda m: ", ".join(f"{n} at {load}" for load, n in m["occupancy"].items())),
]
ROWS: list[Row] = QUALITY_ROWS + [
    ("Solve time (s)", lambda m: f"{m['solve_seconds']:.2f}"),
    ("Iterations", lambda m: f"{m['iterations']:,}"),
]


def comparison_table(
    left: Metrics,
    right: Metrics,
    headers: tuple[str, str] = ("Greedy only", "Greedy + annealing"),
    rows: Sequence[Row] = ROWS,
) -> str:
    label_w = max(len(label) for label, _ in rows)
    cells = [(label, fmt(left), fmt(right)) for label, fmt in rows]
    left_w = max(len(headers[0]), *(len(b) for _, b, _ in cells))
    right_w = max(len(headers[1]), *(len(r) for _, _, r in cells))
    lines = [f"{'':<{label_w}}  {headers[0]:>{left_w}}  {headers[1]:>{right_w}}"]
    lines += [f"{label:<{label_w}}  {b:>{left_w}}  {r:>{right_w}}" for label, b, r in cells]
    return "\n".join(lines)


def _print_failure(plan: Plan) -> None:
    title = "The event cannot be seated" if plan.status == "infeasible" else "No valid plan was found"
    print(f"{title}:")
    for reason in plan.reasons:
        print(f"  - {reason}")


def cmd_solve(args: argparse.Namespace) -> int:
    event = load_event(args.event)
    report = check_feasibility(event)
    print("Shaadi Seating Solver")
    print(
        f"Event:  {args.event}: {len(event.guests)} guests in {len(event.parties())} parties, "
        f"{len(event.tables)} tables"
    )
    print(f"Run:    seed {args.seed}, time budget {args.seconds:g} s")
    for warning in report.warnings:
        print(f"Note:   {warning}")
    print()

    baseline = solve(event, seed=args.seed, time_budget_s=args.seconds, iterations=0)
    if not baseline.solved:
        _print_failure(baseline)
        return 1
    plan = solve(event, seed=args.seed, time_budget_s=args.seconds, iterations=args.iterations)
    if not plan.solved:
        _print_failure(plan)
        return 1

    print(comparison_table(baseline.metrics, plan.metrics))
    print()
    assert baseline.score is not None and plan.score is not None  # both solved
    gain = baseline.score - plan.score
    pct = 100 * gain / baseline.score if baseline.score else 0.0
    print(f"Annealing lowered the penalty by {gain} points ({pct:.1f}%) compared with the greedy start.")
    m = plan.metrics
    if m["stopped_by"] == "time":
        print(f"Annealing hit the time budget after {m['iterations']:,} of {m['planned_iterations']:,} planned iterations.")
    else:
        print(
            f"Annealing ran its planned {m['planned_iterations']:,} iterations in {m['solve_seconds']:.1f} s "
            f"of the {args.seconds:g} s budget."
        )
    if args.benchmark is not None:
        gap = plan.score - args.benchmark
        gap_pct = 100 * gap / args.benchmark if args.benchmark else 0.0
        print(f"Benchmark {args.benchmark}: gap {gap:+d} ({gap_pct:+.1f}%).")
    if args.out is not None:
        save_plan(args.out, event, plan)
        print(f"Saved the plan to {args.out}.")
    return 0


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def _ages(text: str) -> list[int]:
    try:
        return [int(part) for part in text.split(",")]
    except ValueError:
        raise argparse.ArgumentTypeError("ages must be whole numbers separated by commas, e.g. 72,45,12") from None


def cmd_rsvp(args: argparse.Namespace) -> int:
    event, plan = load_plan(args.plan)
    guests = make_party(event, args.party, args.size, ages=args.ages, wheelchair=args.wheelchair)
    before = plan_metrics(event, plan.assignments)
    ids = guests[0].id if len(guests) == 1 else f"{guests[0].id}-{guests[-1].id}"
    wheelchair = f"; {args.wheelchair} using a wheelchair" if args.wheelchair else ""
    print("Shaadi Seating Solver: late RSVP")
    print(f"Plan:   {args.plan}: {len(event.guests)} guests at {len(event.tables)} tables, total soft penalty {before['score']}")
    print(
        f"Party:  {args.party}: {_plural(len(guests), 'guest')} ({ids}, party {guests[0].party_id}), "
        f"ages {', '.join(str(g.age) for g in guests)}{wheelchair}"
    )
    print(f"Run:    seed {args.seed}, time budget {args.seconds:g} s")
    print()

    result = repair(plan, event, guests, seed=args.seed, time_budget_s=args.seconds, iterations=args.iterations)
    if not result.repaired:
        print(f"Could not seat {args.party}; the previous plan is unchanged:")
        for reason in result.reasons:
            print(f"  - {reason}")
        return 1

    diff = result.diff
    after = result.plan.metrics
    protected = f", {after['protected_moved']} of them elders or wheelchair users" if after["protected_moved"] else ""
    print(f"Seated by {result.stage}: {_plural(diff['moved_count'], 'already-seated guest')} moved{protected}.")
    names = {g.id: g.name for g in result.event.guests}
    name_w = max(len(names[gid]) for gid in [a["guest"] for a in diff["added"]] + [m["guest"] for m in diff["moved"]])
    print("Added:")
    for a in diff["added"]:
        print(f"  {a['guest']}  {names[a['guest']]:<{name_w}}  -> {a['table']}")
    print("Moved:" + ("" if diff["moved"] else " nobody"))
    for m in diff["moved"]:
        print(f"  {m['guest']}  {names[m['guest']]:<{name_w}}  {m['from_table']} -> {m['to_table']}")
    print()
    print(comparison_table(before, after, ("Before", "After"), QUALITY_ROWS))
    print()
    print(f"Total soft penalty {before['score']} -> {after['score']}; repair took {after['solve_seconds']:.2f} s.")
    if args.out is not None:
        save_plan(args.out, result.event, result.plan)
        print(f"Saved the updated plan to {args.out}.")
    else:
        print("Not saved: add --out FILE to keep the updated plan.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m shaadi.cli", description="Shaadi Seating Solver")
    commands = parser.add_subparsers(dest="command", required=True)

    p = commands.add_parser("solve", help="seat an event and compare with the greedy-only baseline")
    p.add_argument("event", type=Path, help="event JSON file, e.g. data/sample_event.json")
    p.add_argument("--seed", type=int, default=1, help="random seed (default 1)")
    p.add_argument("--seconds", type=float, default=20.0, help="time budget in seconds (default 20)")
    p.add_argument(
        "--iterations", type=int, default=None, help="annealing iterations (default: planned from --seconds)"
    )
    p.add_argument("--benchmark", type=int, default=None, help="a known good total penalty to report the gap against")
    p.add_argument("--out", type=Path, default=None, help="write the event and plan to this plan file (for rsvp)")
    p.set_defaults(handler=cmd_solve)

    p = commands.add_parser("rsvp", help="seat a late party in a plan file, moving as few guests as possible")
    p.add_argument("plan", type=Path, help="plan file written by solve --out (or by rsvp --out)")
    p.add_argument("--party", required=True, help="party name, e.g. 'Sharma family'")
    p.add_argument("--size", type=int, required=True, help="number of guests in the party")
    p.add_argument("--ages", type=_ages, default=None, help="comma-separated ages, one per guest (default: all 35)")
    p.add_argument("--wheelchair", type=int, default=0, help="how many guests use a wheelchair: the first ones listed")
    p.add_argument("--seed", type=int, default=1, help="random seed (default 1)")
    p.add_argument("--seconds", type=float, default=5.0, help="time budget in seconds (default 5)")
    p.add_argument(
        "--iterations", type=int, default=None, help="annealing iterations (default: planned from --seconds)"
    )
    p.add_argument("--out", type=Path, default=None, help="write the updated plan file here")
    p.set_defaults(handler=cmd_rsvp)

    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
