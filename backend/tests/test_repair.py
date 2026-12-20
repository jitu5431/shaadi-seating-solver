import random
from pathlib import Path

import pytest

from shaadi.config import KEEP_TOGETHER_MAX_MOVES
from shaadi.evaluate import plan_metrics, verify_plan
from shaadi.models import Event, Guest, Rule, Table, load_event
from shaadi.repair import DEFAULT_AGE, close_distance, make_diff, make_party, repair
from shaadi.solver import Plan, load_plan, save_plan, solve

SAMPLE = Path(__file__).resolve().parents[2] / "data" / "sample_event.json"
ITERATIONS = 20_000  # annealing iterations per repair: plenty for these small changes


@pytest.fixture(scope="module")
def seated() -> tuple[Event, Plan]:
    event = load_event(SAMPLE)
    plan = solve(event, seed=1, time_budget_s=30, iterations=300_000)
    assert plan.solved
    return event, plan


def _guest(gid: str, party: str, age: int = 40, wheelchair: bool = False) -> Guest:
    return Guest(id=gid, name=f"Guest {gid}", party_id=party, age=age, uses_wheelchair=wheelchair)


def _small_hall(elders_at_accessible: int) -> tuple[Event, Plan]:
    """Four tables of 4. The only accessible table, A1, is full (party PA, some of them
    elders); N1 has 1 free seat, N2 and the draughty D1 have 2 each."""
    tables = [
        Table(id="A1", capacity=4, accessible=True, x=0.0, y=0.0),
        Table(id="N1", capacity=4, x=10.0, y=0.0),
        Table(id="N2", capacity=4, x=20.0, y=0.0),
        Table(id="D1", capacity=4, zone="draughty", x=30.0, y=0.0),
    ]
    seating = {
        "A1": [_guest(f"A{i}", "PA", age=75 if i < elders_at_accessible else 40) for i in range(4)],
        "N1": [_guest(f"B{i}", "PB") for i in range(3)],
        "N2": [_guest(f"C{i}", "PC") for i in range(2)],
        "D1": [_guest(f"D{i}", "PD") for i in range(2)],
    }
    event = Event(guests=[g for guests in seating.values() for g in guests], tables=tables, rules=[])
    plan = Plan(status="solved", assignments={g.id: t for t, guests in seating.items() for g in guests})
    assert verify_plan(event, plan.assignments) == []
    return event, plan


def _apart_hall(apart_partners: list[str]) -> tuple[Event, Plan]:
    """Accessible A1 (4 seats) holds party X; N1 (5 seats) holds party N. Every member of X
    must sit apart from the listed members of N."""
    tables = [Table(id="A1", capacity=4, accessible=True, x=0.0, y=0.0), Table(id="N1", capacity=5, x=10.0, y=0.0)]
    x = [_guest(gid, "PX") for gid in ("x1", "x2", "x3", "x4")]
    n = [_guest(gid, "PN") for gid in ("n1", "n2", "n3")]
    rules = [Rule(type="apart", guest_ids=(a.id, b)) for a in x for b in apart_partners]
    event = Event(guests=x + n, tables=tables, rules=rules)
    plan = Plan(status="solved", assignments={**{g.id: "A1" for g in x}, **{g.id: "N1" for g in n}})
    assert verify_plan(event, plan.assignments) == []
    return event, plan


def test_a_family_of_four_moves_between_zero_and_a_few_seated_guests(seated):
    event, plan = seated
    family = make_party(event, "Sharma family", 4)
    result = repair(plan, event, family, seed=1, iterations=ITERATIONS)
    assert result.repaired
    assert 0 <= result.diff["moved_count"] <= 3
    assert [a["guest"] for a in result.diff["added"]] == [g.id for g in family]
    assert set(result.plan.assignments) == {g.id for g in result.event.guests}
    assert len(result.event.guests) == len(event.guests) + 4


def test_a_late_family_is_kept_at_one_table_by_moving_whole_small_parties(seated):
    event, plan = seated
    result = repair(plan, event, make_party(event, "Gupta family", 4), seed=1, iterations=ITERATIONS)
    assert result.stage == "keeping the party together (1 table)"
    assert len(result.plan.metrics["new_party_tables"]) == 1 and result.plan.metrics["together_rank"] == 0
    assert 0 < result.diff["moved_count"] <= KEEP_TOGETHER_MAX_MOVES
    _assert_nobody_worse_off(event, plan, result)


def _free_seats(event: Event, assignments: dict[str, str]) -> dict[str, int]:
    seats = {g.id: g.seats for g in event.guests}
    free = {t.id: t.capacity for t in event.tables}
    for gid, table in assignments.items():
        free[table] -= seats[gid]
    return free


def test_a_chain_of_moves_keeps_the_family_together_when_no_table_has_room_for_a_party(seated):
    # In this plan no table has 3 free seats, so a party of 3 can only move whole along a chain:
    # a smaller party first leaves the table it goes to.
    event, plan = seated
    assert max(_free_seats(event, plan.assignments).values()) < 3
    family = make_party(event, "Sharma family", 5, ages=[72, 45, 43, 12, 9], wheelchair=1)
    result = repair(plan, event, family, seed=1, iterations=ITERATIONS)
    assert result.stage == "keeping the party together (2 close tables)"
    assert result.plan.metrics["together_rank"] == 1
    assert result.diff["moved_count"] <= KEEP_TOGETHER_MAX_MOVES
    _assert_nobody_worse_off(event, plan, result)
    moved_parties: dict[str, set[str]] = {}
    party_of = {g.id: g.party_id for g in event.guests}
    for move in result.diff["moved"]:
        moved_parties.setdefault(party_of[move["guest"]], set()).add(move["guest"])
    sizes = {pid: sum(1 for g in event.guests if g.party_id == pid) for pid in moved_parties}
    assert all(len(moved) == sizes[pid] for pid, moved in moved_parties.items())  # whole parties only
    assert max(sizes.values()) >= 3 and len(moved_parties) >= 2  # a party of 3 or more, after another


def test_a_chain_moves_a_party_to_a_table_that_a_smaller_party_leaves_first():
    # A1 is the only accessible table. Party X (3) must leave it for the wheelchair user, but no
    # table has 3 free seats. Y (2) leaves N1 for N2, then X takes N1: 5 guests moved.
    tables = [
        Table(id="A1", capacity=4, accessible=True, x=0.0, y=0.0),
        Table(id="N1", capacity=4, x=10.0, y=0.0),
        Table(id="N2", capacity=4, x=20.0, y=0.0),
    ]
    seating = {
        "A1": [_guest(f"x{i}", "PX") for i in range(3)],
        "N1": [_guest("y0", "PY"), _guest("y1", "PY"), _guest("z0", "PZ")],
        "N2": [_guest("w0", "PW"), _guest("w1", "PW")],
    }
    event = Event(guests=[g for guests in seating.values() for g in guests], tables=tables, rules=[])
    plan = Plan(status="solved", assignments={g.id: t for t, guests in seating.items() for g in guests})
    result = repair(plan, event, [_guest("late", "PL", wheelchair=True)], seed=1, iterations=ITERATIONS)
    assert result.stage == "keeping the party together (1 table)"
    after = result.plan.assignments
    assert after["late"] == "A1"
    assert {after[f"x{i}"] for i in range(3)} == {"N1"} and {after["y0"], after["y1"]} == {"N2"}
    assert after["z0"] == "N1" and {after["w0"], after["w1"]} == {"N2"}
    assert result.diff["moved_count"] == 5
    assert verify_plan(result.event, after) == []


def test_falls_back_to_direct_insertion_when_the_family_cannot_be_kept_together(seated):
    # Both wheelchair users need accessible tables, which elders' and wheelchair users' families
    # hold; they never move. Moving the other parties there frees at most 3 seat-equivalents at
    # any accessible table: too few for this family at one table or at two close tables.
    event, plan = seated
    family = make_party(event, "Kapoor family", 5, ages=[75, 70, 40, 38, 10], wheelchair=2)
    result = repair(plan, event, family, seed=1, iterations=ITERATIONS)
    assert result.stage == "direct insertion"
    assert result.diff["moved"] == [] and result.diff["moved_count"] == 0
    assert result.plan.metrics["together_rank"] == 2
    for gid, table in plan.assignments.items():
        assert result.plan.assignments[gid] == table


def test_hard_rules_still_hold_after_a_repair(seated):
    event, plan = seated
    family = make_party(event, "Nair family", 5, ages=[81, 76, 50, 47, 12], wheelchair=1)
    result = repair(plan, event, family, seed=2, iterations=ITERATIONS)
    assert result.repaired
    assert verify_plan(result.event, result.plan.assignments) == []
    metrics = plan_metrics(result.event, result.plan.assignments)
    assert metrics["hard_violations"] == 0
    assert metrics["elders_at_draughty"] == 0
    assert metrics["wheelchair_at_accessible"] == metrics["wheelchair_total"] == 11
    assert metrics["uncles_apart"]
    assert result.plan.score == metrics["score"] == result.plan.metrics["score"]


def test_moved_counts_only_previously_seated_guests_whose_table_changed(seated):
    event, plan = seated
    family = make_party(event, "Iyer family", 3, wheelchair=3)  # 6 seat-equivalents at accessible tables
    result = repair(plan, event, family, seed=1, iterations=ITERATIONS)
    assert result.repaired
    changed = [gid for gid, table in plan.assignments.items() if result.plan.assignments[gid] != table]
    assert [m["guest"] for m in result.diff["moved"]] == changed
    assert result.diff["moved_count"] == len(changed) == result.plan.metrics["moved_count"]
    new_ids = {g.id for g in family}
    assert not new_ids & {m["guest"] for m in result.diff["moved"]}
    for m in result.diff["moved"]:
        assert m["from_table"] == plan.assignments[m["guest"]] != m["to_table"] == result.plan.assignments[m["guest"]]


def test_a_wheelchair_user_gets_room_by_moving_guests_who_are_not_protected():
    event, plan = _small_hall(elders_at_accessible=1)
    couple = make_party(event, "Late couple", 2, wheelchair=1)
    result = repair(plan, event, couple, seed=1, iterations=ITERATIONS)
    assert result.repaired
    assert result.stage.startswith("local repair")
    assert result.plan.assignments[couple[0].id] == "A1"
    assert result.diff["moved_count"] == 2  # the wheelchair needs 2 seat-equivalents at the full table
    assert result.plan.metrics["protected_moved"] == 0
    assert result.plan.assignments["A0"] == "A1"  # the elder stays put
    assert verify_plan(result.event, result.plan.assignments) == []


def test_elders_are_moved_only_when_there_is_no_other_way():
    event, plan = _small_hall(elders_at_accessible=4)
    couple = make_party(event, "Late couple", 2, wheelchair=1)
    result = repair(plan, event, couple, seed=1, iterations=ITERATIONS)
    assert result.repaired
    assert "elders and wheelchair users allowed to move" in result.stage
    assert result.diff["moved_count"] == result.plan.metrics["protected_moved"] == 2
    assert verify_plan(result.event, result.plan.assignments) == []  # no elder in the draught


def test_a_repair_that_needs_a_chain_of_moves_is_found_by_the_wider_re_optimisation():
    # n1 must leave N1 for the x guests to make room at A1, so one-step displacement is not enough.
    event, plan = _apart_hall(["n1"])
    result = repair(plan, event, [_guest("w", "PW", wheelchair=True)], seed=1, iterations=ITERATIONS)
    assert result.repaired
    assert "from a fresh plan" in result.stage
    assert result.diff["moved_count"] == 6  # the fewest possible: x1-x4 out of A1, n1 and one more in
    assert verify_plan(result.event, result.plan.assignments) == []


def test_a_family_that_cannot_fit_gets_a_clear_reason_and_the_plan_is_kept(seated):
    event, plan = seated
    result = repair(plan, event, make_party(event, "Huge family", 60), seed=1, iterations=ITERATIONS)
    assert result.status == "infeasible"
    assert any(r.startswith("Not enough seats") and "Add at least 10 seats" in r for r in result.reasons)
    assert result.plan is plan and result.event is event
    assert result.diff == {"added": [], "moved": [], "moved_count": 0}


def test_too_many_wheelchair_users_get_a_clear_reason(seated):
    event, plan = seated
    result = repair(plan, event, make_party(event, "Wheelchair group", 16, wheelchair=16), iterations=ITERATIONS)
    assert result.status == "infeasible"
    assert any(r.startswith("Not enough accessible space") for r in result.reasons)


def test_an_impossible_repair_says_why_and_keeps_the_plan():
    event, plan = _apart_hall(["n1", "n2", "n3"])  # A1 cannot hold all of X or all of N with a wheelchair
    result = repair(plan, event, [_guest("w", "PW", wheelchair=True)], seed=1, iterations=ITERATIONS)
    assert result.status == "no_plan_found"
    assert result.plan is plan
    assert len(result.reasons) == 1
    assert "Could not seat Guest w (w)" in result.reasons[0] and "accessible table" in result.reasons[0]


def test_repair_is_deterministic_for_a_given_seed(seated):
    event, plan = seated
    family = make_party(event, "Nair family", 4, ages=[78, 50, 48, 20], wheelchair=1)
    first = repair(plan, event, family, seed=7, iterations=ITERATIONS)
    second = repair(plan, event, family, seed=7, iterations=ITERATIONS)
    assert first.repaired
    assert first.plan.assignments == second.plan.assignments
    assert first.diff == second.diff
    assert first.plan.score == second.plan.score


def test_invalid_inputs_are_rejected(seated):
    event, plan = seated
    with pytest.raises(ValueError, match="appear more than once"):
        repair(plan, event, [_guest(event.guests[0].id, "P999")])
    with pytest.raises(ValueError, match="not a solved plan"):
        repair(Plan(status="infeasible"), event, make_party(event, "Late", 1))
    broken = dict(plan.assignments)
    del broken[event.guests[0].id]
    with pytest.raises(ValueError, match="has no table"):
        repair(Plan(status="solved", assignments=broken), event, make_party(event, "Late", 1))
    with pytest.raises(ValueError, match="no guests"):
        repair(plan, event, [])


def test_make_party_continues_the_event_ids(seated):
    event, _ = seated
    party = make_party(event, "Sharma family", 3, ages=[72, 45, 12], wheelchair=1)
    assert [g.id for g in party] == ["G401", "G402", "G403"]
    assert {g.party_id for g in party} == {"P111"}
    assert [g.name for g in party] == ["Sharma family #1", "Sharma family #2", "Sharma family #3"]
    assert [g.uses_wheelchair for g in party] == [True, False, False]
    assert party[0].is_elder and not party[1].is_elder
    assert [g.age for g in make_party(event, "Solo", 1)] == [DEFAULT_AGE]
    assert make_party(event, "Solo", 1)[0].name == "Solo"
    with pytest.raises(ValueError, match="one age per guest"):
        make_party(event, "Sharma family", 3, ages=[40])


def test_make_diff_ignores_new_and_unchanged_guests():
    diff = make_diff({"G1": "T1", "G2": "T2"}, ["G3"], {"G1": "T1", "G2": "T5", "G3": "T2"})
    assert diff == {
        "added": [{"guest": "G3", "table": "T2"}],
        "moved": [{"guest": "G2", "from_table": "T2", "to_table": "T5"}],
        "moved_count": 1,
    }


def test_plan_files_round_trip(seated, tmp_path):
    event, plan = seated
    path = tmp_path / "plan.json"
    save_plan(path, event, plan)
    loaded_event, loaded_plan = load_plan(path)
    assert loaded_event == event
    assert loaded_plan.assignments == plan.assignments
    assert loaded_plan.score == plan.score and loaded_plan.solved
    with pytest.raises(ValueError, match="not a plan file"):
        (tmp_path / "event.json").write_text(SAMPLE.read_text())
        load_plan(tmp_path / "event.json")


# ---- keeping a late family together (the 400-guest sample, solved as the API does by default) ----


@pytest.fixture(scope="module")
def sample_plan() -> tuple[Event, Plan]:
    """The sample solved like the API default (seed 1, 5 s = 1,250,000 iterations), with the
    iterations fixed so a slow machine gives the same plan."""
    event = load_event(SAMPLE)
    plan = solve(event, seed=1, time_budget_s=120, iterations=1_250_000)
    assert plan.solved and plan.metrics["hard_violations"] == 0
    return event, plan


def _assert_nobody_worse_off(event: Event, plan: Plan, result) -> None:
    """Hard rules hold, no elder or wheelchair user moved, and no seated party sits at more tables."""
    assert result.repaired
    after = result.plan.assignments
    assert verify_plan(result.event, after) == []
    assert result.plan.metrics["hard_violations"] == 0
    assert result.plan.metrics["protected_moved"] == 0
    tables_before: dict[str, set[str]] = {}
    tables_after: dict[str, set[str]] = {}
    for g in event.guests:
        tables_before.setdefault(g.party_id, set()).add(plan.assignments[g.id])
        tables_after.setdefault(g.party_id, set()).add(after[g.id])
        if g.is_elder or g.uses_wheelchair:
            assert after[g.id] == plan.assignments[g.id], f"{g.id} moved"
    for party, tables in tables_before.items():
        assert len(tables_after[party]) <= len(tables), f"party {party} was split by a move"


def test_the_sharma_family_sits_at_one_table_or_two_close_tables(sample_plan):
    event, plan = sample_plan
    family = make_party(event, "Sharma family", 5, ages=[72, 45, 43, 12, 9], wheelchair=1)
    result = repair(plan, event, family, seed=0, iterations=ITERATIONS)
    _assert_nobody_worse_off(event, plan, result)
    tables = result.plan.metrics["new_party_tables"]
    assert tables == sorted({result.plan.assignments[g.id] for g in family})
    assert len(tables) <= 2 and result.plan.metrics["together_rank"] <= 1
    assert result.stage.startswith("keeping the party together")
    assert result.diff["moved_count"] <= KEEP_TOGETHER_MAX_MOVES
    if len(tables) == 2:
        spot = {t.id: (t.x, t.y) for t in event.tables}
        (ax, ay), (bx, by) = spot[tables[0]], spot[tables[1]]
        assert ((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5 <= close_distance(event)
    # The wheelchair user (the elder) sits at an accessible table, away from the draught.
    table = {t.id: t for t in event.tables}[result.plan.assignments[family[0].id]]
    assert table.accessible and table.zone != "draughty"


def test_random_late_parties_never_split_families_or_move_elders(sample_plan):
    """A seeded stress test: 40 random late parties, each added to the sample plan."""
    event, plan = sample_plan
    rng = random.Random(2026)
    kept_together = 0
    for i in range(40):
        size = rng.randint(1, 8)
        ages = [rng.choice([rng.randint(70, 92), rng.randint(18, 69), rng.randint(1, 17)]) for _ in range(size)]
        wheelchair = min(size, rng.choices([0, 1, 2], weights=[7, 2, 1])[0])
        family = make_party(event, f"Late family {i}", size, ages=ages, wheelchair=wheelchair)
        result = repair(plan, event, family, seed=i, iterations=ITERATIONS)
        _assert_nobody_worse_off(event, plan, result)
        assert result.diff["moved_count"] <= KEEP_TOGETHER_MAX_MOVES
        kept_together += result.plan.metrics["together_rank"] <= 1
    assert kept_together >= 30  # most late families end at one table or two close tables
