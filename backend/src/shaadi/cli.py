"""Command line for the seating solver.

    python -m shaadi.cli solve data/sample_event.json --seed 1 --seconds 20

Solves the event and compares the result with the greedy-only baseline.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .models import load_event
from .solver import Plan, solve
from .validation import check_feasibility

Metrics = dict[str, Any]

ROWS: list[tuple[str, Callable[[Metrics], str]]] = [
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
    ("Solve time (s)", lambda m: f"{m['solve_seconds']:.2f}"),
    ("Iterations", lambda m: f"{m['iterations']:,}"),
]


def comparison_table(baseline: Metrics, result: Metrics) -> str:
    label_w = max(len(label) for label, _ in ROWS)
    cells = [(label, fmt(baseline), fmt(result)) for label, fmt in ROWS]
    left_w = max(len("Greedy only"), *(len(b) for _, b, _ in cells))
    right_w = max(len("Greedy + annealing"), *(len(r) for _, _, r in cells))
    lines = [f"{'':<{label_w}}  {'Greedy only':>{left_w}}  {'Greedy + annealing':>{right_w}}"]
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
    p.set_defaults(handler=cmd_solve)

    args = parser.parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
