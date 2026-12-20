import pytest

from shaadi.evaluate import minimum_squared_load, plan_metrics, score_plan, split_distance, verify_plan
from shaadi.models import Event, Guest, Rule, Table


def _event() -> Event:
    return Event(
        guests=[
            Guest("G1", "Nani", "P1", 82),  # priority 3
            Guest("G2", "Ravi", "P1", 50),
            Guest("G3", "Dadi", "P2", 71, uses_wheelchair=True),  # priority 1, 2 seats
            Guest("G4", "Uncle Rakesh", "P3", 60),
            Guest("G5", "Uncle Mahesh", "P4", 62),
        ],
        tables=[
            Table("T1", 4, "warm", True, 0.0, 0.0),
            Table("T2", 4, "normal", False, 3.0, 4.0),
            Table("T3", 4, "draughty", False, 6.0, 8.0),
        ],
        rules=[Rule(guest_ids=["G4", "G5"])],
    )


VALID = {"G1": "T1", "G2": "T1", "G3": "T1", "G4": "T2", "G5": "T3"}


def test_valid_plan_has_no_problems():
    assert verify_plan(_event(), VALID) == []


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"G1": None}, "Nani (G1) has no table."),
        ({"G2": "T9"}, "Ravi (G2) is assigned to unknown table T9."),
        ({"G3": "T2"}, "Dadi (G3) uses a wheelchair but table T2 is not accessible."),
        ({"G1": "T3"}, "Nani (G1) is an elder at draughty table T3."),
        ({"G5": "T2"}, "Uncle Rakesh (G4) and Uncle Mahesh (G5) must sit apart but share table T2."),
    ],
)
def test_each_hard_rule_is_checked(change, expected):
    plan = dict(VALID)
    for gid, tid in change.items():
        if tid is None:
            del plan[gid]
        else:
            plan[gid] = tid
    assert expected in verify_plan(_event(), plan)


def test_capacity_counts_wheelchairs_as_two_seats():
    plan = {"G1": "T1", "G2": "T1", "G3": "T1", "G4": "T1", "G5": "T3"}
    assert "Table T1 holds 5 seat-equivalents but seats only 4." in verify_plan(_event(), plan)


def test_minimum_squared_load_matches_the_documented_sample_figure():
    assert minimum_squared_load(410, 46) == 3658
    assert minimum_squared_load(12, 4) == 36
    # The benchmark occupancy (6 tables at 10, 30 at 9, 10 at 8) costs 2 x 12 = 24.
    assert 2 * (6 * 100 + 30 * 81 + 10 * 64 - 3658) == 24


def test_score_plan_applies_each_agreed_formula():
    # Elders: Nani warm (0), Dadi warm (0). Loads T1 4, T2 1, T3 1: sum of squares 18, minimum for 6 over 3 is 12.
    assert score_plan(_event(), VALID) == {"elder_warmth": 0, "party_split": 0, "seat_imbalance": 12, "total": 12}

    plan = dict(VALID, G1="T2")  # Nani to a normal table: 40 x 3; party P1 now split over 2 tables: 60
    score = score_plan(_event(), plan)
    assert score["elder_warmth"] == 120
    assert score["party_split"] == 60

    draughty = dict(VALID, G1="T3")  # invalid plan, scored as relaxed mode would: 500 + 40 x 3
    assert score_plan(_event(), draughty)["elder_warmth"] == 620


def test_split_distance_sums_distances_between_a_partys_tables():
    assert split_distance(_event(), VALID) == 0
    assert split_distance(_event(), dict(VALID, G2="T2")) == pytest.approx(5.0)


def test_plan_metrics_summarise_the_plan():
    m = plan_metrics(_event(), VALID)
    assert m["hard_violations"] == 0
    assert (m["elders_at_warm"], m["elders_total"], m["elders_at_draughty"]) == (2, 2, 0)
    assert (m["wheelchair_ok"], m["uncles_apart"]) == (True, True)
    assert m["parties_kept_together_pct"] == 100.0
    assert m["tables_used"] == 3
    assert m["occupancy"] == {"4": 1, "1": 2}
    assert m["score"] == 12
