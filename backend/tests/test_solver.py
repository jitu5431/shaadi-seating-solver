from pathlib import Path

import pytest

from shaadi.evaluate import score_plan, verify_plan
from shaadi.models import Event, Guest, Rule, Table, load_event
from shaadi.solver import solve

SAMPLE = Path(__file__).resolve().parents[2] / "data" / "sample_event.json"

# Tests pass explicit iteration counts, so their plans never depend on machine speed.
TEST_ITERATIONS = 300_000


@pytest.fixture(scope="module")
def sample() -> Event:
    return load_event(SAMPLE)


@pytest.fixture(scope="module")
def greedy(sample):
    return solve(sample, seed=1, time_budget_s=60, iterations=0)


@pytest.fixture(scope="module")
def annealed(sample):
    return solve(sample, seed=1, time_budget_s=60, iterations=TEST_ITERATIONS)


def _uncles(event: Event) -> tuple[str, str]:
    ids = {g.name: g.id for g in event.guests}
    return ids["Uncle Rakesh"], ids["Uncle Mahesh"]


def test_plan_seats_everyone_with_no_hard_violations(sample, annealed):
    assert annealed.solved
    assert verify_plan(sample, annealed.assignments) == []
    assert annealed.metrics["hard_violations"] == 0
    assert len(annealed.assignments) == len(sample.guests) == 400
    assert annealed.metrics["elders_at_draughty"] == 0
    assert annealed.metrics["wheelchair_ok"] is True


def test_greedy_start_is_valid_on_its_own(sample, greedy):
    assert greedy.solved
    assert verify_plan(sample, greedy.assignments) == []
    assert greedy.metrics["iterations"] == 0


def test_reported_score_matches_the_independent_scorer(sample, annealed):
    assert annealed.score == score_plan(sample, annealed.assignments)["total"]


def test_same_seed_gives_the_same_plan(sample, annealed):
    again = solve(sample, seed=1, time_budget_s=60, iterations=TEST_ITERATIONS)
    assert again.assignments == annealed.assignments
    assert again.score == annealed.score


@pytest.mark.parametrize("seed", range(1, 7))
def test_apart_rule_always_holds(sample, seed):
    plan = solve(sample, seed=seed, time_budget_s=60, iterations=50_000)
    rakesh, mahesh = _uncles(sample)
    assert plan.assignments[rakesh] != plan.assignments[mahesh]
    assert plan.metrics["uncles_apart"] is True


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_annealing_is_never_worse_than_greedy(sample, greedy, seed):
    plan = solve(sample, seed=seed, time_budget_s=60, iterations=100_000)
    assert plan.metrics["greedy_score"] == greedy.score
    assert plan.score <= greedy.score


def test_sample_finishes_within_the_time_budget(sample):
    plan = solve(sample, seed=4, time_budget_s=3.0)  # default iteration plan for a 3 s budget
    assert plan.solved
    assert plan.metrics["solve_seconds"] <= 3.0


def test_time_budget_caps_a_run_that_planned_too_many_iterations(sample):
    plan = solve(sample, seed=5, time_budget_s=1.0, iterations=100_000_000)
    assert plan.solved
    assert plan.metrics["stopped_by"] == "time"
    assert plan.metrics["solve_seconds"] <= 1.0
    assert verify_plan(sample, plan.assignments) == []


def test_sample_reaches_the_documented_quality_benchmark(sample):
    """Quality regression guard: seed 1 with 4M iterations reached 104 when this was written."""
    plan = solve(sample, seed=1, time_budget_s=120, iterations=4_000_000)
    assert plan.score <= 104
    assert plan.metrics["families_split"] == 0
    assert plan.metrics["elders_at_warm"] >= 18


def test_infeasible_event_returns_a_clear_result_without_solving():
    event = Event(guests=[Guest(f"G{i}", f"Guest {i}", "P1", 30) for i in range(12)], tables=[Table("T1", 10)])
    plan = solve(event, seed=1, time_budget_s=5)
    assert plan.status == "infeasible"
    assert not plan.solved
    assert plan.assignments == {} and plan.score is None
    assert plan.reasons[0].startswith("Not enough seats")
    assert plan.metrics["iterations"] == 0


def test_party_is_split_only_when_no_table_can_hold_it():
    guests = [Guest(f"A{i}", f"Big {i}", "BIG", 30) for i in range(12)]
    guests += [Guest(f"B{i}", f"Small {i}", "SMALL", 30) for i in range(3)]
    event = Event(guests=guests, tables=[Table(f"T{i}", 10) for i in range(1, 4)])
    plan = solve(event, seed=1, time_budget_s=5, iterations=0)
    assert plan.solved
    assert plan.metrics["families_split"] == 1
    assert len({plan.assignments[f"B{i}"] for i in range(3)}) == 1


def _tight_event() -> Event:
    """Small but crowded: elders, wheelchairs, draughty tables, apart rules, a feud inside one party."""
    def g(gid: str, party: str, age: int, wheelchair: bool = False) -> Guest:
        return Guest(gid, gid, party, age, uses_wheelchair=wheelchair)

    guests = [
        g("p1a", "P1", 85, True), g("p1b", "P1", 50), g("p1c", "P1", 48),
        g("p2a", "P2", 78), g("p2b", "P2", 75), g("uncleA", "P2", 55),
        g("uncleB", "P3", 57), g("p3b", "P3", 52), g("p3c", "P3", 12), g("p3d", "P3", 9),
        g("p4a", "P4", 30, True), g("p4b", "P4", 29),
        *[g(f"p5{c}", "P5", 20 + i) for i, c in enumerate("abcdef")],
        g("sib1", "P6", 40), g("sib2", "P6", 42), g("p6c", "P6", 15), g("p6d", "P6", 13),
        g("p7a", "P7", 72), g("p7b", "P7", 45), g("p7c", "P7", 44),
        g("p8a", "P8", 33), g("p8b", "P8", 34),
    ]
    tables = [
        Table("T1", 6, "warm", True, 0.0, 0.0),
        Table("T2", 6, "warm", False, 10.0, 0.0),
        Table("T3", 6, "normal", True, 0.0, 10.0),
        Table("T4", 6, "normal", False, 10.0, 10.0),
        Table("T5", 6, "draughty", False, 0.0, 20.0),
        Table("T6", 6, "draughty", False, 10.0, 20.0),
    ]
    rules = [
        Rule(guest_ids=["uncleA", "uncleB"]),
        Rule(guest_ids=["sib1", "sib2"]),
        Rule(guest_ids=["p5a", "p4a"]),
    ]
    return Event(guests=guests, tables=tables, rules=rules)


@pytest.mark.parametrize("seed", range(1, 21))
def test_hard_rules_and_bookkeeping_hold_on_a_crowded_event(seed):
    event = _tight_event()
    plan = solve(event, seed=seed, time_budget_s=10, iterations=20_000)
    assert plan.solved, plan.reasons
    assert verify_plan(event, plan.assignments) == []
    assert plan.score == score_plan(event, plan.assignments)["total"]
    assert plan.assignments["sib1"] != plan.assignments["sib2"]
