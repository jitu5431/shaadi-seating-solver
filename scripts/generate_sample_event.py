#!/usr/bin/env python3
"""Generate the seeded sample wedding: 400 guests in 110 parties, 46 tables of 10.

Run from the repo root with Python 3.12:

    python3.12 scripts/generate_sample_event.py                  # writes data/sample_event.json
    python3.12 scripts/generate_sample_event.py --seed 7 --out /tmp/event.json

All names are made up by combining common Indian first names and surnames.
The same seed always produces the same event.
"""

from __future__ import annotations

import argparse
import math
import random
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
_SRC = str(REPO_ROOT / "backend" / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from shaadi.models import Event, Guest, Rule, Table, save_event  # noqa: E402
from shaadi.validation import check_feasibility  # noqa: E402

DEFAULT_SEED = 2026
DEFAULT_OUT = REPO_ROOT / "data" / "sample_event.json"

N_GUESTS = 400
N_PARTIES = 110
N_ELDERS = 20
N_WHEELCHAIR = 10
N_WHEELCHAIR_ELDERS = 4  # of the 10 wheelchair users, this many are also elders
TABLE_CAPACITY = 10
MAX_PARTY_SIZE = 8
UNCLES = ("Uncle Rakesh", "Uncle Mahesh")

# Party size -> relative frequency. Mean is about 3.7; sizes are then nudged so
# the total is exactly N_GUESTS.
PARTY_SIZE_WEIGHTS = {1: 7, 2: 20, 3: 20, 4: 24, 5: 15, 6: 8, 7: 4, 8: 2}

# Hall plan in metres. The stage is along the top wall with heaters beside it,
# the dance floor is in front of the stage, and the main entrance (level, with a
# ramp) is in the middle of the bottom wall.
MAIN_ENTRANCE = (45.0, 72.0)
COLUMNS = (10, 20, 30, 40, 50, 60, 70, 80)
ROWS = (12, 22, 32, 42, 52, 62)
DANCE_FLOOR = {(40, 12), (50, 12)}
WARM_ROW = 12  # front row, by the stage heaters: 6 tables
DRAUGHTY = {(x, y) for x in (30, 40, 50, 60) for y in (52, 62)}  # 8 tables nearest the entrance

# Accessible tables: T01 (10, 12) and T02 (20, 12) are warm; T07 (10, 22),
# T15 (10, 32) and T23 (10, 42) are normal. None is in the draughty zone.
ACCESSIBLE = {(10, 12), (20, 12), (10, 22), (10, 32), (10, 42)}

# Step-free route for wheelchairs, as a path of (x, y) points: in at the main
# entrance, along the back aisle (y = 68), up the left aisle (x = 4), then along
# the front aisle between the stage and the first row (y = 6) to T02.
# Every accessible table is within STEP_FREE_REACH metres of this route.
STEP_FREE_ROUTE = (MAIN_ENTRANCE, (45.0, 68.0), (4.0, 68.0), (4.0, 6.0), (24.0, 6.0))
STEP_FREE_REACH = 6.5

MALE_NAMES = [
    "Aarav", "Aditya", "Ajay", "Akash", "Amit", "Anand", "Anil", "Arjun", "Ashok", "Deepak",
    "Dev", "Dinesh", "Gaurav", "Harish", "Karan", "Kunal", "Manish", "Mohan", "Naveen", "Nikhil",
    "Pankaj", "Pradeep", "Rahul", "Rajiv", "Ravi", "Rohan", "Sachin", "Sanjay", "Siddharth", "Sunil",
    "Tarun", "Varun", "Vijay", "Vikram", "Vinod", "Yash",
]
FEMALE_NAMES = [
    "Aarti", "Anita", "Anjali", "Asha", "Deepa", "Divya", "Geeta", "Isha", "Jyoti", "Kavita",
    "Kiran", "Lata", "Meena", "Meera", "Neha", "Nisha", "Pooja", "Priya", "Radha", "Rekha",
    "Ritu", "Sakshi", "Sangeeta", "Seema", "Shalini", "Shanti", "Shreya", "Sneha", "Sunita", "Swati",
    "Tanvi", "Uma", "Usha", "Vandana",
]
SURNAMES = [
    "Agarwal", "Arora", "Banerjee", "Bhatia", "Chauhan", "Das", "Desai", "Dubey", "Ghosh", "Gupta",
    "Iyer", "Jain", "Joshi", "Kapadia", "Kulkarni", "Mehta", "Menon", "Mishra", "Nair", "Pandey",
    "Patel", "Pillai", "Rao", "Reddy", "Saxena", "Sethi", "Sharma", "Shukla", "Sinha", "Srivastava",
    "Tiwari", "Trivedi", "Verma",
]


def distance_to_step_free_route(x: float, y: float) -> float:
    """Shortest distance in metres from (x, y) to the step-free route."""
    best = math.inf
    for (x1, y1), (x2, y2) in zip(STEP_FREE_ROUTE, STEP_FREE_ROUTE[1:]):
        dx, dy = x2 - x1, y2 - y1
        length_sq = dx * dx + dy * dy
        t = 0.0 if length_sq == 0 else max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / length_sq))
        best = min(best, math.hypot(x - (x1 + t * dx), y - (y1 + t * dy)))
    return best


def build_tables() -> list[Table]:
    """46 tables of 10: 6 warm, 32 normal, 8 draughty; 5 accessible (2 warm, 3 normal)."""
    tables: list[Table] = []
    for y in ROWS:
        for x in COLUMNS:
            if (x, y) in DANCE_FLOOR:
                continue
            if y == WARM_ROW:
                zone = "warm"
            elif (x, y) in DRAUGHTY:
                zone = "draughty"
            else:
                zone = "normal"
            tables.append(
                Table(
                    id=f"T{len(tables) + 1:02d}",
                    capacity=TABLE_CAPACITY,
                    zone=zone,
                    accessible=(x, y) in ACCESSIBLE,
                    x=float(x),
                    y=float(y),
                )
            )
    return tables


def _party_sizes(rng: random.Random) -> list[int]:
    sizes = rng.choices(list(PARTY_SIZE_WEIGHTS), weights=list(PARTY_SIZE_WEIGHTS.values()), k=N_PARTIES)
    total = sum(sizes)
    while total > N_GUESTS:
        i = rng.randrange(N_PARTIES)
        if sizes[i] > 1:
            sizes[i] -= 1
            total -= 1
    while total < N_GUESTS:
        i = rng.randrange(N_PARTIES)
        if sizes[i] < MAX_PARTY_SIZE:
            sizes[i] += 1
            total += 1
    return sizes


def _family(rng: random.Random, size: int) -> tuple[list[int], list[str]]:
    """Ages and genders ('m'/'f') for a party, all under 70. Elders are added later."""
    if size == 1:
        return [rng.randint(22, 68)], [rng.choice("mf")]
    head_age = rng.randint(28, 62)
    head_gender = rng.choice("mf")
    ages = [head_age, max(21, min(69, head_age + rng.randint(-5, 5)))]
    genders = [head_gender, "f" if head_gender == "m" else "m"]
    for _ in range(size - 2):
        ages.append(rng.randint(1, max(1, min(head_age - 20, 40))))
        genders.append(rng.choice("mf"))
    return ages, genders


def generate_event(seed: int = DEFAULT_SEED) -> Event:
    rng = random.Random(seed)
    sizes = _party_sizes(rng)
    parties = list(range(N_PARTIES))

    # Wheelchair users come from small parties (3 people or fewer), one per party,
    # so their families can sit with them at the accessible tables.
    small = [p for p in parties if sizes[p] <= 3]
    wheelchair_parties = rng.sample(small, N_WHEELCHAIR)
    wheelchair_elder_parties = wheelchair_parties[:N_WHEELCHAIR_ELDERS]

    # The two uncles head separate ordinary parties and share a surname (brothers).
    ordinary = [p for p in parties if p not in wheelchair_parties and sizes[p] >= 3]
    uncle_parties = rng.sample(ordinary, 2)
    uncle_surname = rng.choice(SURNAMES)

    # The other elders are grandparents in parties of 2 or more.
    elder_candidates = [
        p for p in parties if p not in wheelchair_parties and p not in uncle_parties and sizes[p] >= 2
    ]
    rng.shuffle(elder_candidates)
    elders_left = N_ELDERS - N_WHEELCHAIR_ELDERS
    elders_in: dict[int, int] = {}
    for p in elder_candidates:
        if elders_left == 0:
            break
        count = 2 if sizes[p] >= 4 and rng.random() < 0.4 else 1
        count = min(count, elders_left)
        elders_in[p] = count
        elders_left -= count
    if elders_left:
        raise RuntimeError("Not enough parties to place every elder; change the seed or the counts.")

    guests: list[Guest] = []
    for p in parties:
        size = sizes[p]
        surname = uncle_surname if p in uncle_parties else rng.choice(SURNAMES)
        ages, genders = _family(rng, size)
        if p in uncle_parties:
            genders[0], genders[1] = "m", "f"  # the uncle heads the household, with his wife
        wheelchair = [False] * size
        if p in wheelchair_parties:
            wheelchair[0] = True
            if p in wheelchair_elder_parties:
                ages[0] = rng.randint(72, 94)
        for k in range(elders_in.get(p, 0)):
            ages[size - 1 - k] = rng.randint(70, 94)
        names = [f"{rng.choice(MALE_NAMES if g == 'm' else FEMALE_NAMES)} {surname}" for g in genders]
        if p in uncle_parties:
            names[0] = UNCLES[uncle_parties.index(p)]
            ages[0] = rng.randint(55, 66)
        for k in range(size):
            guests.append(
                Guest(
                    id=f"G{len(guests) + 1:03d}",
                    name=names[k],
                    party_id=f"P{p + 1:03d}",
                    age=ages[k],
                    uses_wheelchair=wheelchair[k],
                )
            )

    by_name = {g.name: g for g in guests if g.name in UNCLES}
    rules = [Rule(type="apart", guest_ids=[by_name[UNCLES[0]].id, by_name[UNCLES[1]].id])]
    return Event(guests=guests, tables=build_tables(), rules=rules)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate the seeded sample wedding event as JSON.")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help=f"random seed (default {DEFAULT_SEED})")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output file (default data/sample_event.json)")
    args = parser.parse_args(argv)

    event = generate_event(args.seed)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    save_event(event, args.out)

    zones = {z: sum(t.zone == z for t in event.tables) for z in ("warm", "normal", "draughty")}
    accessible = [t for t in event.tables if t.accessible]
    accessible_zones = ", ".join(
        f"{sum(t.zone == z for t in accessible)} {z}" for z in ("warm", "normal", "draughty") if any(t.zone == z for t in accessible)
    )
    print(f"Wrote {args.out} (seed {args.seed})")
    print(
        f"{len(event.guests)} guests in {len(event.parties())} parties; "
        f"{sum(g.is_elder for g in event.guests)} elders; "
        f"{sum(g.uses_wheelchair for g in event.guests)} wheelchair users"
    )
    print(
        f"{len(event.tables)} tables: {zones['warm']} warm, {zones['normal']} normal, {zones['draughty']} draughty; "
        f"{len(accessible)} accessible ({accessible_zones})"
    )
    print(check_feasibility(event))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
