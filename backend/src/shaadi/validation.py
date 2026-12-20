"""Checks on an Event before solving.

* ``validate_event`` finds data errors: missing guests or tables, repeated ids,
  rules that name unknown guests or the same guest twice.
* ``check_feasibility`` runs those checks, then looks for reasons no plan can
  meet the hard rules (seats, accessible space, draught-free seats for elders,
  contradictory apart rules), and warns where soft goals will suffer (split
  families, elders missing warm tables).

Standard mode applies: elders never sit at draughty tables. A relaxed mode that
allowed it would have to be switched on explicitly; it does not exist yet.

Every error is a definite reason a plan cannot exist. Passing every check does
not prove that one does: the solver decides that.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from .models import WHEELCHAIR_SEATS, Event, Guest, Table


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    info: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """True when there are no errors. Warnings do not block solving."""
        return not self.errors

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "errors": list(self.errors), "warnings": list(self.warnings), "info": list(self.info)}

    def __str__(self) -> str:
        lines = [f"ERROR: {m}" for m in self.errors]
        lines += [f"WARNING: {m}" for m in self.warnings]
        lines += [f"INFO: {m}" for m in self.info]
        return "\n".join(lines) if lines else "No issues found."


def _label(g: Guest) -> str:
    return f"{g.name} ({g.id})"


def _preview(items: list[str], limit: int = 5) -> str:
    shown = ", ".join(items[:limit])
    return shown if len(items) <= limit else f"{shown} and {len(items) - limit} more"


def _n(count: int, noun: str) -> str:
    """'1 table', '3 tables'."""
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def _table_seats(tables: list[Table]) -> int:
    return sum(t.capacity for t in tables)


def _wheelchair_places(tables: list[Table]) -> int:
    """How many wheelchair users the tables can seat: each takes WHEELCHAIR_SEATS seat-equivalents
    at one table, so a table of 3 seats takes one, and a table of 1 seat none."""
    return sum(t.capacity // WHEELCHAIR_SEATS for t in tables)


def _party_seats(members: list[Guest]) -> int:
    return sum(g.seats for g in members)


def validate_event(event: Event) -> Report:
    """Data errors that make the event impossible to solve as given."""
    report = Report()
    if not event.guests:
        report.errors.append("The event has no guests.")
    if not event.tables:
        report.errors.append("The event has no tables.")

    repeated_guests = sorted(i for i, n in Counter(g.id for g in event.guests).items() if n > 1)
    if repeated_guests:
        report.errors.append(f"Guest ids must be unique; these appear more than once: {_preview(repeated_guests)}.")
    repeated_tables = sorted(i for i, n in Counter(t.id for t in event.tables).items() if n > 1)
    if repeated_tables:
        report.errors.append(f"Table ids must be unique; these appear more than once: {_preview(repeated_tables)}.")

    guests = event.guest_by_id()
    first_seen: dict[frozenset[str], int] = {}
    for n, rule in enumerate(event.rules, start=1):
        a, b = rule.guest_ids
        unknown = [gid for gid in (a, b) if gid not in guests]
        if unknown:
            report.errors.append(f"Rule {n} ({rule.type}) names unknown guest(s): {', '.join(unknown)}.")
            continue
        if a == b:
            report.errors.append(f"Rule {n} asks {_label(guests[a])} to sit apart from themselves.")
            continue
        key = frozenset((a, b))
        if key in first_seen:
            report.warnings.append(
                f"Rule {n} repeats rule {first_seen[key]} ({_label(guests[a])} and {_label(guests[b])} "
                "sit apart); the repeat changes nothing."
            )
        else:
            first_seen[key] = n
    return report


def largest_apart_group(pairs: Iterable[tuple[str, str]]) -> list[str]:
    """The largest set of guests who must all sit at different tables (a maximum clique).

    Apart graphs are tiny, so an exact Bron-Kerbosch search with pivoting is instant.
    """
    adjacent: dict[str, set[str]] = {}
    for a, b in pairs:
        if a != b:
            adjacent.setdefault(a, set()).add(b)
            adjacent.setdefault(b, set()).add(a)

    best: list[str] = []

    def expand(group: list[str], candidates: set[str], excluded: set[str]) -> None:
        nonlocal best
        if not candidates and not excluded:
            if len(group) > len(best):
                best = sorted(group)
            return
        if len(group) + len(candidates) <= len(best):
            return
        pivot = max(sorted(candidates | excluded), key=lambda v: len(adjacent[v] & candidates))
        for v in sorted(candidates - adjacent[pivot]):
            expand(group + [v], candidates & adjacent[v], excluded & adjacent[v])
            candidates = candidates - {v}
            excluded = excluded | {v}

    expand([], set(adjacent), set())
    return best


def check_feasibility(event: Event) -> Report:
    """Data checks plus capacity checks, with human-readable, actionable reasons."""
    report = validate_event(event)
    if not report.ok:
        report.info.append("Feasibility was not checked because the event data has errors.")
        return report

    guests, tables = event.guests, event.tables
    by_id = event.guest_by_id()
    parties = event.parties()
    wheelchair = [g for g in guests if g.uses_wheelchair]
    elders = [g for g in guests if g.is_elder]
    wheelchair_elders = [g for g in elders if g.uses_wheelchair]
    accessible = [t for t in tables if t.accessible]
    warm = [t for t in tables if t.zone == "warm"]
    draught_free = [t for t in tables if t.zone != "draughty"]
    accessible_draught_free = [t for t in accessible if t.zone != "draughty"]
    largest_table = max(t.capacity for t in tables)

    # 1. Total seats against seats needed.
    needed, total = event.seats_needed, event.total_seats
    counting = f", {_n(len(wheelchair), 'wheelchair user')} counting as {WHEELCHAIR_SEATS}" if wheelchair else ""
    if needed > total:
        report.errors.append(
            f"Not enough seats: {_n(needed, 'seat-equivalent')} are needed for {_n(len(guests), 'guest')}{counting}, "
            f"but the tables hold only {_n(total, 'seat')} ({_n(len(tables), 'table')}). "
            f"Add at least {_n(needed - total, 'seat')}."
        )
    else:
        report.info.append(
            f"Seats: {_n(needed, 'seat-equivalent')} needed for {_n(len(guests), 'guest')}{counting}; "
            f"the tables hold {_n(total, 'seat')} ({_n(len(tables), 'table')}), {total - needed} spare."
        )

    # 2. Accessible tables for wheelchair users.
    if wheelchair:
        accessible_seats = sum(t.capacity for t in accessible)
        wheelchair_seats = WHEELCHAIR_SEATS * len(wheelchair)
        users = f"{_n(len(wheelchair), 'user')} x {WHEELCHAIR_SEATS}"
        if not accessible:
            report.errors.append(
                f"No table is marked accessible, so {_n(len(wheelchair), 'wheelchair user')} cannot be seated."
            )
        elif wheelchair_seats > accessible_seats:
            report.errors.append(
                f"Not enough accessible space: wheelchair users need {_n(wheelchair_seats, 'seat-equivalent')} ({users}), "
                f"but the accessible tables hold only {_n(accessible_seats, 'seat')} ({_n(len(accessible), 'table')})."
            )
        elif (places := _wheelchair_places(accessible)) < len(wheelchair):
            report.errors.append(
                f"Not enough room at accessible tables: a wheelchair user takes {WHEELCHAIR_SEATS} seat-equivalents at "
                f"one table, so the accessible tables ({_n(len(accessible), 'table')}, the largest with "
                f"{_n(max(t.capacity for t in accessible), 'seat')}) can seat only {_n(places, 'wheelchair user')}, "
                f"but {_n(len(wheelchair), 'wheelchair user')} {'needs' if len(wheelchair) == 1 else 'need'} a place. "
                "Make the accessible tables larger, or mark another table as accessible."
            )
        else:
            report.info.append(
                f"Accessible space: wheelchair users need {_n(wheelchair_seats, 'seat-equivalent')} ({users}); "
                f"the accessible tables hold {_n(accessible_seats, 'seat')} ({_n(len(accessible), 'table')})."
            )
            family_seats = sum(_party_seats(parties[pid]) for pid in {g.party_id for g in wheelchair})
            if family_seats > accessible_seats:
                report.warnings.append(
                    f"Wheelchair users' families need {family_seats} seats to sit with them, but the accessible "
                    f"tables have {accessible_seats}; some of these families will be split."
                )

    # 3. Elders away from the draught (a hard rule in standard mode).
    if elders:
        elder_seats = sum(g.seats for g in elders)
        free_seats = _table_seats(draught_free)
        if elder_seats > free_seats:
            report.errors.append(
                f"Not enough draught-free seats: elders need {_n(elder_seats, 'seat-equivalent')} "
                f"({_n(len(elders), 'elder')}) away from the draught, but the warm and normal tables hold only "
                f"{_n(free_seats, 'seat')}. Change some draughty tables to normal, or add tables away from the entrance."
            )
        else:
            report.info.append(
                f"Draught rule: elders need {_n(elder_seats, 'seat-equivalent')} away from the draught; "
                f"the warm and normal tables hold {_n(free_seats, 'seat')}."
            )
        if wheelchair_elders and accessible:
            needed_here = sum(g.seats for g in wheelchair_elders)
            have = _table_seats(accessible_draught_free)
            if needed_here > have:
                report.errors.append(
                    f"Not enough accessible seats away from the draught: elders who use wheelchairs need "
                    f"{_n(needed_here, 'seat-equivalent')} ({_n(len(wheelchair_elders), 'elder')}), but accessible warm "
                    f"and normal tables hold only {_n(have, 'seat')}. Mark another warm or normal table as accessible."
                )
            elif (places := _wheelchair_places(accessible_draught_free)) < len(wheelchair_elders):
                who = "elder who uses a wheelchair" if len(wheelchair_elders) == 1 else "elders who use wheelchairs"
                report.errors.append(
                    f"Not enough room at accessible tables away from the draught: a wheelchair user takes "
                    f"{WHEELCHAIR_SEATS} seat-equivalents at one table, so the accessible warm and normal tables can "
                    f"seat only {places} of the {len(wheelchair_elders)} {who}. Make them larger, or mark another "
                    "warm or normal table as accessible."
                )

    # 4. Parties larger than any table.
    for pid, members in parties.items():
        seats = _party_seats(members)
        if seats > largest_table:
            report.warnings.append(
                f"Party {pid} needs {_n(seats, 'seat-equivalent')} but the largest table seats {largest_table}; "
                f"it will be split across at least {math.ceil(seats / largest_table)} tables."
            )

    # 5. Apart rules that contradict each other or the tables.
    pairs = sorted({tuple(sorted(r.guest_ids)) for r in event.rules if r.type == "apart"})
    for a, b in pairs:
        if by_id[a].party_id == by_id[b].party_id:
            report.warnings.append(
                f"{_label(by_id[a])} and {_label(by_id[b])} must sit apart but are both in party "
                f"{by_id[a].party_id}; that party will be split."
            )

    def apart_conflict(
        people: list[Guest], allowed: list[Table], who: str, against: str, noun: str, where: str = ""
    ) -> None:
        """Error if more of `people` must be mutually apart than `allowed` has tables."""
        ids = {g.id for g in people}
        group = largest_apart_group([(a, b) for a, b in pairs if a in ids and b in ids])
        if allowed and len(group) > len(allowed):
            report.errors.append(
                f"Apart rules contradict {against}: {len(group)} {who} must all sit at different tables "
                f"({_preview([_label(by_id[g]) for g in group])}), but the room has only "
                f"{_n(len(allowed), noun)}{where}."
            )

    apart_conflict(guests, tables, "guests", "each other", "table")
    apart_conflict(wheelchair, accessible, "wheelchair users", "the accessible tables", "accessible table")
    apart_conflict(elders, draught_free, "elders", "the draught rule", "table", " away from the draught")
    apart_conflict(
        wheelchair_elders, accessible_draught_free, "elders who use wheelchairs",
        "the accessible tables away from the draught", "accessible table", " away from the draught",
    )
    if pairs:
        report.info.append(f"Apart rules: {_n(len(pairs), 'pair')} must sit at different tables.")

    # 6. Elders and the scarce warm tables (soft: warnings only).
    if elders:
        warm_seats = _table_seats(warm)
        report.info.append(
            f"Elders: {_n(len(elders), 'guest')} aged 70+; warm tables: {_n(len(warm), 'table')} "
            f"with {_n(warm_seats, 'seat')}."
        )
        elder_seats = sum(g.seats for g in elders)
        family_seats = sum(_party_seats(parties[pid]) for pid in {g.party_id for g in elders})
        if not warm:
            report.warnings.append(f"No table is warm, so {_n(len(elders), 'elder')} will sit at normal tables.")
        elif elder_seats > warm_seats:
            report.warnings.append(
                f"Elders need {_n(elder_seats, 'seat-equivalent')} ({_n(len(elders), 'elder')}), but the warm tables "
                f"hold only {_n(warm_seats, 'seat')}; the oldest get warm seats first."
            )
        elif family_seats > warm_seats:
            report.warnings.append(
                f"Elders' families need {family_seats} seats to sit together at warm tables, which hold "
                f"{_n(warm_seats, 'seat')}; some elders will sit at normal tables or apart from part of their family "
                "(the oldest get priority)."
            )

    return report
