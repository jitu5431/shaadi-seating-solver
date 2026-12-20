"""Scoring weights for the seating solver, kept in one place so they are easy to tune.

Hard rules are never traded against soft goals. In standard mode a plan is valid
only if every guest has exactly one table, no table is over its seat-equivalent
capacity, every wheelchair user is at an accessible table, every apart pair is at
different tables, and no elder is at a draughty table. The solver enforces these
as constraints, and an independent validator checks every final plan.

For a valid plan the solver minimises (lower is better):

    total = elder_not_warm_penalty + party_split_penalty + seat_imbalance_penalty

Tune by making a new ``Weights``, for example ``Weights(party_split=80)``;
``DEFAULT_WEIGHTS`` is used when none is given.
"""

from __future__ import annotations

from dataclasses import dataclass

from .models import ELDER_AGE


@dataclass(frozen=True)
class Weights:
    # Per hard-rule violation. A final plan never has one; this weight is kept for
    # diagnostics and for scoring invalid intermediate states during the search.
    hard_violation: int = 10_000

    # Elder at a draughty table. Not used in standard mode, where that is forbidden.
    # Kept for a relaxed mode that must be switched on explicitly (it does not exist
    # yet); there an elder at a draughty table would pay
    # elder_draughty + elder_not_warm * priority.
    elder_draughty: int = 500

    # Elder at a normal table: this times the elder's priority (see elder_priority).
    # An elder at a warm table costs 0.
    elder_not_warm: int = 40

    # Party split: this times (distinct tables the party sits at - 1).
    # One table 0, two tables 60, three 120, four 180.
    party_split: int = 60

    # Seat imbalance, as squared loads normalised so the most even split costs 0:
    #   S = seat-equivalents seated (wheelchair users count WHEELCHAIR_SEATS)
    #   N = tables available for seating, empty ones included
    #   q, r = divmod(S, N)
    #   minimum_squared_load = (N - r) * q**2 + r * (q + 1)**2
    #   penalty = seat_imbalance * (sum of load**2 over all tables - minimum_squared_load)
    # Moving k seat-equivalents from table A to table B changes the penalty by
    #   seat_imbalance * ((load_A - k)**2 + (load_B + k)**2 - load_A**2 - load_B**2)
    # This assumes equal table capacities; capacity-aware balancing replaces it if
    # tables of different sizes are introduced.
    seat_imbalance: int = 2

    # Elder priority rises by 1 for every this many years past ELDER_AGE.
    elder_priority_step_years: int = 5

    # Late RSVP repair only: per already-seated guest the annealing moves to another
    # table. It steers the search towards few moves; the final choice still follows
    # the lexicographic order in repair.py (fewer moved guests outright, then the
    # lower total penalty, once the late party's tables are settled).
    moved_guest: int = 8

    def elder_priority(self, age: int) -> int:
        """0 below ELDER_AGE, otherwise 1 + (age - 70) // 5: 1 at 70-74, 2 at 75-79, 3 at 80-84."""
        if age < ELDER_AGE:
            return 0
        return 1 + (age - ELDER_AGE) // self.elder_priority_step_years


DEFAULT_WEIGHTS = Weights()

# Solves with keepGroups: a group is split only when no table can hold it. With the default
# weights an elder of 75 leaves their family for a warm table (2 x 40 against a split's 60).
KEEP_GROUPS_WEIGHTS = Weights(party_split=1_000)


# Late RSVP repair (see repair.py). The late party is kept at one table, or else at
# two close tables, when that moves at most this many already-seated guests.
KEEP_TOGETHER_MAX_MOVES = 6

# Two tables are close when they are no farther apart than this many times the
# smallest distance between two tables in the hall: side by side or diagonal
# neighbours on a grid.
CLOSE_TABLES_FACTOR = 1.5
