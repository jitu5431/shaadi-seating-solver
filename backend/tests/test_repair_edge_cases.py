"""Late-RSVP repair edge cases: a party that fits no free table, a party larger than any
table, and many late RSVPs in a row until the hall is full.

What must hold every time (docs/DESIGN.md, "Late RSVP replanning"): the repaired plan keeps
every hard rule, elders and wheelchair users stay put when there is another way, no
existing family is split to make room, and a request that cannot be met leaves the
previous plan as it was, with the reason.
"""

from pathlib import Path

import pytest

from shaadi.config import KEEP_TOGETHER_MAX_MOVES
from shaadi.evaluate import verify_plan
from shaadi.models import Event, Guest, Table, load_event
from shaadi.repair import RepairResult, close_distance, make_party, repair
from shaadi.solver import Plan, solve

SAMPLE = Path(__file__).resolve().parents[2] / "data" / "sample_event.json"
ITERATIONS = 20_000


def _guest(gid: str, party: str, age: int = 40) -> Guest:
    return Guest(gid, f"Guest {gid}", party, age)


def _row_of_tables(seated: dict[str, tuple[str, int]]) -> tuple[Event, Plan]:
    """Normal tables of 6 seats in a row, 10 m apart, with whole parties seated at them."""
    tables = [Table(t, 6, x=10.0 * i) for i, t in enumerate(seated)]
    guests, assignments = [], {}
    for table, (party, size) in seated.items():
        for i in range(size):
            guests.append(_guest(f"{party}-{i}", party))
            assignments[f"{party}-{i}"] = table
    event = Event(guests=guests, tables=tables)
    plan = Plan(status="solved", assignments=assignments)
    assert verify_plan(event, plan.assignments) == []
    return event, plan


def _check(before: Event, plan: Plan, result: RepairResult, family: list[Guest]) -> None:
    """The guarantees of every successful repair."""
    assert result.repaired, result.reasons
    after = result.plan.assignments
    assert verify_plan(result.event, after) == []
    assert all(g.id in after for g in family)
    assert set(plan.assignments) <= set(after)  # nobody already seated is dropped
    moved = {m["guest"] for m in result.diff["moved"]}
    assert moved == {g for g, t in plan.assignments.items() if after[g] != t}
    assert result.diff["moved_count"] == len(moved)
    by_party: dict[str, set[str]] = {}
    for g in before.guests:
        by_party.setdefault(g.party_id, set()).add(g.id)
    for members in by_party.values():  # no family is split further to make room
        assert len({after[g] for g in members}) <= len({plan.assignments[g] for g in members})


def test_a_late_party_larger_than_any_free_table_takes_the_free_seats_without_moving_anyone():
    """Free seats: 2, 2, 2 and 1. No whole party can move to make 5 seats at one table, or at
    two close tables, so the family is seated by direct insertion and nobody moves."""
    event, plan = _row_of_tables({"T1": ("P1", 4), "T2": ("P2", 4), "T3": ("P3", 4), "T4": ("P4", 5)})
    family = make_party(event, "Late family", 5)
    result = repair(plan, event, family, seed=0, iterations=ITERATIONS)
    _check(event, plan, result, family)
    assert result.stage == "direct insertion"
    assert result.diff["moved_count"] == 0
    assert sorted(result.plan.assignments[g.id] for g in family) == ["T1", "T1", "T2", "T2", "T3"]


def test_a_late_party_larger_than_any_table_sits_at_two_close_tables():
    """8 guests and tables of 6, each half full. One whole party of 3 moves to free a table,
    and the family sits at it and the table next to it."""
    event, plan = _row_of_tables({"T1": ("Q1", 3), "T2": ("Q2", 3), "T3": ("Q3", 3), "T4": ("Q4", 3)})
    family = make_party(event, "Big family", 8)
    result = repair(plan, event, family, seed=0, iterations=ITERATIONS)
    _check(event, plan, result, family)
    assert result.stage == "keeping the party together (2 close tables)"
    tables = sorted({result.plan.assignments[g.id] for g in family})
    assert len(tables) == 2
    spot = {t.id: (t.x, t.y) for t in event.tables}
    (ax, ay), (bx, by) = spot[tables[0]], spot[tables[1]]
    assert ((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5 <= close_distance(event)
    moved = [m["guest"] for m in result.diff["moved"]]
    assert 0 < len(moved) <= KEEP_TOGETHER_MAX_MOVES
    assert len({g.split("-")[0] for g in moved}) == 1  # one whole party moved, together


# Eleven late parties, one after another: (size, ages, wheelchair users). The sample has
# 50 spare seat-equivalents; the first ten need 48 (the Sharmas' wheelchair counts twice),
# so the eleventh, 5 more, does not fit.
LATE_PARTIES = [
    (5, [72, 45, 43, 12, 9], 1),
    (3, None, 0),
    (6, None, 0),
    (2, [80, 78], 0),
    (4, None, 0),
    (8, None, 0),
    (1, None, 0),
    (5, None, 0),
    (7, None, 0),
    (6, None, 0),
]


@pytest.fixture(scope="module")
def sample_plan() -> tuple[Event, Plan]:
    event = load_event(SAMPLE)
    plan = solve(event, seed=1, time_budget_s=30, iterations=100_000)
    assert plan.solved
    return event, plan


def test_many_late_rsvps_in_a_row_until_the_hall_is_full(sample_plan):
    event, plan = sample_plan
    seats_needed = event.seats_needed
    new_ids: list[str] = []
    for i, (size, ages, wheelchair) in enumerate(LATE_PARTIES):
        family = make_party(event, f"Late family {i}", size, ages=ages, wheelchair=wheelchair)
        assert family[0].party_id == f"P{111 + i}"  # ids continue from the event's, after earlier RSVPs
        assert not {g.id for g in family} & {g.id for g in event.guests}
        result = repair(plan, event, family, seed=i, iterations=ITERATIONS)
        _check(event, plan, result, family)
        protected = {g.id for g in event.guests if g.is_elder or g.uses_wheelchair}
        assert not protected & {m["guest"] for m in result.diff["moved"]}, "an elder or wheelchair user moved"
        if result.plan.metrics["together_rank"] <= 1:
            assert result.diff["moved_count"] <= KEEP_TOGETHER_MAX_MOVES
        new_ids += [g.id for g in family]
        event, plan = result.event, result.plan

    assert len(event.guests) == 400 + sum(size for size, _, _ in LATE_PARTIES)
    assert new_ids == [f"G{n}" for n in range(401, 401 + len(new_ids))]
    assert event.seats_needed == seats_needed + 48 and event.total_seats - event.seats_needed == 2

    # The hall is full: the next party is refused, and the plan stays as it was.
    family = make_party(event, "One too many", 5)
    result = repair(plan, event, family, seed=99, iterations=ITERATIONS)
    assert result.status == "infeasible"
    assert result.reasons[0].startswith("Not enough seats: 463 seat-equivalents are needed")
    assert result.reasons[0].endswith("Add at least 3 seats.")
    assert result.plan is plan and result.event is event
    assert result.diff["moved_count"] == 0
