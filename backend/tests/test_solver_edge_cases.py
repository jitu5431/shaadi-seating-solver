"""Solver edge cases: events at the limits of what can be seated.

Every plan the solver returns must keep the hard rules, and every event it cannot seat must
come back unsolved, with no seating and a reason the organiser can act on.
"""

import pytest

from shaadi.evaluate import score_plan, verify_plan
from shaadi.models import Event, Guest, Rule, Table
from shaadi.solver import Plan, solve

ITERATIONS = 20_000  # small events: plenty, and independent of machine speed


def guest(gid: str, party: str, age: int = 40, wheelchair: bool = False) -> Guest:
    return Guest(gid, f"Guest {gid}", party, age, uses_wheelchair=wheelchair)


def solved(event: Event, seed: int = 1) -> Plan:
    plan = solve(event, seed=seed, time_budget_s=10, iterations=ITERATIONS)
    assert plan.solved, plan.reasons
    assert verify_plan(event, plan.assignments) == []
    assert set(plan.assignments) == {g.id for g in event.guests}
    assert plan.score == score_plan(event, plan.assignments)["total"]
    return plan


def tables_of(plan: Plan, guests: list[str]) -> set[str]:
    return {plan.assignments[g] for g in guests}


# ---- events that cannot be seated ----

INFEASIBLE = {
    "more guests than seats": (
        Event(guests=[guest(f"G{i}", "P1") for i in range(12)], tables=[Table("T1", 10)]),
        "Not enough seats",
    ),
    "a wheelchair user and no accessible table": (
        Event(guests=[guest("W", "P1", wheelchair=True)], tables=[Table("T1", 10)]),
        "No table is marked accessible",
    ),
    "more wheelchair seat-equivalents than accessible seats": (
        Event(guests=[guest(f"W{i}", f"P{i}", wheelchair=True) for i in range(6)], tables=[Table("A1", 10, accessible=True), Table("N1", 10)]),
        "Not enough accessible space",
    ),
    "three guests who must all sit apart, and two tables": (
        Event(
            guests=[guest(g, "P1") for g in "abc"],
            tables=[Table("T1", 10), Table("T2", 10)],
            rules=[Rule(guest_ids=("a", "b")), Rule(guest_ids=("b", "c")), Rule(guest_ids=("a", "c"))],
        ),
        "Apart rules contradict each other",
    ),
    "an elder and only draughty tables": (
        Event(guests=[guest("E", "P1", age=80)], tables=[Table("D1", 10, "draughty")]),
        "Not enough draught-free seats",
    ),
    "an elder who uses a wheelchair, and the only accessible table is draughty": (
        Event(guests=[guest("E", "P1", age=82, wheelchair=True)], tables=[Table("AD", 10, "draughty", True), Table("N1", 10)]),
        "Not enough accessible seats away from the draught",
    ),
}


@pytest.mark.parametrize("event, reason", INFEASIBLE.values(), ids=INFEASIBLE.keys())
def test_an_event_that_cannot_be_seated_is_refused_with_its_reason(event, reason):
    plan = solve(event, seed=1, time_budget_s=5, iterations=ITERATIONS)
    assert plan.status == "infeasible"
    assert plan.assignments == {} and plan.score is None
    assert any(r.startswith(reason) for r in plan.reasons), plan.reasons
    assert plan.metrics["iterations"] == 0


# ---- tables of one seat ----


def test_one_seat_tables_seat_everyone_alone_and_split_every_family():
    guests = [guest(f"a{i}", "PA") for i in range(3)] + [guest(f"b{i}", "PB") for i in range(3)]
    event = Event(guests=guests, tables=[Table(f"T{i}", 1, x=float(i)) for i in range(6)])
    plan = solved(event)
    assert sorted(plan.assignments.values()) == [f"T{i}" for i in range(6)]  # one guest per table
    assert plan.metrics["families_split"] == 2
    assert score_plan(event, plan.assignments)["party_split"] == 2 * 60 * 2  # each party at 3 tables


def test_one_seat_tables_keep_an_elder_out_of_the_draught():
    guests = [guest("elder", "PA", age=80), guest("a1", "PA"), guest("a2", "PA")] + [guest(f"b{i}", "PB") for i in range(3)]
    tables = [Table(f"N{i}", 1, "normal", x=float(i)) for i in range(3)]
    tables += [Table(f"D{i}", 1, "draughty", x=float(i), y=5.0) for i in range(3)]
    plan = solved(Event(guests=guests, tables=tables))
    assert plan.assignments["elder"].startswith("N")


def test_a_wheelchair_user_cannot_sit_at_one_seat_accessible_tables():
    """A wheelchair user takes 2 seat-equivalents at one table. Two 1-seat accessible tables
    hold 2 seats between them, but neither can take a wheelchair."""
    event = Event(
        guests=[guest("W", "P1", wheelchair=True)],
        tables=[Table("A1", 1, accessible=True), Table("A2", 1, accessible=True), Table("N1", 4)],
    )
    plan = solve(event, seed=1, time_budget_s=5, iterations=ITERATIONS)
    assert plan.status == "infeasible" and plan.assignments == {}
    assert plan.reasons[0].startswith("Not enough room at accessible tables")
    assert "can seat only 0 wheelchair users, but 1 wheelchair user needs a place" in plan.reasons[0]


# ---- a party of only elders ----


def elders(count: int, party: str = "PE", age: int = 72) -> list[Guest]:
    return [guest(f"e{i}", party, age=age + i % 3) for i in range(count)]


def test_a_party_of_elders_sits_together_at_a_warm_table_when_it_fits():
    event = Event(guests=elders(4), tables=[Table("W1", 4, "warm"), Table("N1", 4, x=5.0), Table("D1", 10, "draughty", x=10.0)])
    plan = solved(event)
    assert tables_of(plan, [f"e{i}" for i in range(4)]) == {"W1"}
    assert plan.metrics["elders_at_warm"] == 4


def test_a_party_of_elders_never_takes_the_empty_draughty_table():
    """The warm table holds 2 of the 4. The big draughty table is empty, but elders may not sit there."""
    event = Event(guests=elders(4), tables=[Table("W1", 2, "warm"), Table("N1", 4, x=5.0), Table("D1", 10, "draughty", x=10.0)])
    plan = solved(event)
    assert "D1" not in plan.assignments.values()
    assert plan.metrics["elders_at_draughty"] == 0
    assert plan.metrics["elders_at_warm"] == 2  # the warm seats go to elders


def test_a_party_of_elders_larger_than_any_draught_free_table_is_split_away_from_the_draught():
    event = Event(guests=elders(6), tables=[Table("W1", 4, "warm"), Table("N1", 4, x=5.0), Table("D1", 10, "draughty", x=10.0)])
    plan = solved(event)
    assert tables_of(plan, [f"e{i}" for i in range(6)]) == {"W1", "N1"}
    assert plan.metrics["families_split"] == 1


def test_a_party_of_elders_with_too_few_draught_free_seats_is_refused():
    event = Event(guests=elders(4), tables=[Table("W1", 2, "warm"), Table("D1", 10, "draughty", x=10.0)])
    plan = solve(event, seed=1, time_budget_s=5, iterations=ITERATIONS)
    assert plan.status == "infeasible"
    assert plan.reasons[0].startswith("Not enough draught-free seats: elders need 4 seat-equivalents (4 elders)")


# ---- wheelchair users and few accessible tables ----


def test_wheelchair_users_fill_the_only_accessible_table_and_their_families_sit_elsewhere():
    """5 wheelchair users need exactly the 10 seats of the one accessible table, so nobody
    else may take a seat there, not even their own families."""
    guests = []
    for i in range(5):
        guests += [guest(f"w{i}", f"P{i}", wheelchair=True), guest(f"c{i}", f"P{i}")]
    event = Event(guests=guests, tables=[Table("A1", 10, accessible=True), Table("N1", 10, x=5.0), Table("N2", 10, x=10.0)])
    plan = solved(event)
    assert tables_of(plan, [f"w{i}" for i in range(5)]) == {"A1"}
    assert "A1" not in tables_of(plan, [f"c{i}" for i in range(5)])
    assert plan.metrics["wheelchair_at_accessible"] == 5


def test_elders_do_not_take_warm_accessible_seats_that_wheelchair_users_need():
    """The one accessible table is also the one warm table, and the wheelchair users need all of it."""
    guests = [guest(f"w{i}", f"PW{i}", age=30, wheelchair=True) for i in range(3)] + elders(3)
    event = Event(guests=guests, tables=[Table("A1", 6, "warm", True), Table("N1", 10, x=5.0), Table("N2", 10, x=10.0)])
    plan = solved(event)
    assert tables_of(plan, [f"w{i}" for i in range(3)]) == {"A1"}
    assert "A1" not in tables_of(plan, [f"e{i}" for i in range(3)])


def test_each_accessible_table_takes_only_as_many_wheelchairs_as_fit_at_it():
    """Three accessible tables of 3 seats hold 9 seats, more than the 8 that 4 wheelchair users
    need, but each table takes one wheelchair: the fourth has no place."""
    event = Event(
        guests=[guest(f"w{i}", f"P{i}", wheelchair=True) for i in range(4)],
        tables=[Table(f"A{i}", 3, accessible=True, x=float(i)) for i in range(3)] + [Table("N1", 10, x=9.0)],
    )
    plan = solve(event, seed=1, time_budget_s=5, iterations=ITERATIONS)
    assert plan.status == "infeasible"
    assert plan.reasons[0] == (
        "Not enough room at accessible tables: a wheelchair user takes 2 seat-equivalents at one table, so the "
        "accessible tables (3 tables, the largest with 3 seats) can seat only 3 wheelchair users, but 4 wheelchair "
        "users need a place. Make the accessible tables larger, or mark another table as accessible."
    )
    # One accessible table of 4 more, and they fit.
    event.tables.append(Table("A9", 4, accessible=True, x=20.0))
    solved(event)
