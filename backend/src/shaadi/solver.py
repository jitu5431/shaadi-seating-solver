"""Seating solver: greedy construction, then simulated annealing with delta scoring.

Hard rules hold in every state, from the first greedy placement to the final
plan: no table over capacity (a wheelchair user counts WHEELCHAIR_SEATS), wheelchair
users only at accessible tables, apart pairs at different tables, and no elder at
a draughty table (standard mode). A move that would break one is rejected before
it is scored; nothing is merely penalised.

Soft objective, lower is better (formulas in config.Weights and docs/DESIGN.md):

    elder warmth + party split + seat imbalance

1. Greedy start. Parties go in order of difficulty: fewest legal tables first (so
   parties with a wheelchair user, then parties with an elder, then the rest),
   larger parties first within each group. Each whole party goes to the table
   where it adds the least cost. A party is split only when no single table can
   hold it.
2. Simulated annealing. Guest moves, guest swaps, whole-party moves and
   whole-party exchanges (one party trades places with one or more whole parties
   at another table, which includes the plain 1-for-1 party swap); Metropolis
   acceptance; geometric cooling. Each move is scored by its delta alone, which
   touches at most a few tables.
3. The best plan seen (ties broken in the order docs/DESIGN.md gives) is checked by
   the independent validator in evaluate.py and returned.

Determinism: annealing runs a planned number of iterations derived from the time
budget, so the same event, seed and budget give the same plan. The budget is
also a hard cap: on a slower machine the search stops early and the metrics say
stopped_by="time".

Late RSVP repair (repair.py) reuses this search: each guest's cost per table can
include a penalty for leaving the table they had, and the annealing can be
limited to a set of movable guests.
"""

from __future__ import annotations

import itertools
import json
import math
import random
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import DEFAULT_WEIGHTS, Weights
from .evaluate import plan_metrics, verify_plan
from .models import Event
from .validation import check_feasibility

_ZONES = ("warm", "normal", "draughty")
_WARM, _NORMAL, _DRAUGHTY = 0, 1, 2

# Planned annealing iterations per second of budget. A fixed constant, not a
# measurement, so plans do not depend on machine speed.
ITERATIONS_PER_SECOND = 250_000
START_TEMPERATURE = 6.0
END_TEMPERATURE = 0.3
# Stop annealing at this fraction of the budget, and at least TIME_RESERVE_S
# before it ends, leaving time for the final checks.
TIME_SAFETY = 0.95
TIME_RESERVE_S = 0.1

# Move mix, as cumulative probabilities. The rest are whole-party exchanges.
_P_GUEST_MOVE = 0.30
_P_GUEST_SWAP = 0.60
_P_PARTY_MOVE = 0.75
# Share of party moves and exchanges that start from a party with an elder,
# where most of the cost lives.
_P_ELDER_PARTY = 0.5

# Greedy start only: cost per seat-equivalent when a party takes a scarce seat
# that a party still waiting needs more (warm seats for elders, accessible seats
# for wheelchair users). Not part of the objective.
GREEDY_RESERVE_COST = 40

# Repair ranks plans by (protected guests moved, guests moved, soft cost), in that
# order. The annealing tracks the best plan with one number that orders them the
# same way: soft + _MOVED_RANK * moved + _PROTECTED_RANK * protected moved. Each
# rank is far larger than any soft cost.
_MOVED_RANK = 10**9
_PROTECTED_RANK = 10**15


@dataclass
class Plan:
    """A solver result. ``status`` is "solved", "infeasible" or "no_plan_found"."""

    status: str
    assignments: dict[str, str] = field(default_factory=dict)
    score: int | None = None
    metrics: dict[str, Any] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)

    @property
    def solved(self) -> bool:
        return self.status == "solved"

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "score": self.score,
            "metrics": dict(self.metrics),
            "reasons": list(self.reasons),
            "assignments": dict(self.assignments),
        }

    @classmethod
    def from_dict(cls, data: object) -> Plan:
        if not isinstance(data, Mapping):
            raise ValueError("Plan data must be a JSON object.")
        status = data.get("status")
        assignments = data.get("assignments", {})
        score = data.get("score")
        if not isinstance(status, str):
            raise ValueError("Plan data is missing 'status'.")
        if not isinstance(assignments, Mapping) or not all(
            isinstance(g, str) and isinstance(t, str) for g, t in assignments.items()
        ):
            raise ValueError("Plan 'assignments' must map guest ids to table ids.")
        if score is not None and (isinstance(score, bool) or not isinstance(score, int)):
            raise ValueError("Plan 'score' must be a whole number or null.")
        return cls(
            status=status,
            assignments=dict(assignments),
            score=score,
            metrics=dict(data.get("metrics", {})),
            reasons=[str(r) for r in data.get("reasons", [])],
        )


def save_plan(path: str | Path, event: Event, plan: Plan) -> None:
    """Write a plan file: the event and its plan together, so a late RSVP can be repaired from it."""
    data = {"event": event.to_dict(), "plan": plan.to_dict()}
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def load_plan(path: str | Path) -> tuple[Event, Plan]:
    """Read a plan file written by save_plan."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "event" not in data or "plan" not in data:
        raise ValueError(f"{path} is not a plan file: expected a JSON object with 'event' and 'plan'.")
    return Event.from_dict(data["event"]), Plan.from_dict(data["plan"])


def solve(
    event: Event,
    seed: int = 0,
    time_budget_s: float = 10.0,
    *,
    iterations: int | None = None,
    weights: Weights = DEFAULT_WEIGHTS,
) -> Plan:
    """Seat every guest. ``iterations=0`` gives the greedy start alone.

    ``iterations`` defaults to ``time_budget_s * ITERATIONS_PER_SECOND``; the time
    budget always caps the run.
    """
    started = time.perf_counter()
    budget = max(0.0, time_budget_s)
    deadline = started + max(0.0, min(budget * TIME_SAFETY, budget - TIME_RESERVE_S))

    report = check_feasibility(event)
    if not report.ok:
        return Plan(
            status="infeasible",
            reasons=list(report.errors),
            metrics={"solve_seconds": round(time.perf_counter() - started, 3), "iterations": 0},
        )

    search = _Search(event, weights)
    if not search.greedy():
        return Plan(
            status="no_plan_found",
            reasons=[search.failure],
            metrics={"solve_seconds": round(time.perf_counter() - started, 3), "iterations": 0},
        )
    greedy_score = search.cost

    planned = iterations if iterations is not None else int(max(0.0, time_budget_s) * ITERATIONS_PER_SECOND)
    stats = search.anneal(max(0, planned), deadline, random.Random(seed))

    assignments = search.assignments()
    problems = verify_plan(event, assignments)
    if problems:  # never expected: every move keeps the hard rules
        return Plan(
            status="no_plan_found",
            reasons=["Internal error: the solver produced a plan that breaks hard rules."] + problems,
            metrics={"solve_seconds": round(time.perf_counter() - started, 3), "iterations": stats["iterations"]},
        )

    metrics = plan_metrics(event, assignments, weights)
    if metrics["score"] != search.cost:
        raise RuntimeError(
            f"Solver bookkeeping ({search.cost}) disagrees with the independent scorer ({metrics['score']})."
        )
    metrics.update(
        greedy_score=greedy_score,
        seed=seed,
        time_budget_s=time_budget_s,
        planned_iterations=max(0, planned),
        iterations=stats["iterations"],
        accepted_moves=stats["accepted"],
        stopped_by=stats["stopped_by"],
        solve_seconds=round(time.perf_counter() - started, 3),
    )
    return Plan(status="solved", assignments=assignments, score=metrics["score"], metrics=metrics)


class _Search:
    """Index-based state for one solve. Guests, tables and parties are list positions."""

    def __init__(self, event: Event, weights: Weights) -> None:
        guests, tables = event.guests, event.tables
        self.weights = weights
        self.G = G = len(guests)
        self.T = T = len(tables)
        self.guest_ids = [g.id for g in guests]
        self.guest_labels = [f"{g.name} ({g.id})" for g in guests]
        self.table_ids = [t.id for t in tables]
        self.cap = [t.capacity for t in tables]
        self.tz = [_ZONES.index(t.zone) for t in tables]
        self.accessible = [t.accessible for t in tables]
        self.dist = [[math.hypot(a.x - b.x, a.y - b.y) for b in tables] for a in tables]

        self.seats = [g.seats for g in guests]
        self.is_wc = [g.uses_wheelchair for g in guests]
        self.elder = [1 if g.is_elder else 0 for g in guests]
        self.wc_elder = [1 if g.is_elder and g.uses_wheelchair else 0 for g in guests]

        # Elder warmth cost per guest and zone, flattened as guest * 3 + zone.
        # The draughty entry is unreachable in standard mode (the table is illegal).
        self.ecost = [0] * (3 * G)
        for i, g in enumerate(guests):
            if g.is_elder:
                priority = weights.elder_priority(g.age)
                self.ecost[3 * i + _NORMAL] = weights.elder_not_warm * priority
                self.ecost[3 * i + _DRAUGHTY] = weights.elder_draughty + weights.elder_not_warm * priority
        # The cost the search uses, per guest and table (flattened as guest * T + table): the
        # elder warmth cost, plus, in a repair, the move cost for leaving the previous table.
        self.gcost = [self.ecost[3 * i + self.tz[t]] for i in range(G) for t in range(T)]

        # Tables each guest may use, from the rules that depend only on guest and table.
        self.legal: list[list[int]] = []
        self.legal_mask = [False] * (G * T)
        for i, g in enumerate(guests):
            ok = [
                t
                for t in range(T)
                if (self.accessible[t] or not g.uses_wheelchair) and not (g.is_elder and self.tz[t] == _DRAUGHTY)
            ]
            self.legal.append(ok)
            for t in ok:
                self.legal_mask[i * T + t] = True

        index = {gid: i for i, gid in enumerate(self.guest_ids)}
        partners: list[list[int]] = [[] for _ in range(G)]
        for rule in event.rules:
            if rule.type != "apart":
                continue
            a, b = index[rule.guest_ids[0]], index[rule.guest_ids[1]]
            if a != b and b not in partners[a]:
                partners[a].append(b)
                partners[b].append(a)
        self.apart = [tuple(p) for p in partners]

        party_index: dict[str, int] = {}
        self.party = [party_index.setdefault(g.party_id, len(party_index)) for g in guests]
        self.P = P = len(party_index)
        self.members: list[list[int]] = [[] for _ in range(P)]
        for i, p in enumerate(self.party):
            self.members[p].append(i)
        self.party_seats = [sum(self.seats[m] for m in mem) for mem in self.members]
        self.party_elders = [sum(self.elder[m] for m in mem) for mem in self.members]
        self.party_wc_elders = [sum(self.wc_elder[m] for m in mem) for mem in self.members]
        self.party_has_wc = [any(self.is_wc[m] for m in mem) for mem in self.members]
        self.party_ecost = [sum(self.ecost[3 * m + z] for m in mem) for mem in self.members for z in range(3)]
        self.party_legal = [[t for t in range(T) if all(self.legal_mask[m * T + t] for m in mem)] for mem in self.members]
        self.party_legal_mask = [False] * (P * T)
        for p, ok in enumerate(self.party_legal):
            for t in ok:
                self.party_legal_mask[p * T + t] = True
        # Apart partners outside the party, and whether a party holds an apart pair itself.
        self.party_outside = [
            tuple(x for m in mem for x in self.apart[m] if self.party[x] != p) for p, mem in enumerate(self.members)
        ]
        self.party_inside_apart = [
            any(self.party[x] == p for m in mem for x in self.apart[m]) for p, mem in enumerate(self.members)
        ]
        self.party_cost: list[int] = []  # party * T + table -> sum of the members' gcost there
        self._party_costs()

        total = sum(self.seats)
        q, r = divmod(total, T)
        self.min_sq = (T - r) * q * q + r * (q + 1) * (q + 1)

        # Late RSVP repair (see load_previous). In a normal solve nobody has a previous table.
        self.prev = [-1] * G  # table each guest sat at in the previous plan, -1 for new guests
        self.protected = [1 if g.is_elder or g.uses_wheelchair else 0 for g in guests]
        self.move_cost = 0
        self.track_moves = False
        # Guests, and whole parties, the annealing may move: everyone unless set_movable limits it.
        self.mov_guests = list(range(G))
        self.party_movable = [True] * P
        self.mov_parties = list(range(P))
        self.mov_elder_parties = [p for p in range(P) if self.party_elders[p]]

        # Mutable state.
        self.tab = [-1] * G
        self.load = [0] * T
        self.pseats: list[dict[int, int]] = [{} for _ in range(P)]  # party -> {table: seat-equivalents}
        self.table_parties: list[set[int]] = [set() for _ in range(T)]  # table -> parties with someone there
        self.cost = 0
        self.moved = 0  # previously seated guests away from their previous table
        self.pmoved = 0  # of those, elders and wheelchair users
        self.split_count = 0
        self.elders_warm = 0
        self.wc_elders_warm = 0
        self.failure = ""

    # ---- small state helpers (greedy and repair only; annealing inlines them) ----

    def _place(self, g: int, t: int) -> None:
        self.tab[g] = t
        s = self.seats[g]
        self.load[t] += s
        p = self.party[g]
        pc = self.pseats[p]
        pc[t] = pc.get(t, 0) + s
        self.table_parties[t].add(p)

    def _unplace(self, g: int) -> None:
        t = self.tab[g]
        s = self.seats[g]
        self.load[t] -= s
        p = self.party[g]
        pc = self.pseats[p]
        pc[t] -= s
        if pc[t] == 0:
            del pc[t]
            self.table_parties[t].discard(p)
        self.tab[g] = -1

    def _apart_clash(self, g: int, t: int) -> bool:
        return any(self.tab[x] == t for x in self.apart[g])

    def _party_costs(self) -> None:
        T, gcost = self.T, self.gcost
        self.party_cost = [sum(gcost[m * T + t] for m in mem) for mem in self.members for t in range(T)]

    def _recount(self) -> None:
        """Recompute cost and counters from scratch (after greedy, after a repair insertion,
        and after restoring the best plan). The cost includes any move costs."""
        w = self.weights
        G, T = self.G, self.T
        tab, tz, prev = self.tab, self.tz, self.prev
        guest_cost = sum(self.gcost[g * T + tab[g]] for g in range(G))
        split = w.party_split * sum(len(pc) - 1 for pc in self.pseats)
        imbalance = w.seat_imbalance * (sum(v * v for v in self.load) - self.min_sq)
        self.cost = guest_cost + split + imbalance
        self.split_count = sum(1 for pc in self.pseats if len(pc) > 1)
        self.elders_warm = sum(self.elder[g] for g in range(G) if tz[tab[g]] == _WARM)
        self.wc_elders_warm = sum(self.wc_elder[g] for g in range(G) if tz[tab[g]] == _WARM)
        moved = [g for g in range(G) if prev[g] >= 0 and tab[g] != prev[g]]
        self.moved = len(moved)
        self.pmoved = sum(self.protected[g] for g in moved)

    def _split_distance(self) -> float:
        total = 0.0
        for pc in self.pseats:
            if len(pc) > 1:
                ts = sorted(pc)
                for i, a in enumerate(ts):
                    for b in ts[i + 1 :]:
                        total += self.dist[a][b]
        return total

    def assignments(self) -> dict[str, str]:
        return {self.guest_ids[g]: self.table_ids[t] for g, t in enumerate(self.tab)}

    # ---- greedy construction ----

    def greedy(self) -> bool:
        order = sorted(
            range(self.P),
            key=lambda p: (len(self.party_legal[p]), -self.party_seats[p], -self.party_ecost[3 * p + _NORMAL], p),
        )
        warm_demand = sum(self.party_seats[p] for p in range(self.P) if self.party_elders[p])
        access_demand = sum(self.party_seats[p] for p in range(self.P) if self.party_has_wc[p])
        for p in order:
            if not (self._greedy_whole(p, warm_demand, access_demand) or self._greedy_split(p)):
                return False
            if self.party_elders[p]:
                warm_demand -= self.party_seats[p]
            if self.party_has_wc[p]:
                access_demand -= self.party_seats[p]
        self._recount()
        return True

    def _greedy_whole(self, p: int, warm_demand: int, access_demand: int) -> bool:
        """Seat the whole party at the table where it adds least cost. False if none can hold it."""
        if self.party_inside_apart[p]:
            return False
        w = self.weights
        size = self.party_seats[p]
        best_t, best_cost = -1, math.inf
        for t in self.party_legal[p]:
            load = self.load[t]
            if load + size > self.cap[t]:
                continue
            if any(self.tab[x] == t for x in self.party_outside[p]):
                continue
            cost = self.party_ecost[3 * p + self.tz[t]] + w.seat_imbalance * ((load + size) ** 2 - load * load)
            if self.tz[t] == _WARM and not self.party_elders[p] and warm_demand > 0:
                cost += GREEDY_RESERVE_COST * size
            if self.accessible[t] and not self.party_has_wc[p] and access_demand > 0:
                cost += GREEDY_RESERVE_COST * size
            if cost < best_cost:
                best_t, best_cost = t, cost
        if best_t < 0:
            return False
        for m in self.members[p]:
            self._place(m, best_t)
        return True

    def _greedy_split(self, p: int) -> bool:
        """No single table can hold the party: seat members one by one, keeping them close."""
        w = self.weights
        order = sorted(self.members[p], key=lambda m: (-self.is_wc[m], -self.ecost[3 * m + _NORMAL], m))
        for m in order:
            s = self.seats[m]
            pc = self.pseats[p]
            best_t, best_cost = -1, math.inf
            for t in self.legal[m]:
                load = self.load[t]
                if load + s > self.cap[t] or self._apart_clash(m, t):
                    continue
                cost = self.ecost[3 * m + self.tz[t]] + w.seat_imbalance * ((load + s) ** 2 - load * load)
                if pc and t not in pc:
                    cost += w.party_split + min(self.dist[t][u] for u in pc) * 1e-3
                if cost < best_cost:
                    best_t, best_cost = t, cost
            if best_t < 0:
                best_t = self._make_room(m)
                if best_t < 0:
                    self.failure = (
                        f"Could not seat {self.guest_labels[m]} without breaking a hard rule, although the event "
                        "passed the feasibility checks: the free seats are spread too thinly. "
                        "Add a table, or free some seats at accessible or draught-free tables."
                    )
                    return False
            self._place(m, best_t)
        return True

    def _make_room(self, m: int) -> int:
        """Move other guests away from one of m's legal tables until m fits. Returns the table or -1."""
        s = self.seats[m]
        for t in self.legal[m]:
            if self._apart_clash(m, t):
                continue
            occupants = sorted((g for g in range(self.G) if self.tab[g] == t), key=lambda g: (self.seats[g], g))
            moved: list[int] = []
            for x in occupants:
                if self.load[t] + s <= self.cap[t]:
                    break
                for t2 in self.legal[x]:
                    if t2 != t and self.load[t2] + self.seats[x] <= self.cap[t2] and not self._apart_clash(x, t2):
                        self._unplace(x)
                        self._place(x, t2)
                        moved.append(x)
                        break
            if self.load[t] + s <= self.cap[t]:
                return t
            for x in reversed(moved):  # undo: t only lost guests, so they fit back
                self._unplace(x)
                self._place(x, t)
        return -1

    # ---- simulated annealing ----

    def anneal(self, iterations: int, deadline: float, rng: random.Random) -> dict[str, Any]:
        T = self.T
        tab, load, cap, tz = self.tab, self.load, self.cap, self.tz
        seats, party, gcost = self.seats, self.party, self.gcost
        legal, legal_mask, apart = self.legal, self.legal_mask, self.apart
        pseats, members, table_parties = self.pseats, self.members, self.table_parties
        mov = self.mov_guests
        n_mov = len(mov)
        mov_parties, mov_elder_parties = self.mov_parties, self.mov_elder_parties
        n_mov_parties = len(mov_parties)
        n_elder_parties = len(mov_elder_parties)
        party_movable = self.party_movable
        party_legal, party_legal_mask = self.party_legal, self.party_legal_mask
        party_seats, party_cost = self.party_seats, self.party_cost
        party_outside, party_inside_apart = self.party_outside, self.party_inside_apart
        party_elders, party_wc_elders = self.party_elders, self.party_wc_elders
        elder_flag, wc_elder_flag = self.elder, self.wc_elder
        prev, protected = self.prev, self.protected
        # A repair counts moved guests and ranks plans by them first (see _MOVED_RANK).
        # cost already holds move_cost for each moved guest.
        track = self.track_moves
        k_moved = _MOVED_RANK - self.move_cost
        k_pmoved = _PROTECTED_RANK
        w_split = self.weights.party_split
        w_imb = self.weights.seat_imbalance
        w_imb2 = 2 * w_imb
        rand = rng.random
        exp = math.exp
        clock = time.perf_counter
        if not n_mov:
            iterations = 0

        cost = self.cost
        split_count = self.split_count
        ew = self.elders_warm
        wcw = self.wc_elders_warm
        moved = self.moved
        pmoved = self.pmoved

        best_metric = cost + k_moved * moved + k_pmoved * pmoved if track else cost
        best_cost = cost
        best_key = (split_count, -wcw, -ew)
        best_dist = self._split_distance() if split_count else 0.0
        best_tab = tab[:]

        temp = START_TEMPERATURE
        alpha = (END_TEMPERATURE / START_TEMPERATURE) ** (1.0 / iterations) if iterations > 0 else 1.0
        accepted = 0
        stopped_by = "iterations"
        it = 0
        while it < iterations:
            if (it & 1023) == 0 and clock() >= deadline:
                stopped_by = "time"
                break
            it += 1
            temp *= alpha
            r = rand()

            if r < _P_GUEST_MOVE:
                # Move one guest to another legal table with space.
                g = mov[int(rand() * n_mov)]
                lg = legal[g]
                b = lg[int(rand() * len(lg))]
                a = tab[g]
                if b == a:
                    continue
                s = seats[g]
                lb = load[b]
                if lb + s > cap[b]:
                    continue
                clash = False
                for x in apart[g]:
                    if tab[x] == b:
                        clash = True
                        break
                if clash:
                    continue
                pc = pseats[party[g]]
                ca = pc[a]
                cb = pc.get(b, 0)
                la = load[a]
                delta = gcost[g * T + b] - gcost[g * T + a] + w_imb2 * s * (lb - la + s)
                if ca == s:
                    delta -= w_split
                if cb == 0:
                    delta += w_split
                if delta > 0 and rand() >= exp(-delta / temp):
                    continue
                before = len(pc)
                tab[g] = b
                load[a] = la - s
                load[b] = lb + s
                if ca == s:
                    del pc[a]
                    table_parties[a].discard(party[g])
                else:
                    pc[a] = ca - s
                if cb == 0:
                    table_parties[b].add(party[g])
                pc[b] = cb + s
                after = len(pc)
                if before == 1 and after > 1:
                    split_count += 1
                elif before > 1 and after == 1:
                    split_count -= 1
                if elder_flag[g]:
                    dw = (tz[b] == _WARM) - (tz[a] == _WARM)
                    ew += dw
                    wcw += wc_elder_flag[g] * dw
                if track:
                    pv = prev[g]
                    dm = (b != pv) - (a != pv)
                    moved += dm
                    pmoved += protected[g] * dm

            elif r < _P_GUEST_SWAP:
                # Swap two guests at different tables.
                g = mov[int(rand() * n_mov)]
                h = mov[int(rand() * n_mov)]
                a = tab[g]
                b = tab[h]
                if a == b or not legal_mask[g * T + b] or not legal_mask[h * T + a]:
                    continue
                sg = seats[g]
                sh = seats[h]
                k = sg - sh  # net seat-equivalents moving from a to b
                la = load[a]
                lb = load[b]
                if (k > 0 and lb + k > cap[b]) or (k < 0 and la - k > cap[a]):
                    continue
                clash = False
                for x in apart[g]:
                    if x != h and tab[x] == b:
                        clash = True
                        break
                if not clash:
                    for x in apart[h]:
                        if x != g and tab[x] == a:
                            clash = True
                            break
                if clash:
                    continue
                pg = party[g]
                ph = party[h]
                pcg = pseats[pg]
                pch = pseats[ph]
                delta = gcost[g * T + b] - gcost[g * T + a] + gcost[h * T + a] - gcost[h * T + b]
                if k:
                    delta += w_imb2 * k * (lb - la + k)
                cga = cgb = chb = cha = 0
                if pg != ph:
                    cga = pcg[a]
                    cgb = pcg.get(b, 0)
                    chb = pch[b]
                    cha = pch.get(a, 0)
                    if cga == sg:
                        delta -= w_split
                    if cgb == 0:
                        delta += w_split
                    if chb == sh:
                        delta -= w_split
                    if cha == 0:
                        delta += w_split
                if delta > 0 and rand() >= exp(-delta / temp):
                    continue
                tab[g] = b
                tab[h] = a
                if k:
                    load[a] = la - k
                    load[b] = lb + k
                if pg != ph:
                    bg = len(pcg) > 1
                    bh = len(pch) > 1
                    if cga == sg:
                        del pcg[a]
                        table_parties[a].discard(pg)
                    else:
                        pcg[a] = cga - sg
                    if cgb == 0:
                        table_parties[b].add(pg)
                    pcg[b] = cgb + sg
                    if chb == sh:
                        del pch[b]
                        table_parties[b].discard(ph)
                    else:
                        pch[b] = chb - sh
                    if cha == 0:
                        table_parties[a].add(ph)
                    pch[a] = cha + sh
                    split_count += (len(pcg) > 1) - bg + (len(pch) > 1) - bh
                elif k:
                    pcg[a] -= k
                    pcg[b] += k
                if elder_flag[g] or elder_flag[h]:
                    dw = (tz[b] == _WARM) - (tz[a] == _WARM)
                    ew += (elder_flag[g] - elder_flag[h]) * dw
                    wcw += (wc_elder_flag[g] - wc_elder_flag[h]) * dw
                if track:
                    pv = prev[g]
                    dm = (b != pv) - (a != pv)
                    pv = prev[h]
                    dh = (a != pv) - (b != pv)
                    moved += dm + dh
                    pmoved += protected[g] * dm + protected[h] * dh

            elif r < _P_PARTY_MOVE:
                # Move a whole party (merging it if split) to one legal table with space.
                if n_elder_parties and rand() < _P_ELDER_PARTY:
                    p = mov_elder_parties[int(rand() * n_elder_parties)]
                elif n_mov_parties:
                    p = mov_parties[int(rand() * n_mov_parties)]
                else:
                    continue
                pl = party_legal[p]
                if party_inside_apart[p] or not pl:
                    continue
                b = pl[int(rand() * len(pl))]
                pc = pseats[p]
                size = party_seats[p]
                cb = pc.get(b, 0)
                if cb == size:
                    continue
                lb = load[b]
                add = size - cb
                if lb + add > cap[b]:
                    continue
                clash = False
                for x in party_outside[p]:
                    if tab[x] == b:
                        clash = True
                        break
                if clash:
                    continue
                delta = party_cost[p * T + b]
                for m in members[p]:
                    delta -= gcost[m * T + tab[m]]
                delta -= w_split * (len(pc) - 1)
                imb = (lb + add) * (lb + add) - lb * lb
                for t, c in pc.items():
                    if t != b:
                        lt = load[t]
                        imb += (lt - c) * (lt - c) - lt * lt
                delta += w_imb * imb
                if delta > 0 and rand() >= exp(-delta / temp):
                    continue
                if len(pc) > 1:
                    split_count -= 1
                zb = tz[b]
                for m in members[p]:
                    t = tab[m]
                    if t != b:
                        if elder_flag[m]:
                            dw = (zb == _WARM) - (tz[t] == _WARM)
                            ew += dw
                            wcw += wc_elder_flag[m] * dw
                        if track:
                            pv = prev[m]
                            dm = (b != pv) - (t != pv)
                            moved += dm
                            pmoved += protected[m] * dm
                        tab[m] = b
                for t, c in pc.items():
                    if t != b:
                        load[t] -= c
                        table_parties[t].discard(p)
                load[b] = lb + add
                table_parties[b].add(p)
                pseats[p] = {b: size}

            else:
                # Exchange: whole party p (at table a) trades places with one or more
                # whole parties at table b. With one partner this is a plain party swap.
                if n_elder_parties and rand() < _P_ELDER_PARTY:
                    p = mov_elder_parties[int(rand() * n_elder_parties)]
                elif n_mov_parties:
                    p = mov_parties[int(rand() * n_mov_parties)]
                else:
                    continue
                pcp = pseats[p]
                if len(pcp) != 1:
                    continue
                a = tab[members[p][0]]
                pl = party_legal[p]
                b = pl[int(rand() * len(pl))]
                if b == a:
                    continue
                sp = party_seats[p]
                la = load[a]
                lb = load[b]
                need = lb + sp - cap[b]  # seats the partners must free at b
                room = cap[a] - la + sp  # most seats the partners may bring to a
                cand = [
                    q
                    for q in table_parties[b]
                    if len(pseats[q]) == 1 and party_legal_mask[q * T + a] and party_movable[q]
                ]
                n = len(cand)
                if not n:
                    continue
                partners_q: list[int] = []
                sq = 0
                first = int(rand() * n)
                for i in range(n):
                    if sq >= need and partners_q:
                        break
                    q = cand[(first + i) % n]
                    if sq + party_seats[q] <= room:
                        partners_q.append(q)
                        sq += party_seats[q]
                if not partners_q or sq < need:
                    continue
                clash = False
                for x in party_outside[p]:
                    if tab[x] == b and party[x] not in partners_q:
                        clash = True
                        break
                if not clash:
                    for q in partners_q:
                        for x in party_outside[q]:
                            if tab[x] == a and party[x] != p:
                                clash = True
                                break
                        if clash:
                            break
                if clash:
                    continue
                delta = party_cost[p * T + b] - party_cost[p * T + a]
                for q in partners_q:
                    delta += party_cost[q * T + a] - party_cost[q * T + b]
                k = sp - sq
                if k:
                    delta += w_imb2 * k * (lb - la + k)
                if delta > 0 and rand() >= exp(-delta / temp):
                    continue
                dw = (tz[b] == _WARM) - (tz[a] == _WARM)
                for m in members[p]:
                    tab[m] = b
                pseats[p] = {b: sp}
                table_parties[a].discard(p)
                table_parties[b].add(p)
                ew += party_elders[p] * dw
                wcw += party_wc_elders[p] * dw
                if track:
                    for m in members[p]:
                        pv = prev[m]
                        dm = (b != pv) - (a != pv)
                        moved += dm
                        pmoved += protected[m] * dm
                for q in partners_q:
                    for m in members[q]:
                        tab[m] = a
                    pseats[q] = {a: party_seats[q]}
                    table_parties[b].discard(q)
                    table_parties[a].add(q)
                    ew -= party_elders[q] * dw
                    wcw -= party_wc_elders[q] * dw
                    if track:
                        for m in members[q]:
                            pv = prev[m]
                            dm = (a != pv) - (b != pv)
                            moved += dm
                            pmoved += protected[m] * dm
                if k:
                    load[a] = la - k
                    load[b] = lb + k

            # Only accepted moves reach this point.
            cost += delta
            accepted += 1
            metric = cost + k_moved * moved + k_pmoved * pmoved if track else cost
            if metric < best_metric:
                best_metric = metric
                best_cost = cost
                best_key = (split_count, -wcw, -ew)
                best_dist = self._split_distance() if split_count else 0.0
                best_tab = tab[:]
            elif metric == best_metric:
                key = (split_count, -wcw, -ew)
                if key < best_key:
                    best_key = key
                    best_cost = cost
                    best_dist = self._split_distance() if split_count else 0.0
                    best_tab = tab[:]
                elif key == best_key and split_count:
                    d = self._split_distance()
                    if d < best_dist - 1e-9:
                        best_dist = d
                        best_cost = cost
                        best_tab = tab[:]

        self._restore(best_tab)
        if self.cost != best_cost:
            raise RuntimeError(f"Delta scoring drifted: tracked {best_cost}, recomputed {self.cost}.")
        return {"iterations": it, "accepted": accepted, "stopped_by": stopped_by}

    def _restore(self, snapshot: list[int]) -> None:
        self.tab[:] = snapshot
        self.load[:] = [0] * self.T
        self.pseats[:] = [{} for _ in range(self.P)]
        self.table_parties[:] = [set() for _ in range(self.T)]
        for g, t in enumerate(snapshot):
            s = self.seats[g]
            self.load[t] += s
            p = self.party[g]
            pc = self.pseats[p]
            pc[t] = pc.get(t, 0) + s
            self.table_parties[t].add(p)
        self._recount()

    # ---- late RSVP repair support (used by repair.py) ----

    def load_previous(self, previous: Mapping[str, str], move_cost: int) -> None:
        """Remember the table each already-seated guest had. From now on, seating one of them
        at any other table costs move_cost in the search. Guests not in ``previous`` are new."""
        index = {tid: i for i, tid in enumerate(self.table_ids)}
        T, gcost = self.T, self.gcost
        for g, gid in enumerate(self.guest_ids):
            tid = previous.get(gid)
            if tid is None:
                continue
            home = index[tid]
            self.prev[g] = home
            for t in range(T):
                if t != home:
                    gcost[g * T + t] += move_cost
        self.move_cost = move_cost
        self.track_moves = True
        self._party_costs()

    def clear(self) -> None:
        """Unseat everyone (before a fresh greedy plan)."""
        self.tab[:] = [-1] * self.G
        self.load[:] = [0] * self.T
        self.pseats[:] = [{} for _ in range(self.P)]
        self.table_parties[:] = [set() for _ in range(self.T)]

    def seat_previous(self) -> None:
        """Back to the previous plan: every earlier guest at their table, new guests unseated."""
        self.clear()
        for g, t in enumerate(self.prev):
            if t >= 0:
                self._place(g, t)

    def set_movable(self, movable: Sequence[bool]) -> None:
        """Limit the annealing to these guests, and to the parties whose members are all movable."""
        self.mov_guests = [g for g in range(self.G) if movable[g]]
        self.party_movable = [all(movable[m] for m in mem) for mem in self.members]
        self.mov_parties = [p for p in range(self.P) if self.party_movable[p]]
        self.mov_elder_parties = [p for p in self.mov_parties if self.party_elders[p]]

    def room_order(self, b: int) -> list[int]:
        """Tables ranked as places to make room for unseated guest b. First the tables b may use:
        those where unprotected guests hold enough seats to free, then fewest seats to free,
        then cheapest for b. Then every other table, nearest to the best one first."""
        T = self.T
        freeable = [0] * T
        for g, t in enumerate(self.tab):
            if t >= 0 and not self.protected[g]:
                freeable[t] += self.seats[g]

        def key(t: int) -> tuple[bool, int, int, int]:
            need = max(0, self.load[t] + self.seats[b] - self.cap[t])
            return (need > freeable[t], need, self.gcost[b * T + t], t)

        usable = sorted((t for t in self.legal[b] if not self._apart_clash(b, t)), key=key)
        anchor = usable[0] if usable else 0
        taken = set(usable)
        rest = sorted((t for t in range(T) if t not in taken), key=lambda t: (self.dist[anchor][t], t))
        return usable + rest

    def insert(self, new: Sequence[int], movable: Sequence[bool]) -> int:
        """Seat the unseated guests in ``new``, most restricted first. Each goes to the table that
        leaves the fewest protected guests moved, then the fewest guests moved, then costs least.
        To make room, guests marked movable (never one in ``new``) may move, each to the free seat
        where it costs least. Returns -1 once everyone is seated (and the costs are recounted),
        otherwise the guest that could not be seated, with the state left partial."""
        keep = set(new)
        order = sorted(new, key=lambda g: (len(self.legal[g]), -self.seats[g], -self.ecost[3 * g + _NORMAL], g))
        for m in order:
            s = self.seats[m]
            best_t = -1
            best_key: tuple[int, int, int] | None = None
            for t in self.legal[m]:
                if self._apart_clash(m, t):
                    continue
                moves = self._make_space(t, s, movable, keep)
                if moves is None:
                    continue
                self._place(m, t)
                key = self._repair_key()
                self._unplace(m)
                self._undo(moves)
                if best_key is None or key < best_key:
                    best_t, best_key = t, key
            if best_t < 0:
                return m
            self._make_space(best_t, s, movable, keep)
            self._place(m, best_t)
        self._recount()
        return -1

    def seat_together(self, new: Sequence[int], max_moved: int, close: float) -> list[int]:
        """Seat the unseated guests in ``new`` (one late party) at one table, or else at two
        tables no farther apart than ``close``, moving at most ``max_moved`` seated guests.

        Only whole parties with no elder and no wheelchair user, sitting together at one table,
        move to make room, each whole (see _party_route): to the legal table with room where it
        costs least, or, when no table has room for it, along a chain, to a table that smaller
        such parties first leave. Every guest in a chain counts as moved. So no family is split
        and no elder or wheelchair user moves. Prefers one table, then two, then the fewest
        guests moved, then the lowest cost, then the nearest tables. Returns the tables used,
        with the costs recounted, or [] with nothing changed if no way fits."""
        T = self.T
        # New guests with the same seats, legal tables and apart partners are interchangeable.
        kinds: dict[tuple[int, tuple[int, ...], tuple[int, ...]], list[int]] = {}
        for m in sorted(new):
            kinds.setdefault((self.seats[m], tuple(self.legal[m]), self.apart[m]), []).append(m)
        groups = list(kinds.values())
        allowed = [set(self.legal[grp[0]]) for grp in groups]
        sizes = [self.seats[grp[0]] for grp in groups]
        total = sum(self.seats[m] for m in new)

        # Seated parties that may make room at their table t: no elder, no wheelchair user, all
        # at t, and a way to move whole within the limit; extra[p] counts the guests its chain
        # also moves (0 when it moves straight to a table with room). Found per table, as needed.
        extra: dict[int, int] = {}
        options: dict[int, list[tuple[int, int, tuple[int, ...]]]] = {}

        def movers(t: int) -> list[int]:
            found: list[int] = []
            for p in sorted(self.table_parties[t]):
                mem = self.members[p]
                if len(self.pseats[p]) == 1 and len(mem) <= max_moved and not any(self.protected[m] for m in mem):
                    route = self._party_route(p, {t}, max_moved - len(mem))
                    if route is not None:
                        extra[p] = route[0]
                        found.append(p)
            return found

        def room(t: int, k: int) -> tuple[int, list[tuple[int, ...]]]:
            """Fewest guests to move so k more seat-equivalents fit at t, and every way to do it."""
            if t not in options:
                found: list[tuple[int, int, tuple[int, ...]]] = []
                here = movers(t)

                def walk(i: int, moved: int, freed: int, chosen: tuple[int, ...]) -> None:
                    if i == len(here):
                        found.append((moved, freed, chosen))
                        return
                    walk(i + 1, moved, freed, chosen)
                    q = here[i]
                    cost = len(self.members[q]) + extra[q]
                    if moved + cost <= max_moved:
                        walk(i + 1, moved + cost, freed + self.party_seats[q], (*chosen, q))

                walk(0, 0, 0, ())
                options[t] = sorted(found)
            need = self.load[t] + k - self.cap[t]
            fits = [(moved, chosen) for moved, freed, chosen in options[t] if freed >= need]
            if not fits:
                return max_moved + 1, []
            return fits[0][0], [chosen for moved, chosen in fits if moved == fits[0][0]]

        Part = tuple[int, list[int], list[tuple[int, ...]]]
        plans: list[tuple[int, int, list[Part]]] = []
        for t in range(T):
            if all(t in a for a in allowed):
                moved, ways = room(t, total)
                if ways:
                    plans.append((1, moved, [(t, sorted(new), ways)]))
        if T > 1:
            splits = [
                c
                for c in itertools.product(*(range(len(grp) + 1) for grp in groups))
                if any(c) and any(n < len(grp) for n, grp in zip(c, groups))
            ]
            for t1 in range(T):
                for t2 in range(t1 + 1, T):
                    if self.dist[t1][t2] > close:
                        continue
                    for c in splits:
                        if any(n and t1 not in a for n, a in zip(c, allowed)):
                            continue
                        if any(n < len(grp) and t2 not in a for n, grp, a in zip(c, groups, allowed)):
                            continue
                        k1 = sum(n * size for n, size in zip(c, sizes))
                        m1, w1 = room(t1, k1)
                        m2, w2 = room(t2, total - k1)
                        if w1 and w2 and m1 + m2 <= max_moved:
                            first = [m for n, grp in zip(c, groups) for m in grp[:n]]
                            second = [m for n, grp in zip(c, groups) for m in grp[n:]]
                            plans.append((2, m1 + m2, [(t1, first, w1), (t2, second, w2)]))

        # A level's guests moved is at most what its chains planned: a chain may turn out
        # shorter once earlier moves have made room. So the actual count ranks first in a level.
        for level in sorted({(n, moved) for n, moved, _ in plans}):
            best: tuple[int, float, float] | None = None
            choice: tuple[list[Part], tuple[tuple[int, ...], ...], dict[int, int]] | None = None
            for n, moved, parts in plans:
                if (n, moved) != level:
                    continue
                for combo in itertools.product(*(ways for _, _, ways in parts)):
                    done = self._seat_parts(parts, combo, extra)
                    if done is None:
                        continue
                    _, actual, soft = self._repair_key()
                    key = (actual, soft, self.dist[parts[0][0]][parts[-1][0]])
                    self._unseat_parts(*done)
                    if best is None or key < best:
                        best, choice = key, (parts, combo, extra)
            if choice is not None:
                self._seat_parts(*choice)
                self._recount()
                return [t for t, _, _ in choice[0]]
        return []

    def _seat_parts(
        self, parts: Sequence[tuple[int, list[int], Any]], combo: Sequence[tuple[int, ...]], extra: Mapping[int, int]
    ) -> tuple[list[tuple[int, int]], list[int]] | None:
        """Move the parties in combo (one tuple per part) away from the part's table, each along
        a route that moves at most extra[p] more guests and avoids every part's table, then seat
        each part's new guests at its table. Returns (moves, seated) to undo, or None with
        nothing changed if a party has nowhere to go or a guest does not fit."""
        targets = {t for t, _, _ in parts}
        moves: list[tuple[int, int]] = []
        for chosen in combo:
            for p in chosen:
                route = self._party_route(p, targets, extra[p])
                if route is None:
                    self._undo(moves)
                    return None
                for q, u in route[1]:
                    moves.extend(self._move_party(q, u))
        seated: list[int] = []
        for t, mem, _ in parts:
            for m in mem:
                if self.load[t] + self.seats[m] > self.cap[t] or self._apart_clash(m, t):
                    self._unseat_parts(moves, seated)
                    return None
                self._place(m, t)
                seated.append(m)
        return moves, seated

    def _unseat_parts(self, moves: list[tuple[int, int]], seated: list[int]) -> None:
        for m in reversed(seated):
            self._unplace(m)
        self._undo(moves)

    def _move_party(self, p: int, u: int) -> list[tuple[int, int]]:
        """Move party p (all at one table) whole to table u. Returns the moves, (guest, table it
        left), for _undo."""
        moves: list[tuple[int, int]] = []
        for m in self.members[p]:
            moves.append((m, self.tab[m]))
            self._unplace(m)
            self._place(m, u)
        return moves

    def _party_route(self, p: int, avoid: set[int], budget: int) -> tuple[int, list[tuple[int, int]]] | None:
        """How party p (all at one table) moves whole, never to a table in avoid: (guests the
        route moves besides p, [(party, table), ...] in order), or None if it cannot.

        Straight to the table _party_destination picks when one has room. Otherwise a chain of
        moves: first smaller parties with no elder and no wheelchair user, all at one table u,
        leave u, each straight to the table _party_destination picks for it; then p moves to u.
        Those parties hold at most ``budget`` guests. The fewest guests moved wins, then the
        lowest cost (the move costs and the seat imbalance), then the nearest table u."""
        direct = self._party_destination(p, avoid)
        if direct >= 0:
            return 0, [(p, direct)]
        a, s = self.tab[self.members[p][0]], self.party_seats[p]
        best: tuple[tuple[int, int, float, int], list[tuple[int, int]]] | None = None
        for u in self.party_legal[p]:
            # A party with no elder and no wheelchair user frees one seat-equivalent per guest.
            if u == a or u in avoid or self.load[u] + s - self.cap[u] > budget:
                continue
            helpers = [
                r
                for r in sorted(self.table_parties[u])
                if len(self.pseats[r]) == 1
                and len(self.members[r]) <= budget
                and not any(self.protected[m] for m in self.members[r])
            ]
            for n in range(1, len(helpers) + 1):
                for chosen in itertools.combinations(helpers, n):
                    guests = sum(len(self.members[r]) for r in chosen)
                    if guests > budget:
                        continue
                    chain = self._chain(p, u, chosen, avoid)
                    if chain is not None:
                        key = (guests, chain[0], self.dist[a][u], u)
                        if best is None or key < best[0]:
                            best = (key, chain[1])
        return None if best is None else (best[0][0], best[1])

    def _chain(
        self, p: int, u: int, helpers: Sequence[int], avoid: set[int]
    ) -> tuple[int, list[tuple[int, int]]] | None:
        """Try one chain: each helper party leaves table u for the table _party_destination
        picks for it (none in avoid), then party p moves to u. Returns (what it adds to the
        search cost, its moves [(party, table), ...]), or None if a move does not fit. Leaves
        the state unchanged."""
        cost = 0
        moves: list[tuple[int, int]] = []
        route: list[tuple[int, int]] = []
        found: tuple[int, list[tuple[int, int]]] | None = None
        for r in helpers:
            v = self._party_destination(r, avoid)
            if v < 0:
                break
            cost += self._move_cost(r, v)
            moves.extend(self._move_party(r, v))
            route.append((r, v))
        else:
            mem = self.members[p]
            if self.load[u] + self.party_seats[p] <= self.cap[u] and not any(self._apart_clash(m, u) for m in mem):
                found = (cost + self._move_cost(p, u), [*route, (p, u)])
        self._undo(moves)
        return found

    def _move_cost(self, p: int, u: int) -> int:
        """What moving party p (all at one table) whole to table u adds to the search cost: its
        members' costs there (with the move costs) and the seat imbalance."""
        w, T = self.weights, self.T
        a, s = self.tab[self.members[p][0]], self.party_seats[p]
        la, lu = self.load[a], self.load[u]
        imbalance = (la - s) ** 2 + (lu + s) ** 2 - la * la - lu * lu
        return self.party_cost[p * T + u] - self.party_cost[p * T + a] + w.seat_imbalance * imbalance

    def _party_destination(self, p: int, avoid: set[int]) -> int:
        """The legal table with room, not in avoid, where party p (all at one table) costs least
        when moved whole; the nearest on ties. -1 if there is none."""
        w, T = self.weights, self.T
        mem = self.members[p]
        s = self.party_seats[p]
        a = self.tab[mem[0]]
        best_u, best_key = -1, (math.inf, math.inf)
        for u in self.party_legal[p]:
            lu = self.load[u]
            if u == a or u in avoid or lu + s > self.cap[u] or any(self._apart_clash(m, u) for m in mem):
                continue
            key = (self.party_cost[p * T + u] + w.seat_imbalance * (2 * lu * s + s * s), self.dist[a][u])
            if key < best_key:
                best_u, best_key = u, key
        return best_u

    def _repair_key(self) -> tuple[int, int, int]:
        """(protected guests moved, guests moved, soft cost) over the guests seated so far.
        The soft cost leaves out the minimum squared load, a constant here."""
        w = self.weights
        tz, prev = self.tz, self.prev
        moved = pmoved = elder = 0
        for g, t in enumerate(self.tab):
            if t < 0:
                continue
            elder += self.ecost[3 * g + tz[t]]
            if prev[g] >= 0 and t != prev[g]:
                moved += 1
                pmoved += self.protected[g]
        split = w.party_split * sum(len(pc) - 1 for pc in self.pseats if pc)
        imbalance = w.seat_imbalance * sum(v * v for v in self.load)
        return (pmoved, moved, elder + split + imbalance)

    def _make_space(self, t: int, s: int, movable: Sequence[bool], keep: set[int]) -> list[tuple[int, int]] | None:
        """Move movable guests (none in keep) away from table t until s more seat-equivalents fit.
        Returns the moves made as (guest, table it left), or None with nothing changed."""
        moves: list[tuple[int, int]] = []
        if self.load[t] + s <= self.cap[t]:
            return moves
        occupants = [g for g, u in enumerate(self.tab) if u == t and movable[g] and g not in keep]
        # Unprotected guests first; then guests already away from their previous table (moving
        # them again adds no move); then the guests cheapest to move.
        occupants.sort(key=lambda g: (self.protected[g], self.prev[g] == t, self._cheapest_seat(g)[1], g))
        for x in occupants:
            if self.load[t] + s <= self.cap[t]:
                break
            u, _ = self._cheapest_seat(x)
            if u < 0:
                continue
            self._unplace(x)
            self._place(x, u)
            moves.append((x, t))
        if self.load[t] + s <= self.cap[t]:
            return moves
        self._undo(moves)
        return None

    def _cheapest_seat(self, x: int) -> tuple[int, float]:
        """The legal table with room where moving seated guest x costs least, counting the move
        cost (returning x to its previous table saves it). (-1, inf) if there is none."""
        w, T = self.weights, self.T
        a = self.tab[x]
        s = self.seats[x]
        pc = self.pseats[self.party[x]]
        la = self.load[a]
        here = self.gcost[x * T + a]
        leaves = w.party_split if pc.get(a, 0) == s else 0
        best_u, best_c = -1, math.inf
        for u in self.legal[x]:
            if u == a:
                continue
            lu = self.load[u]
            if lu + s > self.cap[u] or self._apart_clash(x, u):
                continue
            c = self.gcost[x * T + u] - here + 2 * w.seat_imbalance * s * (lu - la + s) - leaves
            if u not in pc:
                c += w.party_split
            if c < best_c:
                best_u, best_c = u, c
        return best_u, best_c

    def _undo(self, moves: list[tuple[int, int]]) -> None:
        for x, t in reversed(moves):
            self._unplace(x)
            self._place(x, t)
