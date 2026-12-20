"""Scoring weights for the seating solver, kept in one place so they are easy to tune.

A plan's score is a penalty: lower is better. Each broken hard rule costs
``hard_violation``, which outweighs any realistic total of soft penalties, so
the solver always fixes hard rules first. The soft weights only matter relative
to each other: doubling one makes the solver care twice as much about it.

Tune by making a new ``Weights``, for example ``Weights(party_split=80)``;
``DEFAULT_WEIGHTS`` is used when none is given.
"""

from __future__ import annotations

from dataclasses import dataclass

from .models import ELDER_AGE


@dataclass(frozen=True)
class Weights:
    # Per broken hard rule: an over-full table, a wheelchair user at a table that
    # is not accessible, or two guests with an apart rule at the same table.
    hard_violation: int = 10_000

    # Per elder seated at a draughty table.
    elder_draughty: int = 500

    # Per elder not at a warm table, multiplied by that elder's priority (see
    # elder_priority), so the oldest guests get the scarce warm tables first.
    # A draughty table is also "not warm", so an elder there pays both penalties.
    elder_not_warm: int = 40

    # Per extra table a party is spread across: one table costs 0, two cost 1x,
    # three cost 2x.
    party_split: int = 60

    # Per seat of uneven filling between tables, so tables fill evenly rather
    # than some packed and some half empty. The exact measure is set by the
    # scoring code.
    seat_imbalance: int = 2

    # Elder priority rises by 1 for every this many years past ELDER_AGE.
    elder_priority_step_years: int = 5

    def elder_priority(self, age: int) -> int:
        """0 below ELDER_AGE; 1 at 70-74, 2 at 75-79, 3 at 80-84, and so on."""
        if age < ELDER_AGE:
            return 0
        return 1 + (age - ELDER_AGE) // self.elder_priority_step_years


DEFAULT_WEIGHTS = Weights()
