"""Independent checks and scoring of a finished seating plan.

Nothing here shares code or state with the solver's search. The solver uses
these functions to validate and report its final plan, and the tests use them
to check the solver's own incremental bookkeeping.

A plan is a mapping of guest id -> table id.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping
from typing import Any

from .config import DEFAULT_WEIGHTS, Weights
from .models import Event


def verify_plan(event: Event, assignments: Mapping[str, str]) -> list[str]:
    """Every broken hard rule (standard mode), as a sentence. An empty list means the plan is valid."""
    problems: list[str] = []
    guests = event.guest_by_id()
    tables = event.table_by_id()

    for gid, g in guests.items():
        if gid not in assignments:
            problems.append(f"{g.name} ({gid}) has no table.")
    for gid, tid in assignments.items():
        if gid not in guests:
            problems.append(f"Unknown guest {gid} is assigned to table {tid}.")
        elif tid not in tables:
            problems.append(f"{guests[gid].name} ({gid}) is assigned to unknown table {tid}.")

    seated = {gid: tid for gid, tid in assignments.items() if gid in guests and tid in tables}
    load: Counter[str] = Counter()
    for gid, tid in seated.items():
        load[tid] += guests[gid].seats
    for tid, used in sorted(load.items()):
        if used > tables[tid].capacity:
            problems.append(f"Table {tid} holds {used} seat-equivalents but seats only {tables[tid].capacity}.")

    for gid, tid in seated.items():
        g, t = guests[gid], tables[tid]
        if g.uses_wheelchair and not t.accessible:
            problems.append(f"{g.name} ({gid}) uses a wheelchair but table {tid} is not accessible.")
        if g.is_elder and t.zone == "draughty":
            problems.append(f"{g.name} ({gid}) is an elder at draughty table {tid}.")

    for rule in event.rules:
        a, b = rule.guest_ids
        if rule.type == "apart" and a in seated and seated.get(a) == seated.get(b):
            problems.append(f"{guests[a].name} ({a}) and {guests[b].name} ({b}) must sit apart but share table {seated[a]}.")
    return problems


def table_loads(event: Event, assignments: Mapping[str, str]) -> dict[str, int]:
    """Seat-equivalents at every table, empty tables included."""
    guests = event.guest_by_id()
    loads = {t.id: 0 for t in event.tables}
    for gid, tid in assignments.items():
        if gid in guests and tid in loads:
            loads[tid] += guests[gid].seats
    return loads


def minimum_squared_load(seat_equivalents: int, table_count: int) -> int:
    """Smallest possible sum of squared table loads: the most even integer split."""
    if table_count <= 0:
        return 0
    q, r = divmod(seat_equivalents, table_count)
    return (table_count - r) * q * q + r * (q + 1) * (q + 1)


def score_plan(event: Event, assignments: Mapping[str, str], weights: Weights = DEFAULT_WEIGHTS) -> dict[str, int]:
    """The soft objective, computed from scratch: lower is better."""
    tables = event.table_by_id()
    guests = event.guest_by_id()

    elder = 0
    for gid, tid in assignments.items():
        g, t = guests.get(gid), tables.get(tid)
        if g is None or t is None or not g.is_elder:
            continue
        priority = weights.elder_priority(g.age)
        if t.zone == "normal":
            elder += weights.elder_not_warm * priority
        elif t.zone == "draughty":  # only in an invalid plan (or a future, explicit relaxed mode)
            elder += weights.elder_draughty + weights.elder_not_warm * priority

    party_tables: dict[str, set[str]] = {}
    for gid, tid in assignments.items():
        if gid in guests:
            party_tables.setdefault(guests[gid].party_id, set()).add(tid)
    split = sum(weights.party_split * (len(ts) - 1) for ts in party_tables.values())

    loads = table_loads(event, assignments)
    imbalance = weights.seat_imbalance * (
        sum(v * v for v in loads.values()) - minimum_squared_load(sum(loads.values()), len(loads))
    )
    return {"elder_warmth": elder, "party_split": split, "seat_imbalance": imbalance, "total": elder + split + imbalance}


def split_distance(event: Event, assignments: Mapping[str, str]) -> float:
    """Tie-breaker: for each split party, the summed distance between every pair of its tables."""
    tables = event.table_by_id()
    guests = event.guest_by_id()
    party_tables: dict[str, set[str]] = {}
    for gid, tid in assignments.items():
        if gid in guests and tid in tables:
            party_tables.setdefault(guests[gid].party_id, set()).add(tid)
    total = 0.0
    for ts in party_tables.values():
        ordered = sorted(ts)
        for i, a in enumerate(ordered):
            for b in ordered[i + 1 :]:
                total += math.hypot(tables[a].x - tables[b].x, tables[a].y - tables[b].y)
    return total


def plan_metrics(event: Event, assignments: Mapping[str, str], weights: Weights = DEFAULT_WEIGHTS) -> dict[str, Any]:
    """Quality numbers for a plan, all computed from scratch."""
    tables = event.table_by_id()
    guests = event.guest_by_id()
    seated = {gid: tid for gid, tid in assignments.items() if gid in guests and tid in tables}

    def zone(gid: str) -> str:
        return tables[seated[gid]].zone

    elders = [g for g in event.guests if g.is_elder and g.id in seated]
    wheelchair = [g for g in event.guests if g.uses_wheelchair and g.id in seated]
    wheelchair_elders = [g for g in elders if g.uses_wheelchair]
    apart_pairs = [r.guest_ids for r in event.rules if r.type == "apart"]
    apart_ok = sum(1 for a, b in apart_pairs if a in seated and b in seated and seated[a] != seated[b])

    party_tables: dict[str, set[str]] = {}
    for gid, tid in seated.items():
        party_tables.setdefault(guests[gid].party_id, set()).add(tid)
    parties_total = len(event.parties())
    together = sum(1 for ts in party_tables.values() if len(ts) == 1)

    loads = table_loads(event, seated)
    occupancy = Counter(v for v in loads.values() if v > 0)
    score = score_plan(event, seated, weights)
    accessible_ok = sum(1 for g in wheelchair if tables[seated[g.id]].accessible)

    return {
        "hard_violations": len(verify_plan(event, assignments)),
        "guests_seated": len(seated),
        "guests_total": len(event.guests),
        "seat_equivalents_used": sum(loads.values()),
        "seats_total": event.total_seats,
        "elders_total": sum(1 for g in event.guests if g.is_elder),
        "elders_at_warm": sum(1 for g in elders if zone(g.id) == "warm"),
        "elders_at_normal": sum(1 for g in elders if zone(g.id) == "normal"),
        "elders_at_draughty": sum(1 for g in elders if zone(g.id) == "draughty"),
        "wheelchair_elders_total": sum(1 for g in event.guests if g.is_elder and g.uses_wheelchair),
        "wheelchair_elders_at_warm": sum(1 for g in wheelchair_elders if zone(g.id) == "warm"),
        "wheelchair_total": sum(1 for g in event.guests if g.uses_wheelchair),
        "wheelchair_at_accessible": accessible_ok,
        "wheelchair_ok": accessible_ok == sum(1 for g in event.guests if g.uses_wheelchair),
        "apart_rules_total": len(apart_pairs),
        "apart_rules_satisfied": apart_ok,
        # Named for the sample's feuding uncles; true when every apart rule holds.
        "uncles_apart": apart_ok == len(apart_pairs),
        "parties_total": parties_total,
        "parties_kept_together": together,
        "parties_kept_together_pct": round(100 * together / parties_total, 1) if parties_total else 100.0,
        "families_split": sum(1 for ts in party_tables.values() if len(ts) > 1),
        "split_distance_m": round(split_distance(event, seated), 1),
        "tables_used": sum(1 for v in loads.values() if v > 0),
        "occupancy": {str(k): occupancy[k] for k in sorted(occupancy, reverse=True)},
        "elder_warmth_penalty": score["elder_warmth"],
        "party_split_penalty": score["party_split"],
        "seat_imbalance_penalty": score["seat_imbalance"],
        "score": score["total"],
    }
