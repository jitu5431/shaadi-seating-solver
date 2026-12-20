"""Seating solver: greedy construction, then simulated annealing with delta scoring.

Hard rules hold in every state, from the first greedy placement to the final
plan: no table over capacity (a wheelchair user counts WHEELCHAIR_SEATS), wheelchair
users only at accessible tables, apart pairs at different tables, and no elder at
a draughty table (standard mode). A move that would break one is rejected before
it is scored; nothing is merely penalised.

Soft objective, lower is better (formulas in config.Weights and CLAUDE.md):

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
3. The best plan seen (ties broken in the order CLAUDE.md gives) is checked by
   the independent validator in evaluate.py and returned.

Determinism: annealing runs a planned number of iterations derived from the time
budget, so the same event, seed and budget give the same plan. The budget is
also a hard cap: on a slower machine the search stops early and the metrics say
stopped_by="time".
"""

from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass, field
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

        total = sum(self.seats)
        q, r = divmod(total, T)
        self.min_sq = (T - r) * q * q + r * (q + 1) * (q + 1)

        # Mutable state.
        self.tab = [-1] * G
        self.load = [0] * T
        self.pseats: list[dict[int, int]] = [{} for _ in range(P)]  # party -> {table: seat-equivalents}
        self.table_parties: list[set[int]] = [set() for _ in range(T)]  # table -> parties with someone there
        self.elder_parties = [p for p in range(P) if self.party_elders[p]]
        self.cost = 0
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

    def _recount(self) -> None:
        """Recompute cost and counters from scratch (after greedy, and after restoring the best plan)."""
        w = self.weights
        tab, tz = self.tab, self.tz
        elder = sum(self.ecost[3 * g + tz[tab[g]]] for g in range(self.G))
        split = w.party_split * sum(len(pc) - 1 for pc in self.pseats)
        imbalance = w.seat_imbalance * (sum(v * v for v in self.load) - self.min_sq)
        self.cost = elder + split + imbalance
        self.split_count = sum(1 for pc in self.pseats if len(pc) > 1)
        self.elders_warm = sum(self.elder[g] for g in range(self.G) if tz[tab[g]] == _WARM)
        self.wc_elders_warm = sum(self.wc_elder[g] for g in range(self.G) if tz[tab[g]] == _WARM)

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
        G, T, P = self.G, self.T, self.P
        tab, load, cap, tz = self.tab, self.load, self.cap, self.tz
        seats, party, ecost = self.seats, self.party, self.ecost
        legal, legal_mask, apart = self.legal, self.legal_mask, self.apart
        pseats, members, table_parties = self.pseats, self.members, self.table_parties
        elder_parties = self.elder_parties
        n_elder_parties = len(elder_parties)
        party_legal, party_legal_mask = self.party_legal, self.party_legal_mask
        party_seats, party_ecost = self.party_seats, self.party_ecost
        party_outside, party_inside_apart = self.party_outside, self.party_inside_apart
        party_elders, party_wc_elders = self.party_elders, self.party_wc_elders
        elder_flag, wc_elder_flag = self.elder, self.wc_elder
        w_split = self.weights.party_split
        w_imb = self.weights.seat_imbalance
        w_imb2 = 2 * w_imb
        rand = rng.random
        exp = math.exp
        clock = time.perf_counter

        cost = self.cost
        split_count = self.split_count
        ew = self.elders_warm
        wcw = self.wc_elders_warm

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
                g = int(rand() * G)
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
                delta = ecost[3 * g + tz[b]] - ecost[3 * g + tz[a]] + w_imb2 * s * (lb - la + s)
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

            elif r < _P_GUEST_SWAP:
                # Swap two guests at different tables.
                g = int(rand() * G)
                h = int(rand() * G)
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
                delta = ecost[3 * g + tz[b]] - ecost[3 * g + tz[a]] + ecost[3 * h + tz[a]] - ecost[3 * h + tz[b]]
                if k:
                    delta += w_imb2 * k * (lb - la + k)
                if pg != ph:
                    pcg = pseats[pg]
                    pch = pseats[ph]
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
                    pc = pseats[pg]
                    pc[a] -= k
                    pc[b] += k
                if elder_flag[g] or elder_flag[h]:
                    dw = (tz[b] == _WARM) - (tz[a] == _WARM)
                    ew += (elder_flag[g] - elder_flag[h]) * dw
                    wcw += (wc_elder_flag[g] - wc_elder_flag[h]) * dw

            elif r < _P_PARTY_MOVE:
                # Move a whole party (merging it if split) to one legal table with space.
                if n_elder_parties and rand() < _P_ELDER_PARTY:
                    p = elder_parties[int(rand() * n_elder_parties)]
                else:
                    p = int(rand() * P)
                if party_inside_apart[p]:
                    continue
                pl = party_legal[p]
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
                zb = tz[b]
                delta = party_ecost[3 * p + zb]
                for m in members[p]:
                    delta -= ecost[3 * m + tz[tab[m]]]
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
                for m in members[p]:
                    t = tab[m]
                    if t != b:
                        if elder_flag[m]:
                            dw = (zb == _WARM) - (tz[t] == _WARM)
                            ew += dw
                            wcw += wc_elder_flag[m] * dw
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
                    p = elder_parties[int(rand() * n_elder_parties)]
                else:
                    p = int(rand() * P)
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
                cand = [q for q in table_parties[b] if len(pseats[q]) == 1 and party_legal_mask[q * T + a]]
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
                za = tz[a]
                zb = tz[b]
                delta = party_ecost[3 * p + zb] - party_ecost[3 * p + za]
                for q in partners_q:
                    delta += party_ecost[3 * q + za] - party_ecost[3 * q + zb]
                k = sp - sq
                if k:
                    delta += w_imb2 * k * (lb - la + k)
                if delta > 0 and rand() >= exp(-delta / temp):
                    continue
                dw = (zb == _WARM) - (za == _WARM)
                for m in members[p]:
                    tab[m] = b
                pseats[p] = {b: sp}
                table_parties[a].discard(p)
                table_parties[b].add(p)
                ew += party_elders[p] * dw
                wcw += party_wc_elders[p] * dw
                for q in partners_q:
                    for m in members[q]:
                        tab[m] = a
                    pseats[q] = {a: party_seats[q]}
                    table_parties[b].discard(q)
                    table_parties[a].add(q)
                    ew -= party_elders[q] * dw
                    wcw -= party_wc_elders[q] * dw
                if k:
                    load[a] = la - k
                    load[b] = lb + k

            # Only accepted moves reach this point.
            cost += delta
            accepted += 1
            if cost < best_cost:
                best_cost = cost
                best_key = (split_count, -wcw, -ew)
                best_dist = self._split_distance() if split_count else 0.0
                best_tab = tab[:]
            elif cost == best_cost:
                key = (split_count, -wcw, -ew)
                if key < best_key:
                    best_key = key
                    best_dist = self._split_distance() if split_count else 0.0
                    best_tab = tab[:]
                elif key == best_key and split_count:
                    d = self._split_distance()
                    if d < best_dist - 1e-9:
                        best_dist = d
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
