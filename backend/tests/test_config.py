import dataclasses

import pytest

from shaadi.config import CLOSE_TABLES_FACTOR, DEFAULT_WEIGHTS, KEEP_TOGETHER_MAX_MOVES, Weights


def test_default_weights_match_the_agreed_values():
    w = DEFAULT_WEIGHTS
    assert w.hard_violation == 10_000
    assert w.elder_draughty == 500
    assert w.elder_not_warm == 40
    assert w.party_split == 60
    assert w.seat_imbalance == 2
    assert w.moved_guest == 8


def test_late_rsvp_limits_are_in_config():
    assert KEEP_TOGETHER_MAX_MOVES == 6
    assert CLOSE_TABLES_FACTOR == 1.5


@pytest.mark.parametrize(("age", "priority"), [(45, 0), (69, 0), (70, 1), (74, 1), (75, 2), (84, 3), (95, 6)])
def test_older_elders_get_higher_priority(age, priority):
    assert DEFAULT_WEIGHTS.elder_priority(age) == priority


def test_weights_are_tuned_by_making_a_new_copy():
    tuned = Weights(party_split=80)
    assert tuned.party_split == 80
    assert DEFAULT_WEIGHTS.party_split == 60
    with pytest.raises(dataclasses.FrozenInstanceError):
        DEFAULT_WEIGHTS.party_split = 1  # type: ignore[misc]
